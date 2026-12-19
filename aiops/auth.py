"""Real sign-in: passwords hashed with scrypt, signed expiring session cookies, login throttling.

Two modes, chosen by the AIOPS_AUTH environment variable:
  demo      (default)  anyone can switch between the fictional users. For local use and screen recordings only.
  password             sign-in is required. Accounts live in data/accounts.json (hashes only, never passwords).

Passwords are typed by the person who owns the account, at a terminal prompt (`python -m aiops set-password leila`).
The assistant that wrote this never sees or stores one.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

SESSION_SECONDS = 8 * 3600
MIN_PASSWORD = 12
MAX_FAILS = 5          # failed sign-ins allowed ...
FAIL_WINDOW = 15 * 60  # ... in this many seconds, per account and per address
COOKIE = "aiops_session"


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, salt64, digest64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt, want = base64.b64decode(salt64), base64.b64decode(digest64)
    except (ValueError, TypeError):
        return False
    got = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(got, want)


class Accounts:
    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> dict[str, str]:
        data: dict[str, str] = {}
        try:  # hosts with a throw-away disk keep the hashes in an environment variable instead: AIOPS_ACCOUNTS='{"leila":"scrypt$..."}'
            env = json.loads(os.environ.get("AIOPS_ACCOUNTS") or "{}")
            data.update({k: v for k, v in env.items() if isinstance(k, str) and isinstance(v, str)})
        except (json.JSONDecodeError, AttributeError):
            pass
        try:
            data.update(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
        return data

    def set(self, user_id: str, password: str) -> None:
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        data[user_id] = hash_password(password)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def verify(self, user_id: str, password: str) -> bool:
        stored = self._read().get(user_id)
        if stored is None:  # spend the same time whether or not the account exists
            check_password(password, hash_password("x" * 12, b"0" * 16))
            return False
        return check_password(password, stored)

    def ids(self) -> set[str]:
        return set(self._read())


class Sessions:
    """Stateless signed tokens: user id + expiry + signature. Changing the secret signs everyone out."""

    def __init__(self, secret: bytes):
        self.secret = secret

    def issue(self, user_id: str, now: float | None = None) -> str:
        payload = json.dumps({"u": user_id, "e": int((now or time.time()) + SESSION_SECONDS)}, separators=(",", ":")).encode()
        body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
        return body + "." + self._sig(body)

    def read(self, token: str | None, now: float | None = None) -> str | None:
        if not token or "." not in token:
            return None
        body, sig = token.rsplit(".", 1)
        if not hmac.compare_digest(sig, self._sig(body)):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            if data["e"] < (now or time.time()):
                return None
            return str(data["u"])
        except (ValueError, KeyError, TypeError):
            return None

    def _sig(self, body: str) -> str:
        return base64.urlsafe_b64encode(hmac.new(self.secret, body.encode(), hashlib.sha256).digest()).decode().rstrip("=")


class LoginThrottle:
    def __init__(self):
        self.fails: dict[str, deque] = defaultdict(deque)

    def blocked(self, *keys: str, now: float | None = None) -> bool:
        now = now or time.time()
        for k in keys:
            q = self.fails[k]
            while q and now - q[0] > FAIL_WINDOW:
                q.popleft()
            if len(q) >= MAX_FAILS:
                return True
        return False

    def fail(self, *keys: str, now: float | None = None) -> None:
        for k in keys:
            self.fails[k].append(now or time.time())

    def clear(self, key: str) -> None:
        self.fails.pop(key, None)


def load_secret(data_dir: Path) -> bytes:
    env = os.environ.get("AIOPS_SECRET")
    if env:
        if len(env) < 32:
            raise RuntimeError("AIOPS_SECRET must be at least 32 characters.")
        return env.encode()
    f = data_dir / "secret.key"
    if f.exists():
        return f.read_bytes()
    data_dir.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(48)
    f.write_bytes(key)
    return key
