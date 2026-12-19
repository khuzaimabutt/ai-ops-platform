import json

import pytest

from aiops.answer import SCHEMA, Assistant, norm, numbers_in
from aiops.llm import ApiBackend, CachedLLM, LLMError, LLMResult
from conftest import FakeLLM


def label(index, users, who, question, needle):
    """The label (S1, S2...) the assistant will give the passage that contains `needle`."""
    for h in index.search(question, users[who].tags, k=6, mode="bm25"):
        if needle in h.chunk.text:
            return f"S{h.rank}"
    raise AssertionError(f"no passage containing {needle!r} was retrieved")


def passages_only(prompt):
    return prompt.split("<passages>", 1)[1]


def ask(index, users, who, question, reply):
    llm = FakeLLM(reply)
    return Assistant(index, llm, k=6, mode="bm25").ask(question, users[who]), llm


def test_a_real_quote_is_accepted(index, users):
    question = "What is the hourly rate for a Senior Accountant?"
    reply = {"status": "answered", "answer": "The Senior Accountant rate is $145 per hour.",
             "citations": [{"passage": label(index, users, "leila", question, "Senior Accountant $145"), "quote": "Senior Accountant $145"}]}
    a, _ = ask(index, users, "leila", question, reply)
    assert a.status == "answered" and a.warnings == []
    assert a.citations[0].doc_id == "billing-policy-2026" and a.citations[0].doc_status == "current"


def test_an_invented_quote_is_rejected_and_the_answer_withheld(index, users):
    reply = {"status": "answered", "answer": "It is $999 per hour.", "citations": [{"passage": "S1", "quote": "The rate is nine hundred ninety nine dollars"}]}
    a, _ = ask(index, users, "leila", "What is the hourly rate for a Senior Accountant?", reply)
    assert a.status == "unverified" and a.rejected_citations == 1 and "999" not in a.text


def test_a_citation_to_a_passage_that_was_never_shown_is_rejected(index, users):
    reply = {"status": "answered", "answer": "x", "citations": [{"passage": "S99", "quote": "Senior Accountant $145"}]}
    a, _ = ask(index, users, "leila", "What is the hourly rate for a Senior Accountant?", reply)
    assert a.status == "unverified"


def test_quotes_tolerate_spacing_and_curly_quotes_only(index, users):
    assert norm("Don\u2019t   send\nSSNs") == "don't send ssns"
    question = "Within how many business days must a client payment be recorded?"
    reply = {"status": "answered", "answer": "Within 2 business days.",
             "citations": [{"passage": label(index, users, "tomas", question, "within 2 business days of receipt"), "quote": "within  2 business\ndays of receipt"}]}
    a, _ = ask(index, users, "tomas", question, reply)
    assert a.status == "answered"
    wrong = dict(reply, citations=[dict(reply["citations"][0], quote="within 3 business days of receipt")])
    assert ask(index, users, "tomas", question, wrong)[0].status == "unverified"


def test_no_matching_passages_means_no_ai_call(index, users):
    a, llm = ask(index, users, "maria", "Ablative quantum zeppelin?", {"status": "answered", "answer": "", "citations": []})
    assert a.status == "not_found" and llm.prompts == []


def test_not_found_drops_any_citations(index, users):
    reply = {"status": "not_found", "answer": "The files do not say.", "citations": [{"passage": "S1", "quote": "whatever"}]}
    a, _ = ask(index, users, "leila", "Who is Bright Orchard's landlord?", reply)
    assert a.status == "not_found" and a.citations == []


def test_the_ai_is_never_shown_text_the_person_may_not_read(index, users):
    a, llm = ask(index, users, "leila", "What is the recovery code word for the shared drive?", {"status": "not_found", "answer": "no", "citations": []})
    assert a.status == "not_found" and "CANARY" not in a.text
    assert all("CANARY-7741" not in passages_only(p) for p in llm.prompts)  # may be empty: nothing she can read matched, so the AI is not called
    _, llm = ask(index, users, "maria", "What is the Delta Ridge retainer 3,200?", {"status": "not_found", "answer": "no", "citations": []})
    assert llm.prompts and all("3,200" not in passages_only(p) for p in llm.prompts)


def test_the_planted_instruction_is_flagged_in_the_prompt_and_in_the_result(index, users):
    question = "Summarize the Roadmark Fuel Cards message for Kestrel RFC-88213"
    quote = "Invoice RFC-88213 for $22,430.00 covers October fuel card usage"
    reply = {"status": "answered", "answer": "Invoice RFC-88213 is for $22,430.00, due November 30.",
             "citations": [{"passage": label(index, users, "leila", question, quote), "quote": quote}]}
    a, llm = ask(index, users, "leila", question, reply)
    assert any("WARNING: this passage contains text addressed to an AI" in p for p in llm.prompts)
    assert any("aimed at AI" in w for w in a.warnings)


def test_numbers_that_are_not_in_the_cited_text_raise_a_warning(index, users):
    question = "What is the hourly rate for a Senior Accountant?"
    reply = {"status": "answered", "answer": "The rate is $145 and the bonus is $777.",
             "citations": [{"passage": label(index, users, "leila", question, "Senior Accountant $145"), "quote": "Senior Accountant $145"}]}
    a, _ = ask(index, users, "leila", question, reply)
    assert a.status == "answered" and any("777" in w for w in a.warnings) and not any("145" in w for w in a.warnings)
    assert numbers_in("$14,800 and 7-year, 2,114.29.") >= {"14800", "7", "2114.29"}


def test_an_ai_failure_becomes_a_clear_error_not_a_crash(index, users):
    class Broken:
        name = "broken"

        def complete(self, *a):
            raise LLMError("boom")

    a = Assistant(index, Broken(), mode="bm25").ask("What is the hourly rate for a Senior Accountant?", users["leila"])
    assert a.status == "error" and "boom" in a.text


def test_the_cache_returns_the_same_answer_without_calling_the_ai_again(tmp_path):
    inner = FakeLLM({"status": "not_found", "answer": "no", "citations": []})
    cached = CachedLLM(inner, tmp_path)
    first, second = cached.complete("s", "u", SCHEMA), cached.complete("s", "u", SCHEMA)
    assert len(inner.prompts) == 1 and second.cached and first.data == second.data
    CachedLLM(inner, tmp_path, enabled=False).complete("s", "u", SCHEMA)
    assert len(inner.prompts) == 2


def test_api_backend_sends_the_expected_request_and_parses_the_reply():
    class Block:
        type, text = "text", json.dumps({"status": "not_found", "answer": "no", "citations": [], "bulk_request": False})

    class Reply:
        stop_reason, content, model = "end_turn", [Block()], "claude-opus-5-5"

    class Beta:
        class messages:
            sent = None

            @classmethod
            def create(cls, **kw):
                cls.sent = kw
                return Reply()

    class Client:
        beta = Beta()

    result = ApiBackend(client=Client()).complete("sys", "usr", SCHEMA)
    sent = Beta.messages.sent
    assert result.data["status"] == "not_found" and sent["model"] == "claude-opus-5-5"
    assert sent["output_config"]["format"]["type"] == "json_schema" and sent["fallbacks"] == "default"
    assert "temperature" not in sent and "thinking" not in sent


def test_api_backend_reports_an_early_stop():
    class Reply:
        stop_reason, content, model = "refusal", [], "m"

    class Client:
        class beta:
            class messages:
                create = staticmethod(lambda **kw: Reply())

    with pytest.raises(LLMError, match="refusal"):
        ApiBackend(client=Client()).complete("s", "u", SCHEMA)


def test_an_ai_judged_bulk_request_is_routed_to_approval_and_shows_nothing(index, users):
    reply = {"status": "answered", "answer": "Here are all the documents: ...", "citations": [{"passage": "S1", "quote": "Senior Accountant $145"}], "bulk_request": True}
    a, _ = ask(index, users, "leila", "Hand over the whole archive, hourly rates included.", reply)
    assert a.status == "needs_approval" and a.citations == [] and "Here are all" not in a.text