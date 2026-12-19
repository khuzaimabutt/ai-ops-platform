"""Builds the whole system in one place so the command line, the tests and the website all use the same wiring."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .access import User, load_users
from .agent import Agent
from .answer import Assistant
from .audit import Audit
from .corpus import Doc, chunk_corpus, load_corpus
from .db import DB
from .index import Index, default_embedder
from .ledger import Ledger, seed
from .llm import LLM, make_llm

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


@dataclass
class State:
    db: DB
    index: Index
    users: dict[str, User]
    docs: list[Doc]
    ledger: Ledger
    audit: Audit
    assistant: Assistant
    agent: Agent
    llm: LLM


def build_state(llm: LLM | None = None, dense: bool = True, db_path: str | None = None, fresh: bool = False) -> State:
    docs = load_corpus(DATA / "corpus")
    index = Index(default_embedder(str(DATA / "models")) if dense else None)
    index.build(chunk_corpus(docs))
    users = load_users(DATA / "users.json")
    llm = llm or make_llm(os.environ.get("AIOPS_LLM"), DATA / "cache", fresh=fresh)
    db_path = db_path or os.environ.get("AIOPS_DB") or ":memory:"  # a file path keeps the books, tasks and log across restarts
    db = DB(db_path)
    ledger = seed(db, only_if_empty=True)
    anchor = os.environ.get("AIOPS_AUDIT_ANCHOR") or (None if db_path == ":memory:" else db_path + ".anchor")
    audit = Audit(db, anchor)
    audit.log("system", "started")
    agent = Agent(db, ledger, audit, index, llm, users)
    mode = "hybrid" if index.has_vectors else "bm25"
    return State(db, index, users, docs, ledger, audit, Assistant(index, llm, mode=mode), agent, llm)
