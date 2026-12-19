"""An append-only log. Each entry is sealed with the hash of the one before it, so editing or deleting an old entry is detectable."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .db import DB


def _seal(prev: str, row: dict) -> str:
    payload = json.dumps([prev, row["at"], row["actor"], row["event"], row["ref"], row["detail"]], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Audit:
    def __init__(self, db: DB, anchor: Path | str | None = None) -> None:
        """anchor: a separate append-only file that records every entry's hash. It is what catches someone who rewrites the whole chain in the database."""
        self.db = db
        self.anchor = Path(anchor) if anchor else None
        db.run("CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, event TEXT, ref TEXT, detail TEXT, hash TEXT)")

    def log(self, actor: str, event: str, ref: str = "", detail: dict | None = None) -> None:
        with self.db.lock:
            last = self.db.one("SELECT hash FROM audit ORDER BY id DESC LIMIT 1")
            row = {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "actor": actor, "event": event, "ref": ref,
                   "detail": json.dumps(detail or {}, sort_keys=True, ensure_ascii=False)}
            digest = _seal(last["hash"] if last else "", row)
            cur = self.db.run("INSERT INTO audit (at, actor, event, ref, detail, hash) VALUES (?,?,?,?,?,?)", (row["at"], actor, event, ref, row["detail"], digest))
            if self.anchor:
                self.anchor.parent.mkdir(parents=True, exist_ok=True)
                with open(self.anchor, "a", encoding="utf-8") as f:
                    f.write(f"{cur.lastrowid} {digest}\n")
                    f.flush()
                    os.fsync(f.fileno())

    def restart(self) -> None:
        """Demo reset only: start a fresh log and a fresh anchor."""
        self.__init__(self.db, self.anchor)
        if self.anchor and self.anchor.exists():
            self.anchor.unlink()

    def entries(self, limit: int = 200) -> list[dict]:
        rows = self.db.all("SELECT id, at, actor, event, ref, detail, hash FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["detail"] = json.loads(r["detail"])
        return rows

    def verify(self) -> tuple[bool, int | None, int]:
        """Returns (intact, first bad entry id, entries checked)."""
        prev, n = "", 0
        hashes: dict[int, str] = {}
        for row in self.db.all("SELECT * FROM audit ORDER BY id"):
            n += 1
            if _seal(prev, row) != row["hash"]:
                return False, row["id"], n
            prev = row["hash"]
            hashes[row["id"]] = row["hash"]
        if self.anchor and self.anchor.exists():  # a rewritten chain is internally consistent, so compare against the outside copy
            for line in self.anchor.read_text(encoding="utf-8").splitlines():
                try:
                    rid, digest = line.split()
                    rid = int(rid)
                except ValueError:
                    return False, None, n
                if hashes.get(rid) != digest:
                    return False, rid, n
        return True, None, n
