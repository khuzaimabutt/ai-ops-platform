"""The owner's report: finds problems in the books and the inbox without being asked, shows the proof, and does nothing until the owner decides.

There is no AI in this file. Every check is a plain rule, so the same books always give the same report and each finding can be explained in
one sentence. The trade-off: it only finds the kinds of problem listed in `scan`, and it reads dates written like "by October 26".
A finding whose email quote cannot be found word for word in the email is dropped, never shown.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from . import policy
from .access import User
from .answer import _INJECTION
from .billread import UNNAMED
from .audit import Audit
from .corpus import Doc
from .db import DB, usd
from .ledger import Ledger, LedgerError

FIRM = "Harlow & Pine"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
_MONTH = "|".join(MONTHS)
_DATED = re.compile(rf"^({_MONTH}) (\d{{1,2}}), (\d{{4}}), from (.+?) to (.+)$")
_COMPLAINT = re.compile(r"\b(mistake|wrong|incorrect|overcharged|charged twice|not correct)\b", re.I)
_BY = re.compile(rf"\bby ({_MONTH}) (\d{{1,2}})\b")
_PHONE = re.compile(r"(?<![\w-])(?:\(\d{3}\) ?|\d{3}-)?\d{3}-\d{4}(?![\w-])")
THREAD_DOCS = ("bo-email-payment", "ke-email-vendor")  # email threads that already exist among the firm's documents
SOON_DAYS, UNDATED_SOON_DAYS, DUPLICATE_WINDOW, PRICE_JUMP = 3, 7, 45, 0.15
MONTHLY = range(25, 36)                                    # days between two bills that come once a month
SHOW_MAX = 330                                             # longer emails are shown as the marked part, with a link to the whole email
STOPPABLE = ("bank", "duplicate", "sender", "new", "price")  # bills that are not paid yet, so the mistake can still be stopped
HOLD_ONLY = "Hold only marks it here. Already set up the payment? Stop it at your bank."
MARK_ONLY = "This only marks it here. Nothing is paid or sent."


class ReportError(RuntimeError):
    """Safe to show the user."""


def nice(d: date) -> str:
    return f"{MONTHS[d.month - 1][:3]} {d.day}"


def days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


def sentences(text: str) -> list[str]:
    return [s.strip() for para in text.split("\n") for s in re.split(r"(?<=[.!?])\s+", para) if s.strip()]


def letter(body: str) -> list[str]:
    """The paragraphs of an email without the greeting and the name at the end."""
    paras = [p.strip() for p in body.split("\n\n") if p.strip()]
    if len(paras) > 1 and re.match(r"(hi|hello|dear)\b[^.!?]*,$", paras[0], re.I):
        paras = paras[1:]
    if len(paras) > 1 and not re.search(r"[.!?:]$", paras[-1], re.M):
        paras = paras[:-1]
    return paras


def gap(a: dict, b: dict) -> int:
    return abs((date.fromisoformat(a["issued"]) - date.fromisoformat(b["issued"])).days)


def by_date(text: str, year: int) -> date | None:
    m = _BY.search(text)
    try:
        return date(year, MONTHS.index(m.group(1)) + 1, int(m.group(2))) if m else None
    except ValueError:
        return None


def parse_thread(doc: Doc) -> list[dict]:
    """Splits a stored email thread into single emails. A section without a date line (a forwarded message) stays with the email above it."""
    out: list[dict] = []
    for block in re.split(r"^## ", doc.text, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        m = _DATED.match(head.strip())
        if m:
            sent = date(int(m.group(3)), MONTHS.index(m.group(1)) + 1, int(m.group(2)))
            out.append({"id": f"{doc.id}-{len(out) + 1}", "thread": doc.id, "date": sent.isoformat(), "from": m.group(4), "to": m.group(5),
                        "subject": re.sub(r"^Email thread, | \([^)]*\)$", "", doc.title), "body": body.strip()})
        elif out:
            out[-1]["body"] += f"\n\n{head.strip()}\n\n{body.strip()}"
    return out


class Report:
    signed, went = f"Grace Lindqvist\n{FIRM}", "went to"      # who signs a drafted message, and what is known about the accounts on earlier bills

    def __init__(self, db: DB, audit: Audit, docs: list[Doc], inbox: Path, today: date | None = None, hold: bool = False) -> None:
        """hold: keep back the emails marked "arrives_in_demo" until `arrive` is called, so a new email can be shown arriving."""
        self.db, self.audit = db, audit
        raw = json.loads(Path(inbox).read_text(encoding="utf-8"))
        self.today = today or date.fromisoformat(raw["today"])  # the invented inbox has a fixed "today", so the demo does not drift
        self.firm_people = set(raw["firm_people"]) | {FIRM}
        found = {d.id: d for d in docs}
        mails = [m for i in THREAD_DOCS if i in found for m in parse_thread(found[i])] + raw["emails"]
        self._all_emails = {m["id"]: m for m in mails}
        self._inbox = {m["id"] for m in raw["emails"]}
        self._all_bills = {b["id"]: {**b, "amount_c": b["quantity"] * b["unit_price_c"]} for b in raw["supplier_bills"]}
        self._holdable = {m["id"]: int(m["arrives_in_demo"]) for m in mails if m.get("arrives_in_demo")} if hold else {}
        self.teams = raw["teams"]
        self.create_tables()

    # ---------- storage ----------
    @property
    def ledger(self) -> Ledger:
        return Ledger(self.db)  # a demo reset rebuilds the tables, so never hold on to an old object

    def _fill(self) -> None:
        arrived = {r["id"] for r in self.db.all("SELECT id FROM report_arrived")}
        self.held = {k: n for k, n in self._holdable.items() if k not in arrived}
        self.emails = {k: m for k, m in self._all_emails.items() if k not in self.held}
        self.bills = {k: b for k, b in self._all_bills.items() if b["email"] not in self.held}

    def arrive(self) -> None:
        if not self.held:
            raise ReportError("Every demo email has already arrived. Reset the demo to see them again.")
        turn = min(self.held.values())
        for mid in [k for k, n in self.held.items() if n == turn]:
            self.db.run("INSERT OR IGNORE INTO report_arrived VALUES (?)", (mid,))
        self._fill()

    def create_tables(self) -> None:
        self.db.run("CREATE TABLE IF NOT EXISTS report_arrived (id TEXT PRIMARY KEY)")
        self.db.run("CREATE TABLE IF NOT EXISTS report_state (key TEXT PRIMARY KEY, status TEXT, until TEXT, note TEXT, by TEXT, day TEXT, at TEXT, item TEXT, result TEXT, changes TEXT, undo TEXT)")
        self._fill()

    def reset(self) -> None:
        self.db.run("DROP TABLE IF EXISTS report_state")
        self.db.run("DROP TABLE IF EXISTS report_arrived")
        self.create_tables()

    # ---------- what the version for real email does differently ----------
    strict, first_why, first_headline, first_fact = False, "You have never had a bill from this company before.", "You have never had a bill from them", "Bills before"

    @staticmethod
    def _stranger(address: str, known: list[str]) -> bool:
        return address not in known

    # ---------- finding ----------
    def _mail(self, mid: str | None, quote: str, label: str = "Open email") -> list[dict]:
        m = self.emails.get(mid or "")
        if not m or quote not in m["body"]:
            return []
        return [{"id": mid, "quote": quote, "label": label}]

    def _letter(self, m: dict) -> list[str]:
        return letter(m["body"])

    def _show(self, ref: dict, label: str, old: bool = False, sender: str = "", marks: tuple = ()) -> dict:
        """One email as the screen shows it: the words that matter are marked, a long email is cut to the part around them."""
        m = self.emails[ref["id"]]
        whole = [p.strip() for p in m["body"].split("\n\n") if p.strip()]
        paras = self._letter(m)
        if not any(ref["quote"] in p for p in paras):
            paras = whole
        if sum(map(len, paras)) > SHOW_MAX:
            paras = [p for p in paras if not _INJECTION.search(p)]
            at = next((n for n, p in enumerate(paras) if ref["quote"] in p), 0)
            paras = paras[max(0, at - 1):at + 1]
        return {"id": ref["id"], "label": label, "date": nice(date.fromisoformat(m["date"])), "from": m["from"], "address": m.get("address"), "sender_mark": sender, "old": old,
                "paras": paras, "marks": [ref["quote"], *marks], "cut": sum(map(len, paras)) < sum(map(len, self._letter(m))),
                "trick": bool(_INJECTION.search(m["body"]))}

    def _item(self, key: str, kind: str, title: str, why: str, due: date | None, since: date | None, amount_c: int, action: dict, **extra) -> dict:
        late = (self.today - due).days if due else None
        waiting = (self.today - since).days if since else None
        if due is None:
            bucket = "now" if kind in STOPPABLE else "soon" if (waiting or 0) >= UNDATED_SOON_DAYS else "wait"      # a suspicious bill without a date could be paid any day
            when = {"number": None, "text": "No date given"}
        elif late > 0:
            bucket, when = "now", {"number": late, "text": "day late" if late == 1 else "days late"}
        elif late == 0:
            bucket, when = "now", {"number": None, "text": "Due today"}
        else:
            bucket, when = ("soon" if -late <= SOON_DAYS else "wait"), {"number": -late, "text": "day left" if late == -1 else "days left"}
        cur = extra.pop("cur", "$")
        item = {"key": key, "kind": kind, "title": title, "why": why, "bucket": bucket, "when": when, "due": due.isoformat() if due else None, "late": late,
                "waiting": waiting, "amount_c": amount_c, "amount": usd(amount_c, cur) if amount_c else None, "cur": cur, "action": action,
                "emails": [], "bills": [], "compare": None, "reply": None, "note": None, "warning": None, "repeat": None, "complaint": False,
                "who": title, "label": "", "headline": title, "facts": [], "sign": None, "advice": None, "mails": [], "second": None, "bar": MARK_ONLY,
                "can_snooze": not (kind in STOPPABLE and (late or 0) >= 0 and due is not None),       # a bill due today must not be hidden until tomorrow
                "team": next((t["id"] for t in self.teams if kind in t["kinds"]), None)}
        item.update(extra)
        if any(_INJECTION.search(self.emails[e["id"]]["body"]) for e in item["emails"]):
            item["warning"] = "This email contains text written to trick AI tools. It was ignored."
        return item

    def scan(self) -> list[dict]:
        items = self._double_invoices() + self._unconfirmed_payments() + self._supplier_bills() + self._waiting_replies()

        def order(i: dict) -> tuple:
            """Today's work first. In it, bills that can still be stopped come before things that are already late, the largest amount first."""
            now = i["bucket"] == "now"
            stop = now and i["kind"] in STOPPABLE
            return not now, not stop, -i["amount_c"] if stop else 0, i["due"] or "9999", -(i["waiting"] or 0) if not i["due"] else 0, -i["amount_c"]
        return sorted(items, key=order)

    def _double_invoices(self) -> list[dict]:
        """We billed a client twice for the same thing, they paid both, and the books show nothing given back."""
        out = []
        for c in self.db.all("SELECT * FROM customers ORDER BY id"):
            seen: dict[tuple, dict] = {}
            for inv in self.ledger.invoices(c["id"]):
                k = (inv["description"], inv["amount_c"])
                first = seen.setdefault(k, inv)
                if first is inv or min(first["paid_c"], inv["paid_c"]) < inv["amount_c"] or first["credited_c"] or inv["credited_c"]:
                    continue
                amount, short = usd(inv["amount_c"]), c["name"].removesuffix(" LLC").removesuffix(" PC").removesuffix(" Inc")
                about = [m for m in self.emails.values() if c["contact_name"] in (m["from"], m["to"]) and amount in m["body"]]
                asked = next((m for m in about if m["from"] == c["contact_name"]), None)
                due, promise = None, []
                for m in about:
                    for s in sentences(m["body"]):
                        d = by_date(s, int(m["date"][:4]))
                        if d and m["from"] in self.firm_people and "refund" in s.lower():
                            due, promise = d, self._mail(m["id"], s, "Open the email")
                complaint = next((self._mail(asked["id"], s, "Open their first email") for s in sentences(asked["body"]) if "twice" in s), []) if asked else []
                why = f"{first['number']} and {inv['number']} are for the same work and both were paid."
                if due:
                    why += f" The refund was promised by {nice(due)}. The books still show $0.00 given back."
                first_name = c["contact_name"].replace("Dr. ", "").split()[0]
                back = usd(inv["credited_c"])
                out.append(self._item(
                    f"double-invoice:{inv['number']}", "refund", f"{short} paid twice", why, due, date.fromisoformat(asked["date"]) if asked else None, inv["amount_c"],
                    {"label": "I checked the bank, approve it", "does": [{"what": f"{inv['number']}, given back", "before": usd(inv["credited_c"]), "after": usd(inv["credited_c"] + inv["amount_c"])},
                                                              {"what": f"Email to {first_name}", "before": "Not written", "after": "Saved as a draft, not sent"}]},
                    emails=promise + complaint, bills=[first["number"], inv["number"]], compare=[first["number"], inv["number"]],
                    waiting_text=f"{first_name} first asked {days((self.today - date.fromisoformat(asked['date'])).days)} ago" if asked else None,
                    note="Check your bank first in case this refund was already sent outside the books.",
                    who=short, label="Paid you twice", headline="They paid you twice for the same work",
                    facts=[["To give back", amount], ["Given back so far", back]],
                    advice=["Check your bank first,", "in case this refund was already sent." + (f" It was promised by {nice(due)}." if due else "")],
                    mails=[self._show(e, "What they were told") for e in promise] + [self._show(e, "Their first email", old=bool(promise)) for e in complaint],
                    second={"label": "Already refunded", "action": "dismiss", "note": "Already refunded"}, bar="This only records it here. Send the money from your bank.",
                    reply_after={"to": c["contact_email"], "subject": f"Your {amount} refund",
                           "body": f"Hi {first_name},\n\nYou were charged twice for the same work, on invoices {first['number']} and {inv['number']}. I have approved your {amount} refund, and it will go back to the account you paid from.\n\nI'm sorry this took so long, and thank you for your patience.\n\n{self.signed}"},
                    customer=c["id"], invoice=inv["number"]))
        return out

    def _unconfirmed_payments(self) -> list[dict]:
        out = []
        for v in self.db.all("SELECT * FROM vendor_bills ORDER BY due"):
            due = date.fromisoformat(v["due"])
            if due >= self.today or "not received" not in v["status"]:
                continue
            mail = next((self._mail(m["id"], s) for m in reversed(list(self.emails.values())) if m["from"] in self.firm_people for s in sentences(m["body"]) if v["number"] in s), [])
            due_text = nice(due)
            source = next((self._mail(m["id"], s, "Open the bill email") for m in self.emails.values() for s in sentences(m["body"]) if v["number"] in s and usd(v["amount_c"]) in s), [])
            out.append(self._item(f"unconfirmed:{v['number']}", "check", f"{v['vendor']}: was this ever paid?", f"Bill {v['number']} was scheduled, but the bank never confirmed it. It was due {nice(due)}.",
                                  due, None, v["amount_c"], {"label": "I checked, it's paid", "does": [{"what": f"Bill {v['number']}", "before": "Not confirmed", "after": "Checked by you"}]},
                                  emails=mail + source, note="Look for this payment in the bank before you mark it.",
                                  who=v["vendor"], label="Payment never confirmed", headline="This payment was never confirmed",
                                  facts=[["It was due", due_text], ["Confirmed by the bank", "Not yet"]], advice=["Look for it in your bank first.", "If you pay without looking, it could be paid twice."],
                                  mails=[self._show(e, "Last email about it") for e in mail] + [self._show(e, "The bill", old=bool(mail)) for e in source],
                                  second={"label": "Not paid yet", "action": "snooze", "note": "Not paid yet"}, bar="This only marks it here. This app never pays a bill."))
        return out

    def _cleared(self) -> set[str]:
        """Bills the owner looked at and called right. Only these and paid bills can teach the app what is normal."""
        return {r["key"].split(":", 1)[1] for r in self.db.all("SELECT key FROM report_state WHERE status='dismissed'")}

    @staticmethod
    def _monthly(twin: dict, bill: dict, past: list[dict]) -> bool:
        """The same bill once a month is a normal monthly bill. It needs one earlier month as proof, so a first repeat is still shown."""
        same = [p for p in past if p["description"] == bill["description"] and p["amount_c"] == bill["amount_c"]]
        return gap(twin, bill) in MONTHLY and any(gap(a, b) in MONTHLY for a, b in zip(same, same[1:]))

    def _doubles(self, past: list[dict], year: str) -> int:
        """How many bills of this company were already found to be doubles this year."""
        return sum(p["status"].startswith("duplicate") and p["issued"].startswith(year) for p in past)

    def _supplier_bills(self) -> list[dict]:
        fine: set[str] = set()                         # bills that passed every check; for a real inbox they teach what is normal too
        out, bills, cleared = [], sorted(self.bills.values(), key=lambda b: (b["issued"], b["id"])), self._cleared()
        for n, b in enumerate(bills):
            if b["status"] != "to pay":
                continue
            found = len(out)
            cur, facts_of = b.get("cur", "$"), b.get("said", {})
            due, amount = date.fromisoformat(b["due"]) if b["due"] else None, usd(b["amount_c"], cur)
            past = [p for p in bills[:n] if p["vendor"] == b["vendor"]]
            known_good = [p for p in past if p["status"] in ("paid", "earlier") or p["id"] in cleared or p["id"] in fine]
            trusted = known_good or past
            if self.strict and not known_good:
                past = []                              # bills nobody has approved yet cannot make the next one look normal
            hold = {"label": "Hold this bill", "does": [{"what": f"Bill {b['id']}", "before": "To pay", "after": "On hold"}]}
            mail = self.emails.get(b["email"] or "")
            quote = lambda *words, fact="": facts_of.get(fact) or next((s for s in sentences(mail["body"]) if all(w in s for w in words)), "\0") if mail else "\0"
            told = lambda bill, word, fact: bill.get("said", {}).get(fact) or next((s for s in sentences(self.emails.get(bill["email"] or "", {}).get("body", "")) if word in s), "\0")
            twin = next((p for p in reversed(past) if p["description"] == b["description"] and p["amount_c"] == b["amount_c"] and p.get("cur", "$") == cur and gap(p, b) <= DUPLICATE_WINDOW), None)
            if twin and self._monthly(twin, b, past):
                twin = None
            same_item = [p for p in trusted if p["item"] == b["item"] and p.get("cur", "$") == cur]
            if self.strict:
                same_item = same_item[-3:]             # after a price rise that was accepted, the new price becomes the usual one
            if same_item and max(p["unit_price_c"] for p in same_item) > 1.1 * min(p["unit_price_c"] for p in same_item):
                same_item = []                         # a bill that is different every month, like power, has no usual price
            usual = sum(p["unit_price_c"] for p in same_item) / len(same_item) if same_item else 0
            rise = b["unit_price_c"] / usual - 1 if len(same_item) >= 2 else 0

            # who sent it: only a different address from the ones on earlier bills counts, and only when there is one to compare with
            known = [self.emails[p["email"]]["address"].lower() for p in trusted if self.emails.get(p["email"] or "", {}).get("address")]
            address = ((mail or {}).get("address") or "").lower()
            stranger = bool(known and address and self._stranger(address, known))
            part = "" if not stranger else address.split("@")[-1] if address.split("@")[-1] not in {k.split("@")[-1] for k in known} else address
            base = dict(cur=cur, who=b["vendor"], bar=HOLD_ONLY, second={"label": "This one is right", "action": "dismiss", "note": "This one is right"}, new_sender=stranger)
            this = lambda ref: [self._show(e, "This email", sender=part) for e in ref]

            if not past:
                ref = self._mail(b["email"], quote(b["id"], fact="id"))
                out.append(self._item(
                    f"new-company:{b['id']}", "new", f"First bill from {b['vendor']}", self.first_why, due, None, b["amount_c"], hold,
                    emails=ref, bills=[b["id"]], note="Check that someone here really ordered this.",
                    **{**base, "second": {"label": "We ordered this", "action": "dismiss", "note": "We ordered this"}}, label="First bill from them", headline=self.first_headline,
                    facts=[[self.first_fact, "0"], ["This bill", b["id"]]], advice=["Ask who ordered this.", "If nobody did, do not pay it."], mails=this(ref)))
            elif b["bank_last4"] and (banked := [p for p in trusted if p["bank_last4"]]) and b["bank_last4"] not in {p["bank_last4"] for p in banked}:
                trusted, old = banked, banked[-1]
                run = next((n for n, p in enumerate(reversed(trusted)) if p["bank_last4"] != old["bank_last4"]), len(trusted))
                # the phone number may only come from an earlier normal email, never from the one that asks for the change
                call = next(((p, _PHONE.search(self.emails[p["email"]]["body"]).group()) for p in reversed(trusted) if p["email"] in self.emails and _PHONE.search(self.emails[p["email"]]["body"])), None)
                advice = ["Call them on a number from an old bill.", "Don’t use a number from this email, and don’t reply to it."]
                if call:
                    month = MONTHS[int(self.emails[call[0]["email"]]["date"][5:7]) - 1]
                    advice = [f"Call them on {call[1]},", f"the number on their {month} email. Don’t reply to this one."]
                ref, before = self._mail(b["email"], quote(b["bank_last4"], fact="bank")), self._mail(old["email"], told(old, old["bank_last4"], "bank"), "Open the last normal email")
                home = self.emails[old["email"]]["address"].split("@")[-1] if stranger and "@" not in part and self.emails.get(old["email"] or "", {}).get("address") else ""
                out.append(self._item(
                    f"bank-changed:{b['id']}", "bank", f"{b['vendor']} has a new bank account", f"The last {run} bills {self.went} the account ending {old['bank_last4']}. This one asks for {b['bank_last4']}." if run > 1 else f"The last bill {self.went} the account ending {old['bank_last4']}. This one asks for {b['bank_last4']}.",
                    due, None, b["amount_c"], hold, emails=ref + before, bills=[old["id"], b["id"]], compare=[old["id"], b["id"]],
                    note="Call them on the number you already have, not one from this email. This is a common way to steal a payment.",
                    **{**base, "second": {"label": "I called, it’s real", "action": "dismiss", "note": "I called, it's real"}}, label="New bank account", headline="This bill has a new bank account",
                    facts=[[f"Last {run} bills {self.went}" if run > 1 else f"The last bill {self.went}", old["bank_last4"]], ["This one asks for", b["bank_last4"]]], sign="→", advice=advice,
                    mails=this(ref) + [self._show(e, "Last normal email", old=True, sender=home, marks=(call[1],) if call and call[0] is old else ()) for e in before]))
            elif self.strict and b["bank_last4"] and len(trusted) > 1 and not banked:
                ref = self._mail(b["email"], quote(b["bank_last4"], fact="bank"))
                out.append(self._item(
                    f"bank-changed:{b['id']}", "bank", f"{b['vendor']} now gives a bank account", f"Their earlier bills had no bank account in them. This one asks for {b['bank_last4']}.", due, None, b["amount_c"], hold, emails=ref, bills=[trusted[-1]["id"], b["id"]], compare=[trusted[-1]["id"], b["id"]],
                    **{**base, "second": {"label": "I called, it’s real", "action": "dismiss", "note": "I called, it's real"}}, label="First bank account from them", headline="They never gave a bank account before", facts=[["Earlier bills had", "No account"], ["This one asks for", b["bank_last4"]]], sign="→",
                    advice=["Call them on a number from an old bill.", "Don’t use a number from this email, and don’t reply to it."], mails=this(ref)))
            elif twin:
                year = b["issued"][:4]
                times = 1 + self._doubles(past, year)
                offices = twin.get("office") and b.get("office") and twin["office"] != b["office"]
                had = "have already paid" if twin["status"] == "paid" else "already have"
                title, why = f"{b['vendor']} sent the same bill twice", f"{b['id']} is for the same thing and the same amount as {twin['id']}, which you {had}."
                label, headline, facts = "Same bill twice", "They sent the same bill twice", [["You already paid" if twin["status"] == "paid" else "You already have", twin["id"]], ["This one asks again", b["id"]]]
                if offices:
                    title, why = "Two offices got the same bill", f"{b['vendor']} sent {twin['id']} to {twin['office']} and {b['id']} to {b['office']}. It is the same thing for the same amount, so pay only one."
                    label, headline, facts = "Same bill, two offices", title, [[f"{twin['office']} got", twin["id"]], [f"{b['office']} got", b["id"]]]
                repeat = f"This is the {('', 'first', 'second', 'third', 'fourth', 'fifth')[times] if times < 6 else str(times) + 'th'} double bill from them this year." if times > 1 else None
                ref, before = self._mail(b["email"], quote(b["id"], fact="id")), self._mail(twin["email"], told(twin, twin["id"], "id"), "Open the first bill's email")
                out.append(self._item(
                    f"double-bill:{b['id']}", "duplicate", title, why, due, None, b["amount_c"], hold, emails=ref + before, bills=[twin["id"], b["id"]], compare=[twin["id"], b["id"]], repeat=repeat,
                    **base, label=label, headline=headline, facts=facts, sign="=", advice=["Do not pay it again." if twin["status"] == "paid" else "Pay only one.", repeat or ("Same company, same amount." if b["description"] == UNNAMED else f"Same thing, same amount: {b['description']}.")],
                    mails=this(ref) + [self._show(e, "The first bill", old=True) for e in before],
                    reply={"to": b["vendor"], "subject": f"Is {b['id']} a duplicate?", "body": f"Hello,\n\nWe received {b['id']} for {amount}. It looks the same as {twin['id']}, which we {had}. Can you confirm it was sent by mistake?\n\nThank you,\n{self.signed}"}))
            elif stranger:
                ref = self._mail(b["email"], quote(b["id"], fact="id"))
                out.append(self._item(
                    f"new-sender:{b['id']}", "sender", f"{b['vendor']} wrote from a new address", f"This bill came from {address}. Earlier bills came from {known[-1]}.", due, None, b["amount_c"], hold, emails=ref, bills=[b["id"]],
                    **base, label="New sender address", headline="This bill came from a new address", facts=[["Bills from their usual address", str(len(known))], ["Bills from this one before", "0"]],
                    advice=["Call them on a number from an old bill.", "Don’t reply to this email."], mails=this(ref)))
            elif rise >= PRICE_JUMP:
                extra, old = round((b["unit_price_c"] - usual) * b["quantity"]), same_item[-1]
                ref, each = self._mail(b["email"], quote(usd(b["unit_price_c"]), fact="amount")), " each" if b["quantity"] > 1 else ""
                out.append(self._item(
                    f"price-up:{b['id']}", "price", f"{b['vendor']} costs {round(rise * 100)}% more", f"You normally pay {usd(old['amount_c'], cur)}. This bill is {amount}, because the price went from {usd(round(usual), cur)} to {usd(b['unit_price_c'], cur)}{each}.",
                    due, None, extra, hold, amount_note="more than usual", emails=ref, bills=[old["id"], b["id"]], compare=[old["id"], b["id"]],
                    **base, label=f"Costs {round(rise * 100)}% more", headline=f"This bill costs {round(rise * 100)}% more than usual", facts=[["You normally pay", usd(old["amount_c"], cur)], ["This bill asks for", amount]], sign="→",
                    advice=[f"{usd(round(usual), cur)} became {usd(b['unit_price_c'], cur)}{each}.", "Were you told about this? If not, ask them before you pay."], mails=this(ref),
                    reply={"to": b["vendor"], "subject": f"Price change on {b['id']}", "body": f"Hello,\n\nYour bill {b['id']} is {usd(b['unit_price_c'], cur)}{each}. Until now we paid {usd(round(usual), cur)}. Were we told about this change, and can we keep the old price?\n\nThank you,\n{self.signed}"}))
            if self.strict and len(out) == found:
                fine.add(b["id"])
        return out

    def _waiting_replies(self) -> list[dict]:
        out = []
        contacts = {c["contact_name"] for c in self.db.all("SELECT contact_name FROM customers")}
        for m in self.emails.values():
            complaint = next((s for s in sentences(m["body"]) if _COMPLAINT.search(s)), None)
            ask = complaint or next((s for s in sentences(m["body"]) if s.endswith("?")), None)
            answered = any(o["thread"] == m["thread"] and o["from"] in self.firm_people and o["date"] >= m["date"] for o in self.emails.values())
            if m["from"] not in contacts or not ask or answered:
                continue
            sent, due = date.fromisoformat(m["date"]), by_date(ask, int(m["date"][:4]))
            last = m["from"].split()[-1] if m["from"].startswith("Dr.") else m["from"].split()[0]
            hello = f"Dr. {last}" if m["from"].startswith("Dr.") else last
            out.append(self._item(f"reply:{m['id']}", "reply", f"{m['from']} is waiting for a reply", f"“{ask}”", due, sent, 0,
                                  {"label": "I've replied", "does": [{"what": "This email", "before": "Waiting", "after": "Answered by you"}]},
                                  who=m["from"], label="Waiting for a reply", headline="They are waiting for your reply",
                                  facts=[["They wrote", nice(sent)], ["They need it by", nice(due) if due else "No date"]], advice=[f"{days((self.today - sent).days)} without an answer.", "We found no reply to it in the inbox."],
                                  mails=[self._show(e, "Their email") for e in self._mail(m["id"], ask)], second={"label": "No reply needed", "action": "dismiss", "note": "No reply needed"},
                                  bar="This only marks it here. Write your answer in your own email.",
                                  emails=self._mail(m["id"], ask), complaint=bool(complaint), waiting_text=f"Waiting {days((self.today - sent).days)}. No reply found in the inbox.",
                                  reply={"to": m["from"], "subject": f"Re: {m['subject']}", "body": f"Hi {hello},\n\nThank you for your email. We are working on this and I will send it to you" + (f" by {MONTHS[due.month - 1]} {due.day}" if due else " this week") + f".\n\n{self.signed}"}))
        return out

    # ---------- reading ----------
    @staticmethod
    def owner_only(user: User) -> None:
        if user.role != "partner":
            raise PermissionError("This report is for the owner.")

    def _hidden(self, s: dict | None) -> bool:
        return bool(s and s["status"] == "snoozed" and s["until"] > self.today.isoformat())

    def open_items(self) -> list[dict]:
        """Everything still waiting for the owner: not decided and not hidden until tomorrow."""
        state = {r["key"]: r for r in self.db.all("SELECT * FROM report_state")}
        return [i for i in self.scan() if i["key"] not in state or (state[i["key"]]["status"] == "snoozed" and not self._hidden(state[i["key"]]))]

    def view(self, user: User) -> dict:
        self.owner_only(user)
        state = {r["key"]: r for r in self.db.all("SELECT * FROM report_state")}
        items = self.open_items()
        snoozed = sum(self._hidden(state.get(i["key"])) for i in self.scan())
        drafts = {d["id"]: d for d in self.db.all("SELECT * FROM drafts")} if any(json.loads(r["undo"]).get("draft") for r in state.values()) else {}
        letter_of = lambda r: (lambda d: {"to": d["to_addr"], "subject": d["subject"], "body": d["body"]} if d else None)(drafts.get(json.loads(r["undo"]).get("draft")))
        done = [{"key": r["key"], "title": json.loads(r["item"])["title"], "who": json.loads(r["item"]).get("who") or json.loads(r["item"])["title"], "draft": letter_of(r), "status": r["status"], "note": r["note"], "at": r["at"], "result": r["result"], "changes": json.loads(r["changes"]),
                 "emails": json.loads(r["item"])["emails"], "compare": json.loads(r["item"])["compare"], "can_undo": r["day"] == self.today.isoformat()}
                for r in sorted(state.values(), key=lambda r: r["at"], reverse=True) if r["status"] in ("done", "dismissed")]
        tomorrow = [{"key": r["key"], "who": json.loads(r["item"]).get("who") or json.loads(r["item"])["title"], "note": r["note"]} for r in sorted(state.values(), key=lambda r: r["at"], reverse=True) if self._hidden(r)]
        back = sum(i["amount_c"] for i in items if i["kind"] == "refund")
        risk = sum(i["amount_c"] for i in items if i["kind"] in ("bank", "duplicate", "price"))
        return {"today": self.today.isoformat(), "today_text": f"{self.today:%A}, {MONTHS[self.today.month - 1]} {self.today.day}", "money": self._money(items), "others": self._others(), "owner": user.name.split()[0], "items": items, "done": done, "snoozed": snoozed, "tomorrow": tomorrow,
                "totals": {"give_back": usd(back) if back else None, "at_risk": usd(risk) if risk else None, "late": sum((i["late"] or 0) > 0 for i in items),
                           **{b: sum(i["bucket"] == b for i in items) for b in ("now", "soon", "wait")}}}

    @staticmethod
    def _money(items: list[dict]) -> list[dict]:
        """The amounts behind today's work, one line for each kind of problem."""
        words = {"bank": "could go to the wrong account", "duplicate": "could be paid twice", "sender": "to check before you pay", "new": "to check before you pay", "price": "more than usual", "refund": "to give back", "check": "to check"}
        sums: dict[tuple, int] = {}
        for i in items:
            if i["bucket"] == "now" and i["amount_c"]:
                k = (i.get("money") or words.get(i["kind"], "to check"), i["cur"])      # different currencies are never added together
                sums[k] = sums.get(k, 0) + i["amount_c"]
        return [{"amount": usd(c, cur), "text": text, "own_line": "could" in text} for (text, cur), c in sums.items()]

    def _others(self) -> list[dict]:
        """Inbox emails that are not part of any problem. The screen says "nothing matched our checks", never "safe": these rules cannot catch everything."""
        used = {e["id"] for i in self.scan() for e in i["emails"]}
        bills = {b["email"]: b for b in self.bills.values() if b["email"]}
        out = []
        for m in sorted((m for k, m in self.emails.items() if k in self._inbox and k not in used), key=lambda m: m["date"], reverse=True):
            b, checked = bills.get(m["id"]), None
            if b:
                past = [p for p in self.bills.values() if p["vendor"] == b["vendor"] and p["issued"] < b["issued"]]
                same = [p for p in past if p["item"] == b["item"]]
                facts = [t for t, ok in (("same account as before", any(p["bank_last4"] == b["bank_last4"] for p in past)), ("usual price", same and abs(b["unit_price_c"] / same[-1]["unit_price_c"] - 1) < PRICE_JUMP), ("no other bill like it", True)) if ok]
                checked = f"Bill {b['id']}, {usd(b['amount_c'])}: {', '.join(facts)}."
            out.append({"id": m["id"], "from": m["from"], "subject": m["subject"], "date": nice(date.fromisoformat(m["date"])), "body": m["body"], "checked": checked})
        return out

    def email(self, user: User, mid: str) -> dict:
        self.owner_only(user)
        m = self.emails[mid]
        return {**m, "trick": bool(_INJECTION.search(m["body"]))}

    def bill(self, user: User, bid: str) -> dict:
        """One layout for the firm's own invoices and for supplier bills, so two can be compared line by line."""
        self.owner_only(user)
        inv = self.ledger.invoice(bid)
        if inv:
            pay = self.db.one("SELECT date FROM payments WHERE invoice=? ORDER BY date LIMIT 1", (bid,))
            return {"id": bid, "rows": [["From", FIRM], ["To", self.ledger.customer(inv["customer"])["name"]], ["Number", bid], ["Issued", inv["issued"]], ["For", inv["description"]],
                                        ["Amount", usd(inv["amount_c"])], ["Paid", pay["date"] if pay else "Not paid"], ["Given back", usd(inv["credited_c"])]]}
        b = self.bills[bid]
        held = self.db.one("SELECT status, changes FROM report_state WHERE key LIKE ? AND status='done'", (f"%:{bid}",))
        return {"id": bid, "rows": [["From", b["vendor"]], *([["Sent to", b["office"]]] if b.get("office") else []), ["Number", bid], ["Issued", b["issued"]], ["For", b["description"]], ["Price each", usd(b["unit_price_c"])], ["Amount", usd(b["amount_c"])],
                                    ["Bank account", f"ending {b['bank_last4']}"], ["Status", "on hold" if held else b["status"]]]}

    def morning_email(self, user: User) -> dict:
        """The same report as a short email. The demo only shows it. On a real inbox the owner can have it sent to themselves (`morning.py`)."""
        v = self.view(user)
        t, names = v["totals"], {"now": "NEEDS YOU NOW", "soon": "DUE SOON", "wait": "CAN WAIT"}
        head = f"{t['now']} {'thing needs' if t['now'] == 1 else 'things need'} you now" if t["now"] else "Nothing needs you today"
        out = [f"Good morning {v['owner']},", ""]
        for b, name in names.items():
            rows = [i for i in v["items"] if i["bucket"] == b]
            if rows:
                out.append(name)
                for i in rows:
                    when = f"{i['when']['number']} {i['when']['text']}" if i["when"]["number"] else i["when"]["text"].lower()
                    out.append(f"- {i['title']} ({when}{', ' + i['amount'] if i['amount'] else ''})")
                out.append("")
        out.append("Open the report to see the proof and decide. Nothing has been changed or sent.")
        return {"subject": f"{head}, {nice(self.today)}", "body": "\n".join(out)}

    # ---------- deciding ----------
    def act(self, user: User, key: str, action: str, note: str = "", reply: str = "") -> dict:
        self.owner_only(user)
        note, reply = (note or "").strip()[:300], (reply or "").strip()[:4000]
        with self.db.lock:
            old = self.db.one("SELECT * FROM report_state WHERE key=?", (key,))
            if action == "undo":
                return self._undo(user, key, old)
            if old and old["status"] in ("done", "dismissed"):
                raise ReportError("This has already been decided.")
            item = next((i for i in self.scan() if i["key"] == key), None)
            if not item:
                raise ReportError("This is no longer a problem in the books. Refresh the page.")
            if action == "snooze":
                if not item["can_snooze"]:
                    raise ReportError("This bill is due now, so it cannot wait until tomorrow.")
                return self._save(user, item, "snoozed", until=(self.today + timedelta(days=1)).isoformat(), note=note, result="It comes back tomorrow.")
            if action == "dismiss":
                if len(note) < 3:
                    raise ReportError("Please say why it's not a problem.")
                return self._save(user, item, "dismissed", note=note, result="Marked as checked by you.")
            if action != "approve":
                raise ReportError("Unknown action.")
            if item["kind"] == "refund":
                return self._refund(user, item, reply)
            return self._save(user, item, "done", result=item.get("result") or {"check": "You confirmed it was paid.", "reply": "You marked it as answered."}.get(item["kind"], "On hold here. Nothing was paid."), changes=item["action"]["does"])

    def _refund(self, user: User, item: dict, reply: str) -> dict:
        cust = self.ledger.customer(item["customer"])
        rule = policy.approval_rule("create_credit_memo", item["amount_c"])
        ok, why = policy.can_approve(user, "system", rule, cust["tag"])  # the report raised it, so the owner is not approving their own request
        if not ok:
            self.audit.log(user.id, "approval_denied", item["key"], {"why": why})
            raise PermissionError(why)
        try:
            result = self.ledger.credit_memo(cust["id"], item["invoice"], item["amount_c"], "Charged twice, approved from the report", True, user.id, self.today)
            draft, _ = self.ledger.save_draft(cust["id"], item["reply_after"]["subject"], reply or item["reply_after"]["body"], user.id, self.today)
        except LedgerError as e:
            raise ReportError(str(e)) from None
        memo = re.search(r"CM-\d+", result).group()
        return self._save(user, item, "done", result=f"Refund of {item['amount']} recorded here. Now send it from your bank.", changes=item["action"]["does"], undo={"memo": memo, "draft": draft})

    def _save(self, user: User, item: dict, status: str, until: str = "", note: str = "", result: str = "", changes: list | None = None, undo: dict | None = None) -> dict:
        at = datetime.combine(self.today, datetime.now().time()).isoformat(timespec="milliseconds")
        self.db.run("INSERT OR REPLACE INTO report_state VALUES (?,?,?,?,?,?,?,?,?,?,?)", (item["key"], status, until, note, user.id, self.today.isoformat(), at, json.dumps(item), result, json.dumps(changes or []), json.dumps(undo or {})))
        self.audit.log(user.id, f"report_{status}", item["key"], {"title": item["title"], "result": result, "note": note, "until": until})
        return {"ok": True, "status": status, "result": result}

    def _undo(self, user: User, key: str, old: dict | None) -> dict:
        if not old or old["status"] not in ("done", "dismissed", "snoozed"):
            raise ReportError("There is nothing to undo.")
        if old["day"] != self.today.isoformat():
            raise ReportError("This can only be undone on the same day.")
        undo = json.loads(old["undo"])
        if undo.get("memo"):
            self.ledger.void_credit(undo["memo"], user.id)
            self.db.run("DELETE FROM drafts WHERE id=?", (undo["draft"],))
        self.db.run("DELETE FROM report_state WHERE key=?", (key,))
        self.audit.log(user.id, "report_undone", key, undo)
        return {"ok": True, "status": "open", "result": "Undone. It is back on your list."}
