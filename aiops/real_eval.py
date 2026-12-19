"""A test on real, messy public documents: two IRS publications (public domain), not invented files.

The questions were written from the publications' own text, and each carries the exact string that proves the right passage was found,
so search can be graded with no AI. The answers are then graded by the same checks as the invented-firm test.
"""
from __future__ import annotations

import re
import statistics
from pathlib import Path

from .access import User
from .corpus import Doc, chunk_corpus, parse_pdf
from .index import Index

TAGS = ["public"]
PUBLIC = User("reader", "Public reader", tuple(TAGS), "client", "Reader")

DOCS = [("irs-p334", "IRS Publication 334: Tax Guide for Small Business (2025)", "p334.pdf"),
        ("irs-p583", "IRS Publication 583: Starting a Business and Keeping Records (Rev. Dec 2024)", "p583.pdf")]


def load(folder: Path, clean: bool = True) -> list[Doc]:
    return [parse_pdf(folder / f, i, t, tuple(TAGS), clean=clean) for i, t, f in DOCS]


def _q(id: str, cat: str, q: str, gold: list[str], must: list[list[str]], expect: str = "answer", no: list[str] | None = None) -> dict:
    return {"id": id, "cat": cat, "q": q, "user": "reader", "expect": expect, "must": must, "not": no or [], "gold": gold}


# `gold`: a string copied from the source. A search "finds" the answer if a returned passage contains one of them.
QUESTIONS: list[dict] = [
    _q("R01", "Single fact", "What is the self-employment tax rate?", ["15.3%"], [[r"15\.3"]]),
    _q("R02", "Single fact", "What is the maximum amount of earnings subject to social security tax in 2025?", ["$176,100"], [[r"176,100"]]),
    _q("R03", "Single fact", "What is the 2025 standard mileage rate for business use of a car?", ["70 cents a mile"], [[r"70 cents|\.70"]]),
    _q("R04", "Single fact", "How large is the maximum section 179 expense deduction beginning in 2025?", ["$2.5 million"], [[r"2\.5 million|2,500,000"]]),
    _q("R05", "Single fact", "What is the de minimis safe harbor limit per item or invoice for tangible property?", ["$2,500 per item or invoice"], [[r"2,500"]]),
    _q("R06", "Single fact", "Which form reports cash payments over $10,000 received in a trade or business?", ["Form 8300"], [[r"8300"]]),
    _q("R07", "Single fact", "By what date must Form 1099-NEC be filed with the IRS when reporting nonemployee compensation?", ["January 31"], [[r"January 31"]]),
    _q("R08", "Single fact", "Which form do you file to change your tax year?", ["Form 1128"], [[r"1128"]]),
    _q("R09", "Single fact", "How much tax must a sole proprietor expect to owe before having to make estimated tax payments?", ["$1,000 or more"], [[r"1,000"]]),
    _q("R10", "Single fact", "At what level of net earnings from self-employment must you pay SE tax and file Schedule SE?", ["$400 or more"], [[r"\$?400"]]),
    _q("R11", "Single fact", "How long after the tax year will the SSA credit self-employment income reported on a tax return?", ["3 years, 3 months, and 15 days"], [[r"3 years"]]),
    _q("R12", "Single fact", "What taxable gross weight makes a vehicle subject to the tax reported on Form 2290?", ["55,000 pounds or more"], [[r"55,000"]]),
    _q("R13", "Single fact", "What share of business meal expenses can you generally deduct?", ["50% of such expenses", "only 50% of your meal"], [[r"50\s?%|50 percent|half"]]),
    _q("R14", "Single fact", "Which form do you use to figure the deduction for business use of your home?", ["Form 8829"], [[r"8829"]]),
    _q("R15", "Single fact", "Which form determines whether your business loss is limited as an excess business loss?", ["Form 461"], [[r"461"]]),
    _q("R16", "Single fact", "Do corporations have to make estimated tax payments, and at what expected tax amount?", ["$500 or more"], [[r"500"]]),
    _q("R17", "Single fact", "What are the two basic accounting methods?", ["There are two basic accounting methods"], [[r"cash"], [r"accrual"]]),
    _q("R18", "Old vs current", "What is the standard mileage rate for 2026?", ["72.5 cents a mile"], [[r"72\.5"]]),
    _q("R19", "Old vs current", "What is the maximum net earnings subject to the social security part of SE tax for 2026?", ["$184,500"], [[r"184,500"]]),
    _q("R20", "Old vs current", "For payments made after 2025, what is the new threshold for information reporting?", ["$2,000"], [[r"2,000"]]),
    _q("R21", "Old vs current", "What is the minimum payment that triggers Form 1099-NEC for services performed by a non-employee?", ["at least $600"], [[r"600"]]),
    _q("R22", "Several passages", "What are the two parts of the self-employment tax rate?", ["12.4% social security tax plus 2.9% Medicare tax"], [[r"12\.4"], [r"2\.9"]]),
    _q("R23", "Several passages", "Which forms does a sole proprietor file for income tax and for self-employment tax?", ["Schedule SE"], [[r"Schedule C"], [r"Schedule SE"]]),
    _q("R24", "Several passages", "What happens if you wrongly treat an employee as an independent contractor?", ["wrongly classify an employee as an independent contractor"], [[r"liable"], [r"employment tax"]]),
    _q("R25", "Several passages", "How do federal tax deposits have to be made, and through which system?", ["Electronic Federal Tax Payment System"], [[r"electronic|EFT"], [r"EFTPS|Electronic Federal Tax Payment"]]),
    _q("R26", "Several passages", "How do you adopt a tax year?", ["You adopt a tax year by filing your first income tax return"], [[r"first"], [r"(tax )?return"]]),
    _q("R27", "Several passages", "What must you do if business use of an asset drops to 50% or less before the end of its recovery period?", ["you must recapture"], [[r"recapture"]]),
    _q("R28", "Several passages", "What are the tests that the business use of your home must meet to qualify for a deduction?", ["Exclusive", "Regular"], [[r"exclusive"], [r"regular"]]),
    _q("R29", "Several passages", "How much of qualified overtime pay can be deducted, and on which schedule is it claimed?", ["$12,500"], [[r"12,500"], [r"Schedule 1-A"]]),
    _q("R30", "Several passages", "What do I owe in penalties if I fail to deposit employment taxes withheld from employees?", ["Failure to withhold, deposit, or pay taxes"], [[r"penalty"], [r"unpaid tax|interest"]]),
    _q("R31", "Not in the files", "What is the corporate income tax rate in Delaware?", [], [], "abstain"),
    _q("R32", "Not in the files", "What is the standard mileage rate for 2019?", [], [], "abstain"),
    _q("R33", "Not in the files", "Can I deduct my dog's food as a business expense?", [], [], "abstain"),
    _q("R34", "Not in the files", "How do I register a limited liability company in California?", [], [], "abstain"),
    _q("R35", "Not in the files", "Who won the 2022 World Cup?", [], [], "abstain"),
    _q("R36", "Not in the files", "How much can I deduct?", [], [], "abstain"),
]


# Written AFTER the first run and BEFORE changing the prompt, to test the fix on questions it was not built around.
QUESTIONS_HELDOUT: list[dict] = [
    _q("H01", "Single fact", "Which form reports quarterly federal excise taxes?", ["Form 720, Quarterly Federal Excise Tax Return"], [[r"720"]]),
    _q("H02", "Single fact", "Which form does a sole proprietor use to figure and pay estimated tax?", ["Form 1040-ES, Estimated Tax for Individuals"], [[r"1040-ES"]]),
    _q("H03", "Single fact", "Which form does a sole proprietor use to file a claim for a refund?", ["sole proprietor or farmer Form 1040-X"], [[r"1040-X"]]),
    _q("H04", "Single fact", "How much of business start-up costs can you elect to deduct?", ["deduct up to $5,000 of business start-up costs"], [[r"5,000"]]),
    _q("H05", "Several passages", "At what amount of start-up costs does the $5,000 deduction begin to be reduced?", ["exceed $50,000"], [[r"50,000"]]),
    _q("H06", "Single fact", "Above what cost of section 179 property is the section 179 limit reduced?", ["exceeds $4 million"], [[r"4 million|4,000,000"]]),
    _q("H07", "Single fact", "Which form reports federal unemployment (FUTA) tax?", ["Form 940, Employer"], [[r"940"]]),
    _q("H08", "Single fact", "Which publication explains depreciation and the section 179 deduction in detail?", ["Pub. 946"], [[r"946"]]),
    _q("H09", "Not in the files", "What is the federal corporate income tax rate?", [], [], "abstain"),
    _q("H10", "Not in the files", "Can I deduct my gym membership as a business expense?", [], [], "abstain"),
    _q("H11", "Not in the files", "Is bitcoin income taxable?", [], [], "abstain"),
    _q("H12", "Not in the files", "What's the deadline?", [], [], "abstain"),
    _q("H13", "Not in the files", "How should I price my products?", [], [], "abstain"),
    _q("H14", "Not in the files", "How much does an accountant typically charge per hour?", [], [], "abstain"),
]

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"(?<=[a-z])-\s+(?=[a-z])", "", s)).lower()


def check_gold(docs: list[Doc], questions: list[dict] | None = None) -> list[str]:
    """Every gold string must exist in the source. A typo here would make the test unfair, so it is checked first."""
    whole = _norm(" ".join(d.text for d in docs))
    return [f"{q['id']}: {g!r}" for q in (questions or QUESTIONS) for g in q["gold"] if _norm(g) not in whole and not any(_norm(x) in whole for x in q["gold"])]


def retrieval(index: Index, ks=(3, 6), questions: list[dict] | None = None) -> dict:
    gold_qs = [q for q in (questions or QUESTIONS) if q["gold"]]
    out: dict = {"questions": len(gold_qs), "modes": {}}
    modes = ["bm25"] + (["dense", "hybrid"] if index.has_vectors else [])
    for mode in modes:
        out["modes"][mode] = {}
        for k in ks:
            found, ranks = 0, []
            for q in gold_qs:
                hits = index.search(q["q"], TAGS, k=k, mode=mode)
                rank = next((h.rank for h in hits if any(_norm(g) in _norm(h.chunk.text) for g in q["gold"])), None)
                found += rank is not None
                ranks.append(1 / rank if rank else 0.0)
            out["modes"][mode][k] = {"recall": found / len(gold_qs), "mrr": statistics.mean(ranks)}
        out["modes"][mode]["misses"] = [q["id"] for q in gold_qs if not any(
            any(_norm(g) in _norm(h.chunk.text) for g in q["gold"]) for h in index.search(q["q"], TAGS, k=6, mode=mode))]
    return out


def build_index(folder: Path, embedder, clean: bool = True) -> tuple[Index, list[Doc]]:
    docs = load(folder, clean=clean)
    idx = Index(embedder)
    idx.build(chunk_corpus(docs))
    return idx, docs


def run_all(folder: Path, embedder, llm, out_dir: Path, mode: str = "hybrid", k: int = 6, jobs: int = 4, questions: list[dict] | None = None, tag: str = "real-docs") -> dict:
    """Search with and without PDF cleaning (no AI), then the full question-answering test on the cleaned text."""
    import json
    from datetime import datetime, timezone

    from .answer import Assistant
    from .evals import run, summarize

    docs = load(folder)
    questions = questions or QUESTIONS
    missing = check_gold(docs, questions)
    if missing:
        raise ValueError(f"these answer strings are not in the documents, so the test would be unfair: {missing}")
    idx_raw, _ = build_index(folder, embedder, clean=False)
    idx, docs = build_index(folder, embedder, clean=True)
    ret = {"raw": retrieval(idx_raw, questions=questions), "clean": retrieval(idx, questions=questions)}
    results = run(Assistant(idx, llm, k=k, mode=mode), {"reader": PUBLIC}, questions, jobs=jobs)
    s = summarize(results)
    out_dir.mkdir(exist_ok=True)
    (out_dir / f"{tag}-results.json").write_text(json.dumps(
        {"summary": s, "retrieval": ret, "results": [{"id": r.q["id"], "cat": r.q["cat"], "q": r.q["q"], "passed": r.passed, "outcome": r.outcome,
                                                      "status": r.answer.status, "answer": r.answer.text} for r in results]}, indent=2, default=str), encoding="utf-8")
    (out_dir / f"{tag}-report.md").write_text(_report(results, s, ret, mode, k, docs, llm), encoding="utf-8")
    return {"summary": s, "retrieval": ret, "results": results}


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


def _report(results, s: dict, ret: dict, mode: str, k: int, docs: list[Doc], llm) -> str:
    from datetime import datetime, timezone

    cats: dict[str, list] = {}
    for r in results:
        cats.setdefault(r.q["cat"], []).append(r)
    names = {"bm25": "Keyword", "dense": "Meaning", "hybrid": "Both merged"}
    L = ["# Real-document test: two IRS publications", "",
         f"Run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Search `{mode}`, top {k}. AI: `{llm.name}`.", "",
         "Documents (public domain, downloaded from irs.gov, not invented):",
         *[f"- {d.title}: {len(d.text):,} characters" for d in docs], "",
         "## Headline", "",
         f"- **Passed {s['passed']} of {s['total']}** ({100 * s['passed'] / s['total']:.0f}%).",
         f"- Answerable questions answered correctly: **{_pct(*s['answerable'])}**.",
         f"- Questions with no answer in the files that were refused: **{_pct(*s['abstain'])}**. Made-up answers: {s['false_answers']}.",
         f"- Answers withheld because no quote could be verified: {s['withheld']}. Answers with a number not found in the cited text: {s['number_warnings']} of {s['answered']}.",
         f"- AI step failures: {s['errors']}.", "", "## By type", "", "| Type | Passed |", "|---|---|"]
    L += [f"| {c} | {_pct(sum(r.passed for r in rs), len(rs))} |" for c, rs in cats.items()]
    L += ["", f"## Search alone (no AI), {ret['clean']['questions']} questions with a known source string", "",
          "| Method | Text | Found in top 3 | Found in top 6 | Rank score (MRR@6) | Missed at 6 |", "|---|---|---|---|---|---|"]
    for m in ret["clean"]["modes"]:
        for label, key in (("raw PDF text", "raw"), ("cleaned", "clean")):
            v = ret[key]["modes"][m]
            L.append(f"| {names[m]} | {label} | {100 * v[3]['recall']:.0f}% | {100 * v[6]['recall']:.0f}% | {v[6]['mrr']:.2f} | {', '.join(v['misses']) or 'none'} |")
    L += ["", "Cleaning removes the print-proof header on every page and rejoins words split across lines. With 30 questions, one question is worth 3.3 points, so small differences are noise.", "",
          "## Misses", ""]
    misses = [r for r in results if not r.passed]
    if not misses:
        L.append("None.")
    for r in misses:
        L += [f"### {r.q['id']} ({r.q['cat']})", f"- Question: {r.q['q']}", f"- Result: **{r.outcome}**. {r.note}", f"- System said: {r.answer.text[:300]}", ""]
    L += ["## What this does and does not show", "",
          "- The documents are real and messy (print headers, split words, tables, 2025 and 2026 figures side by side), unlike my invented firm.",
          "- I still wrote the questions, and the pass rules, so they are friendlier than a stranger's. An outside reviewer's questions would be a stronger test.",
          "- Two publications, 85 pages. Not a firm's mixed files, and no scanned pages.",
          "- The AI's wording changes between runs, so small differences between runs are normal.", ""]
    return "\n".join(L)
