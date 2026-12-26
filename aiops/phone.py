"""Opens the owner's page on their phone, over the Wi-Fi it shares with this computer. Off until the owner turns it on.

This computer then also answers on its own address on that Wi-Fi. A phone gets in only after its camera saw the code on the computer's screen.
A code works once and for ten minutes. From a phone you can look, decide and answer alerts, and nothing else: connecting, erasing, the bank file
and adding phones stay on the computer. The way between phone and computer is not encrypted, and the page says so before it is turned on.
"""
from __future__ import annotations

import hashlib
import ipaddress
import secrets
import socket
import threading
import time

from .qr import rows

CODE_SECONDS, MOST = 600, 5
PAGES = ("/", "/report", "/pair")
MAY = {"/api/report/act", "/api/alerts/answer", "/api/alerts/phone", "/api/inbox/check"}       # everything a phone may change


class PhoneError(RuntimeError):
    """Safe to show the user."""


def home_address() -> str:
    """This computer's address on the network it uses, when that is a private one such as home Wi-Fi. Asking for it sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = ipaddress.ip_address(s.getsockname()[0])
        except (OSError, ValueError):
            return ""
    return str(ip) if ip.is_private and not ip.is_loopback and not ip.is_link_local else ""


def kind(agent: str) -> str:
    return next((name for word, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone")) if word in agent), "Another device")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


class Door:
    def __init__(self, settings, port: int, find=home_address, clock=time.monotonic) -> None:
        self.settings, self.port, self.find, self.clock = settings, port, find, clock
        self.app, self.ip, self.tell = None, "", lambda link: None      # tell: who else wants to know the link of the page
        self._server, self._thread, self._code, self._until, self._lock = None, None, "", 0.0, threading.RLock()

    # ---------- open and closed ----------
    @property
    def wanted(self) -> str:
        return self.settings.values.get("door") or ""

    @property
    def on(self) -> bool:
        return bool(self.ip)

    def _listen(self, ip: str) -> None:
        import uvicorn

        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((ip, self.port))
        except OSError:
            s.close()
            raise PhoneError(f"Another program is using port {self.port} on this computer.") from None
        self._server = uvicorn.Server(uvicorn.Config(self.app, log_level="warning", lifespan="off"))      # the reader and the alerts already run once
        self._thread = threading.Thread(target=self._server.run, kwargs={"sockets": [s]}, name="phone", daemon=True)
        self._thread.start()
        self.ip = ip
        self.tell(f"http://{ip}:{self.port}/report")

    def _stop(self) -> None:
        if self._server:
            self._server.should_exit = self._server.force_exit = True
            self._thread.join(5)
        self._server, self._thread, self.ip, self._code = None, None, "", ""
        self.tell("")

    def open(self) -> None:
        with self._lock:
            ip = self.find()
            if not ip:
                raise PhoneError("This computer is not on a home or office network. Connect it to the same Wi-Fi as your phone.")
            if ip != self.ip:
                self._stop()
                self._listen(ip)
            self.settings.save(door=ip)

    def close(self) -> None:
        with self._lock:
            self._stop()
            if "door" in self.settings.values:
                self.settings.save(door=None)

    def stop(self) -> None:
        """The app is closing. It opens again next time, on the same network."""
        with self._lock:
            self._stop()

    def keep(self) -> None:
        """Called now and then: open only while this computer has the address it had when the owner turned this on, so not in a café."""
        with self._lock:
            here = self.wanted and self.find() == self.wanted
            if here and not self.on:
                self._listen(self.wanted)
            elif self.on and not here:
                self._stop()

    # ---------- letting a phone in ----------
    def code(self) -> dict:
        with self._lock:
            if not self.on:
                raise PhoneError("Turn this on first.")
            self._code, self._until = secrets.token_urlsafe(16), self.clock() + CODE_SECONDS
            link = f"http://{self.ip}:{self.port}/pair#{self._code}"      # what follows # is never sent to a server, so it stays out of every log
            return {"link": link, "rows": rows(link), "minutes": CODE_SECONDS // 60}

    def pair(self, code: str, agent: str, day: str) -> str:
        with self._lock:
            if not self._code or self.clock() > self._until or not secrets.compare_digest(_hash(code), _hash(self._code)):
                raise PhoneError("This code is old or was already used. Make a new one on the computer.")
            self._code, key = "", secrets.token_urlsafe(32)
            phones = [*self.settings.values.get("phones", []), {"id": secrets.token_hex(4), "name": kind(agent), "since": day, "hash": _hash(key)}]
            self.settings.save(phones=phones[-MOST:])
            return key

    def knows(self, key: str) -> bool:
        return bool(key) and any(secrets.compare_digest(p["hash"], _hash(key)) for p in self.settings.values.get("phones", []))

    def remove(self, pid: str) -> None:
        with self._lock:
            self.settings.save(phones=[p for p in self.settings.values.get("phones", []) if p["id"] != pid])

    def view(self) -> dict:
        return {"on": self.on, "moved": bool(self.wanted) and not self.on, "address": f"{self.ip}:{self.port}" if self.on else "",
                "phones": [{k: p[k] for k in ("id", "name", "since")} for p in self.settings.values.get("phones", [])]}

    # ---------- the guard ----------
    def refuse(self, method: str, path: str, host: str, key: str) -> tuple[int, str] | None:
        """Why a request that came over the Wi-Fi is turned away, or nothing."""
        if not self.on or host != f"{self.ip}:{self.port}":
            return 403, "Unknown host"
        if path in PAGES or path.startswith("/static/") or path == "/api/health" or (method, path) == ("POST", "/api/pair"):
            return None
        if not path.startswith("/api/"):
            return 404, "Not found."
        if not self.knows(key):
            return 401, "On the computer, open Inbox, then “Open on your phone”, and scan the code."
        if path.startswith("/api/phone") or (method != "GET" and path not in MAY):
            return 403, "Do this on the computer."
        return None
