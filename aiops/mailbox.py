"""Brings real email in: from a mail account (IMAP, opened read-only) or from a folder of saved emails (.eml, .mbox).

It only ever reads. Folders are opened with EXAMINE and messages are fetched with PEEK, so nothing is sent, moved, deleted or marked as read.
Everything is kept in one database file on this computer.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import imaplib
import io
import json
import re
import socket
import ssl
from datetime import date, datetime, timedelta
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path

from .billread import BILL, MONEY, html_text, read, tidy
from .db import DB
from .ocr import text_of

HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com", "yahoo.com": "imap.mail.yahoo.com", "ymail.com": "imap.mail.yahoo.com", "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com",
         "aol.com": "imap.aol.com", "zoho.com": "imap.zoho.com", "fastmail.com": "imap.fastmail.com", "gmx.com": "imap.gmx.com"}
NO_PASSWORDS = {"outlook.com", "hotmail.com", "live.com", "msn.com"}          # Microsoft switched off app passwords for reading mail
MAX_PICTURES, SMALL_PICTURE = 3, 25_000
RECENT, HISTORY = 30, 400                                                     # days: every email, and only the ones about bills
MAX_EMAILS, MAX_BYTES, MAX_PAGES, MAX_TEXT = 1500, 12_000_000, 10, 60_000
WORDS = ("invoice", "bill", "payment", "receipt", "statement")
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_QUOTED = re.compile(r"^(?:On .{6,200}wrote:|-{2,} ?Original Message ?-{2,}|_{10,})\s*$", re.M | re.S)
_FILE = "Attached file: "


class MailError(RuntimeError):
    """Safe to show the user."""


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        pages = PdfReader(io.BytesIO(data)).pages
        return tidy("\n\n".join((pages[n].extract_text() or "") for n in range(min(len(pages), MAX_PAGES))))[:MAX_TEXT]
    except Exception:  # a broken file is reported as unreadable, it must not stop the other emails
        return ""


def split_quoted(text: str) -> tuple[str, str]:
    """What the sender wrote now, and the older email quoted below it."""
    at = [m.start() for m in _QUOTED.finditer(text) if m.end() - m.start() < 260]
    lines = re.search(r"^>.*(?:\n>.*)+", text, re.M)
    if lines:
        at.append(lines.start())
    cut = min(at) if at else len(text)
    return text[:cut].strip(), text[cut:].strip()


def _refs(m) -> list[str]:
    return re.findall(r"<[^<>\s]+>", f"{m.get('In-Reply-To', '')} {m.get('References', '')}")


def _header(m, name: str) -> str:
    try:
        return re.sub(r"\s+", " ", str(m.get(name, "") or "")).strip()
    except Exception:  # some senders write headers that cannot be decoded
        return ""


def parse(raw: bytes, at: datetime | None = None, me: set[str] = frozenset(), only_headers: bool = False) -> dict:
    """One email as a plain record. `at` is when the mail server received it: a sender can write any date they like."""
    m = email.message_from_bytes(raw, policy=email.policy.default)
    sender = next(iter(getaddresses([_header(m, "From")])), ("", ""))
    to = getaddresses([_header(m, "To"), _header(m, "Cc")])
    if at is None:
        try:
            at = parsedate_to_datetime(_header(m, "Date"))
            at = at.astimezone().replace(tzinfo=None) if at.tzinfo else at
        except (TypeError, ValueError):
            at = datetime.now()
    msgid = next(iter(re.findall(r"<[^<>\s]+>", _header(m, "Message-ID"))), "") or "<" + hashlib.sha256(raw).hexdigest()[:32] + ">"
    address = sender[1].lower()
    out = {"id": "m" + hashlib.sha256(msgid.encode()).hexdigest()[:16], "msgid": msgid, "refs": _refs(m), "at": at.isoformat(timespec="seconds"), "date": at.date().isoformat(), "from": sender[0] or address, "address": address,
           "to": ", ".join(n or a for n, a in to)[:300], "to_all": [a.lower() for _, a in to if a], "subject": _header(m, "Subject") or "(no subject)", "mine": address in me,
           "bulk": bool(m.get("List-Unsubscribe") or m.get("List-Id")) or bool(re.match(r"(?:no-?reply|do-?not-?reply|notifications?|news(?:letter)?|mailer-daemon)\b", address)), "body": "", "own": "", "files": "", "unreadable": [], "ocr": False}
    if only_headers or out["mine"]:
        return out
    plain, html, files, pictures, photos = "", "", [], 0, []

    def add_file(name: str, text: str, scan: bool) -> None:
        if len(text) < 20:
            out["unreadable"].append(name)
            files.append(_FILE + name)
        else:
            out["ocr"] = out["ocr"] or scan
            files.append(f"{_FILE}{name}{', read from a picture' if scan else ''}\n\n{text}")

    for part in m.walk():
        if part.is_multipart():
            continue
        name, kind = part.get_filename() or "", part.get_content_type()
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:
            data = b""
        if kind == "application/pdf" or name.lower().endswith(".pdf"):
            text = pdf_text(data) if len(data) <= MAX_BYTES else ""
            scan = len(text) < 300 and not MONEY.search(text) and len(data) <= MAX_BYTES and pictures < MAX_PICTURES      # a scan, or a scan with one line of text from the scanner app
            if scan:
                text, pictures = f"{text}\n\n{tidy(text_of(data, 'file.pdf'))}".strip()[:MAX_TEXT], pictures + 1
            add_file(name or "PDF", text, scan)
        elif kind.startswith("image/") and SMALL_PICTURE <= len(data) <= MAX_BYTES:
            photos.append((name or "a picture", kind, data, part.get_content_disposition() == "attachment"))
        elif name or part.get_content_disposition() == "attachment":
            if part.get_content_disposition() == "attachment":
                files.append(_FILE + (name or kind))
                if kind.startswith("image/") or re.search(r"\.(docx?|xlsx?|odt|zip|html?)$", name, re.I):
                    out["unreadable"].append(name or kind)
        elif kind in ("text/plain", "text/html"):
            try:
                text = data.decode(part.get_content_charset() or "utf-8", "replace")
            except LookupError:                        # an unknown character set
                text = data.decode("utf-8", "replace")
            if kind == "text/html":
                html += text
            else:
                plain += text + "\n"
    shown = html_text(html) if html else ""            # the version most mail apps show, so the proof is what the owner sees too
    text = (shown if len(shown) >= 20 else tidy(plain))[:MAX_TEXT]
    out["own"], quoted = split_quoted(text)
    if photos and BILL.search(f"{out['subject']} {photos[0][0]} {out['own']}") and not MONEY.search(out["own"] + " ".join(files)):
        for name, kind, data, _ in photos[:MAX_PICTURES]:      # a photo of a bill, in an email that talks about one and has no amount in its text
            add_file(name, tidy(text_of(data, "file." + kind.split("/")[1].replace("jpeg", "jpg")))[:MAX_TEXT], True)
    else:
        files += [_FILE + name for name, _, _, attached in photos if attached]
    out["files"] = "\n\n".join(files)
    out["body"] = "\n\n".join(x for x in (out["own"], quoted, out["files"]) if x)
    return out


class Store:
    """The emails that were read, in the same database as the decisions."""

    def __init__(self, db: DB) -> None:
        self.db = db
        db.run("CREATE TABLE IF NOT EXISTS mail (id TEXT PRIMARY KEY, at TEXT, record TEXT, bill TEXT)")
        db.run("CREATE TABLE IF NOT EXISTS mail_seen (place TEXT, item TEXT, PRIMARY KEY (place, item))")
        db.run("CREATE TABLE IF NOT EXISTS mail_file (path TEXT PRIMARY KEY, at INTEGER, mark TEXT)")

    def seen(self, place: str) -> set[str]:
        return {r["item"] for r in self.db.all("SELECT item FROM mail_seen WHERE place=?", (place,))}

    def add(self, place: str, item: str, record: dict | None) -> bool:
        """Saves one email. True when it was not here yet."""
        new = False
        with self.db.tx() as conn:
            if record:
                bill = None if record["mine"] else read(record["subject"], "\n\n".join(x for x in (record["own"], record["files"]) if x), date.fromisoformat(record["date"]))
                new = conn.execute("INSERT OR IGNORE INTO mail VALUES (?,?,?,?)", (record["id"], record["at"], json.dumps(record), json.dumps(bill))).rowcount > 0
            conn.execute("INSERT OR IGNORE INTO mail_seen VALUES (?,?)", (place, item))
        return new

    def has(self, mid: str) -> bool:
        return bool(self.db.one("SELECT 1 FROM mail WHERE id=?", (mid,)))

    def all(self) -> list[dict]:
        return [{**json.loads(r["record"]), "bill": json.loads(r["bill"])} for r in self.db.all("SELECT * FROM mail ORDER BY at, id")]

    def erase(self) -> None:
        self.db.run("DELETE FROM mail")
        self.db.run("DELETE FROM mail_seen")
        self.db.run("DELETE FROM mail_file")


def host_for(address: str) -> str:
    """The mail server for the well-known providers. Company addresses need the owner to type it."""
    domain = address.rsplit("@", 1)[-1].lower()
    if domain in NO_PASSWORDS:
        raise MailError("Outlook and Hotmail no longer allow this kind of sign-in. Use a folder of saved emails instead.")
    return HOSTS.get(domain, "")


def _day(d: date) -> str:
    return f"{d.day:02d}-{_MONTHS[d.month - 1]}-{d.year}"


class Imap:
    """One mail account, read-only."""

    def __init__(self, address: str, password: str, host: str, port: int = 993, make=None) -> None:
        self.address, self._password, self.host, self.port = address, password, host, port
        self._make = make or (lambda: imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=40))      # checks the server's certificate
        self.box: imaplib.IMAP4 | None = None
        self.places: list[tuple[str, str, bool]] = []

    def open(self) -> None:
        if self.box:
            try:
                self.box.noop()
                return
            except (OSError, imaplib.IMAP4.error):
                self.close()
        try:
            self.box = self._make()
        except ssl.SSLCertVerificationError:
            raise MailError(f"The mail server {self.host} could not prove who it is, so no password was sent.") from None
        except (OSError, imaplib.IMAP4.error) as e:
            raise MailError(f"No mail server found at {self.host}." if isinstance(e, socket.gaierror) else f"Could not reach {self.host}. Check the internet connection.") from None
        try:
            self.box.login(self.address, self._password)
        except (imaplib.IMAP4.error, UnicodeEncodeError):
            self.close()
            raise MailError("The mail server refused this address and password. Gmail, Yahoo and iCloud need an app password, not your normal one.") from None
        except OSError:
            self.close()
            raise MailError(f"Lost the connection to {self.host}.") from None
        self.places = self._find()

    def close(self) -> None:
        box, self.box = self.box, None
        try:
            if box:
                box.logout()
        except (OSError, imaplib.IMAP4.error):
            pass

    def _find(self) -> list[tuple[str, str, bool]]:
        """(folder name as the server spells it, a stable name, only the owner's sent mail)."""
        rows = [m.groups() for x in self.box.list()[1] or [] if isinstance(x, bytes) and (m := re.match(rb'\(([^)]*)\) (?:"[^"]*"|NIL) (.+)$', x))]
        named = {flag: name.decode("latin-1") for flags, name in rows for flag in (b"\\All", b"\\Sent", b"\\Archive") if flag.lower() in flags.lower().split()}
        if b"\\All" in named:                          # Gmail: one folder with everything, archived and sent mail too, without spam
            return [(named[b"\\All"], "all", False)]
        sent = named.get(b"\\Sent") or next((n.decode("latin-1") for _, n in rows if re.fullmatch(rb'"?(?:INBOX[./])?Sent(?: Items| Messages| Mail)?"?', n, re.I)), None)
        return [("INBOX", "inbox", False), *([(named[b"\\Archive"], "archive", False)] if b"\\Archive" in named else []), *([(sent, "sent", True)] if sent else [])]

    def _uids(self, *words: str) -> list[int]:
        kind, data = self.box.uid("SEARCH", *words)
        if kind != "OK":
            raise MailError("The mail server could not search this folder.")
        return [int(x) for x in b" ".join(d for d in data if d).split()]

    def _fetch(self, uids: list[int], what: str) -> dict[int, tuple[bytes, bytes]]:
        """uid -> (the server's notes, the text)."""
        kind, data = self.box.uid("FETCH", ",".join(map(str, uids)), what)
        out, notes, text = {}, b"", b""
        for x in [*(data or []), None]:
            if isinstance(x, tuple) or x is None:
                if m := re.search(rb"\bUID (\d+)", notes):
                    out[int(m.group(1))] = (notes, text)
                notes, text = (x[0], x[1]) if x else (b"", b"")
            elif isinstance(x, bytes):
                notes += b" " + x
        return out if kind == "OK" else {}

    def sync(self, store: Store, today: date, progress=lambda done, total: None, stop=lambda: False) -> int:
        """Reads what is new. It saves email by email, so a lost connection continues where it stopped."""
        self.open()
        try:
            work, new = [], 0
            for folder, place, sent in self.places:
                if self.box.select(folder, readonly=True)[0] != "OK":
                    raise MailError("The mail server would not open the inbox.")
                version = (self.box.response("UIDVALIDITY")[1] or [b"0"])[0] or b"0"
                key, since = f"{self.address}/{place}/{version.decode()}", _day(today - timedelta(days=HISTORY))
                every = [] if sent else self._uids("SINCE", _day(today - timedelta(days=RECENT)))[-MAX_EMAILS:]
                about = [] if sent else sorted({u for w in WORDS for u in self._uids("SINCE", since, "SUBJECT", f'"{w}"')})[-MAX_EMAILS:]
                mine = self._uids("SINCE", since)[-MAX_EMAILS:] if sent else self._uids("SINCE", since, "FROM", f'"{self.address}"')[-MAX_EMAILS:] if place == "all" else []
                have = store.seen(key)
                work.append((folder, key, sent, sorted({u for u in (*every, *about, *mine) if str(u) not in have}, reverse=True)))
            total, done = sum(len(w[3]) for w in work), 0
            for folder, key, sent, todo in work:
                if todo:
                    self.box.select(folder, readonly=True)
                for n in range(0, len(todo), 50):
                    heads = self._fetch(todo[n:n + 50], "(UID FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM TO CC DATE SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES LIST-UNSUBSCRIBE LIST-ID)])")
                    for uid in todo[n:n + 50]:
                        if stop():
                            return new
                        notes, head = heads.get(uid, (b"", b""))
                        if head:
                            when = imaplib.Internaldate2tuple(notes)
                            at = datetime(*when[:6]) if when else None
                            record = parse(head, at, {self.address.lower()}, only_headers=True)
                            size = int((re.search(rb"RFC822\.SIZE (\d+)", notes) or [0, 0])[1])
                            if b"\\Draft" in notes:
                                record = None
                            elif sent:
                                record["mine"] = True
                            elif not record["mine"] and size <= MAX_BYTES:
                                full = self._fetch([uid], "(UID BODY.PEEK[])").get(uid)
                                record = parse(full[1], at, {self.address.lower()}) if full and full[1] else record
                            elif not record["mine"]:
                                record.update(body="This email is too large to read here.", own="", unreadable=["a very large email"])
                            new += store.add(key, str(uid), record)
                        done += 1
                        progress(done, total)
            return new
        except (OSError, imaplib.IMAP4.error) as e:
            self.close()
            raise MailError(f"Lost the connection to {self.host}. It tries again by itself.") from e


def is_mbox(p: Path) -> bool:
    """Thunderbird keeps each mail folder in one file without an ending, like INBOX and Sent."""
    if p.suffix or p.name.lower() in NOT_READ or p.stat().st_size < 20:
        return False
    with p.open("rb") as f:
        return f.read(5) == b"From "


NOT_READ = {"trash", "junk", "spam", "bulk mail", "deleted", "deleted items", "deleted messages", "junk e-mail", "junk email", "drafts", "templates", "unsent messages", "outbox"}
_HEADER = re.compile(rb"[!-9;-~]+:")
_DELETED = re.compile(rb"^X-Mozilla-Status: ([0-9a-fA-F]{4})", re.M)


def mbox_emails(p: Path, start: int = 0):
    """The emails in a mail file, from a position on: (where it starts, its bytes, or nothing when it is too large)."""
    with p.open("rb") as f:
        f.seek(start)
        pos = begin = start
        held, size, blank, line_from = [], 0, True, None
        for line in f:
            if line_from:                              # "From ..." starts an email only between an empty line and a header
                if _HEADER.match(line):
                    if size:
                        yield begin, b"".join(held) if size <= MAX_BYTES * 2 else b""
                    begin, held, size = line_from[0], [], 0
                else:
                    held.append(line_from[1])
                    size += len(line_from[1])
                line_from = None
            if blank and line.startswith(b"From "):
                line_from = (pos, line)
            else:
                size += len(line)
                if size <= MAX_BYTES * 2:
                    held.append(line)
            blank = not line.strip()
            pos += len(line)
        if size:
            yield begin, b"".join(held) if size <= MAX_BYTES * 2 else b""


class Folder:
    """Saved emails on this computer: .eml files, .mbox files and the mail folder of Thunderbird, also in folders inside it."""

    def __init__(self, path: str, me: set[str] = frozenset()) -> None:
        self.path, self.me = Path(path), {a.lower() for a in me}

    def open(self) -> None:
        if not self.path.is_dir():
            raise MailError("That folder does not exist.")

    def close(self) -> None:
        """Nothing to close."""

    def sync(self, store: Store, today: date, progress=lambda done, total: None, stop=lambda: False) -> int:
        self.open()
        place, new = str(self.path.resolve()), 0
        have, todo = store.seen(place), []
        for p in sorted(self.path.rglob("*")):
            if p.is_file() and (p.suffix.lower() in (".eml", ".mbox") or is_mbox(p)):
                s = p.stat()
                mark = f"{p.relative_to(self.path).as_posix()}|{s.st_size}|{int(s.st_mtime)}"
                if mark not in have:
                    todo.append((p, mark))
        for n, (p, mark) in enumerate(todo, 1):
            if stop():
                break
            if p.suffix.lower() == ".eml":
                if p.stat().st_size <= MAX_BYTES * 2:
                    new += store.add(place, mark, parse(p.read_bytes(), None, self.me))
            else:
                new += self._mail_file(p, store, today, stop)
                if stop():
                    return new
                store.add(place, mark, None)
            progress(n, len(todo))
        return new

    def _mail_file(self, p: Path, store: Store, today: date, stop) -> int:
        """These files only grow, and can be very large, so the next reading starts where the last one ended."""
        size, path, new = p.stat().st_size, str(p.resolve()), 0
        old = store.db.one("SELECT * FROM mail_file WHERE path=?", (path,))
        start = old["at"] if old and old["at"] <= size and self._end(p, old["at"]) == old["mark"] else 0
        recent, first = (today - timedelta(days=RECENT)).isoformat(), (today - timedelta(days=HISTORY)).isoformat()
        for _, raw in mbox_emails(p, start):
            if stop():
                return new
            head = re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0]
            status = _DELETED.search(head)
            if not raw or (status and int(status.group(1), 16) & 8):
                continue
            h = parse(head + b"\n\n", None, self.me, only_headers=True)
            if h["date"] < first or store.has(h["id"]) or (h["date"] < recent and not h["mine"] and not any(w in h["subject"].lower() for w in WORDS)):
                continue                                # the same choice as for a mail account: everything new, and older emails about bills
            new += store.add(path, h["id"], parse(raw, None, self.me))
        if p.stat().st_size == size:
            store.db.run("INSERT OR REPLACE INTO mail_file VALUES (?,?,?)", (path, size, self._end(p, size)))
        return new

    @staticmethod
    def _end(p: Path, at: int) -> str:
        with p.open("rb") as f:
            f.seek(max(0, at - 200))
            return hashlib.sha256(f.read(at - f.tell())).hexdigest()[:20]
