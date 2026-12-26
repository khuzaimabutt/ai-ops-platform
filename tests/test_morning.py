"""The morning email: only to the owner's own address, only encrypted, only when they turned it on, once a day."""
import email
import email.policy
import ssl
from datetime import date, datetime

import pytest

from aiops.mailbox import MailError
from aiops.morning import SERVERS, deliver, no_links, write
from aiops.sample_mail import ME, emails

from fake_smtp import Smtp, certificate
from test_live import App


@pytest.fixture(autouse=True)
def no_picture_reading(monkeypatch):
    monkeypatch.setattr("aiops.mailbox.text_of", lambda data, name: "")


@pytest.fixture
def app(tmp_path):
    """An app that thinks it reads a mail account. What it would send is kept in `sent`, or refused with `app.fail`."""
    sent = []

    def send(address, password, host, m):
        if app.fail:
            raise MailError(app.fail)
        sent.append((address, password, host, m))

    folder = tmp_path / "mail"
    folder.mkdir()
    for n, raw in enumerate(emails(date(2026, 12, 26)).values()):
        (folder / f"{n}.eml").write_bytes(raw)
    app = App(tmp_path / "data", send=send).folder(folder)
    app.sent, app.fail, app.morning = sent, "", app.app.state.morning
    app.reader.settings.save(source="imap", address=ME, host="imap.gmail.com")
    app.reader.settings.keep_password("app-password")
    app.at = lambda hour, day=26: setattr(app.morning, "clock", lambda: datetime(2026, 12, day, hour, 5)) or setattr(app, "now", date(2026, 12, day))
    return app


def turn(app, on, **more):
    return app.web.post("/api/inbox/morning", json={"on": on, **more})


def test_nothing_is_sent_until_it_is_turned_on_and_then_one_comes_at_once(app):
    app.at(9)
    app.morning.check(True)
    assert app.sent == [] and app.web.get("/api/inbox").json()["morning"]["on"] is False
    now = turn(app, True).json()["morning"]
    assert now["on"] and now["to"] == ME and now["sent"] == "2026-12-26" and len(app.sent) == 1
    (address, password, host, m), = app.sent
    assert (address, password, host) == (ME, "app-password", "smtp.gmail.com") and m["To"] == ME and m["Cc"] is None and m["Bcc"] is None
    assert m["Subject"].endswith("Dec 26") and "NEEDS YOU NOW" in m.get_content() and "Marsh Cleaning" in m.get_content()
    app.morning.check(True)
    assert len(app.sent) == 1                                # not twice on one day


def test_the_next_ones_come_once_every_morning(app):
    turn(app, True)
    for hour, fresh, total in ((7, True, 1), (8, False, 1), (8, True, 2), (9, True, 2), (11, True, 2)):
        app.at(hour, 27)
        app.morning.check(fresh)
        assert len(app.sent) == total, (hour, fresh)
    app.at(13, 28)                                           # the computer was off all morning: a morning email in the afternoon is no use
    app.morning.check(True)
    assert len(app.sent) == 2
    turn(app, False)
    app.at(8, 29)
    app.morning.check(True)
    assert len(app.sent) == 2


def test_when_sending_fails_it_says_so_and_stays_off(app):
    app.fail = "The mail server did not accept the password for sending."
    r = turn(app, True)
    assert r.status_code == 400 and "did not accept" in r.json()["detail"] and not app.morning.on
    app.fail = ""
    turn(app, True)
    app.fail = "Could not send."
    app.at(8, 27)
    app.morning.check(True)
    assert app.web.get("/api/inbox").json()["morning"]["error"] == "Could not send."
    app.fail = ""
    app.morning.check(True)
    assert len(app.sent) == 1                                # it waits ten minutes before it tries again
    app.morning.clock = lambda: datetime(2026, 12, 27, 8, 20)
    app.morning.check(True)
    assert len(app.sent) == 2 and app.web.get("/api/inbox").json()["morning"]["error"] == ""


def test_a_folder_of_emails_cannot_send_and_another_account_starts_with_it_off(app, tmp_path):
    turn(app, True)
    r = app.web.post("/api/inbox/folder", json={"folder": str(tmp_path / "mail"), "address": "new@brightdesk.example", "owner": "Sam"})
    assert r.json()["morning"] == {"can": False, "on": False, "to": None, "host": "", "known": False, "sent": None, "error": ""}
    assert turn(app, True).status_code == 400 and len(app.sent) == 1


def test_a_company_server_can_be_typed(app):
    app.reader.settings.save(host="imap.brightdesk.example")
    assert app.web.get("/api/inbox").json()["morning"]["host"] == "smtp.brightdesk.example"
    assert turn(app, True, host="not a server").status_code == 400
    assert turn(app, True, host="mail.brightdesk.example").status_code == 200 and app.sent[0][2] == "mail.brightdesk.example"


def test_a_strangers_name_cannot_become_a_link():
    m = write(ME, "1 thing needs you now\r\nBcc: thief@evil.example", "- www.evil.example/pay https://evil.example a@evil.example is new to you ($480.00)")
    assert m["Bcc"] is None and "\n" not in m["Subject"]
    text = m.get_content()
    assert "$480.00" in text and not any(x in text for x in ("evil.example", "://", "@", "www.evil"))
    assert no_links("St. Mary, 3.5 hours, Dec. 26") == "St. Mary, 3.5 hours, Dec. 26"


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    cert, key = certificate(tmp_path_factory.mktemp("cert"))
    server, client = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER), ssl.create_default_context(cafile=str(cert))
    server.load_cert_chain(cert, key)
    return server, client


@pytest.mark.parametrize("start", ["tls", "starttls"])
def test_it_is_really_sent_and_only_encrypted(tls, start):
    box = Smtp("pw", tls[0], start)
    ports = (box.port, box.port)
    deliver(ME, "pw", "127.0.0.1", write(ME, "Two things need you", "Zoë waits for a reply"), ports, tls[1])
    (raw,) = box.mails
    m = email.message_from_bytes(raw, policy=email.policy.default)
    assert m["To"] == ME and m["Subject"] == "Two things need you" and "Zoë waits" in m.get_content()
    said = [x.split(" ", 1) for x in box.log]
    assert all(how == "safe" for how, w in said if w.upper().startswith(("AUTH", "MAIL", "RCPT", "DATA"))) and [w.lower() for _, w in said if w.startswith("RCPT")] == [f"rcpt to:<{ME}>"]
    with pytest.raises(MailError, match="did not accept"):
        deliver(ME, "wrong", "127.0.0.1", write(ME, "x", "y"), ports, tls[1])


def test_the_password_is_never_sent_open_or_to_a_stranger(tls):
    plain = Smtp("pw", None, "plain")
    with pytest.raises(MailError, match="Could not send"):
        deliver(ME, "pw", "127.0.0.1", write(ME, "x", "y"), (plain.port, plain.port), tls[1])
    other = Smtp("pw", tls[0], "tls")
    with pytest.raises(MailError, match="could not prove"):
        deliver(ME, "pw", "127.0.0.1", write(ME, "x", "y"), (other.port, other.port))                         # a certificate nobody vouches for
    assert not any("AUTH" in x for x in plain.log + other.log)


def test_every_known_mail_server_has_one_for_sending():
    from aiops.mailbox import HOSTS

    assert set(HOSTS.values()) == set(SERVERS)
