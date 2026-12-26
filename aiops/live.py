"""The owner's page on a real inbox, running on the owner's own computer.

`python -m aiops live` starts it and opens the page. It reads the mail account (or a folder of saved emails), finds the bills in it, learns what
is normal for each company from their earlier bills, and applies the same fixed rules as the demo. It never deletes or pays anything, and the only
thing it can send is the morning email, to the owner's own address, when they turn that on (`morning.py`). A phone can open the page (`phone.py`).
Emails, decisions and settings stay in one folder on this computer (AIOPS_LIVE_DIR). The mail password is locked with the Windows account.
"""
from __future__ import annotations

import ctypes
import difflib
import json
import os
import re
import secrets
import sys
import threading
import time
import webbrowser
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .access import User
from .alerts import Alerts, Ntfy
from .audit import Audit
from .bankfile import EARLY, LATE, Bank, BankFileError, named, pair, steady
from .billread import BILL, CHANGED, accounts, kind_of, sentence
from .db import DB, usd
from .mailbox import Folder, Imap, MailError, Store, host_for
from .morning import Morning, deliver
from .phone import Door, PhoneError, home_address
from .report import _COMPLAINT, _INJECTION, MONTHS, PRICE_JUMP, Report, by_date, days, gap, letter, nice, sentences

TEAMS = [{"id": "accounts", "name": "Accounts", "about": "Bills and payments", "kinds": ["bank", "duplicate", "check", "new", "price", "sender", "unread", "paid"]},
         {"id": "clients", "name": "Client team", "about": "Replies", "kinds": ["refund", "reply"]}]
CHECK_SECONDS, HELPER_SECONDS = 60, 20
NOT_DUE_YET, NEW_FOR, REPLY_AFTER, SHOWN_DAYS = 30, 14, 2, 30
PARA_MAX = 420
FREE = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "ymail.com", "icloud.com", "me.com", "aol.com", "gmx.com", "proton.me", "protonmail.com", "zoho.com"}
BILLERS = {"intuit.com", "quickbooks.com", "xero.com", "stripe.com", "paypal.com", "freshbooks.com", "squareup.com", "bill.com", "waveapps.com", "zohobooks.com"}      # many companies send bills from these
_FILLER = re.compile(r"\b(?:accounts?|accounting|billing|invoices?|invoicing|payments?|finance|team|support|department|dept|office|limited|ltd|inc|llc|llp|pty|company|co|corp|corporation|gmbh|plc|the|no-?reply|via .*)\b\.?", re.I)


# ---------- the password ----------
class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]


def _windows(data: bytes, lock: bool) -> bytes:
    """Windows' own protection (DPAPI): only this Windows account on this computer can open it again."""
    crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    given, out = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), _Blob()
    ok = (crypt.CryptProtectData if lock else crypt.CryptUnprotectData)(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out))
    if not ok:
        raise OSError(ctypes.get_last_error(), "Windows could not lock or unlock the password")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


class Settings:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.file, self.secret, self._lock = self.folder / "settings.json", self.folder / "mail-password.bin", threading.Lock()
        try:
            self.values: dict = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.values = {}

    def save(self, **values) -> None:
        with self._lock:
            self.values.update(values)
            self.file.write_text(json.dumps(self.values, indent=1), encoding="utf-8")

    def keep_password(self, password: str) -> None:
        if sys.platform == "win32":
            self.secret.write_bytes(_windows(password.encode("utf-8"), lock=True))
        else:
            fd = os.open(self.secret, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(password.encode("utf-8"))

    def password(self) -> str:
        try:
            data = self.secret.read_bytes()
            return (_windows(data, lock=False) if sys.platform == "win32" else data).decode("utf-8")
        except OSError:
            return ""

    def forget(self) -> None:
        self.secret.unlink(missing_ok=True)
        self.file.unlink(missing_ok=True)
        self.values = {}


# ---------- companies ----------
def site(address: str) -> str:
    """billing@mail.acme.co.uk -> acme.co.uk"""
    parts = address.rsplit("@", 1)[-1].lower().split(".")
    return ".".join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "gov", "ac", "edu") else parts[-2:])


def shared(address: str) -> bool:
    return site(address) in FREE | BILLERS


def clean_name(name: str, address: str) -> str:
    n = re.sub(r"\s+", " ", _FILLER.sub(" ", name if "@" not in name else "")).strip(" ,.-|()'\"")
    return n if len(n) > 1 else site(address).split(".")[0].replace("-", " ").title() if address and not shared(address) else address.split("@")[0]


def _key(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.lower())


def plain_number(number: str | None) -> str:
    """INV-90 and 90 are the same bill."""
    return re.sub(r"^(?:INV(?:OICE)?|BILL|NO)[\W_]*(?=\w*\d)", "", number or "")


class Vendors:
    """Works out which company an email is from. A thief writes from a new address under a known name, so the name counts as well."""

    def __init__(self) -> None:
        self.by_address: dict[str, str] = {}
        self.by_mail: dict[str, str] = {}
        self.names: dict[str, str] = {}

    def of(self, m: dict) -> str:
        name = clean_name(m["from"], m["address"])
        k, label = _key(name), site(m["address"]).split(".")[0]
        found = self.by_address.get(m["address"]) or next((self.by_mail[r] for r in m["refs"] if r in self.by_mail), None)
        if not found and not shared(m["address"]):
            found = next((v for a, v in self.by_address.items() if site(a) == site(m["address"])), None)
        if not found and len(k) >= 3:
            found = self.names.get(k) or next((v for other, v in self.names.items() if min(len(k), len(other)) >= 5 and (k.startswith(other) or other.startswith(k))), None)
        if not found and not shared(m["address"]):
            found = next((v for a, v in self.by_address.items() if not shared(a) and len(label) >= 5 and difflib.SequenceMatcher(None, label, site(a).split(".")[0]).ratio() >= 0.8), None)
        found = found or name
        self.by_address.setdefault(m["address"], found)
        self.by_mail[m["msgid"]] = found
        self.names.setdefault(k, found)
        return found


# ---------- the report ----------
def by_day(text: str, sent: date) -> date | None:
    """When they need it. "Before Friday" is the first Friday after the day it was written, and "by January 4" in a December email is next year.
    "Next Friday" is left alone, because people mean different days by it."""
    named_day = by_date(text, sent.year)
    if named_day:
        return named_day if named_day >= sent - timedelta(days=60) else by_date(text, sent.year + 1)
    found = SOON.search(text)
    if not found:
        return None
    word = found.group(1).lower()
    return sent + timedelta(days=0 if word in ("today", "tonight") else 1 if word == "tomorrow" else (DAYS.index(word) - sent.weekday() - 1) % 7 + 1)


OUR_BILL = re.compile(r"\b(?:I|we)\b(?:[^.?!\n]|\.(?=\d)){0,40}\b(?:overcharged|(?:charged|billed|paid) twice)\b|\b(?:you|your)\b(?:[^.?!\n]|\.(?=\d)){0,40}\b(?:overcharged|(?:charged|billed) (?:me|us) twice)\b"
                      r"|\b(?:invoice|bill|amount|total)\b(?:[^.?!\n]|\.(?=\d)){0,60}\b(?:is|was|looks?|seems?)\b(?:[^.?!\n]|\.(?=\d)){0,20}\b(?:wrong|incorrect|not (?:right|correct)|a mistake|too high)\b", re.I)      # a client about a bill the owner sent them
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SOON = re.compile(rf"\b(?:by|before|until|no later than)\s+(?:the end of\s+)?(?:this\s+)?(today|tonight|tomorrow|{'|'.join(DAYS)})\b", re.I)
HOLDS = ("bank-changed", "new-company", "double-bill", "new-sender", "price-up")      # findings about one bill, where "done" means on hold
NOT_A_NAME = set("payment payments deposit transfer from to incoming credit ach wire online mobile check cheque cash atm zelle faster bank received ref reference the and inc ltd llc interest payroll refund savings account direct sepa giro standing order invoice inv no".split())


class LiveReport(Report):
    strict, went = True, "asked for"
    first_why, first_headline, first_fact = "You have not had a bill from this company before, or you never approved one.", "This company is new to you", "Bills you approved before"

    def __init__(self, db: DB, audit: Audit, store: Store, settings: Settings, clock=date.today) -> None:
        self.db, self.audit, self.store, self.settings, self.clock = db, audit, store, settings, clock
        self.teams, self.held, self._version, self._cache, self.bank = TEAMS, {}, 0, None, Bank(db)
        self.create_tables()

    @property
    def today(self) -> date:
        return self.clock()

    @property
    def signed(self) -> str:
        return "\n".join(x for x in (self.settings.values.get("owner"), self.settings.values.get("firm")) if x)

    @staticmethod
    def _stranger(address: str, known: list[str]) -> bool:
        """Companies write from billing@ one month and from accounts@ the next. Another website name is what counts."""
        return address not in known and (shared(address) or site(address) not in {site(k) for k in known})

    @staticmethod
    def _monthly(twin: dict, bill: dict, past: list[dict]) -> bool:
        """The same amount in a steady rhythm (weekly, monthly, every quarter) is normal once that rhythm was seen before."""
        same = [p for p in past if p["description"] == bill["description"] and p["amount_c"] == bill["amount_c"]]
        now = gap(twin, bill)
        return now >= 6 and any(abs(gap(a, b) - now) <= 4 for a, b in zip(same, same[1:]))

    def _fill(self) -> None:
        mails = self.store.all()
        start = date.fromisoformat(self.settings.values.get("connected_on") or self.today.isoformat())
        self.emails = {m["id"]: m for m in mails}
        self._sent, self._got = [m for m in mails if m["mine"]], [m for m in mails if not m["mine"]]
        self._inbox = {m["id"] for m in self._got}
        self.vendors, self.bills, self.vendor_of = Vendors(), {}, {}
        self._wrote: dict[str, str] = {}               # everyone the owner has written to, and when that began
        for s in self._sent:
            for a in s["to_all"]:
                self._wrote[a] = min(self._wrote.get(a, s["at"]), s["at"])
        for m in self._got:
            if m["bill"] and not m["bill"]["banks"] and m["address"] not in self.vendors.by_address and self._wrote.get(m["address"], "9") < m["at"] and OUR_BILL.search(m["own"]):
                m["bill"] = None                       # a client who writes about our bill did not send one
            b = m["bill"]
            if b and b["kind"] == "bill":
                self._add_bill(m, b, start)
            elif m["address"] in self.vendors.by_address or (CHANGED.search(m["own"]) and not m["bulk"]):
                self.vendor_of[m["id"]] = self.vendors.of(m)
            if b and b["kind"] == "paid":
                self._receipt(m, b)
        self._lines = self.bank.lines()
        signs = Counter(b["cur"] for b in self.bills.values())
        self._sign = signs.most_common(1)[0][0] if signs else "$"      # for bank files that do not name their currency
        self._version += 1

    def _add_bill(self, m: dict, b: dict, start: date) -> None:
        vendor = self.vendor_of[m["id"]] = self.vendors.of(m)
        mine = [x for x in self.bills.values() if x["vendor"] == vendor]
        known = {x["bank_last4"] for x in mine if x["bank_last4"]}
        bank = next((x for x in b["banks"] if x[0] not in known), None) or (b["banks"][0] if b["banks"] else None)      # one unknown account is enough to matter
        same = next((x for x in mine if b["number"] and plain_number(x["number"]) == plain_number(b["number"])), None)
        if same and same["amount_c"] == b["amount_c"] and (not bank or bank[0] == same["bank_last4"] or bank[0] in known):
            same["due"] = same["due"] or b["due"]      # a reminder for a bill that is already here
            return
        sent = date.fromisoformat(m["date"])
        due = date.fromisoformat(b["due"]) if b["due"] else None
        if m.get("ocr") and mine:
            b = {**b, "cur": mine[-1]["cur"]}          # a currency sign is easily misread in a picture
        old = sent < start and (due < start if due else (start - sent).days > NOT_DUE_YET)
        number = b["number"] or f"{nice(sent)} bill"
        bid = next(x for x in (number, f"{number} ({vendor})", f"{number} ({nice(sent)})", f"{number} ({m['id'][-4:]})") if x not in self.bills)
        self.bills[bid] = {"id": bid, "number": b["number"], "vendor": vendor, "item": kind_of(b["topic"]), "description": b["topic"], "issued": m["date"], "due": b["due"], "quantity": 1, "unit_price_c": b["amount_c"], "amount_c": b["amount_c"],
                           "cur": b["cur"], "bank_last4": bank[0] if bank else None, "status": "earlier" if old else "to pay", "email": m["id"], "said": {"id": b["said"]["id"] or b["said"]["amount"], "amount": b["said"]["amount"], "bank": bank[1] if bank else ""}}

    def _receipt(self, m: dict, r: dict) -> None:
        """A receipt settles a bill only when it cannot help a thief: same sender as the bill, and no unknown bank account on it."""
        for b in reversed(list(self.bills.values())):
            if b["status"] == "to pay" and b["amount_c"] == r["amount_c"] and b["cur"] == r["cur"] and self.emails[b["email"]]["address"] == m["address"] and (not r["number"] or not b["number"] or plain_number(r["number"]) == plain_number(b["number"])):
                others = {x["bank_last4"] for x in self.bills.values() if x["vendor"] == b["vendor"] and x["status"] == "earlier"}
                if not b["bank_last4"] or b["bank_last4"] in others:
                    b["status"] = "paid"
                return

    # ---------- finding ----------
    def scan(self) -> list[dict]:
        holds = self._holds()
        key = (self._version, self.today, tuple(sorted(self._cleared())), tuple(sorted(holds)))
        if not self._cache or self._cache[0] != key:
            found = super()._supplier_bills()
            self._paid = pair(list(self.bills.values()), self._lines, {i["bills"][-1] for i in found if i["kind"] == "duplicate"} | {k for k, r in holds.items() if r["key"].startswith("double-bill:")})
            self._suppliers = self._with_bank(found)
            self._cache = (key, super().scan())
        return self._cache[1]

    def _double_invoices(self) -> list[dict]:
        return self._bank_notes() + self._bank_lines()

    def _unconfirmed_payments(self) -> list[dict]:
        return self._unread()

    def _letter(self, m: dict) -> list[str]:
        """What they wrote now and what is in the attached files, without older emails quoted below."""
        return (letter(m["own"]) if m["own"] else []) + [p for p in m["files"].split("\n\n") if p] or [m["body"]]

    def _show(self, ref: dict, label: str, old: bool = False, sender: str = "", marks: tuple = ()) -> dict:
        out = super()._show(ref, label, old, sender, marks)
        short = []
        for p in out["paras"]:                          # real emails can have very long paragraphs: keep the part around the marked words
            if len(p) > PARA_MAX:
                at = max(0, p.find(ref["quote"]))
                a = max(p.rfind("\n", 0, max(0, at - 90)) + 1, at - 150) if at > 150 else 0
                z = min(len(p), max(a + PARA_MAX, at + len(ref["quote"])))
                p, out["cut"] = ("… " if a else "") + p[a:z].strip() + (" …" if z < len(p) else ""), True
            short.append(p)
        return {**out, "paras": short, "address": out["address"] or None, "picture": bool(self.emails[ref["id"]].get("ocr"))}

    def _bank_notes(self) -> list[dict]:
        """An email that says the bank details changed, without a bill in it. This is how most of these thefts start."""
        out, billed = [], {b["email"] for b in self.bills.values()}
        for m in self._got:
            words = CHANGED.search(m["own"])
            if not words or m["id"] in billed or m["bulk"] or (self.today - date.fromisoformat(m["date"])).days > SHOWN_DAYS or not (BILL.search(m["body"]) or re.search(r"\bpay(?:ments?|ing|able)?\b|\btransfer\b|\biban\b|\bbank\b", m["own"], re.I)):
                continue
            vendor = self.vendor_of.get(m["id"], m["from"])
            past = [b for b in self.bills.values() if b["vendor"] == vendor and b["bank_last4"] and b["status"] != "to pay" and b["issued"] <= m["date"]]
            asks = next((a for a in accounts(m["own"]) if a[0] not in {b["bank_last4"] for b in past}), None)
            quote = sentence(m["body"], m["body"].find(words.group()))
            ref = self._mail(m["id"], quote)
            before = self._mail(past[-1]["email"], past[-1]["said"]["bank"]) if past and past[-1]["said"]["bank"] else []
            out.append(self._item(f"bank-note:{m['id']}", "bank", f"{vendor} says their bank account changed", "This email asks you to use new bank details.", None, date.fromisoformat(m["date"]), 0,
                                  {"label": "Do not use it", "does": [{"what": "New bank details", "before": "Not checked", "after": "Marked: do not use"}]}, emails=ref + before, result="Marked: do not use. Nothing was changed at your bank.",
                                  who=vendor, label="New bank details", headline="They say their bank account changed", sign="→", bar=("This only marks it here. Change nothing at your bank until you have called them."),
                                  facts=[["Their earlier bills asked for", past[-1]["bank_last4"] if past else "Not known"], ["This email asks for", asks[0] if asks else "Another account"]],
                                  advice=["Call them on a number you already have.", "Don’t use a number from this email, and don’t reply to it."],
                                  mails=[self._show(e, "This email", marks=(asks[1],) if asks else ()) for e in ref] + [self._show(e, "Last normal bill", old=True) for e in before],
                                  second={"label": "I called, it’s real", "action": "dismiss", "note": "I called, it's real"}))
        return out

    # ---------- the bank file ----------
    def _holds(self) -> dict[str, dict]:
        """Bills the owner put on hold: bill -> the saved decision."""
        return {r["key"].split(":", 1)[1]: r for r in self.db.all("SELECT * FROM report_state WHERE status='done'") if r["key"].split(":", 1)[0] in HOLDS}

    def _cleared(self) -> set[str]:
        """Only an answer about the bill itself can teach the app what is normal."""
        return {r["key"].split(":", 1)[1] for r in self.db.all("SELECT key FROM report_state WHERE status='dismissed'") if r["key"].split(":", 1)[0] in HOLDS}

    def _supplier_bills(self) -> list[dict]:
        return self._suppliers

    def _doubles(self, past: list[dict], year: str) -> int:
        """Only doubles the owner has confirmed by putting them on hold are counted."""
        held = {r["key"] for r in self._holds().values()}
        return sum(f"double-bill:{p['id']}" in held and p["issued"].startswith(year) for p in past)

    def _wrote_again(self, m: dict) -> list[dict]:
        """The newest email from the same address after this one, when it is not a bill itself."""
        new = next((x for x in reversed(self._got) if x["address"] == m["address"] and x["at"] > m["at"] and not x["bill"] and not x["bulk"]), None)
        said = sentences(new["own"]) if new else []
        return [self._show(e, "They wrote again") for e in self._mail(new["id"], said[0])] if said else []

    def _with_bank(self, items: list[dict]) -> list[dict]:
        """A bill that needs a look, but the money has already left."""
        for i in items:
            x = self._paid.get(i["bills"][-1])
            if x:
                day = nice(date.fromisoformat(x["date"]))
                i["paid_on"], i["bar"] = x["date"], f"Your bank file shows it was paid on {day}. Only your bank can stop a payment."
                if i["kind"] in ("bank", "sender"):
                    i["advice"] = [f"It was already paid on {day}. Call your bank now.", "Then call them on a number from an old bill."]
                elif i["kind"] == "duplicate" and i["bills"][0] in self._paid:
                    i["advice"] = ["You already paid both.", "Ask them to send one back."]
            # An answer is only shown for harmless questions. When the account or the sender is in doubt, an answer by email proves nothing.
            if i["kind"] in ("duplicate", "price") and (new := self._wrote_again(self.emails[self.bills[i["bills"][-1]]["email"]])):
                i["mails"], i["label"], i["advice"] = i["mails"][:1] + new, f"{i['label']}, new email", [i["advice"][0], f"They wrote again on {new[0]['date']}."]
        return items

    def _line(self, x: dict, label: str, old: bool = False) -> dict:
        """A bank line, shown the way an email is shown."""
        amount = usd(abs(x["cents"]), x["cur"] or self._sign)
        return {"id": None, "label": label, "date": nice(date.fromisoformat(x["date"])), "from": "Your bank file", "address": None, "sender_mark": "", "old": old, "paras": [f"{x['text']}\n{'Paid out' if x['cents'] < 0 else 'Came in'}: {amount}"], "marks": [amount], "cut": False, "trick": False}

    def _ago(self, day: date) -> dict:
        n = (self.today - day).days
        return {"number": n, "text": "day ago" if n == 1 else "days ago"} if n > 0 else {"number": None, "text": "Today"}

    def _bank_lines(self) -> list[dict]:
        """What only the bank knows: money that left for a bill on hold, a bill nobody paid, a bill paid twice and a client who paid twice."""
        if not self._lines:
            return []
        out, day = [], lambda x: date.fromisoformat(x["date"])
        first, last, holds, flagged = day(self._lines[0]), day(self._lines[-1]), self._holds(), {i["bills"][-1] for i in self._suppliers}
        used, by_vendor = {x["id"] for x in self._paid.values()}, {}
        for b in self.bills.values():
            by_vendor.setdefault(b["vendor"], []).append(b)
        for vendor, bills in by_vendor.items():
            mine = [x for x in self._lines if x["cents"] < 0 and named(x["text"], vendor)]
            loose = [x for x in mine if x["id"] not in used]
            for b in bills:
                proof, x = self._mail(b["email"], b["said"]["amount"]), self._paid.get(b["id"])
                base = dict(emails=proof, cur=b["cur"], who=vendor, bills=[b["id"]])
                if b["id"] in holds:
                    if x and "paid_on" not in json.loads(holds[b["id"]]["item"]):      # they did not know this when they put it on hold
                        out.append(self._item(f"held-paid:{b['id']}", "bank", f"{vendor}: a bill on hold was paid", "You put this bill on hold, but the money left your account.", None, day(x), b["amount_c"], {"label": "I’ve called my bank", "does": [{"what": f"Bill {b['id']}", "before": "Paid while on hold", "after": "Bank called"}]},
                                              **base, result="Marked: you called your bank.", label="Paid while on hold", headline="A bill on hold was paid", when=self._ago(day(x)), money="paid while on hold", facts=[["You put on hold", b["id"]], ["It was paid on", nice(day(x))]], advice=["Call your bank now.", "The sooner you call, the better the chance to get it back."],
                                              mails=[self._line(x, "Your bank")] + [self._show(e, "The bill", old=True) for e in proof], second={"label": "That is fine", "action": "dismiss", "note": "That is fine"}, bar="This only marks it here. Only your bank can stop a payment."))
                    continue
                due, issued = date.fromisoformat(b["due"]) if b["due"] else None, date.fromisoformat(b["issued"])
                if x or not due or b["status"] == "paid" or b["id"] in flagged or issued < first or due + timedelta(days=3) > last or (self.today - due).days > SHOWN_DAYS * 2:
                    continue
                near = lambda y: issued - timedelta(days=EARLY) <= day(y) <= due + timedelta(days=LATE)
                if not any(y["id"] in used for y in mine) or any(near(y) for y in loose) or any(near(y) and y["cents"] == -b["amount_c"] and y["id"] not in used for y in self._lines):
                    continue                            # never paid from this account, or some other payment could be this one: better quiet than wrong
                out.append(self._item(f"unpaid:{b['id']}", "check", f"{vendor}: was this ever paid?", f"Bill {b['id']} was due {nice(due)}, and no payment for it is in your bank file.", due, None, b["amount_c"], {"label": "I checked, it’s paid", "does": [{"what": f"Bill {b['id']}", "before": "No payment found", "after": "Checked by you"}]},
                                      **base, label="No payment found", headline="No payment was found for this bill", facts=[["It was due", nice(due)], ["In your bank file", "Not found"]], advice=["Look for it in your bank first.", "It could have been paid by card or from another account."],
                                      mails=[self._show(e, "The bill") for e in proof], second={"label": "Not paid yet", "action": "snooze", "note": "Not paid yet"}, bar="This only marks it here. This app never pays a bill."))
            for x in loose:
                twin = min((y for y in mine if y is not x and y["cents"] == x["cents"] and abs((day(y) - day(x)).days) <= 20 and (y["id"] in used or y["id"] < x["id"])), key=lambda y: abs((day(y) - day(x)).days), default=None)
                if twin and (self.today - day(x)).days <= SHOWN_DAYS * 2 and not steady(x, mine):
                    out.append(self._twice("paid-twice", vendor, *sorted((twin, x), key=lambda y: y["date"])))
        payers: dict[str, list[dict]] = {}
        for x in self._lines:
            who = " ".join(w for w in re.sub(r"[^a-z ]", " ", x["text"].lower()).split() if w not in NOT_A_NAME)
            if x["cents"] > 0 and len(who) >= 4:        # "deposit" alone does not say who paid
                payers.setdefault(who, []).append(x)
        for who, got in payers.items():
            for a, x in zip(got, got[1:]):
                if a["cents"] == x["cents"] and (day(x) - day(a)).days <= 20 and (self.today - day(x)).days <= SHOWN_DAYS * 2 and not steady(x, got):
                    out.append(self._twice("got-twice", who.title()[:40], a, x))
        return out

    def _twice(self, name: str, who: str, a: dict, b: dict) -> dict:
        out, amount, one, two = name == "paid-twice", usd(abs(b["cents"]), b["cur"] or self._sign), nice(date.fromisoformat(a["date"])), nice(date.fromisoformat(b["date"]))
        ask = f"Hello,\n\nWe paid {amount} on {one} and again on {two}. We think the second payment was a mistake. Could you send it back, or tell us which bill it was for?\n\nThank you,\n{self.signed}"
        tell = f"Hello,\n\nWe received {amount} from you on {one} and again on {two}. Was the second payment a mistake? If so, I will send it back to the account it came from.\n\n{self.signed}"
        return self._item(f"{name}:{b['id']}", "refund", f"{'You paid ' + who if out else who + ' paid you'} twice", f"The same amount {'left' if out else 'came into'} your account on {one} and on {two}.", None, date.fromisoformat(b["date"]), abs(b["cents"]),
                          {"label": "I’ve asked for it back" if out else "I’ve sorted it out", "does": [{"what": amount, "before": "Paid twice", "after": "Dealt with by you"}]}, cur=b["cur"] or self._sign, who=who, label="You paid twice" if out else "Paid you twice", bucket="now", when=self._ago(date.fromisoformat(b["date"])), money="to ask back" if out else "may have to go back",
                          headline="You may have paid them twice" if out else "They may have paid you twice", facts=[["First payment", one], ["Second payment", two]], sign="=", advice=["Ask them which bill the second one was for." if out else "Ask them before you send it back.", "Both payments are the same amount." if out else "It could also be for two different things."],
                          mails=[self._line(b, "Second payment"), self._line(a, "First payment", old=True)], second={"label": "Both are right", "action": "dismiss", "note": "Both are right"}, bar="This only marks it here. This app never moves money.", reply={"to": who, "subject": f"Two payments of {amount}", "body": ask if out else tell})

    def _unread(self) -> list[dict]:
        """Emails that look like a bill but could not be read. Saying nothing about them would look like "all fine"."""
        out = []
        for m in self._got:
            if m["bill"] and m["bill"]["kind"] == "unread" and not (m["bulk"] and m["bill"]["amount_c"]) and (self.today - date.fromisoformat(m["date"])).days <= NEW_FOR:
                file, found = m["unreadable"][0] if m["unreadable"] else "", usd(m["bill"]["amount_c"], m["bill"]["cur"]) if m["bill"]["amount_c"] else ""
                quote = next((s for s in sentences(m["own"]) if BILL.search(s)), None) or next(iter(sentences(m["body"])), "")
                ref = self._mail(m["id"], quote) if quote else []
                vendor = self.vendor_of.get(m["id"]) or clean_name(m["from"], m["address"])
                out.append(self._item(f"unread:{m['id']}", "unread", f"{vendor}: a bill we could not read", "It looks like a bill, but " + ("no number, date or bank account" if found else "no amount") + " was found in it.", None, date.fromisoformat(m["date"]), 0,
                                      {"label": "I’ve looked at it", "does": [{"what": "This email", "before": "Not read", "after": "Looked at by you"}]}, emails=ref, result="You looked at it yourself.", who=vendor, label="Could not be read", headline="We could not read this bill",
                                      facts=[["It came on", nice(date.fromisoformat(m["date"]))], ["Amount", found or "Not found"]], advice=["Open it in your own email.", "It names an amount, but no number, date or bank account." if found else f"{file} is a picture or a file type this app cannot read." if file else "It may only have a link to the bill."],
                                      mails=[self._show(e, "Their email") for e in ref], second={"label": "Not a bill", "action": "dismiss", "note": "Not a bill"}, bar="Nothing in it was checked. Look at it yourself before you pay."))
        return out

    def _waiting_replies(self) -> list[dict]:
        """People the owner has written to before, who asked something and got no answer."""
        out, seen = [], set()
        for m in reversed(self._got):                   # the newest question of each person, also when they wrote something else after it
            if m["address"] in seen:
                continue
            sent = date.fromisoformat(m["date"])
            waiting = (self.today - sent).days
            if m["bulk"] or waiting > SHOWN_DAYS or self._wrote.get(m["address"], "9") >= m["at"] or m["bill"] or any(s["at"] > m["at"] and (m["address"] in s["to_all"] or m["msgid"] in s["refs"]) for s in self._sent):
                continue
            said = sentences(m["own"])
            complaint = next((s for s in said if _COMPLAINT.search(s) or OUR_BILL.search(s)), None)
            ask = complaint or next((s for s in said if s.endswith("?") and len(s) > 12), None)
            due = by_day(ask, sent) if ask else None
            if not ask or (waiting < REPLY_AFTER and not complaint and not due):
                continue
            seen.add(m["address"])
            new = self._wrote_again(m)
            first = m["from"].split()[0] if "@" not in m["from"] else ""
            ref = self._mail(m["id"], ask)
            out.append(self._item(f"reply:{m['id']}", "reply", f"{m['from']} is waiting for a reply", f"“{ask}”", due, sent, 0, {"label": "I've replied", "does": [{"what": "This email", "before": "Waiting", "after": "Answered by you"}]},
                                  who=m["from"], label="Waiting for a reply, new email" if new else "Waiting for a reply", headline="They are waiting for your reply", facts=[["They wrote", nice(sent)], ["They need it by", nice(due) if due else "No date"]],
                                  advice=[f"{days(waiting)} without an answer." if waiting else "It came today.", f"They wrote again on {new[0]['date']}. Read that first." if new else "We found no reply to it in your sent mail."], mails=[self._show(e, "Their email") for e in ref] + new,
                                  second={"label": "No reply needed", "action": "dismiss", "note": "No reply needed"}, bar="This only marks it here. Write your answer in your own email.", emails=ref, complaint=bool(complaint),
                                  reply={"to": m["address"], "subject": f"Re: {m['subject']}", "body": f"Hi {first},".replace(" ,", ",") + "\n\nThank you for your email. I am looking into this and will get back to you" + (f" by {MONTHS[due.month - 1]} {due.day}" if due else " this week") + f".\n\n{self.signed}"}))
        return out

    def _refund(self, user: User, item: dict, reply: str) -> dict:
        return self._save(user, item, "done", result="Marked as dealt with. No money was moved.", changes=item["action"]["does"])

    # ---------- reading ----------
    def view(self, user: User) -> dict:
        return {**super().view(user), "firm": self.settings.values.get("firm") or "Your inbox"}

    def _others(self) -> list[dict]:
        used, billed = {e["id"] for i in self.scan() for e in i["emails"]}, {b["email"]: b for b in self.bills.values()}
        out = []
        for m in reversed(self._got):
            if (self.today - date.fromisoformat(m["date"])).days > SHOWN_DAYS or len(out) >= 200:
                break
            if m["id"] in used:
                continue
            b, checked = billed.get(m["id"]), None
            if b:
                past = [p for p in self.bills.values() if p["vendor"] == b["vendor"] and p["issued"] < b["issued"]]
                same = [p for p in past if p["item"] == b["item"] and p["cur"] == b["cur"]]
                facts = [t for t, ok in (("same account as before", b["bank_last4"] and any(p["bank_last4"] == b["bank_last4"] for p in past)), ("no bank account in it", not b["bank_last4"]), ("usual price", same and abs(b["amount_c"] / same[-1]["amount_c"] - 1) < PRICE_JUMP), ("found in your bank file", b["id"] in self._paid)) if ok]
                checked = f"Bill {b['id']}, {usd(b['amount_c'], b['cur'])}" + (f": {', '.join(facts)}." if facts else ".")
            elif m["unreadable"]:
                checked = f"{m['unreadable'][0]} could not be read."
            out.append({"id": m["id"], "from": m["from"], "subject": m["subject"], "date": nice(date.fromisoformat(m["date"])), "body": m["body"][:4000], "checked": checked})
        return out

    def email(self, user: User, mid: str) -> dict:
        self.owner_only(user)
        m = self.emails[mid]
        return {**{k: m[k] for k in ("id", "from", "address", "to", "subject", "date", "body")}, "trick": bool(_INJECTION.search(m["body"]))}

    def bill(self, user: User, bid: str) -> dict:
        self.owner_only(user)
        b = self.bills[bid]
        held = self.db.one("SELECT 1 FROM report_state WHERE key LIKE ? AND status='done'", (f"%:{bid}",))
        return {"id": bid, "rows": [["From", b["vendor"]], ["Number", b["number"] or "None found"], ["Issued", b["issued"]], ["For", b["description"]], ["Amount", usd(b["amount_c"], b["cur"])], ["Due", b["due"] or "No date found"],
                                    ["Bank account", f"ending {b['bank_last4']}" if b["bank_last4"] else "None in it"], ["Status", "on hold" if held else {"to pay": "to pay", "paid": "receipt received", "earlier": "from before you connected"}[b["status"]]]]}


# ---------- other programs on this computer ----------
def thunderbird() -> str:
    """Where the free mail program Thunderbird keeps its mail. It can sign in to Outlook.com, which this app cannot."""
    f = Path(os.environ.get("APPDATA", "")) / "Thunderbird" / "Profiles"
    return str(f) if os.environ.get("APPDATA") and f.is_dir() else ""


# ---------- starting with Windows ----------
def autostart_file() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Bill checker.vbs"


def set_autostart(on: bool, folder: Path, port: int) -> None:
    """A small file in the owner's own Startup folder. It is made and removed only when they press the button."""
    f = autostart_file()
    if not on:
        f.unlink(missing_ok=True)
        return
    from .app import ROOT

    program = Path(sys.executable).with_name("pythonw.exe")
    f.parent.mkdir(parents=True, exist_ok=True)
    quote = lambda s: '""' + str(s) + '""'
    f.write_text(f'Set s = CreateObject("WScript.Shell")\r\ns.CurrentDirectory = "{ROOT}"\r\ns.Run "{quote(program)} -m aiops live --folder {quote(Path(folder).resolve())} --port {port} --no-browser", 0, False\r\n', encoding="utf-16")


# ---------- the reader ----------
class Reader:
    """Checks for new email in the background, once a minute."""

    def __init__(self, settings: Settings, store: Store, report: LiveReport, alerts: Alerts, make_imap=Imap) -> None:
        self.settings, self.store, self.report, self.alerts, self.make_imap = settings, store, report, alerts, make_imap
        self.source: Imap | Folder | None = None
        self.checked_at, self.error, self.progress = "", "", [0, 0]
        self._stop, self._kick, self.busy = threading.Event(), threading.Event(), threading.Lock()

    @property
    def connected(self) -> bool:
        return bool(self.settings.values.get("source"))

    @property
    def ready(self) -> bool:
        return self.connected and bool(self.settings.values.get("first_read"))

    def _source(self) -> Imap | Folder:
        v = self.settings.values
        if v["source"] == "folder":
            return Folder(v["folder"], set(filter(None, [v.get("address")])))
        password = self.settings.password()
        if not password:
            raise MailError("The saved password could not be opened. Please connect again.")
        return self.make_imap(v["address"], password, v["host"], v.get("port", 993))

    def connect(self, box: Imap | Folder, password: str = "", **values) -> None:
        """Tries the sign-in first and saves only what works."""
        box.open()
        with self.busy:
            if self.source:
                self.source.close()
            if values.get("address") != self.settings.values.get("address") or values.get("folder") != self.settings.values.get("folder"):
                self.store.erase()
                for k in ("first_read", "morning", "morning_sent", "smtp"):
                    self.settings.values.pop(k, None)
                if self.settings.values.get("sample"):
                    self.report.bank.erase()            # made-up payments must not mix with real ones
            if password:
                self.settings.keep_password(password)
            self.source, self.error, self.checked_at, self.progress = box, "", "", [0, 0]
            self.settings.save(connected_on=self.settings.values.get("connected_on") if self.settings.values.get("first_read") else self.report.today.isoformat(), **values)
            self.report._fill()
        self.report.audit.log("owner", "inbox_connected", values["source"])
        self._kick.set()

    def disconnect(self) -> None:
        self._halt = True
        with self.busy:
            if self.source:
                self.source.close()
            self.source, self.error, self.checked_at = None, "", ""
            self.store.erase()
            made_up = self.settings.folder / "made-up-emails"
            for f in made_up.glob("*.eml"):
                f.unlink()
            self.settings.forget()
            self.report.reset()
            self.alerts.reset()
            self.report.bank.erase()
            self.report._fill()
            self.report.db.run("VACUUM")                # so erased emails do not stay behind in the file
        self._halt = False
        self.report.audit.log("owner", "inbox_disconnected")

    _halt = False

    def check(self) -> int:
        """One round. Used by the thread and by the tests."""
        if not self.connected:
            return 0
        with self.busy:
            if not self.connected:
                return 0
            try:
                self.source = self.source or self._source()
                new = self.source.sync(self.store, self.report.today, lambda a, b: setattr(self, "progress", [a, b]), lambda: self._stop.is_set() or self._halt)
                self.error = ""
            except MailError as e:
                self.error = str(e)
                return 0
            if self._stop.is_set() or self._halt:
                return new
            first = not self.settings.values.get("first_read")
            if new or first:
                self.report._fill()
            self.checked_at = datetime.now().isoformat(timespec="seconds")
            if first:
                self.settings.save(first_read=True)
                self.alerts.reset()                     # what was already in the inbox must not ring all at once
                self.alerts.known()
            return new

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception as e:  # one strange email must not end all later checks
                self.error = "Something went wrong while reading. It tries again by itself."
                print(f"Reading failed: {type(e).__name__}: {e}", flush=True)
            self._kick.wait(CHECK_SECONDS)
            self._kick.clear()

    def stop(self) -> None:
        self._stop.set()
        self._kick.set()

    def view(self) -> dict:
        v = self.settings.values
        return {"connected": self.connected, "ready": self.ready, "source": v.get("source"), "name": v.get("address") if v.get("source") == "imap" else v.get("folder"), "owner": v.get("owner", ""), "firm": v.get("firm", ""), "since": v.get("connected_on"), "sample": bool(v.get("sample")),
                "checked_at": self.checked_at, "error": self.error, "progress": self.progress, "emails": len(self.report.emails), "bills": len(self.report.bills), "companies": len({b["vendor"] for b in self.report.bills.values()}), "folder": str(self.settings.folder),
                "bank": {"lines": len(self.report._lines), "from": self.report._lines[0]["date"], "to": self.report._lines[-1]["date"]} if self.report._lines else None, "autostart": autostart_file().exists() if sys.platform == "win32" else None, "thunderbird": thunderbird()}


# ---------- the server ----------
def page_key(folder: Path) -> str:
    """The secret in the start link. It is kept, so the page still opens after a restart."""
    f = Path(folder) / "page-key.txt"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


def create_live_app(folder: Path, key: str | None = None, clock=date.today, make_imap=Imap, background: bool = True, port: int = 8130, send=deliver, find=home_address) -> FastAPI:
    from .server import ALERT_CHECK_SECONDS, CSP, WEB, body, field, report_routes, run

    settings = Settings(folder)
    db = DB(str(settings.folder / "inbox.db"))
    audit = Audit(db, settings.folder / "log-anchor.txt")
    store = Store(db)
    report = LiveReport(db, audit, store, settings, clock)
    alerts = Alerts(report, audit, lambda who: Ntfy(settings.folder / f"ntfy-{who}.txt", os.environ.get("AIOPS_NTFY_SERVER") or "https://ntfy.sh"))
    reader = Reader(settings, store, report, alerts, make_imap)
    key = key or page_key(settings.folder)
    door = Door(settings, port + 1, find)
    morning = Morning(settings, report, audit, lambda: owner(), deliver=send)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        stop = threading.Event()

        def watch() -> None:
            while not stop.wait(ALERT_CHECK_SECONDS):
                try:
                    if reader.ready:
                        alerts.check()
                except Exception as e:  # one bad check must not end all later alerts
                    print(f"Alert check failed: {type(e).__name__}: {e}", flush=True)
        def helpers() -> None:
            while not stop.wait(HELPER_SECONDS):
                for job in (door.keep, lambda: morning.check(reader.ready and bool(reader.checked_at) and not reader.error)):
                    try:
                        job()
                    except Exception as e:  # tried again next time
                        print(f"A helper failed: {type(e).__name__}: {e}", flush=True)
        if background:
            threading.Thread(target=helpers, name="helpers", daemon=True).start()
            threading.Thread(target=reader.run, name="reader", daemon=True).start()
            threading.Thread(target=watch, name="alerts", daemon=True).start()
        yield
        stop.set()
        reader.stop()
        door.stop()

    app = FastAPI(title="Your inbox", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.reader, app.state.report, app.state.alerts, app.state.key, app.state.door, app.state.morning = reader, report, alerts, key, door, morning
    door.app, door.tell = app, lambda link: setattr(alerts.phones["owner"], "page_url", link)      # so pressing the notification opens the page

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path, host = request.url.path, request.headers.get("host") or ""
        request.state.phone = (request.scope.get("server") or ("", 0))[1] == door.port      # which of the two doors it came through, not what it says about itself
        if request.state.phone:
            no = door.refuse(request.method, path, host, request.cookies.get("inbox_phone", ""))
            if no:
                return JSONResponse({"detail": no[1], "live": True}, status_code=no[0], headers={"Cache-Control": "no-store"})
        elif host.split(":")[0] not in ("localhost", "127.0.0.1", "testserver"):
            return JSONResponse({"error": "Unknown host"}, status_code=403)
        if request.method == "POST" and not (request.headers.get("content-type") or "").startswith("application/json"):
            return JSONResponse({"error": "JSON only"}, status_code=415)
        if not request.state.phone and path.startswith("/api") and path != "/api/health" and not secrets.compare_digest(request.cookies.get("inbox_key", ""), key):
            return JSONResponse({"detail": "Open the page with the start file, so only you can see it."}, status_code=401)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def owner(_: str | None = None) -> User:
        return User("owner", settings.values.get("owner") or "Owner", frozenset({"partner"}), "partner", "Owner")

    def mail(fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except MailError as e:
            raise HTTPException(400, str(e)) from None

    def add_bank(text: str) -> int:
        with reader.busy:                              # waits for a reading that is going on, but only here, never the whole page
            n = report.bank.add(text)
            report._fill()
        alerts.known()
        return n

    @app.get("/start/{given}")
    def start(given: str):
        if not secrets.compare_digest(given, key):
            raise HTTPException(404, "Not found.")
        out = RedirectResponse("/report", status_code=303)
        out.set_cookie("inbox_key", key, max_age=365 * 86400, httponly=True, samesite="strict", path="/")
        return out

    @app.get("/")
    def home():
        return RedirectResponse("/report")

    @app.get("/api/health")
    def health():
        return {"ok": True, "app": "inbox"}

    @app.get("/api/mode")
    def mode():
        return {"mode": "live"}

    def shown(request: Request) -> dict:
        """What the page knows about the connection. A phone does not need the names of folders."""
        return {**reader.view(), "morning": morning.view(), "phones": door.view()["phones"], "door": door.on, **({"on_phone": True, "folder": "", "thunderbird": None} if request.state.phone else {})}

    @app.get("/api/inbox")
    def inbox(request: Request):
        return shown(request)

    @app.post("/api/inbox/morning")
    async def morning_email(request: Request):
        d = await body(request)
        host = field(d, "host", required=False).lower()
        if not isinstance(d.get("on"), bool) or (host and not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]+", host)):
            raise HTTPException(400, "Type the name of your mail server for sending, like smtp.yourcompany.com.")
        await run_in_threadpool(mail, morning.turn, d["on"], host)
        return shown(request)

    @app.get("/api/phone")
    def phone_view():
        return door.view()

    @app.post("/api/phone")
    async def phone(request: Request):
        d = await body(request)
        action = field(d, "action")
        if action not in ("on", "off", "code", "remove") or not reader.ready:
            raise HTTPException(400, "Connect your inbox first." if not reader.ready else "Unknown action.")
        try:
            await run_in_threadpool({"on": door.open, "off": door.close, "code": lambda: None, "remove": lambda: door.remove(field(d, "id"))}[action])
            if action != "code":
                audit.log("owner", f"phone_page_{action}")
            return {**door.view(), "code": door.code() if action in ("on", "code") else None}
        except PhoneError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/pair")
    def pair_page():
        return FileResponse(WEB / "pair.html")

    @app.post("/api/pair")
    async def pair(request: Request):
        try:
            given = door.pair(field(await body(request), "code"), request.headers.get("user-agent") or "", report.today.isoformat())
        except PhoneError as e:
            raise HTTPException(400, str(e)) from None
        audit.log("owner", "phone_page_added")
        out = JSONResponse({"ok": True})
        out.set_cookie("inbox_phone", given, max_age=90 * 86400, httponly=True, samesite="strict", path="/")
        return out

    @app.post("/api/inbox/connect")
    async def connect(request: Request):
        d = await body(request)
        address, password, host = field(d, "address").lower(), re.sub(r"\s", "", field(d, "password")), field(d, "host", required=False).lower()
        if not re.fullmatch(r"[^@\s\"\\]+@[^@\s\"\\]+\.[^@\s\"\\]+", address) or not password:
            raise HTTPException(400, "Type your email address and the app password.")
        host = host or mail(host_for, address)
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]+", host):
            raise HTTPException(400, "Type the name of your mail server, like imap.yourcompany.com.")
        await run_in_threadpool(mail, reader.connect, make_imap(address, password, host), password, source="imap", address=address, host=host, folder=None, sample=False, owner=field(d, "owner")[:60], firm=field(d, "firm", required=False)[:80])
        return shown(request)

    @app.post("/api/inbox/folder")
    async def saved(request: Request):
        d = await body(request)
        path, address = field(d, "folder").strip('"'), field(d, "address", required=False).lower()
        await run_in_threadpool(mail, reader.connect, Folder(path, {address} if address else set()), source="folder", folder=path, address=address or None, sample=False, owner=field(d, "owner")[:60], firm=field(d, "firm", required=False)[:80])
        return shown(request)

    @app.post("/api/inbox/sample")
    async def sample(request: Request):
        """Made-up emails, written to a folder and read like real ones, to see the page work before connecting anything."""
        from . import sample_mail

        path = settings.folder / "made-up-emails"
        await run_in_threadpool(sample_mail.write, path, report.today)
        await run_in_threadpool(mail, reader.connect, Folder(str(path), {sample_mail.ME}), source="folder", folder=str(path), address=sample_mail.ME, sample=True, owner="Sam", firm="Bright Desk")
        await run_in_threadpool(add_bank, sample_mail.bank_file(report.today))
        return shown(request)

    @app.post("/api/inbox/check")
    async def check(request: Request):
        reader._kick.set()
        return shown(request)

    @app.post("/api/inbox/autostart")
    async def autostart(request: Request):
        on = (await body(request)).get("on")
        if sys.platform != "win32" or not isinstance(on, bool):
            raise HTTPException(400, "This only works on Windows.")
        await run_in_threadpool(set_autostart, on, settings.folder, port)
        audit.log("owner", "autostart_on" if on else "autostart_off")
        return shown(request)

    @app.post("/api/bank")
    async def bank_file(request: Request):
        text = (await body(request)).get("text")
        if not isinstance(text, str) or len(text) > 5_000_000:
            raise HTTPException(400, "This file is too large.")
        try:
            new = await run_in_threadpool(add_bank, text)
        except BankFileError as e:
            raise HTTPException(400, str(e)) from None
        audit.log("owner", "bank_file_added", "", {"new_lines": new})
        return {**shown(request), "new": new}

    @app.post("/api/bank/remove")
    def bank_remove(request: Request):
        with reader.busy:
            report.bank.erase()
            report._fill()
        audit.log("owner", "bank_file_removed")
        return shown(request)

    @app.post("/api/inbox/quit")
    async def quit_app(request: Request):
        """For when it was started with Windows and has no window to close."""
        if not getattr(app.state, "server", None):
            raise HTTPException(400, "Close its window to stop it.")
        app.state.server.should_exit = True
        return {"ok": True}

    @app.post("/api/inbox/disconnect")
    async def disconnect(request: Request):
        await run_in_threadpool(door.close)            # and the phones that were let in are forgotten with the settings
        await run_in_threadpool(reader.disconnect)
        return shown(request)

    report_routes(app, report, alerts, owner)
    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app


def main(folder: str, port: int = 8130, show: bool = True, browser: str = "") -> int:
    import socket
    import subprocess

    import uvicorn

    if sys.stdout is None:                             # started without a window
        Path(folder).mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(Path(folder) / "last-run.txt", "w", encoding="utf-8")
    with socket.socket() as s:
        s.settimeout(1)
        running = s.connect_ex(("127.0.0.1", port)) == 0
    if running:
        import urllib.request

        try:
            ours = b'"app":"inbox"' in urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3).read()
        except OSError:
            ours = False
        if not ours:
            print(f"Another program is using port {port}. Close it, or start with --port and another number.")
            return 1
        print("It is already running. Opening the page.")
        link = f"http://127.0.0.1:{port}/start/{page_key(Path(folder))}"
        if show:
            subprocess.Popen([browser, link]) if browser and Path(browser).is_file() else webbrowser.open(link)
        return 0
    app = create_live_app(Path(folder), port=port)
    link = f"http://127.0.0.1:{port}/start/{app.state.key}"
    print(f"Your inbox page. Keep this window open.\n\nOnly this link opens it, so keep it to yourself:\n{link}\n\nYour emails and decisions are kept in {folder}", flush=True)
    if show:
        threading.Thread(target=lambda: (time.sleep(1.5), subprocess.Popen([browser, link]) if browser and Path(browser).is_file() else webbrowser.open(link)), daemon=True).start()
    app.state.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    app.state.server.run()
    return 0
