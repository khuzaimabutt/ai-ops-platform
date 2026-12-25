"""Builds the free online copy of the owner's page: the same page, with no server behind it.

It starts the real app, looks at every email, bill and decision, and saves what the server answered. In the browser,
`web/inbox-demo/server.js` plays those answers back and only keeps track of what was decided. Phones cannot ring from it.
`tests/test_inbox_demo.py` runs the copy next to the real server and fails when they answer differently.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from . import billread
from .app import ROOT, build_state
from .report import PRICE_JUMP
from .server import create_app

GRACE = {"X-Demo-User": "grace"}
COPIED = ["report.css", "report.js", "film.js", "fonts/geist-latin.woff2", "fonts/OFL.txt", "media/alder-computer.mp4", "media/alder-phone.mp4", "media/copper-computer.mp4", "media/copper-phone.mp4"]
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; media-src 'self'; base-uri 'none'; form-action 'none'"
SITE = "https://khuzaimabutt.github.io/ai-ops-platform/inbox/"
HEAD = f"""  <meta http-equiv="Content-Security-Policy" content="{CSP}">
  <meta name="description" content="A demo that checks bills and emails with fixed rules and shows the line that needs you. Invented data.">
  <meta property="og:type" content="website">
  <meta property="og:title" content="This bill has a new bank account">
  <meta property="og:description" content="A demo that checks bills and emails with fixed rules and shows the line that needs you. Invented data.">
  <meta property="og:url" content="{SITE}">
  <meta property="og:image" content="{SITE}preview.jpg">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
"""


class Real:
    """The real app in this process, with the invented data and no AI."""

    def __init__(self) -> None:
        from .llm import make_llm

        self.dir = Path(tempfile.mkdtemp())
        app = create_app(build_state(make_llm("offline", ROOT / "data" / "cache"), dense=False), allowed_hosts={"testserver"}, auth_mode="demo", data_dir=self.dir)
        self.client = TestClient(app)

    def __call__(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        r = self.client.post(path, json=body, headers=GRACE) if body is not None else self.client.get(path, headers=GRACE)
        return r.status_code, r.json()

    def ok(self, path: str, body: dict | None = None) -> dict:
        code, data = self(path, body)
        if code != 200:
            raise RuntimeError(f"{path}: {code} {data}")
        return data


def record() -> dict:
    real, out = Real(), {"views": [], "emails": {}, "bills": {}, "decisions": {}}
    for arrived in (False, True):
        if arrived:
            out["ringing"] = real.ok("/api/demo/arrive", {})["ringing"]
            out["ringing"].pop("at")
        view = real.ok("/api/report")
        out["views"].append(view)
        for i in view["items"]:
            for m in i["emails"]:
                out["emails"][m["id"]] = real.ok("/api/report/email/" + m["id"])
            for b in i["compare"] or []:
                out["bills"][b] = real.ok("/api/report/bill/" + b)
    for i in out["views"][1]["items"]:
        saved = out["decisions"][i["key"]] = {}
        for action, note in (("approve", ""), ("dismiss", "x" * 9), ("snooze", "")):
            code, answer = real("/api/report/act", {"key": i["key"], "action": action, "note": note})
            saved[action] = {"code": code, "answer": answer}
            if code == 200:
                done = next((d for d in real.ok("/api/report")["done"] if d["key"] == i["key"]), None)
                if done:
                    saved[action]["done"] = {k: v for k, v in done.items() if k not in ("at", "note")}
                saved[action]["bills"] = {b: now for b in i["compare"] or [] if (now := real.ok("/api/report/bill/" + b)) != out["bills"][b]}
                saved[action]["undo"] = real.ok("/api/report/act", {"key": i["key"], "action": "undo"})
    out["phones"] = real.ok("/api/alerts")["phones"]
    return out


TRY = ["read.js", "try.js", "try.css"]                 # the page where a visitor checks their own bill


def patterns() -> dict:
    """The patterns of the bill reader, so the browser uses exactly the ones the app uses."""
    js = lambda p: [p.pattern.replace("(?P<", "(?<"), "".join(f for f, on in (("i", re.I), ("s", re.S), ("m", re.M)) if p.flags & on)]
    names = {"MONEY": billread.MONEY, "BILL": billread.BILL, "PAID": billread.PAID, "NOT_BILL": billread.NOT_BILL, "CHANGED": billread.CHANGED, "SUB": billread._SUB, "DUE": billread._DUE, "BY": billread._BY, "NET": billread._NET, "NOW": billread._NOW,
             "ISSUED": billread._ISSUED, "IBAN": billread._IBAN, "ENDING": billread._ENDING, "ACCOUNT": billread._ACCOUNT, "BANK": billread._BANK, "THEIRS": billread._THEIRS, "PAY_TO": billread._PAY_TO}
    return {"one": {k: js(p) for k, p in names.items()}, "totals": [js(p) for p in billread._TOTALS], "numbers": [js(p) for p in billread._NUMBER], "months": list(billread.MONTHS.items()), "signs": billread.SIGNS, "unnamed": billread.UNNAMED, "price_jump": PRICE_JUMP}


def build(out: Path) -> None:
    static = out / "static"
    for name in COPIED:
        (static / name).parent.mkdir(parents=True, exist_ok=True)
        if name.endswith((".css", ".js", ".txt")):
            (static / name).write_text((ROOT / "web" / name).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        else:
            shutil.copyfile(ROOT / "web" / name, static / name)
    (static / "server.js").write_text((ROOT / "web" / "inbox-demo" / "server.js").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (static / "data.js").write_text("// Recorded from the real app by `python -m aiops build-inbox-demo`. Invented data.\nconst RECORDED = " + json.dumps(record(), ensure_ascii=False, indent=1) + ";\n", encoding="utf-8", newline="\n")
    for name in TRY:
        (static / name).write_text((ROOT / "web" / "inbox-demo" / name).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (static / "patterns.js").write_text("// Written by `python -m aiops build-inbox-demo` from aiops/billread.py.\nconst PATTERNS = " + json.dumps(patterns(), ensure_ascii=False, indent=1) + ";\n", encoding="utf-8", newline="\n")
    own = (ROOT / "web" / "inbox-demo" / "try.html").read_text(encoding="utf-8")
    if own.count('  <link rel="icon"') != 1:
        raise RuntimeError("web/inbox-demo/try.html changed: update aiops/inbox_demo.py")
    policy = f'  <meta http-equiv="Content-Security-Policy" content="{CSP}">\n  <meta name="description" content="Paste a bill and see if the bank account, the sender or the price changed. It runs in your browser and sends nothing.">\n'
    (out / "try.html").write_text(own.replace('  <link rel="icon"', policy + '  <link rel="icon"'), encoding="utf-8", newline="\n")
    shutil.copyfile(ROOT / "web" / "inbox-demo" / "preview.jpg", out / "preview.jpg")
    page = (ROOT / "web" / "report.html").read_text(encoding="utf-8")
    first = '  <script src="static/film.js"></script>\n'
    if page.count(first) != 1 or page.count('  <link rel="icon"') != 1 or '"/' in page:
        raise RuntimeError("web/report.html changed: update aiops/inbox_demo.py")
    page = page.replace(first, '  <script src="static/data.js"></script>\n  <script src="static/server.js"></script>\n' + first).replace('  <link rel="icon"', HEAD + '  <link rel="icon"')
    (out / "index.html").write_text(page, encoding="utf-8", newline="\n")
