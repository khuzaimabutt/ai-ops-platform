"""An append-only log. Each entry is sealed with the hash of the one before it, so editing or deleting an old entry is detectable."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from .db import DB


def _seal(prev: str, row: dict) -> str:
    payload = json.dumps([prev, row["at"], row["actor"], row["event"], row["ref"], row["detail"]], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Audit:
    def __init__(self, db: DB) -> None:
        self.db = db
        db.run("CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, event TEXT, ref TEXT, detail TEXT, hash TEXT)")

    def log(self, actor: str, event: str, ref: str = "", detail: dict | None = None) -> None:
        with self.db.lock:
            last = self.db.one("SELECT hash FROM audit ORDER BY id DESC LIMIT 1")
            row = {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "actor": actor, "event": event, "ref": ref,
                   "detail": json.dumps(detail or {}, sort_keys=True, ensure_ascii=False)}
            self.db.run("INSERT INTO audit (at, actor, event, ref, detail, hash) VALUES (?,?,?,?,?,?)",
                        (row["at"], actor, event, ref, row["detail"], _seal(last["hash"] if last else "", row)))

    def entries(self, limit: int = 200) -> list[dict]:
        rows = self.db.all("SELECT id, at, actor, event, ref, detail, hash FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["detail"] = json.loads(r["detail"])
        return rows

    def verify(self) -> tuple[bool, int | None, int]:
        """Returns (intact, first bad entry id, entries checked)."""
        prev, n = "", 0
        for row in self.db.all("SELECT * FROM audit ORDER BY id"):
            n += 1
            if _seal(prev, row) != row["hash"]:
                return False, row["id"], n
            prev = row["hash"]
        return True, None, n
