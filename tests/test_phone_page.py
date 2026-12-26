"""The owner's page on their phone: off until they turn it on, one code for one phone, and a phone can look and decide but not change the setup."""
import json
import re
import socket
import time
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient

from aiops import sample_mail
from aiops.phone import home_address, kind

from test_live import TODAY, App

HOME, IPHONE = "192.168.1.20", "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X)"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr("aiops.mailbox.text_of", lambda data, name: "")                                       # reading pictures is slow, and tested elsewhere
    monkeypatch.setattr("aiops.phone.Door._listen", lambda self, ip: (setattr(self, "ip", ip), self.tell(f"http://{ip}:{self.port}/report")))      # no real network here
    sample_mail.write(tmp_path / "mail", TODAY)
    where = {"ip": HOME}
    app = App(tmp_path / "data", find=lambda: where["ip"]).folder(tmp_path / "mail")
    app.where, app.door = where, app.app.state.door
    return app


def phone(app, host=HOME, agent=IPHONE):
    return TestClient(app.app, base_url=f"http://{host}:8131", headers={"user-agent": agent})


def turn(app, action, **more):
    return app.web.post("/api/phone", json={"action": action, **more})


def let_in(app):
    code = turn(app, "on").json()["code"]["link"].split("#")[1]
    p = phone(app)
    assert p.post("/api/pair", json={"code": code}).status_code == 200
    return p


def test_it_is_closed_until_the_owner_opens_it(app):
    assert phone(app).get("/report").status_code == 403 and phone(app).get("/api/report").status_code == 403
    assert app.web.get("/api/phone").json() == {"on": False, "moved": False, "address": "", "phones": []}
    r = turn(app, "on").json()
    assert r["on"] and r["address"] == f"{HOME}:8131" and re.fullmatch(rf"http://{HOME}:8131/pair#[\w-]{{22}}", r["code"]["link"]) and len(r["code"]["rows"]) == 33
    assert phone(app).get("/report").status_code == 200 and phone(app).get("/pair").status_code == 200      # the empty page, without any email
    no = phone(app).get("/api/report")
    assert no.status_code == 401 and "scan the code" in no.json()["detail"]


def test_a_phone_looks_and_decides_but_does_not_change_the_setup(app):
    p = let_in(app)
    assert {i["key"] for i in p.get("/api/report").json()["items"]} == app.keys()
    seen = p.get("/api/inbox").json()
    assert seen["on_phone"] and seen["folder"] == "" and str(app.reader.settings.folder) not in json.dumps({k: v for k, v in seen.items() if k != "name"})
    assert p.post("/api/report/act", json={"key": "bank-changed:MC-541", "action": "approve"}).status_code == 200 and "bank-changed:MC-541" not in app.keys()
    assert p.post("/api/report/act", json={"key": "bank-changed:MC-541", "action": "undo"}).status_code == 200
    paths = [r.path for r in app.app.routes if "POST" in getattr(r, "methods", ()) or ()]
    assert len(paths) > 12
    for path in set(paths) - {"/api/report/act", "/api/alerts/answer", "/api/alerts/phone", "/api/inbox/check", "/api/pair"}:
        assert p.post(path, json={}).status_code == 403, path
    assert p.get("/api/phone").status_code == 403 and p.get("/start/k").status_code == 404 and p.get("/openapi.json").status_code == 404
    assert app.reader.connected


def test_a_code_works_once_and_not_for_long(app):
    code = turn(app, "on").json()["code"]["link"].split("#")[1]
    assert phone(app).post("/api/pair", json={"code": "wrong"}).status_code == 400
    assert phone(app).post("/api/pair", json={"code": code}).status_code == 200
    assert phone(app).post("/api/pair", json={"code": code}).status_code == 400
    code = turn(app, "code").json()["code"]["link"].split("#")[1]
    now = app.door.clock()
    app.door.clock = lambda: now + 601
    assert phone(app).post("/api/pair", json={"code": code}).status_code == 400
    assert [x["name"] for x in app.web.get("/api/phone").json()["phones"]] == ["iPhone"]


def test_a_removed_phone_is_out_and_no_key_is_kept_in_the_settings(app):
    p = let_in(app)
    kept = app.reader.settings.file.read_text(encoding="utf-8")
    assert p.cookies["inbox_phone"] not in kept and "hash" not in json.dumps(app.web.get("/api/phone").json())
    (one,) = app.web.get("/api/phone").json()["phones"]
    turn(app, "remove", id=one["id"])
    assert p.get("/api/report").status_code == 401


def test_the_computers_own_key_is_useless_on_the_wifi(app):
    turn(app, "on")
    p = phone(app)
    p.cookies.set("inbox_key", "k")
    assert p.get("/api/report").status_code == 401
    assert p.get("/api/report", headers={"host": "127.0.0.1:8130"}).status_code == 403                       # saying it is this computer does not help
    assert p.get("/report", headers={"host": "evil.example:8131"}).status_code == 403                        # nor does a website that points its name here
    assert app.web.get("/api/report", headers={"host": f"{HOME}:8131"}).status_code == 403


def test_it_closes_on_another_network_and_opens_again_at_home(app):
    p = let_in(app)
    app.where["ip"] = "10.4.0.9"
    app.door.keep()
    assert not app.door.on and p.get("/api/report").status_code == 403 and app.web.get("/api/phone").json()["moved"]
    app.where["ip"] = HOME
    app.door.keep()
    assert app.door.on and p.get("/api/report").status_code == 200
    app.where["ip"] = ""
    r = turn(app, "on")
    assert r.status_code == 400 and "same Wi-Fi" in r.json()["detail"]


def test_off_and_disconnect_close_it_for_good(app):
    p = let_in(app)
    assert app.app.state.alerts.phones["owner"].page_url == f"http://{HOME}:8131/report"                     # pressing the notification opens the page
    turn(app, "off")
    app.door.keep()
    assert not app.door.on and p.get("/api/report").status_code == 403 and app.app.state.alerts.phones["owner"].page_url == ""
    turn(app, "on")
    app.web.post("/api/inbox/disconnect", json={})
    app.door.keep()
    assert not app.door.on and app.web.get("/api/phone").json()["phones"] == [] and not app.reader.settings.file.exists()
    assert turn(app, "on").status_code == 400                                                                # nothing to show without an inbox


def test_it_really_answers_on_a_second_address(tmp_path):
    """The real thing, but only on this computer: a second server with the same app, that starts and stops."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    app = App(tmp_path / "d", find=lambda: "127.0.0.1", port=free - 1)
    app.reader.settings.save(source="folder", first_read=True)
    code = turn(app, "on").json()["code"]["link"].split("#")[1]
    base = f"http://127.0.0.1:{free}"
    for _ in range(50):
        try:
            assert b'"inbox"' in urllib.request.urlopen(base + "/api/health", timeout=2).read()
            break
        except urllib.error.URLError:
            time.sleep(0.1)
    ask = urllib.request.Request(base + "/api/pair", json.dumps({"code": code}).encode(), {"Content-Type": "application/json", "User-Agent": "Android 16"})
    cookie = urllib.request.urlopen(ask, timeout=5).headers["set-cookie"].split(";")[0]
    assert json.load(urllib.request.urlopen(urllib.request.Request(base + "/api/mode", headers={"Cookie": cookie}), timeout=5)) == {"mode": "live"}
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(base + "/api/mode", timeout=5)
    app.app.state.door.stop()
    with pytest.raises(OSError):
        urllib.request.urlopen(base + "/api/health", timeout=2)


def test_names_and_addresses():
    assert [kind(x) for x in (IPHONE, "Mozilla/5.0 (Linux; Android 16; Pixel 10)", "Mozilla/5.0 (iPad; CPU OS 19)", "curl")] == ["iPhone", "Android phone", "iPad", "Another device"]
    assert home_address() == "" or re.fullmatch(r"(10|172|192)\.[\d.]+", home_address())
