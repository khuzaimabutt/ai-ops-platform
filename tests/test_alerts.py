"""Alerts: the right things ring, everything else stays quiet, it stops when told, and nothing private leaves for the phone."""
import json
from datetime import date, datetime, timedelta
from urllib.error import URLError

import pytest
from fastapi.testclient import TestClient

from aiops.agent import Agent
from aiops.alerts import Alerts, Ntfy, in_nine, level
from aiops.answer import Assistant
from aiops.app import State
from aiops.audit import Audit
from aiops.corpus import load_corpus
from aiops.db import DB
from aiops.ledger import seed
from aiops.report import Report, ReportError
from aiops.server import create_app
from conftest import DATA, FakeLLM

INBOX = DATA / "inbox" / "december-2026.json"
BANK = "bank-changed:AC-612"


class FakePhone(Ntfy):
    """Real message building, no internet."""

    def __init__(self, path):
        super().__init__(path)
        self.sent, self.pressed, self.down, self.n = [], [], False, 0

    def _open(self, url, body=None):
        if self.down:
            raise OSError("no internet")
        if body:
            self.sent.append(body)
            return json.dumps({"id": "x", "time": 1000})
        out, self.pressed = self.pressed, []
        return "\n".join(json.dumps({"id": f"r{n}", "event": "message", "message": w}) for n, w in enumerate(out))


class World:
    def __init__(self, docs, tmp_path, at="2026-12-20 10:00", hold=True, change=None, phone=True):
        raw = json.loads(INBOX.read_text(encoding="utf-8"))
        for m in raw["emails"]:                                # these tests need two emails that arrive one after the other
            if m["id"] in ("alder-dec", "copper-river"):
                m["arrives_in_demo"] = 1 if m["id"] == "alder-dec" else 2
        if change:
            change(raw)
        path = tmp_path / "inbox.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        self.now, self.db = datetime.fromisoformat(at), DB()
        seed(self.db)
        self.report = Report(self.db, Audit(self.db), docs, path, self.now.date(), hold)
        self.alerts = Alerts(self.report, Audit(self.db), lambda who: FakePhone(tmp_path / f"{who}.txt"), lambda: self.now)
        self.phones = self.alerts.phones
        self.phone = self.phones["owner"]
        if phone:
            self.phone.turn_on()

    def pass_time(self, **kw):
        end = self.now + timedelta(**kw)
        while self.now < end:
            self.now = min(end, self.now + timedelta(seconds=30))
            self.report.today = self.now.date()
            self.alerts.check()

    def rings(self, who="owner"):
        return [m for m in self.phones[who].sent if m["priority"] == 5]


@pytest.fixture(scope="module")
def docs():
    return load_corpus(DATA / "corpus")


@pytest.fixture
def grace(users):
    return users["grace"]


def item(kind, late, amount_c=48000, waiting=None, complaint=False):
    return {"kind": kind, "late": late, "amount_c": amount_c, "waiting": waiting, "complaint": complaint}


@pytest.mark.parametrize("what,want", [
    (item("bank", 0), "ring"), (item("bank", 2), "ring"), (item("bank", -4), "now"),
    (item("duplicate", 0, 150_000), "ring"), (item("duplicate", -3, 150_000), "now"), (item("duplicate", 0, 21450), "nine"),
    (item("check", 1, 2_243_000), "ring"), (item("check", 5, 9000), "nine"), (item("new", -9), "now"), (item("sender", 0), "now"),
    (item("reply", None, 0), "nine"), (item("reply", None, 0, complaint=True), "now"), (item("refund", 55, 31240), "nine"), (item("price", 0), "quiet")])
def test_the_rule_book(what, want):
    assert level(what) == want


@pytest.mark.parametrize("what,monday,want", [
    (item("refund", -2), False, False), (item("refund", -1), False, True), (item("refund", 7), False, True), (item("refund", 8), False, False), (item("refund", 8), True, True),
    (item("reply", None, waiting=6), False, False), (item("reply", None, waiting=7), False, True), (item("price", 0), True, False), (item("bank", 0), True, False), (item("bank", 1), False, True)])
def test_what_goes_in_the_nine_oclock_group(what, monday, want):
    assert in_nine(what, monday) is want


def test_old_problems_do_not_ring_on_day_one(docs, tmp_path):
    w = World(docs, tmp_path)
    w.alerts.check()
    assert not w.rings()                                       # the $22,430 payment was already there


def test_a_new_email_rings_and_nothing_private_is_sent(docs, tmp_path, grace):
    w = World(docs, tmp_path)
    assert not w.alerts.view(grace)["ringing"] and w.alerts.view(grace)["can_arrive"]
    v = w.alerts.arrive(grace)
    assert v["ringing"]["key"] == BANK and len(w.rings()) == 1
    everything = json.dumps(w.phone.sent)
    for private in ("Alder", "480", "9032", "4417", "Harlow", "AC-612"):
        assert private not in everything
    assert not w.alerts.arrive(grace)["can_arrive"]             # the second and last demo email
    with pytest.raises(ReportError):
        w.alerts.arrive(grace)


def test_it_rings_three_times_five_minutes_apart_then_stops(docs, tmp_path, grace):
    w = World(docs, tmp_path)
    w.alerts.arrive(grace)
    w.pass_time(minutes=4)
    assert len(w.rings()) == 1
    w.pass_time(minutes=2)
    assert len(w.rings()) == 2
    w.pass_time(hours=2)
    assert len(w.rings()) == 3 and w.alerts.view(grace)["ringing"] is None
    assert w.alerts.view(grace)["log"][0]["status"] == "missed"


@pytest.mark.parametrize("where", ["page", "phone"])
def test_seen_stops_it_and_later_waits_an_hour(docs, tmp_path, grace, where):
    w = World(docs, tmp_path)
    press = lambda word: w.alerts.answer(grace, word) if where == "page" else w.phone.pressed.append(word)
    w.alerts.arrive(grace)
    press("later")
    w.pass_time(minutes=55)
    assert len(w.rings()) == 1
    w.pass_time(minutes=7)
    assert len(w.rings()) == 2
    press("seen")
    w.pass_time(hours=3)
    assert len(w.rings()) == 2


def test_dealing_with_the_bill_stops_the_ringing(docs, tmp_path, grace):
    w = World(docs, tmp_path)
    w.alerts.arrive(grace)
    w.report.act(grace, BANK, "approve")
    assert w.alerts.view(grace)["ringing"] is None
    w.pass_time(hours=1)
    assert len(w.rings()) == 1


def test_no_ringing_at_night_except_the_demo_button(docs, tmp_path, grace):
    w = World(docs, tmp_path, at="2026-12-20 22:30")
    w.report.arrive()                                          # arrives by itself, not through the button
    w.pass_time(minutes=20)
    assert not w.rings()
    w.now, w.report.today = datetime(2026, 12, 21, 7, 58), date(2026, 12, 21)
    w.alerts.check()
    assert not w.rings()
    w.pass_time(minutes=3)                                     # 8 AM comes
    assert len(w.rings()) == 1
    other = tmp_path / "b"
    other.mkdir()
    n = World(docs, other, at="2026-12-20 23:00")
    n.alerts.arrive(grace)
    assert len(n.rings()) == 1


def test_it_notifies_early_then_rings_on_the_due_day(docs, tmp_path, grace):
    w = World(docs, tmp_path, at="2026-12-18 12:00")
    w.report.arrive()
    w.alerts.check()
    assert not w.rings() and "Something new needs a look today." in [m["message"] for m in w.phone.sent]
    w.pass_time(hours=44)                                      # to 8 AM on the due day
    assert len(w.rings()) == 1


def test_one_group_message_at_nine(docs, tmp_path):
    w = World(docs, tmp_path, at="2026-12-21 08:00")           # a Monday, so older items are included too
    w.pass_time(minutes=59)
    assert not w.phone.sent
    w.pass_time(hours=5)
    assert len(w.phone.sent) == 1 and "need a look today" in w.phone.sent[0]["message"] and w.phone.sent[0]["priority"] == 3


def test_a_first_bill_from_an_unknown_company_is_shown(docs, tmp_path, grace):
    def add(raw):
        raw["emails"].append({"id": "n1", "arrives_in_demo": True, "thread": "n1", "date": "2026-12-19", "from": "Northgate Supplies", "to": "Harlow & Pine", "subject": "Invoice", "body": "Invoice NG-1 is attached."})
        raw["supplier_bills"].append({"id": "NG-1", "vendor": "Northgate Supplies", "item": "Chairs", "description": "Chairs", "issued": "2026-12-19", "due": "2027-01-10", "quantity": 1, "unit_price_c": 9000, "bank_last4": "1111", "status": "to pay", "email": "n1"})
    w = World(docs, tmp_path, change=add)
    w.report.arrive()
    assert next(i for i in w.report.view(grace)["items"] if i["kind"] == "new")["emails"][0]["quote"] == "Invoice NG-1 is attached."
    w.alerts.check()
    assert [m["priority"] for m in w.phone.sent if m["priority"] == 3]


def test_no_internet_is_shown_and_it_does_not_ring_forever(docs, tmp_path, grace):
    w = World(docs, tmp_path)
    w.phone.down = True
    v = w.alerts.arrive(grace)
    assert v["ringing"] and "could not be sent" in v["phones"][0]["error"]
    w.pass_time(hours=1)
    assert w.alerts.view(grace)["ringing"] is None


@pytest.mark.parametrize("cuts,arrives", [(4, True), (5, False)])
def test_a_cut_connection_is_tried_again(tmp_path, monkeypatch, cuts, arrives):
    calls = []

    class Reply:
        __enter__ = lambda self: self
        __exit__ = lambda self, *a: None
        read = lambda self, n: b'{"time": 5}'

    def open_(req, timeout):
        calls.append(req)
        if len(calls) <= cuts:
            raise URLError(ConnectionResetError())
        return Reply()
    monkeypatch.setattr("aiops.alerts.urllib.request.urlopen", open_)
    monkeypatch.setattr("aiops.alerts.time.sleep", lambda s: None)
    phone = Ntfy(tmp_path / "c.txt")
    phone.turn_on()
    assert phone.send("x", loud=True) is arrives and len(calls) == 5 and bool(phone.error) is not arrives


def test_phone_is_off_until_the_owner_turns_it_on(docs, tmp_path, grace, users):
    w = World(docs, tmp_path, phone=False)
    assert w.alerts.arrive(grace)["ringing"] and not w.phone.sent
    with pytest.raises(ReportError):
        w.alerts.set_phone(grace, "test")
    with pytest.raises(PermissionError):
        w.alerts.set_phone(users["leila"], "on")
    channel = w.alerts.set_phone(grace, "on")["phones"][0]["channel"]
    assert len(channel) > 30 and w.alerts.set_phone(grace, "test") and w.phone.sent[-1]["topic"] == channel
    assert not w.alerts.set_phone(grace, "off")["phones"][0]["on"]


@pytest.mark.parametrize("ms", [0, 900, 940, 970, 990])
def test_it_rings_at_once_even_as_the_second_changes(docs, tmp_path, grace, ms):
    w = World(docs, tmp_path)
    at = [datetime(2026, 12, 20, 10, 0, 0, ms * 1000)]

    def moving_clock():
        at[0] += timedelta(milliseconds=30)
        return at[0]
    w.alerts.clock = moving_clock
    assert w.alerts.arrive(grace)["ringing"]


# ---------- teams ----------
def test_the_right_team_rings_and_only_that_team(docs, tmp_path, grace):
    w = World(docs, tmp_path)
    for p in w.phones.values():
        p.turn_on()
    assert len({p.topic for p in w.phones.values()}) == 3        # one private channel each
    w.alerts.arrive(grace)
    w.alerts.answer(grace, "seen")
    v = w.alerts.arrive(grace)
    assert v["ringing"]["title"] == "Two offices got the same bill" and v["ringing"]["team"] == "Accounts" and v["ringing"]["team_phone"]
    assert len(w.rings("accounts")) == 2 and not w.rings("clients") and not w.rings("owner")


def test_the_owner_rings_when_the_team_does_not_answer(docs, tmp_path, grace):
    w = World(docs, tmp_path)
    w.phones["accounts"].turn_on()
    w.alerts.arrive(grace)
    w.pass_time(minutes=14)
    assert len(w.rings("accounts")) == 3 and not w.rings()
    w.pass_time(hours=1)
    assert [m["message"] for m in w.rings()] == ["Nobody answered an urgent alert. Please open the report."] and len(w.rings("accounts")) == 3


def test_a_team_can_only_answer_its_own_alerts(docs, tmp_path, grace):
    w = World(docs, tmp_path)
    w.phones["accounts"].turn_on()
    w.phones["clients"].turn_on()
    w.alerts.arrive(grace)
    w.phones["clients"].pressed.append("seen")
    w.pass_time(minutes=6)
    assert w.alerts.view(grace)["ringing"] and len(w.rings("accounts")) == 2
    w.phones["accounts"].pressed.append("seen")
    w.pass_time(minutes=1)
    assert not w.alerts.view(grace)["ringing"]


def test_the_nine_oclock_message_is_split_by_team(docs, tmp_path):
    w = World(docs, tmp_path, at="2026-12-21 08:50")
    w.phones["clients"].turn_on()
    w.pass_time(hours=2)
    assert len(w.phones["clients"].sent) == 1 and len(w.phone.sent) == 1


def test_every_kind_of_problem_has_a_team(docs, tmp_path, grace):
    w = World(docs, tmp_path, hold=False)
    assert all(i["team"] for i in w.report.view(grace)["items"])


def test_through_the_website(index, users, docs, tmp_path):
    db = DB()
    llm, ledger, audit = FakeLLM({}), seed(db), Audit(db)
    app = create_app(State(db, index, users, docs, ledger, audit, Assistant(index, llm, mode="bm25"), Agent(db, ledger, audit, index, llm, users), llm), auth_mode="demo", data_dir=tmp_path)
    app.state.alerts.phones = {k: FakePhone(tmp_path / f"{k}.txt") for k in app.state.alerts.phones}
    client, h = TestClient(app), {"X-Demo-User": "grace"}
    assert client.get("/api/alerts", headers={"X-Demo-User": "leila"}).status_code == 403 and client.post("/api/demo/arrive", json={}, headers={"X-Demo-User": "leila"}).status_code == 403
    assert client.get("/api/report/bill/CL-884", headers=h).status_code == 404            # not here yet
    assert client.post("/api/demo/arrive", json={}, headers=h).json()["ringing"]["key"] == "double-bill:CL-884"
    assert client.get("/api/report/bill/CL-884", headers=h).status_code == 200
    assert client.post("/api/alerts/answer", json={"answer": "seen"}, headers=h).status_code == 200 and not client.get("/api/alerts", headers=h).json()["ringing"]
    on = client.post("/api/alerts/phone", json={"who": "accounts", "action": "on"}, headers=h).json()["phones"]
    assert [p["on"] for p in on] == [False, True, False] and client.post("/api/alerts/phone", json={"who": "nobody", "action": "on"}, headers=h).status_code == 404
    assert client.post("/api/demo/arrive", json={}, headers=h).status_code == 400
    assert client.post("/api/demo/reset", json={}, headers=h).status_code == 200 and client.get("/api/alerts", headers=h).json()["can_arrive"]
    assert client.post("/api/demo/arrive", json={}, headers=h).json()["ringing"]["team"] == "Accounts"
