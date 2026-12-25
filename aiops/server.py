"""The website's server.

Sign-in has two modes (AIOPS_AUTH): "demo" lets you switch between fictional users (local use only), "password" needs a real
sign-in with a signed session cookie. Every permission check happens here on the server in both modes.
"""
from __future__ import annotations

import contextvars
import json
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .access import User, allowed
from .agent import AgentError
from .alerts import Alerts, Ntfy
from .answer import Answer
from .app import ROOT, State, build_state
from .auth import COOKIE, SESSION_SECONDS, Accounts, LoginThrottle, Sessions, load_secret
from .ledger import LedgerError
from .policy import ROLE_RANK
from .report import Report, ReportError

WEB = ROOT / "web"
REPORTS = ROOT / "reports"
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
AI_CALLS_PER_MINUTE = 20
ALERT_CHECK_SECONDS = 5


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _hidden_label(tags: tuple[str, ...]) -> str:
    if any(t.startswith("internal:") for t in tags):
        return "internal staff notes"
    if any(t.startswith("client:") for t in tags):
        return "client files"
    if "partner" in tags:
        return "partner-only documents"
    return "firm documents"


def answer_view(a: Answer, user: User) -> dict:
    return {"status": a.status, "text": a.text, "warnings": a.warnings, "retrieval_ms": a.retrieval_ms, "llm_ms": a.llm_ms, "cost": a.cost_usd, "cached": a.cached,
            "citations": [{"passage": c.passage, "chunk_id": c.chunk_id, "title": c.title, "section": c.section, "doc_status": c.doc_status, "quote": c.quote} for c in a.citations],
            "can_request_export": a.status == "needs_approval" and ROLE_RANK.get(user.role, 0) >= ROLE_RANK["staff"]}


async def body(request: Request) -> dict:
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid JSON.") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "Expected a JSON object.")
    return data


def field(data: dict, name: str, required: bool = True) -> str:
    value = data.get(name)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise HTTPException(400, f"{name!r} must be text.")
    return value.strip()


def run(fn, *args):
    try:
        return fn(*args)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except (AgentError, ReportError, LedgerError) as e:
        raise HTTPException(400, str(e)) from None
    except KeyError:
        raise HTTPException(404, "Not found.") from None


def report_routes(app: FastAPI, report: Report, alerts: Alerts, current_user) -> None:
    """The owner's page. The demo and the version for a real inbox share these."""
    @app.get("/api/report")
    def report_view(x_demo_user: str | None = Header(None)):
        return run(report.view, current_user(x_demo_user))

    @app.get("/api/report/morning")
    def report_morning(x_demo_user: str | None = Header(None)):
        return run(report.morning_email, current_user(x_demo_user))

    @app.get("/api/report/email/{mid}")
    def report_email(mid: str, x_demo_user: str | None = Header(None)):
        return run(report.email, current_user(x_demo_user), mid)

    @app.get("/api/report/bill/{bid:path}")
    def report_bill(bid: str, x_demo_user: str | None = Header(None)):
        return run(report.bill, current_user(x_demo_user), bid)

    @app.post("/api/report/act")
    async def report_act(request: Request, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        data = await body(request)
        return run(report.act, u, field(data, "key"), field(data, "action"), field(data, "note", required=False), field(data, "reply", required=False))

    @app.get("/api/alerts")
    def alerts_view(x_demo_user: str | None = Header(None)):
        return run(alerts.view, current_user(x_demo_user))

    @app.post("/api/alerts/answer")
    async def alerts_answer(request: Request, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        return await run_in_threadpool(run, alerts.answer, u, field(await body(request), "answer"))

    @app.post("/api/alerts/phone")
    async def alerts_phone(request: Request, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        data = await body(request)
        return await run_in_threadpool(run, alerts.set_phone, u, field(data, "action"), field(data, "who"))

    @app.get("/report")
    def report_page():
        return FileResponse(WEB / "report.html")


def create_app(state: State | None = None, allowed_hosts: set[str] | None = None, auth_mode: str | None = None, data_dir: Path | None = None) -> FastAPI:
    st = state or build_state()
    mode = (auth_mode or os.environ.get("AIOPS_AUTH", "demo")).lower()
    if mode not in ("demo", "password"):
        raise RuntimeError("AIOPS_AUTH must be demo or password.")
    ddir = data_dir or ROOT / "data"
    accounts, throttle_login = Accounts(ddir / "accounts.json"), LoginThrottle()
    sessions = Sessions(load_secret(ddir)) if mode == "password" else None
    secure_cookie = os.environ.get("AIOPS_INSECURE_COOKIE") != "1"  # HTTPS-only cookies unless testing on http://localhost
    cur_uid: contextvars.ContextVar[str | None] = contextvars.ContextVar("cur_uid", default=None)
    hosts = allowed_hosts or set(filter(None, os.environ.get("AIOPS_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")))
    recent: dict[str, deque] = defaultdict(deque)
    report = Report(st.db, st.audit, st.docs, ROOT / "data" / "inbox" / "december-2026.json", hold=mode == "demo")
    alerts = Alerts(report, st.audit, lambda who: Ntfy(ddir / f"ntfy-{who}.txt", os.environ.get("AIOPS_NTFY_SERVER") or "https://ntfy.sh", os.environ.get("AIOPS_PAGE_URL", "")))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        """Checks for alerts in the background while the site is running, so a phone can ring with the page closed."""
        stop = threading.Event()

        def watch() -> None:
            while not stop.wait(ALERT_CHECK_SECONDS):
                try:
                    alerts.check()
                except Exception as e:  # one bad check must not end all later alerts
                    print(f"Alert check failed: {type(e).__name__}: {e}", flush=True)

        threading.Thread(target=watch, name="alerts", daemon=True).start()
        yield
        stop.set()

    app = FastAPI(title="AI operations platform", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.alerts = alerts

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = (request.headers.get("host") or "").split(":")[0]
        if host not in hosts and not any(h.startswith(".") and host.endswith(h) for h in hosts):  # an entry like ".hf.space" allows any subdomain
            return JSONResponse({"error": "Unknown host"}, status_code=403)
        if request.method == "POST" and not (request.headers.get("content-type") or "").startswith("application/json"):
            return JSONResponse({"error": "JSON only"}, status_code=415)
        cur_uid.set(sessions.read(request.cookies.get(COOKIE)) if sessions else None)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def current_user(x_demo_user: str | None) -> User:
        uid = cur_uid.get() if mode == "password" else x_demo_user
        user = st.users.get(uid or "")
        if not user:
            raise HTTPException(401, "Please sign in." if mode == "password" else "Choose a demo user first.")
        return user

    def staff_only(user: User) -> None:
        if ROLE_RANK.get(user.role, 0) < ROLE_RANK["staff"]:
            raise HTTPException(403, "This page is for staff.")

    def throttle(user: User) -> None:
        q, now = recent[user.id], time.time()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= AI_CALLS_PER_MINUTE:
            raise HTTPException(429, "Too many requests. Please wait a minute.")
        q.append(now)

    # ---------- people ----------
    @app.get("/api/mode")
    def get_mode():
        return {"mode": mode}

    @app.post("/api/login")
    async def login(request: Request):
        if mode != "password":
            raise HTTPException(404, "Not found.")
        data = await body(request)
        uid, pw = field(data, "user"), field(data, "password")
        addr = request.client.host if request.client else "?"
        if throttle_login.blocked("u:" + uid, "ip:" + addr):
            raise HTTPException(429, "Too many failed attempts. Wait 15 minutes.")
        if uid not in st.users or not accounts.verify(uid, pw):
            throttle_login.fail("u:" + uid, "ip:" + addr)
            st.audit.log("unknown", "login_failed", "", {"tried": uid[:40]})
            raise HTTPException(401, "Wrong name or password.")
        throttle_login.clear("u:" + uid)
        st.audit.log(uid, "login", "", {})
        resp = JSONResponse({"ok": True})
        resp.set_cookie(COOKIE, sessions.issue(uid), max_age=SESSION_SECONDS, httponly=True, samesite="strict", secure=secure_cookie, path="/")
        return resp

    @app.post("/api/logout")
    async def logout(request: Request):
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE, path="/")
        return resp

    @app.get("/api/users")
    def users():
        if mode == "password":
            raise HTTPException(404, "Not found.")
        return [{"id": u.id, "name": u.name, "title": u.title, "role": u.role} for u in st.users.values()]

    @app.get("/api/me")
    def me(x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        hidden: dict[str, int] = defaultdict(int)
        visible = 0
        for d in st.docs:
            if allowed(u.tags, d.access):
                visible += 1
            else:
                hidden[_hidden_label(d.access)] += 1
        return {"id": u.id, "name": u.name, "title": u.title, "role": u.role, "is_staff": ROLE_RANK.get(u.role, 0) >= ROLE_RANK["staff"],
                "docs_total": len(st.docs), "docs_visible": visible, "docs_hidden": dict(hidden)}

    # ---------- asking ----------
    @app.post("/api/ask")
    async def ask(request: Request, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        question = field(await body(request), "question")
        if not question or len(question) > 1000:
            raise HTTPException(400, "Type a question of up to 1000 characters.")
        throttle(u)
        a = st.assistant.ask(question, u)
        st.agent.log_call("ask", u.id, a.llm_ms, a.cost_usd, a.cached)
        st.audit.log(u.id, "question_asked", "", {"question": question[:300], "status": a.status, "cited": [c.chunk_id for c in a.citations]})
        return answer_view(a, u)

    @app.get("/api/passage/{chunk_id}")
    def passage(chunk_id: str, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        ch = st.index._chunks.get(chunk_id)
        if not ch or not allowed(u.tags, ch.access):  # same answer whether it is missing or private
            raise HTTPException(404, "Not found.")
        return {"id": ch.id, "title": ch.title, "section": ch.section, "status": ch.status, "text": ch.text, "visible_to": [_hidden_label(ch.access)] if False else list(ch.access)}

    # ---------- doing ----------
    @app.post("/api/tasks")
    async def create_task(request: Request, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        text = field(await body(request), "text")
        throttle(u)
        return run(st.agent.propose, u, text)

    @app.post("/api/export-request")
    async def export_request(request: Request, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        scope = field(await body(request), "scope")
        if not scope:
            raise HTTPException(400, "Describe what to export.")
        return run(st.agent.request_export, u, scope)

    @app.get("/api/tasks")
    def tasks(x_demo_user: str | None = Header(None)):
        return st.agent.tasks_for(current_user(x_demo_user))

    @app.get("/api/approvals")
    def approvals(x_demo_user: str | None = Header(None)):
        return st.agent.approvals_for(current_user(x_demo_user))

    @app.post("/api/steps/{step_id}/decision")
    async def decide(step_id: str, request: Request, x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        data = await body(request)
        return run(st.agent.decide, u, step_id, field(data, "decision"), field(data, "note", required=False))

    # ---------- the owner's report ----------
    report_routes(app, report, alerts, current_user)

    @app.post("/api/demo/arrive")
    async def demo_arrive(request: Request, x_demo_user: str | None = Header(None)):
        return await run_in_threadpool(run, alerts.arrive, current_user(x_demo_user))

    # ---------- looking ----------
    @app.get("/api/ledger")
    def ledger(x_demo_user: str | None = Header(None)):
        u = current_user(x_demo_user)
        staff_only(u)
        return [{**c, **st.ledger.rows(c["id"])} for c in st.ledger.customers(u.tags)]

    @app.get("/api/audit")
    def audit(x_demo_user: str | None = Header(None)):
        staff_only(current_user(x_demo_user))
        ok, bad, n = st.audit.verify()
        return {"intact": ok, "first_bad": bad, "checked": n, "entries": st.audit.entries(150)}

    @app.get("/api/results")
    def results(x_demo_user: str | None = Header(None)):
        current_user(x_demo_user)
        calls = st.db.all("SELECT kind, COUNT(*) n, AVG(ms) ms, SUM(cost) cost FROM calls WHERE cached=0 GROUP BY kind")
        return {"part1": _read_json(REPORTS / "eval-summary.json"), "part1_results": _read_json(REPORTS / "eval-results.json"), "part1_history": [json.loads(x) for x in (REPORTS / "history.jsonl").read_text(encoding="utf-8").splitlines()[-8:]] if (REPORTS / "history.jsonl").exists() else [],
                "part2": _read_json(REPORTS / "agent-eval.json"), "live": calls, "tests": _read_json(REPORTS / "tests.json")}

    @app.post("/api/demo/reset")
    async def reset(request: Request, x_demo_user: str | None = Header(None)):
        staff_only(current_user(x_demo_user))
        if mode == "password":
            raise HTTPException(403, "Reset is only available in demo mode.")
        st.agent.reset()
        report.reset()
        await run_in_threadpool(alerts.reset)
        return {"ok": True}

    @app.get("/api/health")
    def health():
        return {"ok": True, "search": "hybrid" if st.index.has_vectors else "keyword", "llm": st.llm.name}

    @app.get("/")
    def index_page():
        return FileResponse(WEB / "index.html")

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app
