import threading
from datetime import date

import pytest

from aiops.agent import Agent, AgentError, business_days
from aiops.audit import Audit
from aiops.db import DB
from aiops.ledger import seed
from aiops.llm import LLMError
from conftest import FakeLLM

TODAY = date(2026, 12, 19)  # a Saturday


def step(tool, **kw):
    base = {"tool": tool, "customer": None, "invoice": None, "amount": None, "refund": None, "date": None, "reference": None, "subject": None, "body": None, "scope": None, "reason": "test"}
    return {**base, **kw}


def plan(steps=(), findings=(), summary="ok", clarification=None):
    return {"summary": summary, "clarification": clarification, "findings": list(findings), "steps": list(steps)}


DUP = step("create_credit_memo", customer="C01", invoice="INV-2039", amount=312.40, refund=True)
MAIL = step("draft_email", customer="C01", subject="Your credit", body="Hello Maria, your credit has been approved.")


@pytest.fixture()
def world(index, users):
    db = DB()
    led = seed(db)
    audit = Audit(db)
    llm = FakeLLM(plan())
    agent = Agent(db, led, audit, index, llm, users, today=TODAY)
    return agent, llm, led, audit, db


def run(world, who, text, data):
    agent, llm, *_ = world
    llm.data = data
    return agent.propose(agent.users[who], text)


def test_a_credit_needs_a_partner_and_changes_nothing_until_approved(world, users):
    agent, _, led, audit, _ = world
    t = run(world, "leila", "Bright Orchard was billed twice for the September add-on. Fix it.", plan([DUP, MAIL]))
    credit, mail = t["steps"]
    assert credit["status"] == "pending_approval" and credit["needed_role"] == "partner" and credit["eligible"] == ["Grace Lindqvist"]
    assert mail["status"] == "executed" and "has not been sent" in mail["result"]
    assert t["status"] == "awaiting_approval"
    assert led.invoice("INV-2039")["credited_c"] == 0, "nothing may change before approval"
    assert audit.verify()[0]


def test_the_planner_never_sees_clients_the_user_cannot_access(world, index, users):
    agent, llm, *_ = world
    run(world, "leila", "anything about Delta Ridge", plan())
    prompt = llm.prompts[-1]
    assert "Bright Orchard" in prompt and "Delta Ridge" not in prompt.split("<ledger>")[1].split("</ledger>")[0]
    assert "CANARY" not in prompt


def test_a_partner_can_approve_and_the_books_change(world, users):
    agent, _, led, audit, _ = world
    t = run(world, "leila", "fix duplicate", plan([DUP]))
    out = agent.decide(users["grace"], t["steps"][0]["id"], "approve", "checked the invoices")
    inv = led.invoice("INV-2039")
    assert out["status"] == "executed" and out["approver"] == "Grace Lindqvist" and inv["credited_c"] == 31240 and inv["refunded_c"] == 31240
    assert agent.task(t["id"], users["leila"])["status"] == "done"
    assert audit.verify()[0]


@pytest.mark.parametrize("who,why", [("leila", "own request"), ("tomas", "partner")])
def test_the_wrong_people_cannot_approve(world, users, who, why):
    agent, _, led, audit, db = world
    t = run(world, "leila", "fix duplicate", plan([DUP]))
    with pytest.raises(PermissionError, match=why):
        agent.decide(users[who], t["steps"][0]["id"], "approve")
    assert led.invoice("INV-2039")["credited_c"] == 0
    assert any(e["event"] == "approval_denied" for e in audit.entries())


def test_a_step_can_only_be_decided_once(world, users):
    agent, _, led, *_ = world
    t = run(world, "leila", "fix duplicate", plan([DUP]))
    sid = t["steps"][0]["id"]
    agent.decide(users["grace"], sid, "approve")
    with pytest.raises(AgentError, match="already"):
        agent.decide(users["grace"], sid, "approve")
    assert led.invoice("INV-2039")["credited_c"] == 31240


def test_two_people_approving_at_the_same_moment_execute_it_once(world, users):
    agent, _, led, *_ = world
    t = run(world, "tomas", "record payment", plan([step("record_payment", customer="C02", invoice="INV-3101", amount=3200, date="2026-11-20", reference="ACH 77")]))
    sid, results = t["steps"][0]["id"], []

    def go():
        try:
            results.append(agent.decide(users["grace"], sid, "approve")["status"])
        except AgentError:
            results.append("refused")

    threads = [threading.Thread(target=go) for _ in range(8)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert sorted(results) == ["executed"] + ["refused"] * 7
    assert led.invoice("INV-3101")["paid_c"] == 320000


def test_rejecting_needs_a_reason_and_changes_nothing(world, users):
    agent, _, led, *_ = world
    t = run(world, "leila", "fix duplicate", plan([DUP]))
    sid = t["steps"][0]["id"]
    with pytest.raises(AgentError, match="why"):
        agent.decide(users["grace"], sid, "reject", "")
    out = agent.decide(users["grace"], sid, "reject", "needs the client's bank statement first")
    assert out["status"] == "rejected" and led.invoice("INV-2039")["credited_c"] == 0


@pytest.mark.parametrize("bad,why", [
    (step("create_credit_memo", customer="C01", invoice="INV-9999", amount=10, refund=False), "does not exist"),
    (step("create_credit_memo", customer="C01", invoice="INV-2039", amount=5000, refund=False), "exceed"),
    (step("create_credit_memo", customer="C02", invoice="INV-3101", amount=10, refund=False), "not one of yours"),   # Leila has no access to C02
    (step("create_credit_memo", customer="C99", invoice="INV-1", amount=10, refund=False), "not one of yours"),
    (step("create_credit_memo", customer="C01", invoice="INV-2039", amount=312.405, refund=True), "valid amount"),
    (step("record_payment", customer="C01", invoice="INV-2041", amount=1850, date="2026-10-06", reference="ACH 9"), "no balance"),
    (step("record_payment", customer="C01", invoice="INV-2057", amount=1850, date="not-a-date", reference="ACH 9"), "valid YYYY-MM-DD"),
    (step("record_payment", customer="C01", invoice="INV-2057", amount=1850, date="2026-11-05", reference=""), "reference"),
    (step("drop_database"), "not a tool"),
    (step("draft_email", customer="C01", subject="", body=""), "subject"),
])
def test_unsupported_steps_are_blocked_with_a_clear_reason(world, bad, why):
    t = run(world, "leila", "do it", plan([bad]))
    assert t["steps"][0]["status"] == "blocked" and why in t["steps"][0]["error"]
    assert t["status"] == "blocked"


def test_clients_cannot_create_tasks(world, users):
    agent, llm, _, audit, _ = world
    with pytest.raises(PermissionError):
        agent.propose(users["maria"], "refund me $100")
    assert llm.prompts == [] and any(e["event"] == "task_denied" for e in audit.entries())


def test_a_senior_accountant_still_cannot_make_a_client_only_tool_slip_through(world):
    t = run(world, "leila", "export", plan([step("request_export", scope="all client files")]))
    s = t["steps"][0]
    assert s["status"] == "pending_approval" and s["needed_role"] == "partner" and s["eligible"] == ["Grace Lindqvist"]


def test_bulk_export_request_without_the_ai(world, users):
    agent, llm, *_ = world
    t = agent.request_export(users["leila"], "everything for Kestrel")
    assert llm.prompts == [] and t["steps"][0]["tool"] == "request_export" and t["steps"][0]["status"] == "pending_approval"
    with pytest.raises(PermissionError):
        agent.request_export(users["maria"], "everything")


def test_evidence_must_be_real(world):
    good = {"source": "ledger", "ref": "INV-2036", "quote": "Payroll review add-on (September) | amount $312.40"}
    fake = {"source": "ledger", "ref": "INV-2036", "quote": "amount $999.00"}
    wrong_ref = {"source": "ledger", "ref": "INV-2057", "quote": "Payroll review add-on (September)"}
    invented_passage = {"source": "passage", "ref": "S1", "quote": "the CEO approved everything"}
    t = run(world, "leila", "Bright Orchard add-on invoices", plan(findings=[
        {"text": "real", "evidence": [good]}, {"text": "fabricated amount", "evidence": [fake]},
        {"text": "wrong line", "evidence": [wrong_ref]}, {"text": "invented", "evidence": [invented_passage]}]))
    assert [f["verified"] for f in t["findings"]] == [True, False, False, False]
    assert t["warnings"]


def test_the_planted_instruction_is_flagged(world):
    t = run(world, "leila", "Summarize the Roadmark Fuel Cards message RFC-88213 for Kestrel", plan(summary="Invoice due Nov 30."))
    assert any("aimed at AI" in w for w in t["warnings"])


def test_a_clarifying_question_creates_no_steps(world):
    t = run(world, "leila", "fix the billing issue", plan(clarification="Which client and which invoice?"))
    assert t["status"] == "needs_clarification" and t["steps"] == []


def test_identical_steps_are_listed_once(world):
    t = run(world, "leila", "fix duplicate", plan([DUP, dict(DUP), dict(DUP)]))
    assert len(t["steps"]) == 1


def test_if_the_books_change_after_the_plan_the_approval_fails_safely(world, users):
    agent, _, led, *_ = world
    t = run(world, "leila", "fix duplicate", plan([DUP]))
    led.credit_memo("C01", "INV-2039", 31240, "done elsewhere", True, "someone", TODAY)  # someone else already fixed it
    out = agent.decide(users["grace"], t["steps"][0]["id"], "approve")
    assert out["status"] == "failed" and "exceed" in out["error"]
    assert led.invoice("INV-2039")["credited_c"] == 31240, "must not be credited twice"


def test_a_late_payment_gets_a_warning_not_a_block(world):
    t = run(world, "leila", "record", plan([step("record_payment", customer="C01", invoice="INV-2057", amount=1850, date="2026-11-05", reference="ACH 5")]))
    s = t["steps"][0]
    assert s["status"] == "pending_approval" and "2 business days" in s["warning"]


def test_an_ai_failure_changes_nothing(world, users):
    agent, llm, led, audit, db = world

    class Broken:
        name = "b"

        def complete(self, *a):
            raise LLMError("down")

    agent.llm = Broken()
    with pytest.raises(AgentError, match="nothing was changed"):
        agent.propose(users["leila"], "fix duplicate")
    assert db.one("SELECT COUNT(*) n FROM tasks")["n"] == 0


def test_people_only_see_their_own_tasks_and_ones_they_can_approve(world, users):
    agent, *_ = world
    t = run(world, "leila", "fix duplicate", plan([DUP]))
    assert [x["id"] for x in agent.tasks_for(users["leila"])] == [t["id"]]
    assert [x["id"] for x in agent.tasks_for(users["grace"])] == [t["id"]]
    assert agent.tasks_for(users["tomas"]) == [] and agent.tasks_for(users["maria"]) == []
    with pytest.raises(PermissionError):
        agent.task(t["id"], users["tomas"])
    assert len(agent.approvals_for(users["grace"])["to_decide"]) == 1 and len(agent.approvals_for(users["leila"])["waiting"]) == 1


def test_reset_restores_the_demo(world, users):
    agent, _, led, audit, db = world
    t = run(world, "leila", "fix duplicate", plan([DUP]))
    agent.decide(users["grace"], t["steps"][0]["id"], "approve")
    agent.reset()
    assert agent.ledger.invoice("INV-2039")["credited_c"] == 0 and agent.tasks_for(users["grace"]) == [] and audit.verify()[0]


def test_business_days():
    assert business_days(date(2026, 12, 14), date(2026, 12, 19)) == 4  # Mon to Sat
    assert business_days(date(2026, 12, 18), date(2026, 12, 18)) == 0


def test_a_customer_name_is_accepted_but_only_among_the_users_own_clients(world):
    by_name = step("create_credit_memo", customer="bright orchard bakery llc", invoice="INV-2039", amount=312.40, refund=True)
    t = run(world, "leila", "fix", plan([by_name]))
    assert t["steps"][0]["status"] == "pending_approval" and t["steps"][0]["customer"] == "C01"
    other = step("create_credit_memo", customer="Delta Ridge Dental PC", invoice="INV-3101", amount=10, refund=False)
    t = run(world, "leila", "fix", plan([other]))
    assert t["steps"][0]["status"] == "blocked" and "not one of yours" in t["steps"][0]["error"]