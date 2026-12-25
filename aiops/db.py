"""One SQLite connection shared by the ledger, the task store and the audit log. Writes are serialized."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation


class DB:
    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()

    def run(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, params)

    def all(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    @contextmanager
    def tx(self):
        """All or nothing. If anything inside raises, nothing inside is saved."""
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            else:
                self.conn.execute("COMMIT")


def to_cents(value) -> int:
    """Money is stored as whole cents. Anything that is not a plain amount with at most 2 decimals is refused."""
    try:
        d = Decimal(str(value))
        if not d.is_finite() or d != d.quantize(Decimal("0.01")):
            raise ValueError
        return int((d * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        raise ValueError(f"{value!r} is not a valid amount (use at most 2 decimals)") from None


def usd(cents: int, sign: str = "$") -> str:
    return f"{sign}{cents / 100:,.2f}"
