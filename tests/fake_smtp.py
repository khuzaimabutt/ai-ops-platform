"""A small mail server for sending, on this computer only. It writes down every command, and can speak encrypted with a certificate made for the test."""
import base64
import re
import shutil
import socket
import ssl
import subprocess
import threading
from pathlib import Path


def certificate(folder: Path) -> tuple[Path, Path]:
    """Made anew for each run by openssl, which is part of Linux and of Git for Windows."""
    program = shutil.which("openssl") or next(str(p) for p in map(Path, ("C:/Program Files/Git/usr/bin/openssl.exe", "C:/Program Files/Git/mingw64/bin/openssl.exe")) if p.exists())
    key, cert = folder / "key.pem", folder / "cert.pem"
    subprocess.run([program, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
    return cert, key


class Smtp:
    def __init__(self, password: str, tls: ssl.SSLContext | None = None, start: str = "tls") -> None:
        """start: tls from the first moment, starttls on request, or plain (no encryption on offer)."""
        self.password, self.tls, self.start, self.log, self.mails = password, tls, start, [], []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(c,), daemon=True).start()

    def _talk(self, c: socket.socket) -> None:
        try:
            safe = self.start == "tls"
            if safe:
                c = self.tls.wrap_socket(c, server_side=True)
            f = c.makefile("rwb")
            say = lambda t: (f.write(t.encode() + b"\r\n"), f.flush())
            say("220 test")
            while line := f.readline():
                word = line.decode("latin-1").strip()
                word = re.sub(r"^\w+", lambda m: m.group().upper(), word)
                self.log.append(("safe " if safe else "open ") + word)
                if word.startswith("EHLO"):
                    say("250-test\r\n" + ("250-STARTTLS\r\n" if self.start == "starttls" and not safe else "") + "250 AUTH PLAIN")
                elif word == "STARTTLS" and self.start == "starttls":
                    say("220 go")
                    c, safe = self.tls.wrap_socket(c, server_side=True), True
                    f = c.makefile("rwb")
                elif word.startswith("AUTH PLAIN"):
                    say("235 ok" if base64.b64decode(word.split()[2]).split(b"\0")[2].decode() == self.password else "535 no")
                elif word == "DATA":
                    say("354 go")
                    text = b""
                    while (part := f.readline()) != b".\r\n":
                        text += part
                    self.mails.append(text)
                    say("250 ok")
                elif word == "QUIT":
                    say("221 bye")
                    return
                else:
                    say("250 ok")
        except (OSError, ssl.SSLError):
            pass
        finally:
            c.close()
