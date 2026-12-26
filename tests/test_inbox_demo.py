"""The free online copy has no server. It must still answer exactly like the real one, and it must not be out of date."""
import json
import random
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from aiops import billread, sample_mail
from aiops.inbox_demo import COPIED, TRY, Real, build
from aiops.mailbox import parse

from test_billread import BILLS, SENT

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "docs" / "inbox"
KEYS = ["bank-changed:AC-612", "double-bill:CL-884", "double-invoice:INV-2039", "unconfirmed:RFC-88213", "reply:ibarra-dec", "double-bill:PT-375", "price-up:BP-2212", "reply:priya-dec"]
RUN = """
const vm = require("vm"), fs = require("fs"), [data, server, steps] = process.argv.slice(1).map((f) => fs.readFileSync(f, "utf8"));
vm.runInThisContext(data + server + "\\n;globalThis.ask = offlineApi;");
(async () => { const out = []; for (const [path, body] of JSON.parse(steps)) { try { out.push([200, await ask(path, body || undefined)]); } catch (e) { out.push([e.status || 0, { detail: e.message }]); } } console.log(JSON.stringify(out)); })();
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("inbox")
    build(out)
    return out


def test_the_online_copy_is_up_to_date(built):
    """If this fails: python -m aiops build-inbox-demo"""
    files = {p.relative_to(built).as_posix() for p in built.rglob("*") if p.is_file()}
    assert files == {p.relative_to(SITE).as_posix() for p in SITE.rglob("*") if p.is_file()} and len(files) == len(COPIED) + len(TRY) + 12
    for name in files:
        a, b = built / name, SITE / name
        same = a.read_bytes() == b.read_bytes() if name.endswith((".mp4", ".jpg", ".webp", ".png", ".woff2")) else a.read_text(encoding="utf-8") == b.read_text(encoding="utf-8")
        assert same, f"{name} is out of date"


def test_nothing_private_or_from_this_computer_is_in_it():
    text = "".join(p.read_text(encoding="utf-8") for p in SITE.rglob("*") if p.suffix in (".html", ".js", ".css"))
    for bad in ("Users\\", "D:\\", "D:/", "alerts-", "sk-ant", "gmail", "testserver"):
        assert bad not in text


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node to run the page's code")
def test_the_scripts_of_the_online_copy_load_together(built):
    """Browsers refuse a script that declares a name another script on the page already has."""
    names = re.findall(r'<script src="static/([^"]+)"', (built / "index.html").read_text(encoding="utf-8"))
    assert names[:3] == ["first.js", "data.js", "server.js"] and "report.js" in names
    joined = "\n".join((built / "static" / n).read_text(encoding="utf-8") for n in names)
    run = subprocess.run(["node", "--check", "-"], input=joined, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr[-400:]


def test_the_first_moment_online_is_not_empty(built):
    """The bar and the film's first picture are there before any data, and every film has a light file and a first picture."""
    page, css = (built / "index.html").read_text(encoding="utf-8"), (built / "static" / "report.css").read_text(encoding="utf-8")
    assert '<div class="demo" id="demo">' in page and page.index("static/first.js") < page.index("static/report.css") < page.index("static/data.js")
    assert '<a class="own" href="try.html">' in page and 'href="index.html"' in (built / "try.html").read_text(encoding="utf-8")      # each page leads to the other
    for size in ("phone", "computer"):
        assert f'href="static/media/alder-{size}.webp" as="image"' in page and f"url(media/alder-{size}.webp)" in css
        for clip in ("alder", "copper"):
            full, light, picture = ((built / "static" / "media" / f"{clip}-{size}{kind}").stat().st_size for kind in (".mp4", ".av1.mp4", ".webp"))
            assert light < 0.6 * full and picture < 25_000


def test_a_shared_link_shows_a_picture(built):
    for name, picture in (("index.html", "preview.jpg"), ("try.html", "preview-try.jpg")):
        page = (built / name).read_text(encoding="utf-8")
        assert f'<meta property="og:image" content="https://khuzaimabutt.github.io/ai-ops-platform/inbox/{picture}">' in page and page.count("og:title") == 1
        assert (built / picture).read_bytes()[:2] == b"\xff\xd8" and (built / picture).stat().st_size < 300_000


def test_a_phone_can_keep_it_as_an_app(built):
    app = json.loads((built / "app.webmanifest").read_text(encoding="utf-8"))
    page = (built / "index.html").read_text(encoding="utf-8")
    assert '<link rel="manifest" href="app.webmanifest">' in page and "manifest-src 'self'" in page and app["display"] == "standalone" and app["start_url"] == app["scope"] == "./"
    for i in app["icons"]:
        raw = (built / i["src"]).read_bytes()
        assert raw[:8] == b"\x89PNG\r\n\x1a\n" and f"{int.from_bytes(raw[16:20])}x{int.from_bytes(raw[20:24])}" == i["sizes"]


def steps(seed: int) -> list:
    rnd, out = random.Random(seed), []
    look = [["/api/report", None], ["/api/report/morning", None]]
    for _ in range(45):
        kind = rnd.random()
        if kind < 0.05:
            out.append(["/api/demo/reset", {}])
        elif kind < 0.13:
            out.append(["/api/demo/arrive", {}])
        else:
            out.append(["/api/report/act", {"key": rnd.choice(KEYS), "action": rnd.choice(["approve", "approve", "dismiss", "snooze", "undo", "undo", "pay"]), "note": rnd.choice(["This one is right", "Not paid yet", ""])}])
        out += look + [["/api/report/bill/" + rnd.choice(["AC-598", "AC-612", "INV-2036", "INV-2039", "PT-371", "PT-375", "BP-2145", "BP-2212", "NOPE-1"]), None], ["/api/report/email/" + rnd.choice(["alder-dec", "alder-nov", "bo-email-payment-3"]), None], ["/api/alerts", None]]
    return out


def plain(path: str, answer: list) -> list:
    """Without clock times, which can never be equal."""
    code, data = answer
    if path == "/api/report":
        for d in data["done"]:
            d.pop("at")
    if path in ("/api/alerts", "/api/demo/arrive") and code == 200:
        ringing = data["ringing"] and {k: v for k, v in data["ringing"].items() if k != "at"}
        data = {"ringing": ringing, "can_arrive": data["can_arrive"], "phones": data["phones"]}
    return [code, data]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node to run the page's code")
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_online_copy_answers_like_the_real_server(built, tmp_path, seed):
    todo, real = steps(seed), Real()
    (tmp_path / "steps.json").write_text(json.dumps(todo), encoding="utf-8")
    run = subprocess.run(["node", "-e", RUN, str(built / "static" / "data.js"), str(built / "static" / "server.js"), str(tmp_path / "steps.json")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr
    copy = json.loads(run.stdout)
    for n, ((path, body), theirs) in enumerate(zip(todo, copy, strict=True)):
        mine = list(real(path, body))
        a, b = plain(path, theirs), plain(path, mine)
        differs = [k for k in b[1] if a[1].get(k) != b[1][k]] or a[0] != b[0] or a[1].keys() != b[1].keys()
        assert not differs, f"step {n}: {path} {body}: {differs}: {[(a[1].get(k), b[1][k]) for k in differs] if isinstance(differs, list) else (a, b)}"


# ---------- the page where a visitor checks their own bill ----------
READ = """
const vm = require("vm"), fs = require("fs"), [patterns, reader, steps] = process.argv.slice(1).map((f) => fs.readFileSync(f, "utf8"));
vm.runInThisContext(patterns + reader + "\\n;globalThis.r = billReader;");
console.log(JSON.stringify(JSON.parse(steps).map(([s, b, d]) => { const t = r.tidy(b); return [t, r.read(s, t, d), Boolean(r.changed(t))]; })));
"""


def letters() -> list:
    """The bills of the reader's own tests, the made-up inbox, and the same texts cut, mixed and changed at random."""
    base = [(s, b, SENT) for s, b, _ in BILLS.values()] + [(m["subject"], m["body"], date.fromisoformat(m["date"])) for m in (parse(raw) for raw in sample_mail.emails(date(2026, 12, 26)).values())]
    rnd, out, lines = random.Random(11), list(base), [x for _, b, _ in base for x in b.split("\n")]
    for _ in range(600):
        s, b, d = rnd.choice(base)
        part = b.split("\n")
        for _ in range(rnd.randint(1, 4)):
            at = rnd.randrange(len(part) + 1)
            part[at:at + rnd.randint(0, 2)] = rnd.sample(lines, rnd.randint(0, 2))
        text = "\n".join(part)
        if rnd.random() < .5:
            text = re.sub(r"\d", lambda m: m.group() if rnd.random() < .7 else str(rnd.randint(0, 9)), text)
        out.append((rnd.choice(base)[0] if rnd.random() < .3 else s, text, d))
    return out


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node to run the page's code")
def test_the_browser_reads_bills_exactly_like_the_app(built, tmp_path):
    asked = letters()
    (tmp_path / "steps.json").write_text(json.dumps([(s, b, d.isoformat()) for s, b, d in asked]), encoding="utf-8")
    run = subprocess.run(["node", "-e", READ, str(built / "static" / "patterns.js"), str(built / "static" / "read.js"), str(tmp_path / "steps.json")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr[-600:]
    bills = 0
    for (s, b, d), (text, got, changed) in zip(asked, json.loads(run.stdout), strict=True):
        body = billread.tidy(b)
        want = billread.read(s, body, d)
        assert text == body and got == json.loads(json.dumps(want)) and changed == bool(billread.CHANGED.search(body)), (s, body)
        bills += bool(want)
    assert bills > 300


def test_the_try_page_cannot_send_anything():
    page, code = (SITE / "try.html").read_text(encoding="utf-8"), "".join((SITE / "static" / n).read_text(encoding="utf-8") for n in ("read.js", "try.js"))
    assert "default-src 'none'" in page and "connect-src" not in page and "form-action 'none'" in page
    assert not re.search(r"fetch\(|XMLHttpRequest|sendBeacon|WebSocket|localStorage|sessionStorage|cookie|innerHTML", code)
