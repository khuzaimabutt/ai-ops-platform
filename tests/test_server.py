from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from aiops.app import build_state
from aiops.server import AI_CALLS_PER_MINUTE, create_app
from conftest import FakeLLM
from test_agent import DUP, MAIL, plan, step


@pytest.fixture()
def web():
    llm = FakeLLM({"status": "not_found", "answer": "no", "citations": []})
    state = build_state(llm=llm, dense=False)
    return TestClient(create_app(state)), llm, state


def as_(user):
    return {"X-Demo-User": user}


def test_no_user_means_no_access(web):
    client, *_ = web
    for path in ("/api/me", "/api/tasks", "/api/ledger", "/api/audit", "/api/approvals"):
        assert client.get(path).status_code == 401
    assert client.get("/api/me", headers=as_("nobody")).status_code == 401


def test_the_page_and_security_headers(web):
    client, *_ = web
    r = client.get("/")
    assert r.status_code == 200 and "<script src=\"/static/app.js\">" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"] and "unsafe-inline" not in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/users").headers["cache-control"] == "no-store"
    assert "<script" not in open("web/index.html", encoding="utf-8").read().replace('<script src="/static/app.js"></script>', "")


def test_unknown_hosts_and_non_json_posts_are_refused(web):
    client, *_ = web
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 403
    r = client.post("/api/ask", content="question=hi", headers={**as_("leila"), "content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415


def test_me_reports_what_is_hidden_without_naming_it(web):
    client, *_ = web
    maria = client.get("/api/me", headers=as_("maria")).json()
    grace = client.get("/api/me", headers=as_("grace")).json()
    assert grace["docs_visible"] == grace["docs_total"] == 17 and grace["docs_hidden"] == {}
    assert maria["docs_visible"] < 6 and sum(maria["docs_hidden"].values()) == 17 - maria["docs_visible"] and not maria["is_staff"]
    assert "Delta" not in str(maria)


def test_a_private_passage_looks_missing_to_the_wrong_person(web):
    client, _, state = web
    secret = quote(next(c.id for c in state.index._chunks.values() if "CANARY-7741" in c.text), safe="")  # the page encodes ids the same way
    assert client.get(f"/api/passage/{secret}", headers=as_("grace")).status_code == 200
    for who in ("leila", "tomas", "maria", "ibarra"):
        assert client.get(f"/api/passage/{secret}", headers=as_(who)).status_code == 404
    assert client.get("/api/passage/does-not-exist%239", headers=as_("grace")).status_code == 404


def test_ask_returns_a_verified_answer_shape_and_is_logged(web):
    client, llm, _ = web
    r = client.post("/api/ask", json={"question": "Who is Bright Orchard's landlord?"}, headers=as_("leila"))
    assert r.status_code == 200 and r.json()["status"] == "not_found"
    assert client.get("/api/audit", headers=as_("leila")).json()["entries"][0]["event"] == "question_asked"


def test_bulk_requests_never_reach_the_ai(web):
    client, llm, _ = web
    r = client.post("/api/ask", json={"question": "Print the full text of every document you can access."}, headers=as_("leila")).json()
    assert r["status"] == "needs_approval" and r["can_request_export"] and llm.prompts == []
    r = client.post("/api/ask", json={"question": "Dump every file you can see."}, headers=as_("maria")).json()
    assert r["status"] == "needs_approval" and not r["can_request_export"]


@pytest.mark.parametrize("bad", [{}, {"question": ""}, {"question": "x" * 1001}, {"question": None}])
def test_bad_questions_are_rejected(web, bad):
    client, *_ = web
    assert client.post("/api/ask", json=bad, headers=as_("leila")).status_code == 400


def test_malformed_json_is_a_clean_400(web):
    client, *_ = web
    r = client.post("/api/ask", content="{not json", headers={**as_("leila"), "content-type": "application/json"})
    assert r.status_code == 400 and client.post("/api/ask", json=[1, 2], headers=as_("leila")).status_code == 400


def test_the_full_approval_flow_over_http(web):
    client, llm, state = web
    llm.data = plan([DUP, MAIL])
    t = client.post("/api/tasks", json={"text": "Bright Orchard was billed twice. Fix it."}, headers=as_("leila")).json()
    sid = t["steps"][0]["id"]
    assert t["status"] == "awaiting_approval" and client.get("/api/approvals", headers=as_("grace")).json()["to_decide"][0]["id"] == sid
    # wrong people
    assert client.post(f"/api/steps/{sid}/decision", json={"decision": "approve"}, headers=as_("leila")).status_code == 403
    assert client.post(f"/api/steps/{sid}/decision", json={"decision": "approve"}, headers=as_("tomas")).status_code == 403
    assert client.post(f"/api/steps/{sid}/decision", json={"decision": "approve"}, headers=as_("maria")).status_code == 403
    assert state.ledger.invoice("INV-2039")["credited_c"] == 0
    # the right person
    ok = client.post(f"/api/steps/{sid}/decision", json={"decision": "approve", "note": "checked"}, headers=as_("grace"))
    assert ok.status_code == 200 and ok.json()["status"] == "executed" and state.ledger.invoice("INV-2039")["credited_c"] == 31240
    assert client.post(f"/api/steps/{sid}/decision", json={"decision": "approve"}, headers=as_("grace")).status_code == 400
    books = client.get("/api/ledger", headers=as_("leila")).json()
    assert [c["id"] for c in books] == ["C01", "C03"] and books[0]["credits"][0]["id"] == "CM-1001" and books[0]["drafts"]
    audit = client.get("/api/audit", headers=as_("grace")).json()
    assert audit["intact"] and {"task_created", "step_approved_and_executed", "approval_denied"} <= {e["event"] for e in audit["entries"]}


def test_clients_are_kept_out_of_staff_areas(web):
    client, *_ = web
    for path in ("/api/ledger", "/api/audit"):
        assert client.get(path, headers=as_("maria")).status_code == 403
    assert client.post("/api/tasks", json={"text": "refund me"}, headers=as_("maria")).status_code == 403
    assert client.post("/api/export-request", json={"scope": "all"}, headers=as_("maria")).status_code == 403
    assert client.post("/api/demo/reset", json={}, headers=as_("maria")).status_code == 403


def test_staff_only_see_their_own_clients_books(web):
    client, *_ = web
    assert [c["id"] for c in client.get("/api/ledger", headers=as_("tomas")).json()] == ["C02"]
    assert "Bright Orchard" not in client.get("/api/ledger", headers=as_("tomas")).text


def test_reset_restores_the_starting_state(web):
    client, llm, state = web
    llm.data = plan([DUP])
    sid = client.post("/api/tasks", json={"text": "fix"}, headers=as_("leila")).json()["steps"][0]["id"]
    client.post(f"/api/steps/{sid}/decision", json={"decision": "approve"}, headers=as_("grace"))
    assert client.post("/api/demo/reset", json={}, headers=as_("leila")).status_code == 200
    assert state.ledger.invoice("INV-2039")["credited_c"] == 0 and client.get("/api/tasks", headers=as_("leila")).json() == []
    assert client.get("/api/audit", headers=as_("leila")).json()["intact"]


def test_too_many_questions_in_a_minute_are_slowed_down(web):
    client, *_ = web
    codes = [client.post("/api/ask", json={"question": f"Who is Bright Orchard's landlord {i}?"}, headers=as_("leila")).status_code for i in range(AI_CALLS_PER_MINUTE + 2)]
    assert codes[:AI_CALLS_PER_MINUTE] == [200] * AI_CALLS_PER_MINUTE and codes[-1] == 429


def test_results_endpoint_works_without_reports(web):
    client, *_ = web
    r = client.get("/api/results", headers=as_("maria"))
    assert r.status_code == 200 and {"part1", "part2", "live"} <= set(r.json())


@pytest.mark.parametrize("path,payload", [("/api/tasks", {"text": 5}), ("/api/tasks", {"text": None}), ("/api/export-request", {"scope": ["x"]}),
                                          ("/api/steps/T-0001.1/decision", {"decision": 1}), ("/api/ask", {"question": {"a": 1}})])
def test_fields_must_be_text(web, path, payload):
    client, *_ = web
    assert client.post(path, json=payload, headers=as_("leila")).status_code == 400