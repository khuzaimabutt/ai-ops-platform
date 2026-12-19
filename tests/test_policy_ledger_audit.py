from datetime import date

import pytest

from aiops import policy
from aiops.audit import Audit
from aiops.db import DB, to_cents
from aiops.ledger import LedgerError, seed

TODAY = date(2026, 12, 19)


@pytest.fixture()
def books():
    db = DB()
    return db, seed(db)


# ---------- money ----------
@pytest.mark.parametrize("value,cents", [(312.40, 31240), ("312.40", 31240), (0.1, 10), (5, 500), (1850, 185000)])
def test_amounts_become_whole_cents(value, cents):
    assert to_cents(value) == cents


@pytest.mark.parametrize("bad", [1.005, "abc", float("nan"), float("inf"), None, "1e400"])
def test_odd_amounts_are_refused(bad):
    with pytest.raises(ValueError):
        to_cents(bad)


# ---------- approval rules ----------
def test_credit_threshold_matches_the_written_policy():
    assert policy.approval_rule("create_credit_memo", 25000).needed_role == "senior_accountant"  # $250.00 exactly
    assert policy.approval_rule("create_credit_memo", 25001).needed_role == "partner"
    assert policy.approval_rule("create_credit_memo", 31240).source == "expense-refund-policy"
    assert policy.approval_rule("request_export").needed_role == "partner"
    assert policy.approval_rule("draft_email").needed_role is None


def test_clients_cannot_ask_the_system_to_act(users):
    for tool in policy.TOOLS:
        assert not policy.can_request(users["maria"], tool)[0]
    assert policy.can_request(users["leila"], "record_payment")[0]
    assert not policy.can_request(users["leila"], "delete_everything")[0]


def test_nobody_approves_their_own_request(users):
    rule = policy.approval_rule("create_credit_memo", 31240)
    assert not policy.can_approve(users["grace"], "grace", rule, "client:C01")[0]


def test_approval_needs_enough_rank_and_access_to_that_client(users):
    partner_rule = policy.approval_rule("create_credit_memo", 31240)
    assert not policy.can_approve(users["tomas"], "leila", partner_rule, "client:C01")[0]  # senior, but a partner is needed
    senior_rule = policy.approval_rule("record_payment")
    assert not policy.can_approve(users["tomas"], "leila", senior_rule, "client:C01")[0]  # senior, but not Tomas's client
    assert policy.can_approve(users["grace"], "leila", senior_rule, "client:C01")[0]


def test_who_can_approve_a_small_credit(users):
    rule = policy.approval_rule("create_credit_memo", 5000)
    assert [u.id for u in policy.eligible_approvers(users, "leila", rule, "client:C01")] == ["grace"]
    assert [u.id for u in policy.eligible_approvers(users, "grace", rule, "client:C01")] == ["leila"]


# ---------- the books ----------
def test_seed_matches_the_documents(books):
    _, led = books
    assert led.invoice("INV-2039")["balance_c"] == 0 and led.invoice("INV-2057")["balance_c"] == 185000
    assert [c["id"] for c in led.customers({"client:C01"})] == ["C01"]
    assert led.customers({"public"}) == []


def test_credit_with_refund_updates_the_invoice(books):
    _, led = books
    msg = led.credit_memo("C01", "INV-2039", 31240, "duplicate", True, "grace", TODAY)
    inv = led.invoice("INV-2039")
    assert "CM-1001" in msg and inv["credited_c"] == 31240 and inv["refunded_c"] == 31240 and inv["balance_c"] == 0


@pytest.mark.parametrize("args,why", [
    (("C01", "INV-9999", 100, False), "does not exist"),
    (("C02", "INV-2039", 100, False), "does not exist"),       # invoice belongs to another customer
    (("C01", "INV-2039", 31241, False), "exceed"),
    (("C01", "INV-2039", 0, False), "more than"),
    (("C01", "INV-2057", 100, True), "cannot be refunded"),     # unpaid, so nothing to refund
])
def test_bad_credits_are_refused(books, args, why):
    _, led = books
    with pytest.raises(LedgerError, match=why):
        led.credit_memo(*args[:3], "x", args[3], "grace", TODAY)


def test_the_same_credit_cannot_be_applied_twice(books):
    _, led = books
    led.credit_memo("C01", "INV-2039", 31240, "dup", True, "grace", TODAY)
    with pytest.raises(LedgerError):
        led.credit_memo("C01", "INV-2039", 31240, "dup", True, "grace", TODAY)
    assert led.invoice("INV-2039")["credited_c"] == 31240


def test_payment_rules(books):
    _, led = books
    pay = lambda **kw: led.record_payment(**{"cid": "C02", "invoice": "INV-3101", "amount_c": 320000, "when": date(2026, 11, 20), "reference": "ACH 1", "by": "x", "today": TODAY, **kw})
    for bad, why in [({"amount_c": 320001}, "too much"), ({"when": date(2027, 1, 1)}, "future"), ({"when": date(2026, 10, 1)}, "before the invoice"),
                     ({"reference": " "}, "reference"), ({"invoice": "INV-3088"}, "no balance"), ({"cid": "C01"}, "does not exist")]:
        with pytest.raises(LedgerError, match=why):
            pay(**bad)
    assert "PMT-8003" in pay()  # continues from the highest existing number
    assert led.invoice("INV-3101")["balance_c"] == 0
    with pytest.raises(LedgerError):
        pay()


def test_a_failed_change_leaves_nothing_behind(books):
    db, led = books
    before = db.one("SELECT COUNT(*) n FROM credit_memos")["n"]
    db.run("DROP TABLE vendor_bills")  # not used by credits; sanity that unrelated tables do not matter
    with pytest.raises(LedgerError):
        led.credit_memo("C01", "INV-2039", 99999999, "x", False, "g", TODAY)
    assert db.one("SELECT COUNT(*) n FROM credit_memos")["n"] == before


def test_ai_visible_lines_exist_for_every_record(books):
    _, led = books
    refs = {r for r, _ in led.lines("C01")}
    assert {"C01", "INV-2036", "INV-2039", "PMT-7712"} <= refs


# ---------- audit log ----------
def test_audit_log_detects_edits_and_deletions():
    db = DB()
    audit = Audit(db)
    for i in range(5):
        audit.log("grace", "approved", f"S-{i}", {"n": i})
    assert audit.verify() == (True, None, 5)
    db.run("UPDATE audit SET detail='{\"n\": 99}' WHERE id=3")
    assert audit.verify()[:2] == (False, 3)

    db2 = DB()
    a2 = Audit(db2)
    for i in range(5):
        a2.log("grace", "approved", f"S-{i}")
    db2.run("DELETE FROM audit WHERE id=2")
    assert a2.verify()[0] is False


def test_audit_log_survives_odd_characters():
    audit = Audit(DB())
    audit.log("x", "e", "r", {"text": "caf\u00e9 \u202e \u0000 \"quotes\""})
    assert audit.verify()[0] is True
