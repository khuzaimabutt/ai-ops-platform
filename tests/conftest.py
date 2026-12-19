from pathlib import Path

import pytest

from aiops.access import load_users
from aiops.corpus import chunk_corpus, load_corpus
from aiops.index import Index
from aiops.llm import LLMResult

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture(scope="session")
def chunks():
    return chunk_corpus(load_corpus(DATA / "corpus"))


@pytest.fixture(scope="session")
def users():
    return load_users(DATA / "users.json")


@pytest.fixture(scope="session")
def index(chunks):
    idx = Index(embedder=None)  # keyword search only, so tests need no model download
    idx.build(chunks)
    return idx


class FakeLLM:
    """Returns a prepared answer and records every prompt it was given."""

    name = "fake"

    def __init__(self, data):
        self.data, self.prompts = data, []

    def complete(self, system, user, schema):
        self.prompts.append(user)
        return LLMResult(self.data, "fake", 1, 0.0)
