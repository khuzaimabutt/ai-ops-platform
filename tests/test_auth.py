import pytest
from fastapi.testclient import TestClient

from aiops.app import build_state
from aiops.auth import FAIL_WINDOW, MAX_FAILS, Accounts, LoginThrottle, Sessions, check_password, hash_password
from aiops.server import create_app
from conftest import FakeLLM

PW = "correct horse battery"


def test_hash_is_salted_and_verifies():
    a, b = hash_password(PW), hash_password(PW)
    assert a != b and PW not in a
    assert check_password(PW, a) and not check_password(PW + "x", a)
    assert not check_password(PW, "garbage") and not check_password(PW, "md5$a$b")


def test_short_passwords_are_refused(tmp_path):
    with pytest.raises(ValueError):
        Accounts(tmp_path / "a.json").set("leila", "short")


def test_session_tokens_are_signed_and_expire():
    s = Sessions(b"k" * 32)
    t = s.issue("leila", now=1000)
    assert s.read(t, now=1001) == "leila"
    assert s.read(t, now=1000 + 9 * 3600) is None                     # expired
    assert Sessions(b"z" * 32).read(t, now=1001) is None              # other secret
    body, sig = t.split(".")
    assert s.read(body + "." + sig[:-2] + "AA", now=1001) is None     # tampered signature
    assert s.read("", now=1) is None and s.read("nodot", now=1) is None


def test_throttle_blocks_then_recovers():
    th = LoginThrottle()
    for i in range(MAX_FAILS):
        th.fail("u:x", now=100 + i)
    assert th.blocked("u:x", now=110)
    assert not th.blocked("u:x", now=100 + FAIL_WINDOW + 10)


@pytest.fixture()
def secured(tmp_path, monkeypatch):
    monkeypatch.setenv("AIOPS_INSECURE_COOKIE", "1")  # the test client speaks plain http
    state = build_state(llm=FakeLLM({"status": "not_found", "answer": "no", "citations": [], "bulk_request": False}), dense=False)
    Accounts(tmp_path / "accounts.json").set("leila", PW)
    Accounts(tmp_path / "accounts.json").set("maria", PW + "2")
    return TestClient(create_app(state, auth_mode="password", data_dir=tmp_path)), state


def test_nothing_works_without_signing_in(secured):
    client, _ = secured
    for path in ("/api/me", "/api/tasks", "/api/ledger", "/api/audit", "/api/approvals", "/api/results"):
        assert client.get(path).status_code == 401
    assert client.get("/api/users").status_code == 404                 # no list of names to guess from
    assert client.get("/api/mode").json() == {"mode": "password"}


def test_the_demo_header_is_ignored_in_password_mode(secured):
    client, _ = secured
    assert client.get("/api/me", headers={"X-Demo-User": "grace"}).status_code == 401


def test_sign_in_sets_a_safe_cookie_and_works(secured):
    client, _ = secured
    r = client.post("/api/login", json={"user": "leila", "password": PW})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    me = client.get("/api/me")
    assert me.status_code == 200 and me.json()["id"] == "leila"
    assert client.get("/api/ledger").status_code == 200
    client.post("/api/logout", json={})
    assert client.get("/api/me").status_code == 401


def test_wrong_and_unknown_logins_look_the_same(secured):
    client, _ = secured
    a = client.post("/api/login", json={"user": "leila", "password": "nope-nope-nope"})
    b = client.post("/api/login", json={"user": "ghost", "password": "nope-nope-nope"})
    c = client.post("/api/login", json={"user": "grace", "password": PW})  # real person, no password set
    assert a.status_code == b.status_code == c.status_code == 401
    assert a.json() == b.json() == c.json()


def test_repeated_failures_lock_out(secured):
    client, _ = secured
    for _ in range(MAX_FAILS):
        client.post("/api/login", json={"user": "leila", "password": "wrong-wrong-wrong"})
    assert client.post("/api/login", json={"user": "leila", "password": PW}).status_code == 429


def test_permissions_still_apply_after_sign_in(secured):
    client, _ = secured
    client.post("/api/login", json={"user": "maria", "password": PW + "2"})
    assert client.get("/api/me").json()["is_staff"] is False
    assert client.get("/api/ledger").status_code == 403
    assert client.get("/api/audit").status_code == 403


def test_forged_cookie_is_rejected(secured):
    client, _ = secured
    client.cookies.set("aiops_session", Sessions(b"x" * 48).issue("grace"))
    assert client.get("/api/me").status_code == 401


def test_reset_is_disabled_in_password_mode(secured):
    client, _ = secured
    client.post("/api/login", json={"user": "leila", "password": PW})
    assert client.post("/api/demo/reset", json={}).status_code == 403


def test_logins_are_in_the_audit_log(secured):
    client, state = secured
    client.post("/api/login", json={"user": "leila", "password": PW})
    client.post("/api/login", json={"user": "leila", "password": "wrong-wrong-wrong"})
    actions = [e["event"] for e in state.audit.entries(20)]
    assert "login" in actions and "login_failed" in actions
    assert state.audit.verify()[0]


def test_demo_login_route_is_absent_in_demo_mode(tmp_path):
    state = build_state(llm=FakeLLM({"status": "not_found", "answer": "no", "citations": [], "bulk_request": False}), dense=False)
    client = TestClient(create_app(state, auth_mode="demo", data_dir=tmp_path))
    assert client.post("/api/login", json={"user": "leila", "password": PW}).status_code == 404
