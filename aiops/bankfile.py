"""Reads the file that a bank lets you download (CSV or OFX): dates, descriptions and amounts. Money out is negative.

Every bank names its columns differently, so columns are found by name, and by what is in them when there are no names.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import re
from collections import Counter
from datetime import date, timedelta

from .billread import MONTHS, SIGNS, cents
from .db import DB

NAMES = {"date": r"date|posted|booked|day", "text": r"description|details|narrative|payee|memo|reference|particulars|transaction|name|merchant|counterparty|text",
         "out": r"debit|withdrawal|paid out|money out|out|spent|payments?", "in": r"credit|deposit|paid in|money in|in|received|receipts?", "amount": r"amount|value|sum|transaction amount"}
MAX_LINES = 20_000
NOTHING = "No dates and amounts were found in this file. Download your bank’s CSV file and try that one."


class BankFileError(ValueError):
    """Safe to show the user."""


def amount(text: str) -> int | None:
    t = text.strip().replace("\u2212", "-").replace("\xa0", " ")
    m = re.fullmatch(r"(?P<a>[-+(]?)\s*(?:[A-Z]{2,3}|[^\w\s.,()+-]{1,2})?\s*(?P<b>-?)\s*(?P<n>\d[\d.,' ]*)\s*(?:[A-Z]{3}|[^\w\s.,()+-])?\s*(?P<c>-|\)|DR|CR)?", t, re.I)
    if not m:
        return None
    n = cents(m["n"].strip())
    return -n if "-" in (m["a"], m["b"], m["c"]) or m["a"] == "(" or (m["c"] or "").upper() == "DR" else n


def _day(text: str, day_first: bool) -> date | None:
    parts = [p for p in re.split(r"[\s/.,\-]+", re.sub(r"[T ]\d{1,2}:\d{2}.*$", "", text.strip()).lower()) if p]
    try:
        if len(parts) == 1 and re.fullmatch(r"20\d{6}", parts[0]):
            parts = [parts[0][:4], parts[0][4:6], parts[0][6:]]
        month = next((MONTHS[p] for p in parts if p in MONTHS), None)
        n = [int(p) for p in parts if p.isdigit()]
        year = lambda y: y + 2000 if y < 100 else y
        if month:
            return date(year(n[1]), month, n[0])
        if len(n) != 3:
            return None
        if n[0] > 31:
            return date(n[0], n[1], n[2])
        return date(year(n[2]), n[1], n[0]) if day_first else date(year(n[2]), n[0], n[1])
    except (ValueError, IndexError):
        return None


def _which(rows: list[list[str]]) -> tuple[dict[str, int], int]:
    """Which column holds what, and the first line with data."""
    for at, row in enumerate(rows[:25]):
        low, found = [c.strip().lower() for c in row], {}
        for what in ("date", "amount", "out", "in", "text"):
            pattern = re.compile(rf"\b(?:{NAMES[what]})\b")
            hits = [n for n, c in enumerate(low) if n not in found.values() and pattern.search(c) and len(c) < 40 and not (what != "date" and "date" in c) and not (what in ("amount", "text") and "balance" in c) and not (what in ("out", "in", "text") and "type" in c)]
            if hits:
                found[what] = min(hits, key=lambda n: (len(low[n]) if what != "text" else next(k for k, w in enumerate(("description", "payee", "narrative", "counterparty", "merchant", "")) if w in low[n]), n))
        if "date" in found and "text" in found and ("amount" in found or ("out" in found and "in" in found)):
            if "out" in found and "in" in found:
                found.pop("amount", None)
            else:
                found.pop("out", None), found.pop("in", None)
            return found, at + 1
    for at, row in enumerate(rows[:25]):                # no names: a date, an amount and the longest text
        days = [n for n, c in enumerate(row) if _day(c, False) or _day(c, True)]
        money = [n for n, c in enumerate(row) if n not in days and re.search(r"\d", c) and re.search(r"[.,]\d{2}\D*$", c) and amount(c) is not None]
        words = [n for n, c in enumerate(row) if n not in days + money and re.search(r"[A-Za-z]{3}", c)]
        if days and money and words:
            return {"date": days[0], "amount": money[0], "text": max(words, key=lambda n: len(row[n]))}, at
    raise BankFileError(NOTHING)


def _ofx(text: str) -> list[dict]:
    """The other file most banks offer (.ofx, .qfx)."""
    cur, out = (re.search(r"<CURDEF>\s*([A-Z]{3})", text) or ["", ""])[1], []
    for block in re.split(r"<STMTTRN>", text)[1:]:
        tag = lambda name: (re.search(rf"<{name}>([^<\r\n]*)", block) or ["", ""])[1].strip()
        d, c = _day(tag("DTPOSTED")[:8], False), amount(tag("TRNAMT"))
        if d and c:
            out.append({"date": d.isoformat(), "text": html.unescape(re.sub(r"\s+", " ", f"{tag('NAME')} {tag('MEMO')}")).strip(), "cents": c, "cur": SIGNS.get(cur.lower(), "")})
    return _numbered(out)


def _numbered(rows: list[dict]) -> list[dict]:
    """Two equal lines on one day are two payments; the same line in a second file is not."""
    if not rows:
        raise BankFileError(NOTHING)
    count: Counter = Counter()
    for x in rows:
        k = (x["date"], x["text"], x["cents"])
        count[k] += 1
        x["id"] = hashlib.sha256(repr((*k, count[k])).encode()).hexdigest()[:16]
    return rows


def parse(text: str) -> list[dict]:
    text = text.lstrip("\ufeff")
    if "<STMTTRN>" in text:
        return _ofx(text)
    first = "\n".join(text.splitlines()[:30])
    sign = max(",;\t|", key=first.count)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=sign) if any(c.strip() for c in r)]
    if not rows:
        raise BankFileError("This file is empty.")
    col, start = _which(rows)
    data = [r for r in rows[start:start + MAX_LINES] if len(r) > max(col.values())]
    raw = [r[col["date"]] for r in data]

    def score(day_first: bool) -> tuple:
        got = [_day(x, day_first) for x in raw]
        good = [d for d in got if d]
        jumps = sum(abs((a - b).days) for a, b in zip(good, good[1:]))
        return -len(good), jumps                        # 03/04 reads both ways: the right reading keeps the lines in order
    day_first = score(True) < score(False)
    names = [c.strip().lower() for c in rows[start - 1]] if start else []
    kind, money = next((n for n, c in enumerate(names) if n not in col.values() and re.search(r"\btype\b|debit/credit|\bdr/cr\b", c)), None), next((n for n, c in enumerate(names) if "currency" in c), None)
    out = []
    for r in data:
        d, words = _day(r[col["date"]], day_first), re.sub(r"\s+", " ", r[col["text"]]).strip()
        if "amount" in col:
            c, cell = amount(r[col["amount"]]), r[col["amount"]]
        else:
            paid, got, cell = amount(r[col["out"]] or "0"), amount(r[col["in"]] or "0"), r[col["out"]] + r[col["in"]]
            c = abs(got or 0) - abs(paid or 0) if paid is not None or got is not None else None
        if d and c:
            sign = re.search(r"[£€₹$]", cell)
            cur = SIGNS.get(r[money].strip().lower(), "") if money is not None and len(r) > money else sign.group() if sign else ""
            out.append({"date": d.isoformat(), "text": words, "cents": c, "cur": cur, "kind": r[kind].lower() if kind is not None and len(r) > kind else ""})
    if "amount" in col and out and all(x["cents"] > 0 for x in out):
        if not any(re.search(r"\bdebit|\bdr\b|withdrawal|payment|purchase|\bsale", x["kind"]) for x in out):
            raise BankFileError("Every amount in this file is a plus, so money in and money out look the same. Try another file format from your bank.")
        for x in out:
            if re.search(r"\bdebit|\bdr\b|withdrawal|payment|purchase|\bsale", x["kind"]) and "credit" not in x["kind"].replace("credit card", ""):
                x["cents"] = -x["cents"]
    for x in out:
        x.pop("kind")
    return _numbered(out)


# ---------- which payment belongs to which bill ----------
def key(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def named(text: str, company: str) -> bool:
    """The company's name in a bank line. Banks cut and squeeze names, so one long word of it is enough."""
    flat, words = key(text), [key(w) for w in company.split()]
    return (len(key(company)) >= 3 and key(company) in flat) or any(len(w) >= 5 and w[:9] in flat and w not in COMMON for w in words)


COMMON = {"services", "service", "company", "group", "studio", "design", "digital", "solutions", "global", "international", "online", "limited", "office", "supply", "supplies", "cleaning", "repairs", "print", "printing", "media", "consulting", "partners", "agency"}
EARLY, LATE = 3, 45                                    # days: a payment can be a little before the bill's date, and up to this long after its due date


def pair(bills: list[dict], lines: list[dict], doubles: set[str]) -> dict[str, dict]:
    """Gives each payment to one bill: first by the bill's number in the bank line, then by company, amount and the closest day.
    `doubles` are bills on hold as the second of two: a payment belongs to the first one before it is blamed on them."""
    out: dict[str, dict] = {}
    used: set[str] = set()
    pairs = []
    for b in bills:
        issued = date.fromisoformat(b["issued"])
        due = date.fromisoformat(b["due"]) if b["due"] else issued + timedelta(days=14)
        for x in lines:
            if x["cents"] != -b["amount_c"] or (x["cur"] and x["cur"] != b["cur"]):
                continue
            day = date.fromisoformat(x["date"])
            number = bool(b["number"] and len(key(b["number"])) > 3 and key(b["number"]) in key(x["text"]))
            if number or (issued - timedelta(days=EARLY) <= day <= due + timedelta(days=LATE) and named(x["text"], b["vendor"])):
                pairs.append((not number, b["id"] in doubles, abs((day - due).days), b["issued"], b["id"], x))
    for *_, bid, x in sorted(pairs, key=lambda p: p[:5]):
        if bid not in out and x["id"] not in used:
            out[bid] = x
            used.add(x["id"])
    return out


def steady(x: dict, same: list[dict]) -> bool:
    """Weekly wages and weekly clients are the same amount again and again. That is a rhythm, not a mistake."""
    days = sorted(date.fromisoformat(s["date"]) for s in same if s["cents"] == x["cents"])
    return sum(0 < (b - a).days <= 20 for a, b in zip(days, days[1:])) >= 3


class Bank:
    """The lines of every bank file that was added."""

    def __init__(self, db: DB) -> None:
        self.db = db
        db.run("CREATE TABLE IF NOT EXISTS bank_line (id TEXT PRIMARY KEY, date TEXT, text TEXT, cents INTEGER, cur TEXT)")

    def add(self, text: str) -> int:
        rows, old, new = parse(text), self.lines(), 0
        have = Counter((x["date"], x["cents"]) for x in old)
        over = [x for x in rows if old and old[0]["date"] <= x["date"] <= old[-1]["date"]]
        again = sum((Counter((x["date"], x["cents"]) for x in over) & have).values()) > len(over) / 2      # the same account in another format: its lines are here already
        with self.db.tx() as conn:
            for x in rows:
                if again and have[x["date"], x["cents"]] > 0:
                    have[x["date"], x["cents"]] -= 1
                    continue
                new += conn.execute("INSERT OR IGNORE INTO bank_line VALUES (?,?,?,?,?)", (x["id"], x["date"], x["text"], x["cents"], x["cur"])).rowcount
        return new

    def lines(self) -> list[dict]:
        return self.db.all("SELECT * FROM bank_line ORDER BY date, id")

    def erase(self) -> None:
        self.db.run("DELETE FROM bank_line")
