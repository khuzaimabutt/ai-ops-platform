"""The version for a real inbox, from raw emails to the page: read from a mail server or a folder, checked with the same rules, kept after a restart."""
import imaplib
import sys
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from aiops import sample_mail
from aiops.live import Settings, Vendors, create_live_app, site
from aiops.mailbox import Imap, parse, split_quoted
from aiops.sample_mail import ME, message

from fake_imap import Server

TODAY = date(2026, 12, 26)
ALL = {"bank-changed:MC-541", "new-company:88120", "price-up:BL-300", "double-bill:HP-1204"}


class App:
    def __init__(self, folder, today=TODAY, **kw):
        self.now = today
        self.app = create_live_app(folder, "k", lambda: self.now, background=False, **kw)
        self.reader, self.web = self.app.state.reader, TestClient(self.app)
        self.web.get("/start/k")

    def folder(self, path, **more):
        r = self.web.post("/api/inbox/folder", json={"folder": str(path), "address": ME, "owner": "Sam", "firm": "Bright Desk", **more})
        assert r.status_code == 200, r.text
        self.reader.check()
        assert self.reader.error == ""
        return self

    def keys(self):
        return {i["key"] for i in self.web.get("/api/report").json()["items"]}

    def act(self, key, action, note=""):
        return self.web.post("/api/report/act", json={"key": key, "action": action, "note": note})


def save(folder, **mails):
    folder.mkdir(exist_ok=True)
    for name, raw in mails.items():
        (folder / f"{name}.eml").write_bytes(raw)
    return folder


def bill(ago, number, *, name="Marsh Cleaning", address="billing@marsh.example", amount="$390.00", bank="ending 2281", subject="Invoice {}", extra=""):
    day = TODAY - timedelta(days=ago)
    due = day + timedelta(days=10)
    return message(day, name, address, subject.format(number), f"Hello,\n\nInvoice {number} is {amount}, due {due:%B} {due.day}, {due.year}." + (f" Please pay to our bank account {bank}." if bank else "") + f"\n\n{extra}")


@pytest.fixture(autouse=True)
def no_picture_reading(monkeypatch):
    """Reading pictures is slow and only works on Windows. tests/test_live_more.py tests it on its own."""
    monkeypatch.setattr("aiops.mailbox.text_of", lambda data, name: "")


@pytest.fixture
def sample(tmp_path):
    sample_mail.write(tmp_path / "mail", TODAY)
    return App(tmp_path / "data").folder(tmp_path / "mail")


def test_every_planted_problem_is_found_and_nothing_else(sample):
    keys = sample.keys()
    assert {k for k in keys if not k.startswith(("bank-note:", "reply:", "unread:"))} == ALL
    assert sorted(k.split(":")[0] for k in keys - ALL) == ["bank-note", "reply", "unread"]
    items = {i["key"].split(":")[0]: i for i in sample.web.get("/api/report").json()["items"]}
    assert items["bank-changed"]["facts"] == [["Last 8 bills asked for", "2281"], ["This one asks for", "7740"]] and items["bank-changed"]["new_sender"] and "555-0177" in items["bank-changed"]["advice"][0]
    assert items["bank-note"]["who"] == "Nadia Petrov" and items["bank-note"]["facts"][0][1] == "5566"
    assert items["unread"]["advice"][1].startswith("scan0041.pdf") and items["reply"]["who"] == "Lena Fischer"
    for i in items.values():                              # the proof is always the email's own words, and the page can mark them
        for m in i["mails"]:
            assert m["marks"] and any(m["marks"][0] in p for p in m["paras"]), i["key"]
    others = sample.web.get("/api/report").json()["others"]
    assert {o["from"] for o in others} == {"Design Weekly", "Priya", "Hollis Print", "Omar Said", "Brightloop Billing"}


def test_decisions_and_emails_are_kept_after_a_restart(sample, tmp_path):
    assert sample.act("bank-changed:MC-541", "approve").status_code == 200
    again = App(tmp_path / "data")
    assert again.reader.ready and "bank-changed:MC-541" not in again.keys() and len(again.keys()) == 6
    assert again.act("bank-changed:MC-541", "undo").status_code == 200 and "bank-changed:MC-541" in again.keys()


def test_mail_from_a_server_is_read_and_nothing_is_changed_there(tmp_path):
    made = sample_mail.emails(TODAY)
    mine = {k: v for k, v in made.items() if f"<{ME}>".encode() in v.split(b"\n")[0]}
    server = Server({"INBOX": ("\\HasNoChildren", [v for k, v in made.items() if k not in mine]), "Sent Items": ("\\Sent", list(mine.values()))}, ME, "abcd efgh".replace(" ", ""))
    app = App(tmp_path / "data", make_imap=lambda a, p, h, port=993: Imap(a, p, h, make=lambda: imaplib.IMAP4("127.0.0.1", server.port, timeout=5)))
    form = {"address": ME, "owner": "Sam", "host": "imap.brightdesk.example"}
    r = app.web.post("/api/inbox/connect", json={**form, "password": "wrong"})
    assert r.status_code == 400 and "app password" in r.json()["detail"] and not app.reader.connected
    assert app.web.post("/api/inbox/connect", json={**form, "password": "abcd efgh"}).status_code == 200
    server.drop_after = 10                               # the connection breaks in the middle, and the next round continues
    app.reader.check()
    assert "Lost the connection" in app.reader.error and not app.reader.ready
    app.reader.check()
    assert app.reader.ready and app.reader.error == "" and ALL < app.keys() and len(app.keys()) == 7
    full = [c for c in server.log if "BODY.PEEK[])" in c]
    assert len(full) == len(set(full)) + 1               # only the email that was cut off is read twice
    allowed = ("CAPABILITY", "LOGIN", "LIST", "EXAMINE", "UID SEARCH", "NOOP", "LOGOUT")
    assert all(c.startswith(allowed) or (c.startswith("UID FETCH") and "BODY.PEEK[" in c and "BODY[" not in c) for c in server.log), "only commands that read"
    app.reader.check()
    assert app.reader.store.db.one("SELECT COUNT(*) n FROM mail")["n"] == len(made)
    app.reader.source.box.logout()                       # the server went away in between: it signs in again by itself
    app.reader.check()
    assert app.reader.error == ""


def test_gmail_is_read_from_its_one_folder_with_everything(tmp_path):
    server = Server({"INBOX": ("", []), "[Gmail]/All Mail": ("\\HasNoChildren \\All", list(sample_mail.emails(TODAY).values())), "[Gmail]/Sent Mail": ("\\Sent", [])}, ME, "pw")
    app = App(tmp_path / "data", make_imap=lambda a, p, h, port=993: Imap(a, p, h, make=lambda: imaplib.IMAP4("127.0.0.1", server.port, timeout=5)))
    app.web.post("/api/inbox/connect", json={"address": ME, "owner": "Sam", "host": "imap.x.example", "password": "pw"})
    app.reader.check()
    assert len(app.keys()) == 7


def test_the_password_is_locked_and_never_shown(tmp_path):
    s = Settings(tmp_path)
    s.keep_password("abcdefghijklmnop")
    assert s.password() == "abcdefghijklmnop"
    if sys.platform == "win32":
        assert b"abcdefgh" not in s.secret.read_bytes()
    server = Server({"INBOX": ("", [])}, ME, "topsecretpw")
    app = App(tmp_path / "data", make_imap=lambda a, p, h, port=993: Imap(a, p, h, make=lambda: imaplib.IMAP4("127.0.0.1", server.port, timeout=5)))
    seen = app.web.post("/api/inbox/connect", json={"address": ME, "owner": "Sam", "host": "imap.x.example", "password": "topsecretpw"}).text + app.web.get("/api/inbox").text
    assert "topsecretpw" not in seen
    for f in (tmp_path / "data").iterdir():
        assert sys.platform != "win32" or b"topsecretpw" not in f.read_bytes(), f.name


def test_disconnecting_erases_everything(sample, tmp_path):
    sample.act("bank-changed:MC-541", "approve")
    assert sample.web.post("/api/inbox/disconnect", json={}).json()["connected"] is False
    assert sample.keys() == set() and not (tmp_path / "data" / "settings.json").exists() and not (tmp_path / "data" / "mail-password.bin").exists()
    assert b"brightloop" not in (tmp_path / "data" / "inbox.db").read_bytes().lower()


def test_only_the_start_link_opens_it(tmp_path):
    web = TestClient(create_live_app(tmp_path, "right", background=False))
    assert web.get("/api/report").status_code == 401 and web.get("/api/inbox").status_code == 401 and web.post("/api/inbox/disconnect", json={}).status_code == 401
    assert web.get("/start/wrong").status_code == 404 and web.get("/api/report").status_code == 401
    assert web.get("/start/right").status_code == 200 and web.get("/api/report").status_code == 200
    assert web.get("/api/report", headers={"host": "evil.example"}).status_code == 403
    assert web.post("/api/inbox/disconnect", data="x", headers={"content-type": "text/plain"}).status_code == 415


@pytest.mark.parametrize("hour", [3, 8, 9, 15, 20, 22])
def test_old_problems_do_not_ring_but_a_new_one_does(tmp_path, hour):
    sample_mail.write(tmp_path / "mail", TODAY)
    sample = App(tmp_path / "data")
    alerts = sample.app.state.alerts
    alerts.clock = lambda: datetime(TODAY.year, TODAY.month, TODAY.day, hour, 30)      # connected at any time of the day
    sample.folder(tmp_path / "mail")
    alerts.check()
    assert sample.web.get("/api/alerts").json()["ringing"] is None and sample.web.get("/api/alerts").json()["log"] == []
    save(tmp_path / "mail", new=message(TODAY, "Hollis Print", "office@hollis-pay.example", "Invoice HP-1300", f"Invoice HP-1300 for posters, $1,900.00, due {TODAY:%B} {TODAY.day}, {TODAY.year}. Please use our new bank account ending 1111."))
    assert sample.reader.check() == 1 and "bank-changed:HP-1300" in sample.keys()
    alerts.check(forced=True)
    assert sample.web.get("/api/alerts").json()["ringing"]["key"] == "bank-changed:HP-1300"


def test_the_nine_o_clock_message_still_comes_the_next_day(sample):
    alerts = sample.app.state.alerts
    for hour, told in ((8, 0), (9, 1), (15, 1)):
        sample.now = TODAY + timedelta(days=1)
        alerts.clock = lambda: datetime(2026, 12, 27, hour, 30)
        alerts.check()
        assert sum(x["key"].startswith("nine:") for x in sample.web.get("/api/alerts").json()["log"]) == told, hour


# ---------- learning what is normal ----------
def test_a_bill_sent_again_with_another_account_is_caught(tmp_path):
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(60, "M-1"), b=bill(30, "M-2"), c=bill(3, "M-3"), d=bill(2, "M-3", extra="A reminder."), e=bill(1, "M-3", bank="ending 9999")))
    assert app.keys() == {"bank-changed:M-3 (Marsh Cleaning)"}


def test_the_new_account_is_the_one_that_counts_when_both_are_named(tmp_path):
    both = bill(1, "M-3", bank="", extra="Our bank account ending 2281 is closed. Please transfer to our bank account ending 9999.")
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(60, "M-1"), b=bill(30, "M-2"), c=both))
    assert app.keys() == {"bank-changed:M-3"} and app.web.get("/api/report").json()["items"][0]["facts"][1][1] == "9999"


def test_a_new_company_stays_new_until_the_owner_approves_it(tmp_path):
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(8, "X-1", name="Quick Listing", address="pay@quick.example")))
    assert app.act("new-company:X-1", "approve").status_code == 200      # on hold
    save(tmp_path / "m", b=bill(1, "X-2", name="Quick Listing", address="pay@quick.example", amount="$410.00"))
    app.reader.check()
    assert app.keys() == {"new-company:X-2"}, "a bill on hold must not make the next one look normal"
    app.act("new-company:X-2", "dismiss", "We ordered this")
    save(tmp_path / "m", c=bill(0, "X-3", name="Quick Listing", address="pay@quick.example", amount="$415.00"))
    app.reader.check()
    assert app.keys() == set()


def test_steady_bills_of_the_same_amount_are_not_doubles(tmp_path):
    weekly = {f"w{n}": bill(7 * n, f"W-{50 - n}") for n in range(0, 9)}
    assert App(tmp_path / "d").folder(save(tmp_path / "m", **weekly)).keys() == set()


def test_bills_that_change_every_month_have_no_usual_price(tmp_path):
    power = {f"p{n}": bill(30 * n + 1, f"P-{9 - n}", amount=f"${a}.00") for n, a in enumerate((260, 90, 140, 75, 180))}
    assert App(tmp_path / "d").folder(save(tmp_path / "m", **power)).keys() == set()


def test_a_first_bank_account_after_bills_without_one_is_shown(tmp_path):
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(70, "N-1", bank=""), b=bill(40, "N-2", bank=""), c=bill(1, "N-3")))
    assert app.keys() == {"bank-changed:N-3"}


def test_a_receipt_from_a_thief_cannot_settle_their_bill(tmp_path):
    fake = "pay@marsh-billing.example"
    receipt = message(TODAY, "Marsh Cleaning", fake, "Receipt for your payment", "We received your payment of $390.00 for invoice M-3. Thank you.")
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(60, "M-1"), b=bill(30, "M-2"), c=bill(1, "M-3", address=fake, bank="ending 9999"), r=receipt))
    assert app.keys() == {"bank-changed:M-3"}


def test_other_currencies_are_kept_apart(tmp_path):
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(9, "R-1", name="Raza Estates", address="a@raza.example", amount="PKR 85,000"), b=bill(9, "K-1", name="Kiln Studio", address="a@kiln.example", amount="€200,00")))
    v = app.web.get("/api/report").json()
    assert {i["amount"] for i in v["items"]} == {"Rs 85,000.00", "€200.00"}


def test_who_sent_it():
    v = Vendors()
    of = lambda name, address, refs=(): v.of({"from": name, "address": address, "refs": list(refs), "msgid": f"<{address}>"})
    assert of("Marsh Cleaning", "billing@marsh.example") == "Marsh Cleaning"
    assert of("Accounts Dept", "accounts@marsh.example") == "Marsh Cleaning" and of("MARSH CLEANING Ltd", "x@other.example") == "Marsh Cleaning"
    assert of("Pat", "pat@gmail.com", ["<billing@marsh.example>"]) == "Marsh Cleaning" and of("Someone Else", "z@gmail.com") == "Someone Else"
    assert of("", "info@northfield.example") == "Northfield" and of("NF Billing", "info@northfieId.example") == "Northfield"      # a capital i in place of an l
    assert site("a@mail.acme.co.uk") == "acme.co.uk" and site("a@news.acme.com") == "acme.com"


# ---------- reading single emails ----------
def from_sam(ago, to):
    raw = message(TODAY - timedelta(days=ago), "Sam", ME, "Hello", "All good here.")
    return raw.replace(f"To: {ME}".encode(), f"To: {to}".encode())


def client(ago, text, subject="Site plan", address="omar@client.example"):
    return message(TODAY - timedelta(days=ago), "Omar Reid", address, subject, text)


@pytest.mark.parametrize("subject, text", [("My invoice", "Hi Sam,\n\nI think I was charged twice in November. Please check."), ("Invoice 204", "Hi Sam,\n\nInvoice 204 for $390.00 looks wrong to me."), ("Your bill", "You billed us twice for the same work, $1,200.00 in total.")])
def test_a_client_who_complains_about_our_bill_did_not_send_one(tmp_path, subject, text):
    app = App(tmp_path / "d").folder(save(tmp_path / "m", s=from_sam(40, "omar@client.example"), c=client(0, text, subject)))
    (i,) = app.web.get("/api/report").json()["items"]
    assert i["kind"] == "reply" and i["complaint"] and i["who"] == "Omar Reid"


def test_a_complaint_does_not_hide_a_bill(tmp_path):
    """A bill with a bank account, or from someone the owner never wrote to, stays a bill whatever words are in it."""
    wrong = "The last invoice was wrong, sorry. Invoice OR-7 is $390.00. Please pay to our bank account ending 7777."
    a = App(tmp_path / "d").folder(save(tmp_path / "m", s=from_sam(40, "omar@client.example"), c=client(0, wrong, "Invoice OR-7")))
    b = App(tmp_path / "e").folder(save(tmp_path / "n", c=client(0, "The last invoice was wrong, sorry. Invoice OR-7 is $390.00.", "Invoice OR-7")))
    assert a.keys() == b.keys() == {"new-company:OR-7"}


def test_a_question_stays_when_they_write_something_else(tmp_path):
    ask = client(6, "Hi Sam,\n\nCan you send me the site plan before Friday?")
    app = App(tmp_path / "d").folder(save(tmp_path / "m", s=from_sam(40, "omar@client.example"), q=ask))
    (key,) = app.keys()
    save(tmp_path / "m", t=client(1, "Here are the photos from the site."))
    app.reader.check()
    (i,) = app.web.get("/api/report").json()["items"]
    assert i["key"] == key and i["label"] == "Waiting for a reply, new email" and i["mails"][1]["label"] == "They wrote again" and "photos" in i["mails"][1]["paras"][0]
    save(tmp_path / "m", r=from_sam(0, "omar@client.example"))
    app.reader.check()
    assert app.keys() == set()


@pytest.mark.parametrize("words, due", [("before Friday", "2026-12-25"), ("by the end of this Tuesday", "2026-12-22"), ("by tomorrow", "2026-12-22"), ("until Monday", "2026-12-28"), ("by today", "2026-12-21"), ("by January 4", "2027-01-04"), ("next Friday", None)])
def test_when_they_need_the_answer(tmp_path, words, due):
    app = App(tmp_path / "d").folder(save(tmp_path / "m", s=from_sam(40, "omar@client.example"), q=client(5, f"Can you send me the site plan {words}?")))      # written on Monday, December 21
    (i,) = app.web.get("/api/report").json()["items"]
    assert i["due"] == due


def test_doubles_the_owner_confirmed_are_counted(tmp_path):
    two = {"a": bill(300, "MC-1"), "b": bill(200, "MC-2"), "c": bill(100, "MC-3"), "d": bill(12, "MC-4", subject="Invoice {} for windows"), "e": bill(8, "MC-5", subject="Invoice {} for windows")}
    app = App(tmp_path / "d").folder(save(tmp_path / "m", **two))
    app.act("double-bill:MC-5", "approve")
    save(tmp_path / "m", f=bill(5, "MC-6", subject="Invoice {} for the roof"), g=bill(2, "MC-7", subject="Invoice {} for the roof"))
    app.reader.check()
    i = next(x for x in app.web.get("/api/report").json()["items"] if x["key"] == "double-bill:MC-7")
    assert i["repeat"] == "This is the second double bill from them this year."
    save(tmp_path / "m", h=message(TODAY, "Marsh Cleaning", "billing@marsh.example", "Re: a question", "You are right, that one was sent by mistake."))
    app.reader.check()
    i = next(x for x in app.web.get("/api/report").json()["items"] if x["key"] == "double-bill:MC-7")
    assert i["label"] == "Same bill twice, new email" and "They wrote again on" in i["advice"][1] and len(i["mails"]) == 2


def test_an_answer_about_a_new_account_is_not_shown_as_proof(tmp_path):
    app = App(tmp_path / "d").folder(save(tmp_path / "m", a=bill(90, "MC-1"), b=bill(60, "MC-2"), c=bill(5, "MC-3", bank="ending 7777"), d=message(TODAY, "Marsh Cleaning", "billing@marsh.example", "Re: account", "Yes, the new account is right. Please pay today.")))
    i = next(x for x in app.web.get("/api/report").json()["items"] if x["key"] == "bank-changed:MC-3")
    assert "new email" not in i["label"] and "Don’t use a number from this email" in i["advice"][1]


def test_strange_emails_do_not_stop_the_reading(tmp_path):
    bad = {"empty": b"", "nonsense": bytes(range(256)) * 4, "charset": b"From: a@b.example\nSubject: =?bogus?Q?x?=\nContent-Type: text/plain; charset=nope\n\nInvoice 5, $5.00 due today\n",
           "pdf": message(TODAY, "A", "a@b.example", "Invoice", "See file", files={"x.pdf": b"%PDF-1.4 broken"})}
    app = App(tmp_path / "d").folder(save(tmp_path / "m", **bad))
    assert len(app.web.get("/api/report").json()["others"]) + len(app.keys()) >= 3


def test_only_what_they_wrote_now_counts():
    own, old = split_quoted("Yes please.\n\nOn Mon, Dec 14, 2026 at 9:00 AM Sam <s@x.example> wrote:\n> Invoice 5?")
    assert own == "Yes please." and "Invoice 5" in old
    r = parse(message(TODAY, "A", "a@b.example", "Re: hello", "plain", html="<div>Rich text that people see in their mail app</div>"))
    assert r["body"] == "Rich text that people see in their mail app" and not r["bulk"] and r["date"] == TODAY.isoformat()


def test_a_mailbox_file_is_read(tmp_path):
    import mailbox
    (tmp_path / "m").mkdir()
    box = mailbox.mbox(str(tmp_path / "m" / "takeout.mbox"))
    for raw in sample_mail.emails(TODAY).values():
        box.add(raw)
    box.flush(); box.close()
    assert len(App(tmp_path / "d").folder(tmp_path / "m").keys()) == 7
