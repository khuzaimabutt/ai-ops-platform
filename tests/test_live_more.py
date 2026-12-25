"""The real inbox together with the bank's file, scanned bills, the mail files of Thunderbird, and starting with Windows."""
import json
import mailbox
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import timedelta
from pathlib import Path

import pytest

from aiops import live, ocr, sample_mail
from aiops.mailbox import Folder, Store, mbox_emails, parse
from aiops.db import DB
from aiops.sample_mail import message
from test_live import ALL, ME, TODAY, App, bill, save

SCANS = Path(__file__).with_name("scans")


@pytest.fixture(autouse=True)
def no_picture_reading(request, monkeypatch):
    if "scan" not in request.node.name:
        monkeypatch.setattr("aiops.mailbox.text_of", lambda data, name: "")


def bank(app, *rows):
    text = "Date,Description,Amount\n" + "".join(f"{TODAY - timedelta(days=ago)},{words},{amount}\n" for ago, words, amount in sorted(rows, reverse=True))
    r = app.web.post("/api/bank", json={"text": text})
    assert r.status_code == 200, r.text
    return app


def item(app, start):
    return next(i for i in app.web.get("/api/report").json()["items"] if i["key"].startswith(start))


def marsh(tmp_path, **more):
    return App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(90, "MC-1"), b=bill(60, "MC-2"), c=bill(30, "MC-3"), **more))


PAID = ((82, "MARSH CLEANING", "-390.00"), (52, "MARSH CLEANING", "-390.00"))
END = (0, "CORNER CAFE", "-6.40")


# ---------- the bank file ----------
def test_the_made_up_bank_file_adds_two_problems(tmp_path):
    app = App(tmp_path / "d")
    assert app.web.post("/api/inbox/sample", json={}).status_code == 200
    app.reader.check()
    more = {k.split(":")[0] for k in app.keys() - ALL}
    assert more == {"bank-note", "reply", "unread", "unpaid", "got-twice"} and len(app.keys()) == 9
    twice, unpaid = item(app, "got-twice"), item(app, "unpaid")
    assert (twice["who"], twice["amount"], twice["when"]) == ("Cobalt Yoga", "$1,200.00", {"number": 11, "text": "days ago"}) and (unpaid["who"], unpaid["amount"]) == ("Nadia Petrov", "$850.00")
    for i in (twice, unpaid):
        for m in i["mails"]:
            assert any(m["marks"][0] in p for p in m["paras"])


def test_a_bill_nobody_paid(tmp_path):
    app = bank(marsh(tmp_path), *PAID, END)
    assert app.keys() == {"unpaid:MC-3"}
    assert app.act("unpaid:MC-3", "approve").status_code == 200 and app.keys() == set()
    bank(app, (1, "MARSH CLEANING", "-390.00"))
    assert app.keys() == set(), "a bill marked as paid is not a bill on hold"


def test_a_bill_that_may_be_paid_is_left_alone(tmp_path):
    for n, extra in enumerate(([(20, "MARSH CLEANING", "-390.00")], [(20, "MARSH CLEANING", "-780.00")], [(20, "CARD 4411", "-390.00")])):
        assert bank(marsh(tmp_path / str(n)), *PAID, END, *extra).keys() == set(), extra
    assert bank(marsh(tmp_path / "4"), (82, "SOMEONE ELSE", "-20.00"), END).keys() == set(), "they pay this company from another account"
    assert bank(marsh(tmp_path / "5"), *PAID).keys() == set(), "the bank file ends before the bill was due"


@pytest.fixture(autouse=True)
def folders(tmp_path):
    for n in range(6):
        (tmp_path / str(n)).mkdir()


def test_money_that_left_for_a_bill_on_hold(tmp_path):
    app = marsh(tmp_path, d=bill(4, "MC-4", bank="ending 9999"))
    assert app.keys() == {"bank-changed:MC-4"} and app.act("bank-changed:MC-4", "approve").status_code == 200
    bank(app, *PAID, (22, "MARSH CLEANING", "-390.00"), END)
    assert app.keys() == set()
    bank(app, (1, "MARSH CLEANING", "-390.00"))
    assert app.keys() == {"held-paid:MC-4"} and item(app, "held")["when"] == {"number": 1, "text": "day ago"} and "Call your bank" in item(app, "held")["advice"][0]
    assert app.act("held-paid:MC-4", "approve").json()["result"] == "Marked: you called your bank." and app.act("held-paid:MC-4", "undo").status_code == 200
    assert app.act("held-paid:MC-4", "dismiss", "That is fine").status_code == 200
    save(tmp_path / "m", e=bill(0, "MC-5", bank="ending 9999"))
    app.reader.check()
    assert "bank-changed:MC-5" in app.keys(), "saying a payment is fine does not make a new account normal"


def test_a_suspicious_bill_that_was_already_paid_says_so(tmp_path):
    app = bank(marsh(tmp_path, d=bill(4, "MC-4", bank="ending 9999")), *PAID, (22, "MARSH CLEANING", "-390.00"), (1, "MARSH CLEANING", "-390.00"), END)
    i = item(app, "bank-changed")
    assert app.keys() == {"bank-changed:MC-4"} and "already paid on Dec 25" in i["advice"][0] and "Only your bank" in i["bar"]
    app.act("bank-changed:MC-4", "approve")
    assert app.keys() == set(), "it was said once already"


def test_the_first_of_two_equal_bills_gets_the_payment(tmp_path):
    app = marsh(tmp_path, d=bill(20, "MC-4", subject="Invoice {} for windows"), e=bill(10, "MC-5", subject="Invoice {} for windows"))
    assert app.keys() == {"double-bill:MC-5"}
    bank(app, *PAID, (21, "MARSH CLEANING", "-390.00"), (2, "MARSH CLEANING", "-390.00"), (0, "CORNER CAFE", "-6.40"))      # the day fits the second bill better
    assert app.keys() == {"double-bill:MC-5"} and "paid_on" not in item(app, "double-bill")
    app.act("double-bill:MC-5", "approve")
    assert app.keys() == set()


def test_paid_twice_by_the_owner_and_by_a_client(tmp_path):
    app = bank(marsh(tmp_path), *PAID, (22, "MARSH CLEANING", "-390.00"), (15, "MARSH CLEANING", "-390.00"), (9, "ACH DEPOSIT COBALT YOGA 1182", "1200.00"), (3, "ACH DEPOSIT COBALT YOGA 1190", "1200.00"), (9, "MOBILE DEPOSIT", "50.00"), (8, "MOBILE DEPOSIT", "50.00"), END)
    assert sorted(k.split(":")[0] for k in app.keys()) == ["got-twice", "paid-twice"]
    assert item(app, "paid")["who"] == "Marsh Cleaning" and item(app, "got")["who"] == "Cobalt Yoga" and "send it back" in item(app, "got")["reply"]["body"]
    assert {m["text"] for m in app.web.get("/api/report").json()["money"]} == {"to ask back", "may have to go back"}
    r = app.act(item(app, "got")["key"], "approve")
    assert r.status_code == 200 and "No money was moved" in r.json()["result"]


def test_a_weekly_client_did_not_pay_twice(tmp_path):
    assert bank(marsh(tmp_path), *PAID, (22, "MARSH CLEANING", "-390.00"), END, *[(7 * n, "WEEKLY CLASS OMAR", "80.00") for n in range(8)]).keys() == set()


def test_adding_a_bank_file_does_not_ring_and_removing_it_forgets_it(tmp_path):
    big = {k: bill(n, f"MC-{k}", amount="$1,390.00") for k, n in (("a", 90), ("b", 60), ("c", 30))}
    app = bank(App(tmp_path / "d").folder(save(tmp_path / "m", **{"x" + k: v for k, v in big.items()})), *[(n, w, "-1390.00") for n, w, _ in PAID], END)
    assert len(app.keys()) == 1
    app.app.state.alerts.check(forced=True)
    a = app.web.get("/api/alerts").json()
    assert a["ringing"] is None and a["log"] == [] and app.web.get("/api/inbox").json()["bank"]["lines"] == 3
    app.web.post("/api/bank/remove", json={})
    assert app.keys() == set() and app.web.get("/api/inbox").json()["bank"] is None
    assert app.web.post("/api/bank", json={"text": "hello"}).status_code == 400


def test_bank_lines_are_erased_on_disconnect_and_made_up_ones_never_stay(tmp_path):
    app = bank(marsh(tmp_path), *PAID, END)
    app.web.post("/api/inbox/disconnect", json={})
    assert app.reader.report.bank.lines() == [] and b"MARSH CLEANING" not in (tmp_path / "d" / "inbox.db").read_bytes()
    app.web.post("/api/inbox/sample", json={})
    app.reader.check()
    assert app.web.get("/api/inbox").json()["bank"]["lines"] == 19
    app.folder(tmp_path / "m")                          # a real folder straight after the made-up one
    assert app.web.get("/api/inbox").json()["bank"] is None and app.keys() == set()


# ---------- scans ----------
needs_windows = pytest.mark.skipif(sys.platform != "win32" or not ocr.text_of((SCANS / "tilted.jpg").read_bytes(), "x.jpg"), reason="needs the text reader of Windows")


@needs_windows
def test_scan_as_pdf_and_as_a_photo(tmp_path):
    got = parse(message(TODAY, "Oakley Repairs", "hello@oakley.example", "Invoice for the door repair", "Please see the attached invoice.", files={"scan.pdf": (SCANS / "straight.pdf").read_bytes()}))
    b = Store(DB())
    b.add("x", "1", got)
    b = b.all()[0]["bill"]
    assert (b["kind"], b["number"], b["amount_c"], b["due"], [a[0] for a in b["banks"]]) == ("bill", "OR-2047", 33480, "2026-12-28", ["8856"]) and got["ocr"] and not got["unreadable"]
    from email import message_from_bytes, policy
    m = message_from_bytes(message(TODAY, "Oakley Repairs", "hello@oakley.example", "Invoice for the gate", "Photo of the invoice."), policy=policy.default)
    m.add_attachment((SCANS / "tilted.jpg").read_bytes(), maintype="image", subtype="jpeg", filename="photo.jpg")
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=m.as_bytes()))
    i = item(app, "new-company:OR-2051")
    assert i["amount"] == "$1,274.40" and i["mails"][0]["picture"]


def test_words_on_a_tilted_page_become_lines():
    assert ocr.lines([(10, 10, 40, 20, "Total"), (60, 12, 30, 20, "due"), (500, 33, 20, 20, "$1"), (523, 34, 60, 20, ",274.40"), (10, 50, 40, 20, "Thanks")]) == ["Total due $1,274.40", "Thanks"]
    assert ocr.lines([]) == [] and ocr.text_of(b"x", "file.exe") == ""


# ---------- the mail files of Thunderbird ----------
def add(path, *raws):
    box = mailbox.mbox(str(path))
    for raw in raws:
        box.add(raw)
    box.flush(); box.close()


def test_thunderbird_folders_are_read_and_only_the_new_part_is_read_again(tmp_path, monkeypatch):
    mail, made = tmp_path / "Profiles" / "x.default" / "ImapMail" / "outlook", sample_mail.emails(TODAY)
    mail.mkdir(parents=True)
    mine = [k for k, v in made.items() if f"<{ME}>".encode() in v.split(b"\n")[0]]
    add(mail / "INBOX", *[v for k, v in made.items() if k not in mine])
    add(mail / "Sent", *[made[k] for k in mine])
    add(mail / "Trash", bill(1, "BAD-1", name="Thief", address="x@thief.example"))
    (mail / "INBOX.msf").write_text("an index, not mail")
    (mail / "prefs").write_text("something else without an ending")
    app = App(tmp_path / "d").folder(tmp_path / "Profiles")
    assert ALL < app.keys() and len(app.keys()) == 7
    read, real = [], Folder._mail_file.__globals__["parse"]
    monkeypatch.setitem(Folder._mail_file.__globals__, "parse", lambda raw, *a, **k: (read.append(k.get("only_headers", False)), real(raw, *a, **k))[1])
    add(mail / "INBOX", bill(0, "Z-9", name="New One", address="a@newone.example"))
    app.reader.check()
    assert "new-company:Z-9" in app.keys() and read == [True, False], "the old part of the file is not read again"
    whole = (mail / "INBOX").read_bytes()
    (mail / "INBOX").write_bytes(whole[whole.index(b"\nFrom ", 1500) + 1:])      # tidied up by the mail program: read again from the start, nothing doubled
    add(mail / "INBOX", bill(0, "Z-10", name="Other One", address="a@otherone.example"))
    app.reader.check()
    assert {"new-company:Z-9", "new-company:Z-10"} < app.keys() and len(app.keys()) == 9


def test_deleted_mail_and_words_that_look_like_a_separator(tmp_path):
    f = tmp_path / "INBOX"
    f.write_bytes(b"From - Mon Dec 21 2026\r\nX-Mozilla-Status: 0009\r\nFrom: a@b.example\r\nSubject: gone\r\n\r\nx\r\n\r\nFrom - Mon Dec 21 2026\r\nX-Mozilla-Status: 0001\r\nFrom: a@b.example\r\nSubject: here\r\nDate: Mon, 21 Dec 2026 09:00:00 +0000\r\n\r\nHello\r\n\r\nFrom now on we work on Fridays.\r\nBye\r\n")
    assert len(list(mbox_emails(f))) == 2
    store = Store(DB())
    assert Folder(str(tmp_path)).sync(store, TODAY) == 1 and "From now on we work" in store.all()[0]["body"]


# ---------- starting with Windows, and stopping ----------
@pytest.mark.skipif(sys.platform != "win32", reason="only on Windows")
def test_starting_with_windows_is_one_small_file_the_owner_controls(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    app = App(tmp_path / "my data")
    assert app.web.get("/api/inbox").json()["autostart"] is False
    assert app.web.post("/api/inbox/autostart", json={"on": True}).json()["autostart"] is True
    f = live.autostart_file()
    text = f.read_text(encoding="utf-16")
    assert f.is_relative_to(tmp_path) and "aiops live" in text and str((tmp_path / "my data").resolve()) in text and "--no-browser" in text
    check = tmp_path / "check.vbs"                      # Windows must accept the line, so the same file is run with a harmless program
    check.write_text(text.replace('""' + str(Path(sys.executable).with_name("pythonw.exe")) + '"" -m aiops live', f'""{sys.executable}"" -c ""import sys;open(sys.argv[2]+chr(47)+chr(111)+chr(107),chr(119)).write(sys.argv[2])""').replace("False", "True"), encoding="utf-16")
    (tmp_path / "my data").mkdir(exist_ok=True)
    subprocess.run(["cscript", "//nologo", str(check)], timeout=20, check=True)
    assert (tmp_path / "my data" / "ok").read_text() == str((tmp_path / "my data").resolve())
    assert app.web.post("/api/inbox/autostart", json={"on": False}).json()["autostart"] is False and not f.exists()
    assert app.web.post("/api/inbox/autostart", json={"on": "yes"}).status_code == 400


def test_the_page_can_stop_the_app_and_the_link_stays_the_same(tmp_path):
    app = App(tmp_path / "d")
    assert app.web.post("/api/inbox/quit", json={}).status_code == 400
    app.app.state.server = type("S", (), {"should_exit": False})()
    assert app.web.post("/api/inbox/quit", json={}).status_code == 200 and app.app.state.server.should_exit
    assert live.page_key(tmp_path / "d") == live.page_key(tmp_path / "d") and len(live.page_key(tmp_path / "d")) > 30


def test_it_really_starts_without_a_window_and_stops_from_the_page(tmp_path):
    """Programs without a window have nowhere to print, and that once stopped it at the first line."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    code = "import sys; sys.stdout = sys.stderr = None; from aiops.cli import main; sys.argv = ['aiops', 'live', '--folder', sys.argv[1], '--port', sys.argv[2], '--no-browser']; main()"
    run = subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "data"), str(port)], cwd=Path(__file__).resolve().parent.parent)

    def ask(path, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json", "Cookie": "inbox_key=" + live.page_key(tmp_path / "data")})
        return json.loads(urllib.request.urlopen(r, timeout=3).read())
    try:
        for _ in range(120):
            try:
                assert ask("/api/health")["app"] == "inbox"
                break
            except OSError:
                assert run.poll() is None, "it stopped by itself"
                time.sleep(0.25)
        assert ask("/api/inbox")["connected"] is False and ask("/api/inbox/quit", {}) == {"ok": True}
        run.wait(15)
    finally:
        if run.poll() is None:
            run.kill()
