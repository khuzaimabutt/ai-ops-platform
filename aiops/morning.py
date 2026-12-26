"""Sends the morning email. It is the only thing this app can send, and it can only go to one address: the owner's own, the one they connected.

Off until the owner turns it on. It uses the same app password and an encrypted connection, once a day after 8 AM. If the computer was off
at 8, it goes out when the computer is on again, until noon.
"""
from __future__ import annotations

import re
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from .mailbox import MailError

SERVERS = {"imap.gmail.com": "smtp.gmail.com", "imap.mail.yahoo.com": "smtp.mail.yahoo.com", "imap.mail.me.com": "smtp.mail.me.com", "imap.aol.com": "smtp.aol.com", "imap.zoho.com": "smtp.zoho.com",
           "imap.fastmail.com": "smtp.fastmail.com", "imap.gmx.com": "mail.gmx.com"}
FROM, UNTIL, RETRY = 8, 12, timedelta(minutes=10)
ME = "[127.0.0.1]"                   # what it calls itself to the mail server, so the computer's name is not in the email


def no_links(text: str) -> str:
    """Company names come from strangers' emails. Mail programs turn "evil.example" into a link, and a link in an email from yourself looks safe."""
    return re.sub(r"\.(?=[^\W\d_])", ". ", re.sub(r"://|@", " ", text))


def write(address: str, subject: str, body: str) -> EmailMessage:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = formataddr(("What needs you", address)), address, re.sub(r"\s+", " ", subject)
    m["Date"], m["Message-ID"], m["Auto-Submitted"] = formatdate(localtime=True), make_msgid(domain=address.rsplit("@", 1)[-1]), "auto-generated"
    m.set_content(no_links(body) + "\n\nThis email is from the app on your own computer. You can turn it off there, under Morning email.\n")
    return m


def deliver(address: str, password: str, host: str, m: EmailMessage, ports: tuple[int, int] = (465, 587), context: ssl.SSLContext | None = None) -> None:
    """Port 465 first, then 587. Both are encrypted before the password is sent, or nothing is sent at all."""
    safe = context or ssl.create_default_context()
    box = None
    try:
        try:
            box = smtplib.SMTP_SSL(host, ports[0], ME, timeout=15, context=safe)
        except ssl.SSLCertVerificationError:
            raise
        except (OSError, smtplib.SMTPException):
            box = smtplib.SMTP(host, ports[1], ME, timeout=15)
            box.starttls(context=safe)
        box.login(address, password)
        box.send_message(m, address, [address])
    except smtplib.SMTPAuthenticationError:
        raise MailError("The mail server did not accept the password for sending. Make a new app password and connect again.") from None
    except ssl.SSLError:
        raise MailError(f"The mail server {host} could not prove who it is, so nothing was sent.") from None
    except (OSError, smtplib.SMTPException, UnicodeEncodeError):
        raise MailError(f"Could not send through {host}. Check the internet connection.") from None
    finally:
        try:
            if box:
                box.quit()
        except (OSError, smtplib.SMTPException):
            pass                                       # the email was already accepted or refused before this


class Morning:
    def __init__(self, settings, report, audit, user, clock=datetime.now, deliver=deliver) -> None:
        self.settings, self.report, self.audit, self.user, self.clock, self.deliver = settings, report, audit, user, clock, deliver
        self.error, self._next = "", datetime.min

    @property
    def can(self) -> bool:
        return self.settings.values.get("source") == "imap"

    @property
    def on(self) -> bool:
        return self.can and bool(self.settings.values.get("morning"))

    @property
    def host(self) -> str:
        v = self.settings.values
        return v.get("smtp") or SERVERS.get(v.get("host") or "") or re.sub(r"^imap\.", "smtp.", v.get("host") or "")

    def send(self) -> None:
        address, password = self.settings.values["address"], self.settings.password()
        if not password:
            raise MailError("The saved password could not be opened. Please connect again.")
        m = self.report.morning_email(self.user())
        self.deliver(address, password, self.host, write(address, m["subject"], m["body"].replace(" Nothing has been changed or sent.", "")))
        self.settings.save(morning_sent=self.report.today.isoformat())
        self.audit.log("owner", "morning_email_sent")

    def turn(self, on: bool, host: str = "") -> None:
        """Turning it on sends the first one straight away, so the owner sees at once that it works. If that fails, it stays off."""
        if not self.can:
            raise MailError("This only works with a connected mail account.")
        if on:
            if host:
                self.settings.save(smtp=host)
            self.send()
        self.error = ""
        self.settings.save(morning=on)
        self.audit.log("owner", "morning_email_on" if on else "morning_email_off")

    def check(self, fresh: bool) -> None:
        """Called now and then. `fresh`: the inbox was read since the computer came on, so last night's email is in it."""
        now = self.clock()
        if not self.on or not fresh or not FROM <= now.hour < UNTIL or now < self._next or self.settings.values.get("morning_sent") == self.report.today.isoformat():
            return
        try:
            self.send()
            self.error = ""
        except MailError as e:
            self.error, self._next = str(e), now + RETRY

    def view(self) -> dict:
        v = self.settings.values
        return {"can": self.can, "on": self.on, "to": v.get("address") if self.can else None, "host": self.host if self.can else "", "known": self.can and (v.get("host") or "") in SERVERS, "sent": v.get("morning_sent"), "error": self.error}
