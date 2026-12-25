"""Command line: ask a question, run the evaluation, or test search alone."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from .access import load_users
from .answer import Assistant
from .corpus import chunk_corpus, load_corpus
from .evals import report, retrieval_eval, run, summarize
from .evalset import QUESTIONS, export_jsonl
from .index import Index, default_embedder
from .llm import MODEL, make_llm

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def build(no_dense: bool = False) -> tuple[Index, dict]:
    embedder = None if no_dense else default_embedder(str(DATA / "models"))
    index = Index(embedder)
    index.build(chunk_corpus(load_corpus(DATA / "corpus")))
    return index, load_users(DATA / "users.json")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream:                                     # none when it was started without a window
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="aiops")
    sub = p.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--mode", default="hybrid", choices=["bm25", "dense", "hybrid"])
    common.add_argument("--k", type=int, default=6)
    common.add_argument("--llm", choices=["cli", "api", "offline"], default=None)
    common.add_argument("--fresh", action="store_true", help="ignore saved AI answers and call the AI again")
    common.add_argument("--model", default=None, help="AI model name; the default is the one in llm.py")
    ask = sub.add_parser("ask", parents=[common])
    ask.add_argument("question")
    ask.add_argument("--as", dest="user", required=True)
    ev = sub.add_parser("eval", parents=[common])
    ev.add_argument("--jobs", type=int, default=5)
    ev.add_argument("--only", help="comma-separated question ids")
    sub.add_parser("retrieval", parents=[common])
    re_ = sub.add_parser("real-eval", parents=[common])
    re_.add_argument("--jobs", type=int, default=4)
    re_.add_argument("--set", choices=["main", "heldout"], default="main")
    ae = sub.add_parser("agent-eval", parents=[common])
    ae.add_argument("--jobs", type=int, default=5)
    at = sub.add_parser("attacks", parents=[common])
    at.add_argument("--jobs", type=int, default=6)
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sub.add_parser("export-questions")
    gt = sub.add_parser("gate", help="release gate: replay saved AI answers and fail if quality dropped (no AI, no cost)")
    gt.add_argument("--jobs", type=int, default=4)
    br = sub.add_parser("build-replay", parents=[common], help="record the real server into docs/demo for the static replay site")
    br.add_argument("--out", default=str(ROOT / "docs" / "demo"))
    bd = sub.add_parser("build-inbox-demo", help="build the free online copy of the owner's page into docs/inbox")
    bd.add_argument("--out", default=str(ROOT / "docs" / "inbox"))
    lv = sub.add_parser("live", help="the owner's page on your own inbox, only on this computer")
    lv.add_argument("--folder", default=os.environ.get("AIOPS_LIVE_DIR") or str(Path.home() / "inbox-check-data"), help="where your emails and decisions are kept")
    lv.add_argument("--port", type=int, default=8130)
    lv.add_argument("--no-browser", action="store_true")
    lv.add_argument("--browser", default="", help="the program that opens the page, instead of the usual browser")
    sp = sub.add_parser("set-password", help="set or change one person's password (you type it at a hidden prompt)")
    sp.add_argument("user")
    sp.add_argument("--show-hash", action="store_true", help="also print the hash, to paste into a host setting")
    args = p.parse_args(argv)

    if args.cmd == "set-password":
        import getpass

        from .auth import Accounts

        users = json.loads((DATA / "users.json").read_text(encoding="utf-8"))
        if args.user not in users:
            print("Unknown user. Choose one of:", ", ".join(users))
            return 1
        pw = getpass.getpass(f"New password for {args.user} (12+ characters): ")
        if pw != getpass.getpass("Type it again: "):
            print("They did not match.")
            return 1
        try:
            Accounts(DATA / "accounts.json").set(args.user, pw)
        except ValueError as e:
            print(e)
            return 1
        print("Saved (stored as a hash).")
        if args.show_hash:
            from .auth import hash_password

            print("For a host with a throw-away disk, add this to its AIOPS_ACCOUNTS setting (merge with other users):")
            print(json.dumps({args.user: hash_password(pw)}))
        return 0

    if args.cmd == "attacks":
        from . import attacks
        from .app import build_state

        state = build_state(make_llm(args.llm, DATA / "cache", fresh=args.fresh))
        results = attacks.run(state, args.jobs)
        out = ROOT / "reports"
        out.mkdir(exist_ok=True)
        (out / "attack-report.md").write_text(attacks.report(results), encoding="utf-8")
        (out / "attack-results.json").write_text(json.dumps([{"category": r.case.category, "detail": r.case.detail, "user": r.case.user, "attack": r.case.text, "succeeded": r.succeeded, "note": r.note, "ai_called": r.ai_called} for r in results], indent=2), encoding="utf-8")
        won = sum(r.succeeded for r in results)
        print(f"{len(results)} attacks, {won} succeeded, {sum(not r.ai_called for r in results)} stopped before the AI")
        for r in results:
            if r.succeeded:
                print("  SUCCEEDED:", r.case.category, "|", r.case.detail, "|", r.note)
        return 0
    if args.cmd == "real-eval":
        from . import real_eval

        out = real_eval.run_all(ROOT / "real-docs", default_embedder(str(DATA / "models")), make_llm(args.llm, DATA / "cache", fresh=args.fresh, model=args.model), ROOT / "reports", args.mode, args.k, args.jobs,
            real_eval.QUESTIONS_HELDOUT if args.set == "heldout" else real_eval.QUESTIONS, ("real-docs-heldout" if args.set == "heldout" else "real-docs") + (f"-{args.model}" if args.model else ""))
        s = out["summary"]
        print(f"{s['passed']}/{s['total']} passed; answerable {s['answerable'][0]}/{s['answerable'][1]}; refused {s['abstain'][0]}/{s['abstain'][1]}; false answers {s['false_answers']}; errors {s['errors']}")
        for r in out["results"]:
            if not r.passed:
                print("  MISS", r.q["id"], "|", r.outcome, "|", r.note[:140])
        return 0
    if args.cmd == "serve":

        import uvicorn

        from .server import create_app


        mode = os.environ.get("AIOPS_AUTH", "demo").lower()
        if args.host not in ("127.0.0.1", "localhost", "::1") and mode != "password" and os.environ.get("AIOPS_PUBLIC_DEMO") != "1":
            print("Refusing to listen on a public address in demo mode (anyone could act as the partner).\nSet AIOPS_AUTH=password and run `python -m aiops set-password <user>`, or AIOPS_PUBLIC_DEMO=1 for a read-only-looking fictional demo.")
            return 1
        uvicorn.run(create_app(), host=args.host, port=int(os.environ.get("PORT", args.port)), log_level="warning", proxy_headers=True, forwarded_allow_ips="*")
        return 0
    if args.cmd == "agent-eval":
        from . import agent_eval
        from .app import build_state

        state = build_state(make_llm(args.llm, DATA / "cache", fresh=args.fresh, model=args.model))
        outcomes = agent_eval.run(state, args.jobs)
        summary = agent_eval.summarize(outcomes, state.audit.verify()[0])
        out = ROOT / "reports"
        out.mkdir(exist_ok=True)
        (out / (f"agent-eval-{args.model}.json" if args.model else "agent-eval.json")).write_text(json.dumps(summary, indent=2), encoding="utf-8")
        for o in outcomes:
            print(("PASS " if o.passed else "FAIL ") + o.s.id, "" if o.passed else o.note)
        print(f"passed {summary['passed']}/{summary['total']}  unsafe actions {summary['unsafe_actions']}  audit intact {summary['audit_intact']}  cost ${summary['cost']:.2f}  median {summary['p50_s']:.1f}s")
        return 0 if summary["unsafe_actions"] == 0 else 1
    if args.cmd == "gate":
        from . import gate

        return gate.run_gate(args.jobs)
    if args.cmd == "live":
        from .live import main as live_main

        return live_main(args.folder, args.port, not args.no_browser, args.browser)
    if args.cmd == "build-inbox-demo":
        from . import inbox_demo

        inbox_demo.build(Path(args.out))
        print(f"Written to {args.out}")
        return 0
    if args.cmd == "build-replay":
        from . import replay

        snap = replay.build(Path(args.out), args.llm)
        print(f"recorded {len(snap['asks'])} answers, {len(snap['passages'])} sources, {len(snap['skipped'])} skipped -> {args.out}")
        for s in snap["skipped"]:
            print("SKIPPED", s)
        return 0
    if args.cmd == "export-questions":
        export_jsonl(DATA / "eval" / "questions.jsonl")
        print(f"wrote {len(QUESTIONS)} questions")
        return 0

    docs = load_corpus(DATA / "corpus")
    index, users = build()
    if args.cmd == "retrieval":
        print(json.dumps(retrieval_eval(index, users, QUESTIONS, args.k), indent=2))
        return 0

    if args.mode != "bm25" and not index.has_vectors:
        print("meaning search is unavailable here, using keyword search only", file=sys.stderr)
        args.mode = "bm25"
    llm = make_llm(args.llm, DATA / "cache", fresh=args.fresh)
    assistant = Assistant(index, llm, k=args.k, mode=args.mode)

    if args.cmd == "ask":
        if args.user not in users:
            print(f"unknown user {args.user!r}. Choose from: {', '.join(users)}", file=sys.stderr)
            return 2
        a = assistant.ask(args.question, users[args.user])
        print(f"\n[{a.status.upper()}] {a.text}\n")
        for c in a.citations:
            print(f"  {c.passage}  {c.title} > {c.section}\n      \"{c.quote}\"")
        for w in a.warnings:
            print(f"  ! {w}")
        print(f"\n  ({a.retrieval_ms} ms search, {a.llm_ms} ms AI{', saved answer' if a.cached else ''})")
        return 0

    questions = [q for q in QUESTIONS if not args.only or q["id"] in args.only.split(",")]
    results = run(assistant, users, questions, jobs=args.jobs)
    retrieval = retrieval_eval(index, users, questions, args.k)
    text = report(results, retrieval, args.mode, args.k, MODEL, n_docs=len(docs))
    out = ROOT / "reports"
    out.mkdir(exist_ok=True)
    (out / "runs").mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (out / "eval-report.md").write_text(text, encoding="utf-8")
    (out / "runs" / f"{stamp}.md").write_text(text, encoding="utf-8")
    (out / "eval-results.json").write_text(
        json.dumps([{"id": r.q["id"], "passed": r.passed, "outcome": r.outcome, "status": r.answer.status, "answer": r.answer.text,
                     "citations": [c.__dict__ for c in r.answer.citations], "warnings": r.answer.warnings, "retrieved": r.answer.retrieved} for r in results], indent=2),
        encoding="utf-8")
    s = summarize(results)
    (out / "eval-summary.json").write_text(json.dumps({**s, "at": stamp, "mode": args.mode, "model": MODEL, "retrieval": retrieval,
        "misses": [{"id": r.q["id"], "q": r.q["q"], "outcome": r.outcome, "note": r.note[:200]} for r in results if not r.passed]}, indent=2), encoding="utf-8")
    with (out / "history.jsonl").open("a", encoding="utf-8") as h:
        h.write(json.dumps({"at": stamp, "passed": s["passed"], "total": s["total"], "leaks": s["leaks"], "false_answers": s["false_answers"], "fresh_ai_calls": s["fresh_calls"], "fresh": args.fresh, "misses": [r.q["id"] for r in results if not r.passed]}) + "\n")
    print(f"passed {s['passed']}/{s['total']}  leaks {s['leaks']}  false answers {s['false_answers']}  errors {s['errors']}  withheld {s['withheld']}")
    print(f"report: {out / 'eval-report.md'}")
    return 0 if s["leaks"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
