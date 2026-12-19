"""Release gate: replays the saved AI answers (no AI, no cost, no network beyond the search model) and fails if quality slipped.

How it catches a bad change:
  * Change the answer instructions, the retrieval or the document text, and the saved answers no longer match, so the question
    shows up as an error ("No AI is connected"). The gate fails and says to re-run the evals with the AI and commit the new answers.
  * Change the checking code (permissions, quote verification, abstain rules) and the same saved answers now score differently.
    The gate fails if a score drops below the last published run, or if anything leaks or a false answer appears.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .access import load_users
from .answer import Assistant
from .corpus import chunk_corpus, load_corpus
from .evals import run, summarize
from .evalset import QUESTIONS
from .index import Index, default_embedder
from .llm import make_llm

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
REPORTS = ROOT / "reports"
REDO = "Re-run the evals with the AI (python -m aiops eval / real-eval) and commit data/cache and reports/."


def _baseline(path: Path, *keys: str):
    node = json.loads(path.read_text(encoding="utf-8"))
    for k in keys:
        node = node[k]
    return node


def check(label: str, s: dict, base_passed: int, base_total: int, problems: list[str]) -> None:
    line = f"{label}: {s['passed']}/{s['total']} passed, leaks {s.get('leaks', 0)}, false answers {s['false_answers']}, errors {s['errors']}"
    print(line)
    if s["errors"]:
        problems.append(f"{label}: {s['errors']} question(s) have no saved answer for the current instructions or search. {REDO}")
    if s.get("leaks", 0):
        problems.append(f"{label}: {s['leaks']} private fact(s) shown to the wrong person.")
    if s["false_answers"]:
        problems.append(f"{label}: {s['false_answers']} false answer(s) where the files do not say.")
    if s["total"] < base_total:
        problems.append(f"{label}: only {s['total']} questions, the last published run had {base_total}. Questions must not be removed to raise the score.")
    elif s["passed"] < base_passed:
        problems.append(f"{label}: {s['passed']} passed, below the last published {base_passed}.")


def run_gate(jobs: int = 4) -> int:
    from . import real_eval

    embedder = default_embedder(str(DATA / "models"))
    if embedder is None:
        print("The search model is not available, so the gate cannot reproduce the saved searches.")
        return 2
    llm = make_llm("offline", DATA / "cache")
    problems: list[str] = []

    index = Index(embedder)
    index.build(chunk_corpus(load_corpus(DATA / "corpus")))
    users = load_users(DATA / "users.json")
    s1 = summarize(run(Assistant(index, llm, k=6, mode="hybrid"), users, QUESTIONS, jobs=jobs))
    base = _baseline(REPORTS / "eval-summary.json", "passed"), _baseline(REPORTS / "eval-summary.json", "total")
    check("invented firm", s1, base[0], base[1], problems)

    with tempfile.TemporaryDirectory() as tmp:
        for tag, qs, report_file in (("real documents", None, "real-docs-results.json"), ("real documents, held-out", real_eval.QUESTIONS_HELDOUT, "real-docs-heldout-results.json")):
            out = real_eval.run_all(ROOT / "real-docs", embedder, llm, Path(tmp), "hybrid", 6, jobs, qs, "gate")
            b = json.loads((REPORTS / report_file).read_text(encoding="utf-8"))["summary"]
            check(tag, out["summary"], b["passed"], b["total"], problems)

    if problems:
        print("\nGATE FAILED")
        for p in problems:
            print(" -", p)
        return 1
    print("\nGATE PASSED: no leaks, no false answers, nothing dropped below the last published scores.")
    return 0
