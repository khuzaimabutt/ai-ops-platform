"""A tiny mail server for the tests. It speaks just enough IMAP and writes down every command, so a test can prove that nothing was changed."""
from __future__ import annotations

import re
import socketserver
import threading
from datetime import datetime, timedelta


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address, daemon_threads = True, True

    def __init__(self, folders: dict[str, tuple[str, list[bytes]]], user: str, password: str) -> None:
        """folders: name -> (flags, emails)"""
        self.folders, self.user, self.password, self.log = folders, user, password, []
        self.drop_after = None                       # cut the connection after this many full emails
        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def port(self) -> int:
        return self.server_address[1]


def _when(raw: bytes) -> datetime:
    from email import message_from_bytes
    from email.utils import parsedate_to_datetime
    return parsedate_to_datetime(message_from_bytes(raw)["Date"])


class Handler(socketserver.StreamRequestHandler):
    def say(self, line: str | bytes) -> None:
        self.wfile.write((line if isinstance(line, bytes) else line.encode()) + b"\r\n")

    def handle(self) -> None:
        self.say("* OK ready")
        box: list[bytes] = []
        while line := self.rfile.readline().decode("latin-1").strip():
            tag, _, rest = line.partition(" ")
            word = rest.split(" ")[0].upper()
            self.server.log.append(re.sub(r"^LOGIN .*", "LOGIN", rest))
            if word == "CAPABILITY":
                self.say("* CAPABILITY IMAP4rev1")
            elif word == "LOGIN":
                if rest.split(" ", 1)[1].replace('"', "") != f"{self.server.user} {self.server.password}":
                    self.say(f"{tag} NO [AUTHENTICATIONFAILED] wrong")
                    continue
            elif word == "LIST":
                for name, (flags, _) in self.server.folders.items():
                    self.say(f'* LIST ({flags}) "/" "{name}"')
            elif word in ("EXAMINE", "SELECT"):
                box = self.server.folders[rest.split(" ", 1)[1].strip('"')][1]
                self.say(f"* {len(box)} EXISTS")
                self.say("* OK [UIDVALIDITY 7] ok")
            elif rest.upper().startswith("UID SEARCH"):
                since = datetime.strptime(re.search(r"SINCE (\S+)", rest).group(1), "%d-%b-%Y").date()
                m, f = re.search(r'SUBJECT "([^"]+)"', rest), re.search(r'FROM "([^"]+)"', rest)
                hit = [n for n, raw in enumerate(box, 1) if _when(raw).date() >= since and (not m or re.search(rb"^Subject:.*" + m.group(1).encode(), raw, re.I | re.M)) and (not f or re.search(rb"^From:.*" + re.escape(f.group(1).encode()), raw, re.I | re.M))]
                self.say("* SEARCH " + " ".join(map(str, hit)))
            elif rest.upper().startswith("UID FETCH"):
                uids, what = re.match(r"UID FETCH (\S+) (.+)", rest, re.I).groups()
                for uid in map(int, uids.split(",")):
                    raw = box[uid - 1].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                    if "HEADER" in what:
                        data = raw.split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                        when = (_when(box[uid - 1]) + timedelta(minutes=1)).strftime("%d-%b-%Y %H:%M:%S %z")
                        self.say(f'* {uid} FETCH (UID {uid} FLAGS () INTERNALDATE "{when}" RFC822.SIZE {len(raw)} BODY[HEADER.FIELDS (FROM)] {{{len(data)}}}')
                    else:
                        if self.server.drop_after is not None:
                            self.server.drop_after -= 1
                            if self.server.drop_after < 0:
                                self.server.drop_after = None
                                self.connection.close()
                                return
                        data = raw
                        self.say(f"* {uid} FETCH (UID {uid} BODY[] {{{len(data)}}}")
                    self.wfile.write(data)
                    self.say(b")")
            elif word == "LOGOUT":
                self.say("* BYE")
                self.say(f"{tag} OK bye")
                return
            self.say(f"{tag} OK done")
