"""A small stand-in for an accounting system such as QuickBooks Online: customers, invoices, payments, credit memos.

It is NOT QuickBooks. A real integration needs the vendor's sandbox credentials. This class is the one place the rest of the
system talks to the books, so a real adapter could replace it without touching the agent.
"""
from __future__ import annotations

from datetime import date

from .db import DB, usd


class LedgerError(ValueError):
    """The requested change is not allowed by the books. The message is safe to show the user."""


class Ledger:
    def __init__(self, db: DB) -> None:
        self.db = db
        db.run("CREATE TABLE IF NOT EXISTS customers (id TEXT PRIMARY KEY, name TEXT, tag TEXT, contact_name TEXT, contact_email TEXT)")
        db.run("CREATE TABLE IF NOT EXISTS invoices (number TEXT PRIMARY KEY, customer TEXT, issued TEXT, description TEXT, amount_c INTEGER, paid_c INTEGER, credited_c INTEGER, refunded_c INTEGER)")
        db.run("CREATE TABLE IF NOT EXISTS payments (id TEXT PRIMARY KEY, customer TEXT, invoice TEXT, amount_c INTEGER, date TEXT, reference TEXT, by TEXT)")
        db.run("CREATE TABLE IF NOT EXISTS credit_memos (id TEXT PRIMARY KEY, customer TEXT, invoice TEXT, amount_c INTEGER, reason TEXT, refund INTEGER, at TEXT, by TEXT)")
        db.run("CREATE TABLE IF NOT EXISTS vendor_bills (id TEXT PRIMARY KEY, customer TEXT, vendor TEXT, number TEXT, amount_c INTEGER, due TEXT, status TEXT)")
        db.run("CREATE TABLE IF NOT EXISTS drafts (id TEXT PRIMARY KEY, customer TEXT, to_addr TEXT, subject TEXT, body TEXT, at TEXT, by TEXT)")

    # ---------- reading ----------
    def customer(self, cid: str) -> dict | None:
        return self.db.one("SELECT * FROM customers WHERE id=?", (cid,))

    def customers(self, tags) -> list[dict]:
        return [c for c in self.db.all("SELECT * FROM customers ORDER BY id") if c["tag"] in tags]

    def invoice(self, number: str) -> dict | None:
        row = self.db.one("SELECT * FROM invoices WHERE number=?", (number,))
        if row:
            row["balance_c"] = row["amount_c"] - row["credited_c"] - (row["paid_c"] - row["refunded_c"])
        return row

    def invoices(self, cid: str) -> list[dict]:
        return [self.invoice(r["number"]) for r in self.db.all("SELECT number FROM invoices WHERE customer=? ORDER BY issued, number", (cid,))]

    def rows(self, cid: str) -> dict[str, list[dict]]:
        q = lambda t, order: self.db.all(f"SELECT * FROM {t} WHERE customer=? ORDER BY {order}", (cid,))
        return {"invoices": self.invoices(cid), "payments": q("payments", "date, id"), "credits": q("credit_memos", "id"),
                "vendor_bills": q("vendor_bills", "due"), "drafts": q("drafts", "id")}

    def lines(self, cid: str) -> list[tuple[str, str]]:
        """(reference, one line of text) for everything the AI is allowed to see about one customer. Evidence quotes are checked against these lines."""
        c = self.customer(cid)
        if not c:
            return []
        out = [(cid, f"CUSTOMER {cid} | {c['name']} | contact {c['contact_name']} <{c['contact_email']}>")]
        r = self.rows(cid)
        for i in r["invoices"]:
            status = "paid" if i["balance_c"] == 0 else "open"
            out.append((i["number"], f"INVOICE {i['number']} | issued {i['issued']} | {i['description']} | amount {usd(i['amount_c'])} | paid {usd(i['paid_c'])} | credited {usd(i['credited_c'])} | balance {usd(i['balance_c'])} | {status}"))
        for p in r["payments"]:
            out.append((p["id"], f"PAYMENT {p['id']} | {p['date']} | {usd(p['amount_c'])} | applied to {p['invoice']} | reference {p['reference']}"))
        for m in r["credits"]:
            out.append((m["id"], f"CREDIT MEMO {m['id']} | {usd(m['amount_c'])} | against {m['invoice']} | {'refunded to original payment method' if m['refund'] else 'applied to balance'} | {m['reason']}"))
        for v in r["vendor_bills"]:
            out.append((v["number"], f"VENDOR BILL {v['number']} | {v['vendor']} | {usd(v['amount_c'])} | due {v['due']} | status: {v['status']}"))
        return out

    # ---------- writing (each runs as one all-or-nothing transaction) ----------
    def _next_id(self, prefix: str, table: str, start: int) -> str:
        row = self.db.one(f"SELECT id FROM {table} WHERE id LIKE ? ORDER BY CAST(SUBSTR(id, ?) AS INTEGER) DESC LIMIT 1", (f"{prefix}-%", len(prefix) + 2))
        return f"{prefix}-{int(row['id'].split('-')[1]) + 1 if row else start:04d}"

    def check_credit(self, cid: str, invoice: str, amount_c: int, refund: bool) -> dict:
        inv = self.invoice(invoice)
        if not inv or inv["customer"] != cid:
            raise LedgerError(f"Invoice {invoice} does not exist for this customer.")
        if amount_c <= 0:
            raise LedgerError("A credit must be more than $0.00.")
        if inv["credited_c"] + amount_c > inv["amount_c"]:
            raise LedgerError(f"{invoice} is {usd(inv['amount_c'])} and already has {usd(inv['credited_c'])} credited. {usd(amount_c)} more would exceed the invoice.")
        if refund and amount_c > inv["paid_c"] - inv["refunded_c"]:
            raise LedgerError(f"Only {usd(inv['paid_c'] - inv['refunded_c'])} has been paid and not yet refunded on {invoice}, so {usd(amount_c)} cannot be refunded.")
        return inv

    def credit_memo(self, cid: str, invoice: str, amount_c: int, reason: str, refund: bool, by: str, today: date) -> str:
        with self.db.tx() as conn:
            self.check_credit(cid, invoice, amount_c, refund)
            memo = self._next_id("CM", "credit_memos", 1001)
            conn.execute("INSERT INTO credit_memos VALUES (?,?,?,?,?,?,?,?)", (memo, cid, invoice, amount_c, reason[:200], int(refund), today.isoformat(), by))
            conn.execute("UPDATE invoices SET credited_c = credited_c + ?, refunded_c = refunded_c + ? WHERE number=?", (amount_c, amount_c if refund else 0, invoice))
        return f"Credit memo {memo} for {usd(amount_c)} created against {invoice}" + (" and refund queued to the original payment method." if refund else ".")

    def void_credit(self, memo: str, by: str) -> str:
        """Takes back a credit whose refund has not left yet. The memo stays in the books, marked void, so nothing disappears."""
        with self.db.tx() as conn:
            m = self.db.one("SELECT * FROM credit_memos WHERE id=?", (memo,))
            if not m or m["amount_c"] == 0:
                raise LedgerError(f"{memo} does not exist or is already void.")
            conn.execute("UPDATE invoices SET credited_c = credited_c - ?, refunded_c = refunded_c - ? WHERE number=?", (m["amount_c"], m["amount_c"] if m["refund"] else 0, m["invoice"]))
            conn.execute("UPDATE credit_memos SET amount_c=0, refund=0, reason=? WHERE id=?", (f"VOID, was {usd(m['amount_c'])}, undone by {by}", memo))
        return f"Credit memo {memo} is void."

    def check_payment(self, cid: str, invoice: str, amount_c: int, when: date, reference: str, today: date) -> dict:
        inv = self.invoice(invoice)
        if not inv or inv["customer"] != cid:
            raise LedgerError(f"Invoice {invoice} does not exist for this customer.")
        if amount_c <= 0:
            raise LedgerError("A payment must be more than $0.00.")
        if inv["balance_c"] <= 0:
            raise LedgerError(f"{invoice} has no balance due, so there is nothing to apply a payment to.")
        if amount_c > inv["balance_c"]:
            raise LedgerError(f"{invoice} has {usd(inv['balance_c'])} due, so a payment of {usd(amount_c)} is too much.")
        if when > today:
            raise LedgerError("A payment cannot be dated in the future.")
        if when.isoformat() < inv["issued"]:
            raise LedgerError(f"A payment cannot be dated before the invoice ({inv['issued']}).")
        if not reference.strip():
            raise LedgerError("A payment needs a reference such as an ACH or check number.")
        if self.db.one("SELECT id FROM payments WHERE invoice=? AND amount_c=? AND reference=?", (invoice, amount_c, reference.strip())):
            raise LedgerError("A payment with the same invoice, amount and reference is already recorded.")
        return inv

    def record_payment(self, cid: str, invoice: str, amount_c: int, when: date, reference: str, by: str, today: date) -> str:
        with self.db.tx() as conn:
            self.check_payment(cid, invoice, amount_c, when, reference, today)
            pid = self._next_id("PMT", "payments", 9001)
            conn.execute("INSERT INTO payments VALUES (?,?,?,?,?,?,?)", (pid, cid, invoice, amount_c, when.isoformat(), reference.strip()[:60], by))
            conn.execute("UPDATE invoices SET paid_c = paid_c + ? WHERE number=?", (amount_c, invoice))
        return f"Payment {pid} for {usd(amount_c)} recorded against {invoice}."

    def save_draft(self, cid: str, subject: str, body: str, by: str, today: date) -> tuple[str, str]:
        c = self.customer(cid)
        if not c:
            raise LedgerError("Unknown customer.")
        did = self._next_id("DRAFT", "drafts", 1)
        self.db.run("INSERT INTO drafts VALUES (?,?,?,?,?,?,?)", (did, cid, c["contact_email"], subject[:200], body[:4000], today.isoformat(), by))
        return did, c["contact_email"]


def seed(db: DB, only_if_empty: bool = False) -> Ledger:
    """Books that match the story told in the documents. With only_if_empty, an existing database is left alone (so data survives a restart)."""
    if only_if_empty:
        has = db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='customers'")
        if has and db.one("SELECT 1 AS x FROM customers LIMIT 1"):
            return Ledger(db)
    for t in ("customers", "invoices", "payments", "credit_memos", "vendor_bills", "drafts"):
        db.run(f"DROP TABLE IF EXISTS {t}")
    led = Ledger(db)
    db.conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", [
        ("C01", "Bright Orchard Bakery LLC", "client:C01", "Maria Okafor", "maria@brightorchard.example"),
        ("C02", "Delta Ridge Dental PC", "client:C02", "Dr. Samuel Ibarra", "ibarra@deltaridge.example"),
        ("C03", "Kestrel Logistics Inc", "client:C03", "Priya Nandakumar", "priya@kestrel.example"),
    ])
    db.conn.executemany("INSERT INTO invoices VALUES (?,?,?,?,?,?,?,?)", [
        ("INV-2036", "C01", "2026-09-30", "Payroll review add-on (September)", 31240, 31240, 0, 0),
        ("INV-2039", "C01", "2026-09-30", "Payroll review add-on (September)", 31240, 31240, 0, 0),
        ("INV-2041", "C01", "2026-10-01", "Monthly retainer (October)", 185000, 185000, 0, 0),
        ("INV-2057", "C01", "2026-11-02", "Monthly retainer (November)", 185000, 0, 0, 0),
        ("INV-3088", "C02", "2026-10-01", "Monthly retainer (October)", 320000, 320000, 0, 0),
        ("INV-3101", "C02", "2026-11-01", "Monthly retainer (November)", 320000, 0, 0, 0),
        ("INV-4410", "C03", "2026-11-02", "Monthly retainer (November)", 540000, 0, 0, 0),
    ])
    db.conn.executemany("INSERT INTO payments VALUES (?,?,?,?,?,?,?)", [
        ("PMT-7688", "C01", "INV-2036", 31240, "2026-10-02", "ACH 8841", "seed"),
        ("PMT-7695", "C01", "INV-2039", 31240, "2026-10-02", "ACH 8842", "seed"),
        ("PMT-7712", "C01", "INV-2041", 185000, "2026-10-08", "ACH 8860", "seed"),
        ("PMT-8002", "C02", "INV-3088", 320000, "2026-10-28", "ACH 5521", "seed"),
    ])
    db.conn.execute("INSERT INTO vendor_bills VALUES (?,?,?,?,?,?,?)",
                    ("VB-1", "C03", "Roadmark Fuel Cards", "RFC-88213", 2243000, "2026-11-30", "payment scheduled for 2026-11-27, bank confirmation not received"))
    return led
