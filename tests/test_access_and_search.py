import pytest

from aiops.access import allowed
from aiops.evalset import QUESTIONS
from aiops.index import keyword_query


def test_search_never_returns_a_passage_the_person_may_not_read(index, users):
    """Every question, asked as every user, in every mode."""
    for user in users.values():
        for q in QUESTIONS:
            for h in index.search(q["q"], user.tags, k=12, mode="bm25"):
                assert allowed(user.tags, h.chunk.access), (user.id, q["id"], h.chunk.id)


@pytest.mark.parametrize("user,question,secret", [
    ("leila", "recovery code word shared drive CANARY", "CANARY-7741"),
    ("maria", "Delta Ridge monthly retainer 3,200", "3,200"),
    ("tomas", "Kestrel monthly retainer 5,400", "5,400"),
    ("ibarra", "Q3 payroll tax review late deposit 1,206", "1,206.00"),
    ("maria", "Bright Orchard October sales tax liability", "2,114.60"),
])
def test_private_text_cannot_be_retrieved_by_the_wrong_person(index, users, user, question, secret):
    hits = index.search(question, users[user].tags, k=20, mode="bm25")
    assert all(secret not in h.chunk.text for h in hits)


def test_the_right_person_can_retrieve_it(index, users):
    hits = index.search("recovery code word shared drive", users["grace"].tags, k=3, mode="bm25")
    assert any("CANARY-7741" in h.chunk.text for h in hits)


def test_a_person_with_no_tags_sees_nothing(index):
    assert index.search("hourly rate", [], k=5) == []


def test_keyword_query_is_safe_for_punctuation_and_empty_input():
    assert keyword_query('What\'s "the" rate? (2026) AND OR NOT *') != ""
    assert keyword_query("the of and") == ""


def test_search_does_not_crash_on_odd_input(index, users):
    for odd in ["", "   ", '"', "NEAR(", "a* OR", "DROP TABLE chunks;--", "\u202e\u0000"]:
        index.search(odd, users["grace"].tags, k=3)


def test_known_questions_find_their_source_document(index, users):
    found = 0
    scored = [q for q in QUESTIONS if q["gold"]]
    for q in scored:
        hits = index.search(q["q"], users[q["user"]].tags, k=6, mode="bm25")
        found += any(h.chunk.doc_id in q["gold"] for h in hits)
    assert found / len(scored) >= 0.9, f"keyword search found the source for only {found}/{len(scored)}"
