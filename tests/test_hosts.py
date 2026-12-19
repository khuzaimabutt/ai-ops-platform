from fastapi.testclient import TestClient

from aiops.app import build_state
from aiops.server import create_app
from conftest import FakeLLM


def _app(hosts):
    state = build_state(llm=FakeLLM({"status": "not_found", "answer": "no", "citations": [], "bulk_request": False}), dense=False)
    return TestClient(create_app(state, allowed_hosts=hosts))


def test_suffix_entry_allows_subdomains_only():
    c = _app({"localhost", ".hf.space"})
    assert c.get("/api/health", headers={"host": "someone-demo.hf.space"}).status_code == 200
    assert c.get("/api/health", headers={"host": "evil.example.com"}).status_code == 403
    assert c.get("/api/health", headers={"host": "hf.space.evil.com"}).status_code == 403   # must END with the suffix
    assert c.get("/api/health", headers={"host": "xhf.space"}).status_code == 403         # a suffix needs its dot


def test_exact_hosts_still_work():
    c = _app({"localhost"})
    assert c.get("/api/health", headers={"host": "localhost"}).status_code == 200
    assert c.get("/api/health", headers={"host": "sub.localhost"}).status_code == 403
