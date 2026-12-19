"""The replay site must never show a person something the real server would not show them."""
import json
from pathlib import Path

import pytest

SNAP = Path(__file__).resolve().parent.parent / "docs" / "demo" / "snapshot.json"
pytestmark = pytest.mark.skipif(not SNAP.exists(), reason="replay not built yet")


@pytest.fixture(scope="module")
def snap():
    return json.loads(SNAP.read_text(encoding="utf-8"))


def test_clients_do_not_get_staff_pages(snap):
    for uid in ("maria", "ibarra"):
        pages = snap["pages"][uid]
        assert "/api/ledger" not in pages                                   # the books are staff only
        assert pages["/api/approvals"] == {"to_decide": [], "waiting": []}  # nothing to decide, nothing of staff shown
        assert pages["/api/tasks"] == []


def test_answers_only_cite_passages_that_person_may_read(snap):
    users = json.loads((Path(__file__).resolve().parent.parent / "data" / "users.json").read_text(encoding="utf-8"))
    for key, p in snap["passages"].items():
        uid = key.split("|")[0]
        allowed = set(users[uid]["tags"])
        assert set(p["visible_to"]) & allowed, f"{uid} was shown a passage meant for {p['visible_to']}"
    assert snap["passages"], "no passages recorded, so the check above proved nothing"


def test_every_cited_source_is_in_the_recording(snap):
    for key, a in snap["asks"].items():
        uid = key.split("|")[0]
        for c in a["citations"]:
            assert f"{uid}|{c['chunk_id']}" in snap["passages"]


def test_no_secrets_or_machine_paths_in_the_recording(snap):
    text = json.dumps(snap)
    for bad in ("C:\\\\Users", "D:\\\\", "khuzaimaup", "sk-ant", "ANTHROPIC_API_KEY"):
        assert bad not in text
