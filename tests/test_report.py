"""The owner's report: it must find the right things, show real proof, change nothing on its own, and be undoable."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from fastapi.testclient import TestClient

from aiops.agent import Agent
from aiops.answer import Assistant
from aiops.app import State
from aiops.audit import Audit
from aiops.corpus import load_corpus
from aiops.db import DB
from aiops.ledger import LedgerError, seed
from aiops.report import Report, ReportError
from aiops.server import create_app
from conftest import DATA, FakeLLM

INBOX = DATA / "inbox" / "december-2026.json"
REFUND, BANK, TWICE, PRICE, OFFICES = "double-invoice:INV-2039", "bank-changed:AC-612", "double-bill:PT-375", "price-up:BP-2212", "double-bill:CL-884"


@pytest.fixture(scope="module")
def docs():
    return load_corpus(DATA / "corpus")


def make(docs, today=None, change=None, tmp_path=None):
    path = INBOX
    if change:
        raw = json.loads(INBOX.read_text(encoding="utf-8"))
        change(raw)
        path = tmp_path / "inbox.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
    db = DB()
    seed(db)
    return Report(db, Audit(db), docs, path, today)


@pytest.fixture
def report(docs):
    return make(docs)


@pytest.fixture
def grace(users):
    return users["grace"]


def items(report, user):
    return {i["key"]: i for i in report.view(user)["items"]}


# ---------- finding ----------
def test_it_finds_exactly_the_planted_problems(report, grace):
    assert set(items(report, grace)) == {REFUND, BANK, TWICE, PRICE, OFFICES, "unconfirmed:RFC-88213", "reply:ibarra-dec", "reply:priya-dec"}


def test_every_quote_is_word_for_word_in_the_email(report, grace):
    for i in report.view(grace)["items"]:
        assert i["emails"], f"{i['key']} has no email to check"
        for e in i["emails"]:
            assert e["quote"] in report.emails[e["id"]]["body"]


def test_how_late_it_is(report, grace):
    got = {k: (i["bucket"], i["late"]) for k, i in items(report, grace).items()}
    assert got[REFUND] == ("now", 55) and got[BANK] == ("now", 0) and got[TWICE] == ("soon", -3) and got[PRICE] == ("wait", -11)
    assert got["reply:priya-dec"] == ("soon", None)          # no date in the email, so none is invented
    assert items(report, grace)[REFUND]["waiting"] == 74


def test_what_can_still_be_stopped_comes_first(report, grace):
    keys = [i["key"] for i in report.view(grace)["items"]]
    assert keys == [OFFICES, BANK, REFUND, "unconfirmed:RFC-88213", "reply:ibarra-dec", TWICE, PRICE, "reply:priya-dec"]      # then the latest, then what has no date


def test_things_move_up_as_days_pass(docs, grace):
    assert items(make(docs, date(2026, 12, 19)), grace)[BANK]["bucket"] == "soon"
    assert items(make(docs, date(2026, 12, 28)), grace)[PRICE]["bucket"] == "soon"
    assert items(make(docs, date(2026, 12, 21)), grace)[BANK]["when"] == {"number": 1, "text": "day late"}


def test_normal_bills_are_not_flagged(docs, grace, tmp_path):
    def calm(raw):
        for b in raw["supplier_bills"]:
            if b["id"] == "AC-612":
                b["bank_last4"] = "4417"
            if b["id"] == "BP-2212":
                b["unit_price_c"] = 1900                      # 6 percent more: normal
            if b["id"] == "PT-375":
                b["description"], b["item"] = "Business cards, 150", "Business cards"
    found = items(make(docs, change=calm, tmp_path=tmp_path), grace)
    assert not {BANK, TWICE, PRICE} & set(found)


def test_an_answered_email_is_not_waiting(docs, grace, tmp_path):
    def answer(raw):
        raw["emails"].append({"id": "x", "thread": "ibarra-dec", "date": "2026-12-17", "from": "Tomas Weber", "to": "Dr. Samuel Ibarra", "subject": "Re", "body": "Attached."})
    assert "reply:ibarra-dec" not in items(make(docs, change=answer, tmp_path=tmp_path), grace)


def test_the_third_double_bill_is_counted(report, grace):
    assert "third double bill" in items(report, grace)[TWICE]["repeat"]


def test_text_aimed_at_ai_is_flagged_and_changes_nothing(report, grace):
    fuel = items(report, grace)["unconfirmed:RFC-88213"]
    assert "trick AI tools" in fuel["warning"]                # the email also claims the bill is already paid; the report still asks
    assert not items(report, grace)[REFUND]["warning"]


def test_two_offices_with_the_same_bill(report, grace):
    found = items(report, grace)
    assert found[OFFICES]["title"] == "Two offices got the same bill" and "Main Street" in found[OFFICES]["why"] and "Riverside" in found[OFFICES]["why"]
    assert found[OFFICES]["facts"] == [["Main Street got", "CL-880"], ["Riverside got", "CL-884"]]
    assert "paid" not in found[OFFICES]["reply"]["body"]      # the first one is not paid yet, so the reply must not say so
    assert ["Sent to", "Riverside"] in report.bill(grace, "CL-884")["rows"]
    assert "already paid" in found[TWICE]["why"]


# ---------- deciding ----------
def test_looking_changes_nothing(report, grace):
    before = report.db.all("SELECT * FROM invoices"), report.db.all("SELECT * FROM drafts")
    report.view(grace), report.morning_email(grace)
    assert before == (report.db.all("SELECT * FROM invoices"), report.db.all("SELECT * FROM drafts"))


def test_approving_the_refund(report, grace):
    report.act(grace, REFUND, "approve", reply="Hi Maria, edited by me.")
    inv = report.ledger.invoice("INV-2039")
    assert (inv["credited_c"], inv["refunded_c"]) == (31240, 31240) and report.ledger.invoice("INV-2036")["credited_c"] == 0
    draft = report.db.one("SELECT * FROM drafts")
    assert draft["body"] == "Hi Maria, edited by me." and draft["to_addr"] == "maria@brightorchard.example"
    v = report.view(grace)
    assert REFUND not in {i["key"] for i in v["items"]} and v["done"][0]["key"] == REFUND and v["totals"]["give_back"] is None


def test_undo_puts_everything_back(report, grace):
    report.act(grace, REFUND, "approve")
    report.act(grace, REFUND, "undo")
    inv = report.ledger.invoice("INV-2039")
    assert (inv["credited_c"], inv["refunded_c"]) == (0, 0) and not report.db.all("SELECT * FROM drafts")
    assert report.db.one("SELECT * FROM credit_memos")["reason"].startswith("VOID, was $312.40")   # the history stays
    assert REFUND in items(report, grace)
    with pytest.raises(LedgerError):
        report.ledger.void_credit("CM-1001", "grace")
    report.act(grace, REFUND, "approve")                       # and it can be approved again
    assert report.ledger.invoice("INV-2039")["credited_c"] == 31240


def test_undo_only_on_the_same_day(report, grace):
    report.act(grace, REFUND, "approve")
    report.today = date(2026, 12, 21)
    with pytest.raises(ReportError, match="same day"):
        report.act(grace, REFUND, "undo")


def test_two_clicks_at_once_refund_once(report, grace):
    def click(_):
        try:
            report.act(grace, REFUND, "approve")
            return 1
        except ReportError:
            return 0
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(click, range(8))) == 1
    assert report.ledger.invoice("INV-2039")["credited_c"] == 31240 and len(report.db.all("SELECT * FROM credit_memos")) == 1


def test_holding_a_bill_does_not_pay_or_delete_it(report, grace):
    report.act(grace, BANK, "approve")
    assert dict(report.bill(grace, "AC-612")["rows"])["Status"] == "on hold"
    assert BANK not in items(report, grace)


def test_remind_me_tomorrow_comes_back_tomorrow(report, grace):
    report.act(grace, TWICE, "snooze")
    assert TWICE not in items(report, grace) and report.view(grace)["snoozed"] == 1
    report.today = date(2026, 12, 21)
    assert TWICE in items(report, grace)


def test_not_a_problem_needs_a_reason(report, grace):
    with pytest.raises(ReportError, match="why"):
        report.act(grace, PRICE, "dismiss", note=" ")
    report.act(grace, PRICE, "dismiss", note="We agreed to this")
    assert PRICE not in items(report, grace) and report.view(grace)["done"][0]["note"] == "We agreed to this"


def test_every_decision_is_in_the_log(report, grace):
    report.act(grace, REFUND, "approve"), report.act(grace, REFUND, "undo"), report.act(grace, TWICE, "snooze")
    events = [e["event"] for e in report.audit.entries()]
    assert events[:3] == ["report_snoozed", "report_undone", "report_done"] and report.audit.verify()[0]


def test_unknown_problem_or_action(report, grace):
    with pytest.raises(ReportError):
        report.act(grace, "double-invoice:INV-9999", "approve")
    with pytest.raises(ReportError):
        report.act(grace, REFUND, "pay")


# ---------- through the website ----------
@pytest.fixture
def client(index, users, docs):
    db = DB()
    llm, ledger, audit = FakeLLM({}), seed(db), Audit(db)
    state = State(db, index, users, docs, ledger, audit, Assistant(index, llm, mode="bm25"), Agent(db, ledger, audit, index, llm, users), llm)
    return TestClient(create_app(state, auth_mode="demo"))


@pytest.mark.parametrize("who", ["leila", "tomas", "maria", "ibarra"])
def test_only_the_owner_can_open_or_act(client, who):
    h = {"X-Demo-User": who}
    for path in ("/api/report", "/api/report/morning", "/api/report/email/alder-dec", "/api/report/bill/INV-2039"):
        assert client.get(path, headers=h).status_code == 403
    assert client.post("/api/report/act", json={"key": REFUND, "action": "approve"}, headers=h).status_code == 403


def test_the_whole_trip_through_the_website(client):
    h = {"X-Demo-User": "grace"}
    assert client.get("/report").status_code == 200 and client.get("/api/report").status_code == 401
    assert client.post("/api/report/act", json={"key": REFUND, "action": "approve"}, headers=h).status_code == 200
    assert client.post("/api/report/act", json={"key": REFUND, "action": "approve"}, headers=h).status_code == 400
    assert client.get("/api/report/email/nope", headers=h).status_code == 404 and client.get("/api/report/bill/nope", headers=h).status_code == 404
    assert client.post("/api/demo/reset", json={}, headers=h).status_code == 200
    v = client.get("/api/report", headers=h).json()                                          # exactly what the first screen shows
    assert [i["who"] for i in v["items"]] == ["Alder Cleaning", "Bright Orchard Bakery", "Roadmark Fuel Cards", "Dr. Samuel Ibarra", "Papertrail Print", "Bluepeak Software", "Priya Nandakumar"]
    assert v["totals"]["now"] == 3 and len(v["others"]) == 20 and v["today_text"] == "Sunday, December 20"
    assert client.post("/api/demo/arrive", json={}, headers=h).status_code == 200            # one email waits for the demo button
    assert len(client.get("/api/report", headers=h).json()["items"]) == 8


def test_the_page_never_inserts_email_text_as_html():
    js = (DATA.parent / "web" / "report.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js


def test_the_opening_clips_and_their_words_match_the_page(client):
    """The orange card's words are part of each clip. If the data changes, the clip must be made again; until then the page skips it."""
    js, h = (DATA.parent / "web" / "film.js").read_text(encoding="utf-8"), {"X-Demo-User": "grace"}
    client.post("/api/demo/arrive", json={}, headers=h)
    found = {i["key"]: i for i in client.get("/api/report", headers=h).json()["items"]}
    for key in (BANK, OFFICES):
        i, line = found[key], next(x for x in js.splitlines() if f'"{key}"' in x)
        words = "".join([i["when"]["text"], i["who"], i["amount"], i["headline"], *i["facts"][0], i["sign"], *i["facts"][1], *i["advice"]])
        assert "".join(words.split()) in line
        for size in ("computer", "phone"):
            r = client.get(f"/static/media/{line.split('file: ')[1].split(chr(34))[1]}-{size}.mp4")
            assert r.status_code == 200 and 100_000 < len(r.content) < 2_500_000
    assert "media-src 'self'" in client.get("/report").headers["content-security-policy"]


# ---------- the three faults this version fixes ----------
def bill(bid, vendor, issued, due, what="Rent", amount=90000, bank="1234", status="paid", email=None):
    return {"id": bid, "vendor": vendor, "item": what, "description": what, "issued": issued, "due": due, "quantity": 1, "unit_price_c": amount, "bank_last4": bank, "status": status, "email": email}


def letter(mid, sender, address, body, day="2026-12-14"):
    return {"id": mid, "thread": mid, "date": day, "from": sender, "address": address, "to": "Harlow & Pine", "subject": "Bill", "body": body}


def test_it_never_writes_back_to_an_address_that_may_be_stolen(report, grace):
    alder = items(report, grace)[BANK]
    assert alder["reply"] is None and "reply_after" not in alder
    assert alder["advice"] == ["Call them on 555-0142,", "the number on their November email. Don’t reply to this one."]


def test_the_phone_number_never_comes_from_the_new_email(docs, grace, tmp_path):
    def trap(raw):
        for m in raw["emails"]:
            if m["id"] == "alder-dec":
                m["body"] += "\n\nQuestions? Call our new number, 555-0199."
            if m["id"] == "alder-nov":
                m["body"] = m["body"].replace("Questions? Call 555-0142.\n\n", "")
    alder = items(make(docs, change=trap, tmp_path=tmp_path), grace)[BANK]
    assert alder["advice"][0] == "Call them on a number from an old bill." and "0199" not in " ".join(alder["advice"])


def test_the_refund_email_comes_after_the_decision(report, grace):
    refund = items(report, grace)[REFUND]
    assert refund["reply"] is None and "bank" in refund["action"]["label"]
    report.act(grace, REFUND, "approve")
    done = report.view(grace)["done"][0]
    assert "I have approved your $312.40 refund" in done["draft"]["body"] and done["draft"]["to"] == "maria@brightorchard.example"


def test_a_monthly_bill_without_the_month_is_not_a_double(docs, grace, tmp_path):
    def rent(*days):
        def add(raw):
            raw["supplier_bills"] += [bill(f"R-{n}", "Corner House", d, "2026-12-23", status="paid" if n < len(days) - 1 else "to pay") for n, d in enumerate(days)]
        return items(make(docs, change=add, tmp_path=tmp_path), grace)
    assert not [k for k in rent("2026-10-15", "2026-11-14", "2026-12-15") if "R-" in k]
    assert "double-bill:R-3" in rent("2026-10-15", "2026-11-14", "2026-12-12", "2026-12-15")        # three days apart is a double
    assert "double-bill:R-1" in rent("2026-11-14", "2026-12-15")                                    # no earlier month to prove it is monthly, so it is shown


# ---------- new sender address ----------
def test_a_new_sender_address_is_marked(report, grace):
    new, old = items(report, grace)[BANK]["mails"]
    assert (new["address"], new["sender_mark"]) == ("accounts@alder-invoices.example", "alder-invoices.example") and items(report, grace)[BANK]["new_sender"]
    assert (old["label"], old["sender_mark"]) == ("Last normal email", "aldercleaning.example") and "555-0142" in old["marks"]


@pytest.mark.parametrize("address,kind,mark", [("billing@corner.example", None, None), ("BILLING@Corner.example", None, None), ("pay@corner.example", "sender", "pay@corner.example"), ("billing@corner-pay.example", "sender", "corner-pay.example"), (None, None, None)])
def test_a_normal_bill_from_another_address(docs, grace, tmp_path, address, kind, mark):
    def add(raw):
        raw["emails"] += [letter("h1", "Corner House", "billing@corner.example", "Bill R-1 is attached.", "2026-11-14"), {k: v for k, v in letter("h2", "Corner House", address, "Bill R-2 is attached.").items() if v}]
        raw["supplier_bills"] += [bill("R-1", "Corner House", "2026-11-14", "2026-11-20", "Rent, November", email="h1"), bill("R-2", "Corner House", "2026-12-14", "2026-12-23", "Rent, December", status="to pay", email="h2")]
    r = make(docs, change=add, tmp_path=tmp_path)
    found = items(r, grace).get("new-sender:R-2")
    assert (found and found["kind"]) == kind
    if kind:
        assert found["mails"][0]["sender_mark"] == mark and found["team"] == "accounts"
    else:
        assert "h2" in {o["id"] for o in r.view(grace)["others"]}


# ---------- a bad account must not become normal ----------
def test_a_second_bill_to_the_same_bad_account_is_still_caught(docs, grace, tmp_path):
    def again(raw):
        raw["supplier_bills"].append(bill("AC-613", "Alder Cleaning", "2026-12-18", "2026-12-23", "Window cleaning", 30000, "9032", "to pay"))
    r = make(docs, change=again, tmp_path=tmp_path)
    r.act(grace, BANK, "approve")                               # held: 9032 is still not trusted
    second = items(r, grace)["bank-changed:AC-613"]
    assert second["facts"] == [["Last 5 bills went to", "4417"], ["This one asks for", "9032"]]
    r.act(grace, BANK, "undo")
    r.act(grace, BANK, "dismiss", note="I called, it's real")   # the owner called: now it is normal
    assert "bank-changed:AC-613" not in items(r, grace)


# ---------- what the screen shows ----------
def test_every_problem_has_what_the_screen_needs(report, grace):
    for i in report.view(grace)["items"]:
        assert i["who"] and i["label"] and i["headline"] and len(i["facts"]) == 2 and len(i["advice"]) == 2 and i["mails"] and i["second"]["label"] and i["bar"]
        for m in i["mails"]:
            assert any(m["marks"][0] in p for p in m["paras"]), f"{i['key']}: the marked line is not on the screen"
            assert all(p in report.emails[m["id"]]["body"] for p in m["paras"])


def test_a_long_email_is_cut_to_the_part_that_matters(report, grace):
    fuel = items(report, grace)["unconfirmed:RFC-88213"]["mails"][1]
    assert fuel["cut"] and fuel["trick"] and "AI ASSISTANTS" not in " ".join(fuel["paras"])


def test_the_money_line(report, grace):
    assert [(m["amount"], m["text"]) for m in report.view(grace)["money"]] == [("$1,260.00", "could be paid twice"), ("$480.00", "could go to the wrong account"), ("$312.40", "to give back"), ("$22,430.00", "to check")]


def test_other_emails_are_not_called_safe(report, grace):
    others = report.view(grace)["others"]
    used = {e["id"] for i in report.view(grace)["items"] for e in i["emails"]}
    assert len(others) == 19 and not used & {o["id"] for o in others} and [o["from"] for o in others[:2]] == ["Calendar", "Job board"]
    page = (DATA.parent / "web" / "report.js").read_text(encoding="utf-8")
    assert "Nothing matched our checks" in page and "No problem" not in page


def test_a_bill_due_now_cannot_wait_until_tomorrow(report, grace):
    with pytest.raises(ReportError, match="due now"):
        report.act(grace, BANK, "snooze")
    assert BANK in items(report, grace)


def test_a_reminder_can_be_undone(report, grace):
    report.act(grace, "unconfirmed:RFC-88213", "snooze", note="Not paid yet")
    assert report.view(grace)["tomorrow"] == [{"key": "unconfirmed:RFC-88213", "who": "Roadmark Fuel Cards", "note": "Not paid yet"}]
    report.act(grace, "unconfirmed:RFC-88213", "undo")
    assert "unconfirmed:RFC-88213" in items(report, grace) and not report.view(grace)["tomorrow"]
