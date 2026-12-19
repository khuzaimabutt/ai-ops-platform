import json

from aiops.audit import Audit, _seal
from aiops.db import DB
from aiops.ledger import seed


def test_data_survives_a_restart_and_is_not_reseeded(tmp_path):
    path = str(tmp_path / "books.db")
    db = DB(path)
    led = seed(db, only_if_empty=True)
    from datetime import date

    memo = led.credit_memo("C01", "INV-2039", 31240, "duplicate charge", True, "grace", date(2026, 12, 1))
    assert memo
    before = db.all("SELECT * FROM credit_memos")
    db.conn.close()
    db2 = DB(path)
    seed(db2, only_if_empty=True)                      # a restart must not wipe or rebuild
    assert db2.all("SELECT * FROM credit_memos") == before
    assert len(before) == 1 and len(db2.all("SELECT * FROM customers")) == 3


def test_a_fully_rewritten_chain_is_caught_by_the_outside_anchor(tmp_path):
    db = DB(str(tmp_path / "a.db"))
    audit = Audit(db, tmp_path / "a.anchor")
    for i in range(4):
        audit.log("leila", "task", f"T{i}", {"n": i})
    assert audit.verify()[0]
    # An attacker with database access rewrites entry 2 AND re-seals every later entry, so the chain is still self-consistent.
    rows = db.all("SELECT * FROM audit ORDER BY id")
    prev = ""
    for r in rows:
        if r["id"] == 2:
            r["detail"] = json.dumps({"n": 999}, sort_keys=True)
        r["hash"] = _seal(prev, r)
        prev = r["hash"]
        db.run("UPDATE audit SET detail=?, hash=? WHERE id=?", (r["detail"], r["hash"], r["id"]))
    plain = Audit(db)                                    # without the anchor, the rewrite looks fine
    assert plain.verify()[0]
    ok, bad, _ = audit.verify()                          # with the anchor, it is caught at the first altered entry
    assert not ok and bad == 2


def test_deleting_the_newest_entries_is_caught(tmp_path):
    db = DB(str(tmp_path / "b.db"))
    audit = Audit(db, tmp_path / "b.anchor")
    for i in range(3):
        audit.log("grace", "approve", f"S{i}")
    db.run("DELETE FROM audit WHERE id=3")
    ok, bad, _ = audit.verify()
    assert not ok and bad == 3


def test_demo_reset_starts_a_fresh_anchor(tmp_path):
    db = DB(str(tmp_path / "c.db"))
    audit = Audit(db, tmp_path / "c.anchor")
    audit.log("x", "y")
    db.run("DROP TABLE audit")
    audit.restart()
    audit.log("x", "again")
    assert audit.verify() == (True, None, 1)
