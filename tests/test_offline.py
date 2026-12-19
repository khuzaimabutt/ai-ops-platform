import pytest

from aiops.llm import CachedLLM, LLMError, OfflineBackend, make_llm

SCHEMA = {"type": "object", "required": ["x"]}


def test_saved_answers_work_with_no_ai(tmp_path):
    seed = CachedLLM(OfflineBackend(), tmp_path)
    key = seed.key("sys", "user", SCHEMA)
    (tmp_path / f"{key}.json").write_text('{"data": {"x": 1}, "model": "m", "ms": 5, "cost_usd": 0.01}', encoding="utf-8")
    res = CachedLLM(OfflineBackend(), tmp_path).complete("sys", "user", SCHEMA)
    assert res.data == {"x": 1} and res.cached


def test_new_questions_get_a_plain_message(tmp_path):
    with pytest.raises(LLMError, match="No AI is connected"):
        CachedLLM(OfflineBackend(), tmp_path).complete("sys", "new question", SCHEMA)


def test_no_key_and_no_claude_means_offline(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("aiops.llm.shutil.which", lambda name: None)
    assert make_llm(None, tmp_path).name == "offline+cache"


def test_visitor_sees_the_plain_offline_message_not_a_crash_message():
    from aiops.app import build_state

    state = build_state(llm=OfflineBackend(), dense=False)
    answer = state.assistant.ask("What is the office wifi password at the Denver branch?", state.users["leila"])
    assert answer.status == "error"
    assert answer.text.startswith("No AI is connected")
    assert "failed" not in answer.text
