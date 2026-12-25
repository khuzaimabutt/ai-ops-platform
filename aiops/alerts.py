"""Decides which findings ring, which notify and which stay quiet, and can pass that on to the owner's phone.

There is no AI here either. `level` is the whole rule book. A phone message never holds a name, an amount or a bank detail, because it
travels through a notification service (ntfy) that is outside this system. Nothing is sent to a phone until the owner turns that on.

Each finding belongs to one team. That team's phone gets the alert; the owner's phone gets it when the team has no phone, or when nobody answers.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from .access import User
from .audit import Audit
from .report import UNDATED_SOON_DAYS, Report, ReportError

BIG_C = 100_000                      # over $1,000
RING_FROM, RING_UNTIL, NOTIFY_AT = 8, 21, 9
TRIES = 5                            # some networks cut off a share of connections; trying again straight away gets through
RINGS, GAP, LATER, RETRY = 3, timedelta(minutes=5), timedelta(hours=1), timedelta(minutes=1)
OWNER = "owner"
TEXT = {"ring": "A bill needs you before you pay it.", "missed": "Nobody answered an urgent alert. Please open the report.", "now": "Something new needs a look today.", "test": "This is a test ring. Your phone alerts work."}


def level(i: dict) -> str:
    """ring, now (one notification straight away), nine (the 9 AM group) or quiet (morning email only)."""
    late, big = i["late"], i["amount_c"] > BIG_C
    due = late is not None and late >= 0
    if i["kind"] == "bank" or (i["kind"] == "duplicate" and big):
        return "ring" if due else "now"
    if i["kind"] == "check" and big and (late or 0) >= 1:
        return "ring"
    if i["kind"] in ("new", "sender") or i["complaint"]:
        return "now"
    return "quiet" if i["kind"] == "price" else "nine"


def in_nine(i: dict, monday: bool) -> bool:
    """The day before, the due day, then daily for a week, then only on Mondays. Undated emails start after 7 days."""
    lvl, late = level(i), i["late"] if i["late"] is not None else (i["waiting"] or 0) - UNDATED_SOON_DAYS
    if lvl == "quiet" or (lvl != "nine" and late < 1) or late < (-1 if i["late"] is not None else 0):
        return False
    return late <= 7 or monday


class Ntfy:
    """Sends to the free ntfy app. The channel name is the only secret: anyone who knows it can read and answer, so it is long and random."""

    def __init__(self, path: Path, server: str = "https://ntfy.sh", page_url: str = "") -> None:
        self.path, self.server, self.page_url = Path(path), server.rstrip("/"), page_url
        self.error, self.since = "", "10m"

    @property
    def topic(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def turn_on(self) -> None:
        if not self.topic:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("alerts-" + secrets.token_urlsafe(24), encoding="utf-8")

    def turn_off(self) -> None:
        self.path.unlink(missing_ok=True)
        self.error = ""

    def _open(self, url: str, body: dict | None = None) -> str:
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json"} if body else {})
        for left in range(TRIES - 1, -1, -1):
            try:
                with urllib.request.urlopen(req, timeout=6) as r:
                    return r.read(200_000).decode("utf-8")
            except OSError as e:
                cut = isinstance(e, ConnectionError) or isinstance(getattr(e, "reason", None), ConnectionError)
                if not cut or not left:               # a slow or refusing service is not retried here, so a check never hangs for long
                    raise
                time.sleep(0.3)

    def send(self, text: str, loud: bool, answers: bool = False) -> bool:
        """True when there was nothing to do or it was delivered to the service. It cannot know if the phone itself was on."""
        topic = self.topic
        if not topic:
            return True
        msg = {"topic": topic, "title": "Needs you now" if loud else "For you", "message": text, "priority": 5 if loud else 3, "tags": ["rotating_light"] if loud else ["bell"]}
        if self.page_url:
            msg["click"] = self.page_url
        if answers:
            msg["actions"] = [{"action": "http", "label": label, "url": f"{self.server}/{topic}-back", "method": "POST", "body": word, "clear": True}
                              for label, word in (("I've seen it", "seen"), ("Ring me in 1 hour", "later"))]
        try:
            sent = json.loads(self._open(self.server, msg))
            if answers:
                self.since = str(sent["time"])        # the service's clock, so a wrong clock on this computer cannot hide an answer
            self.error = ""
            return True
        except (OSError, ValueError, KeyError, TypeError):
            self.error = "The last phone alert could not be sent. Check the internet connection."
            return False

    def answer(self) -> str:
        """The latest button pressed on the phone: seen, later or nothing."""
        topic, last = self.topic, ""
        if not topic:
            return ""
        try:
            for line in self._open(f"{self.server}/{topic}-back/json?poll=1&since={self.since}").splitlines():
                m = json.loads(line)
                if m.get("event") == "message" and m.get("message") in ("seen", "later"):
                    last, self.since = m["message"], m["id"]
        except (OSError, ValueError, KeyError, AttributeError):
            return ""                                 # no answer heard: keep ringing, which is the safe mistake
        return last


class Alerts:
    def __init__(self, report: Report, audit: Audit, phone_for, clock=datetime.now) -> None:
        """phone_for: makes the phone for the owner or for a team, given its id."""
        self.report, self.audit, self.clock = report, audit, clock
        self.phones: dict[str, Ntfy] = {k: phone_for(k) for k in (OWNER, *(t["id"] for t in report.teams))}
        self.db, self.lock = report.db, threading.Lock()
        self._listen_at = self._nine_at = datetime.min
        self._create()

    def _create(self) -> None:
        self.db.run("CREATE TABLE IF NOT EXISTS alerts (key TEXT, level TEXT, status TEXT, rings INTEGER, forced INTEGER, next_at TEXT, at TEXT, title TEXT, PRIMARY KEY (key, level))")
        if not self.db.one("SELECT 1 FROM alerts WHERE key='start'"):
            self._add("start", "", "old", "")          # what is already in the books on day one must not ring all at once
            self._all_known()

    def _all_known(self) -> None:
        for i in self.report.open_items():
            self._add(i["key"], level(i), "old", i["title"])

    def known(self) -> None:
        """The owner is looking at the screen that shows all of this, so none of it has to ring later."""
        with self.lock:
            self._all_known()
            if self.clock().hour >= NOTIFY_AT:         # and today's 9 AM message would only repeat it
                for who in self.phones:
                    self._add(f"nine:{who}", self.report.today.isoformat(), "old", "")

    def reset(self) -> None:
        with self.lock:
            self.db.run("DROP TABLE IF EXISTS alerts")
            self._create()

    def _add(self, key: str, lvl: str, status: str, title: str, forced: bool = False) -> None:
        now = self.clock().isoformat(timespec="seconds")
        self.db.run("INSERT OR IGNORE INTO alerts VALUES (?,?,?,0,?,?,?,?)", (key, lvl, status, int(forced), now, now, title))

    def _set(self, r: dict, status: str, rings: int, next_at: datetime | None = None, forced: int | None = None) -> None:
        now = self.clock()
        self.db.run("UPDATE alerts SET status=?, rings=?, forced=?, next_at=?, at=? WHERE key=? AND level=?",
                    (status, rings, r["forced"] if forced is None else forced, (next_at or now).isoformat(timespec="seconds"), now.isoformat(timespec="seconds"), r["key"], r["level"]))

    def _who(self, team: str | None) -> str:
        return team if team in self.phones and self.phones[team].topic else OWNER

    def _group(self, rows: list[dict], items: dict) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(self._who(items[r["key"]]["team"]), []).append(r)
        return out

    # ---------- the clock ----------
    def check(self, forced: bool = False) -> None:
        """Called every few seconds. `forced` is the demo button: it rings even at night, so the demo can be shown at any hour."""
        with self.lock:
            items = {i["key"]: i for i in self.report.open_items()}
            for i in items.values():
                if level(i) in ("ring", "now"):
                    self._add(i["key"], level(i), "waiting", i["title"], forced)
            now = self.clock()                         # read after adding, so a new alert is never "a moment in the future"
            self._hear(now, items)
            ring, tell, missed = [], [], []
            for r in self.db.all("SELECT * FROM alerts WHERE status IN ('waiting', 'ringing', 'later')"):
                item = items.get(r["key"])
                if not item or level(item) != r["level"]:
                    self._set(r, "closed", r["rings"])   # decided, hidden or changed, so stop
                elif datetime.fromisoformat(r["next_at"]) > now:
                    continue
                elif r["rings"] >= RINGS:
                    self._set(r, "missed" if r["level"] == "ring" else "told", r["rings"])
                    if r["level"] == "ring" and self._who(item["team"]) != OWNER:
                        missed.append(r)
                elif r["level"] == "now":
                    tell.append(r)
                elif r["forced"] or RING_FROM <= now.hour < RING_UNTIL:
                    ring.append(r)
            if missed:
                ok = self.phones[OWNER].send(TEXT["missed"], loud=True)
                self.audit.log("system", "alert_passed_to_owner", ", ".join(r["key"] for r in missed), {"phone": bool(self.phones[OWNER].topic) and ok})
            for who, rows in self._group(ring, items).items():
                ok = self.phones[who].send(TEXT["ring"], loud=True, answers=True)
                for r in rows:
                    self._set(r, "ringing", r["rings"] + 1, now + (GAP if ok else RETRY))
                    self.audit.log("system", "alert_rang", r["key"], {"ring": r["rings"] + 1, "to": who, "phone": bool(self.phones[who].topic) and ok})
            for who, rows in self._group(tell, items).items():
                ok = self.phones[who].send(TEXT["now"], loud=False)
                for r in rows:
                    self._set(r, "told" if ok else "waiting", r["rings"] + 1, now + RETRY)
                    self.audit.log("system", "alert_sent", r["key"], {"to": who, "phone": bool(self.phones[who].topic) and ok})
            self._nine(now, items)

    def _nine(self, now: datetime, items: dict) -> None:
        day = self.report.today
        if not NOTIFY_AT <= now.hour < RING_UNTIL or now < self._nine_at:
            return
        for who in self.phones:
            if self.db.one("SELECT 1 FROM alerts WHERE key=? AND level=?", (f"nine:{who}", day.isoformat())):
                continue
            n = sum(in_nine(i, day.weekday() == 0) for i in items.values() if self._who(i["team"]) == who)
            text = f"{n} {'thing needs' if n == 1 else 'things need'} a look today."
            if n and not self.phones[who].send(text, loud=False):
                self._nine_at = now + RETRY
                continue
            self._add(f"nine:{who}", day.isoformat(), "told" if n else "old", text)

    # ---------- the owner's answer ----------
    def _hear(self, now: datetime, items: dict) -> None:
        if now < self._listen_at:
            return
        self._listen_at = now + timedelta(seconds=10)
        for who, rows in self._group([r for r in self._ringing() if r["key"] in items], items).items():
            word = self.phones[who].answer()
            if word:
                self._answer(word, f"phone:{who}", rows)       # a team can only answer its own alerts

    def _ringing(self) -> list[dict]:
        return self.db.all("SELECT * FROM alerts WHERE status='ringing' ORDER BY at DESC, key")

    def _answer(self, word: str, by: str, rows: list[dict]) -> None:
        for r in rows:
            if word == "later":
                self._set(r, "later", 0, self.clock() + LATER, forced=0)
            else:
                self._set(r, "seen", r["rings"])
            self.audit.log(by, f"alert_{word}", r["key"])

    def answer(self, user: User, word: str) -> dict:
        self.report.owner_only(user)
        if word not in ("seen", "later"):
            raise ReportError("Unknown answer.")
        with self.lock:
            self._answer(word, user.id, self._ringing())
        return {"ok": True}

    def arrive(self, user: User) -> dict:
        """The demo button: the email that was held back arrives now."""
        self.report.owner_only(user)
        self.report.arrive()
        self.audit.log(user.id, "demo_email_arrived")
        self.check(forced=True)
        return self.view(user)

    def set_phone(self, user: User, action: str, who: str = OWNER) -> dict:
        self.report.owner_only(user)
        phone = self.phones[who]
        if action == "on":
            phone.turn_on()
        elif action == "off":
            phone.turn_off()
        elif action == "test":
            if not phone.topic:
                raise ReportError("Turn on phone alerts first.")
            if not phone.send(TEXT["test"], loud=True):
                raise ReportError(phone.error)
        else:
            raise ReportError("Unknown action.")
        self.audit.log(user.id, f"phone_alerts_{action}", who)
        return self.view(user)

    def view(self, user: User) -> dict:
        self.report.owner_only(user)
        teams = {t["id"]: t for t in self.report.teams}
        items, ringing = {i["key"]: i for i in self.report.open_items()}, None
        for r in self._ringing():
            i = items.get(r["key"])
            if i:
                ringing = {"key": i["key"], "title": i["title"], "why": i["why"], "when": i["when"], "amount": i["amount"], "at": r["at"], "ring": r["rings"], "of": RINGS,
                           "emails": i["emails"], "team": teams[i["team"]]["name"] if i["team"] else None, "team_phone": self._who(i["team"]) != OWNER}
                break
        log = self.db.all("SELECT key, level, status, rings, at, title FROM alerts WHERE status NOT IN ('old', 'waiting') ORDER BY at DESC LIMIT 12")
        return {"ringing": ringing, "log": log, "can_arrive": bool(self.report.held), "phones": [{"id": k, "name": teams[k]["name"] if k in teams else "You", "about": teams[k]["about"] if k in teams else "Anything a team has no phone for, or does not answer",
                            "on": bool(p.topic), "channel": p.topic, "error": p.error} for k, p in self.phones.items()]}
