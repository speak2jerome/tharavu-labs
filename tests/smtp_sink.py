"""A mail server that swallows what it is sent, for tests: enough SMTP for smtplib to deliver a message to it.

    with Sink() as sink:                 # listens on 127.0.0.1, a free port
        ... send to ("127.0.0.1", sink.port) ...
        sink.messages -> [email.message.EmailMessage, ...]
"""
from __future__ import annotations

import email
import email.policy
import socket
import threading


class Sink:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.messages: list = []
        self.envelopes: list[dict] = []
        self._stop = False
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop = True
        try:
            socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
        except OSError:
            pass
        self.sock.close()

    def _serve(self) -> None:
        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def _talk(self, conn: socket.socket) -> None:
        f = conn.makefile("rwb")
        env = {"from": None, "to": []}

        def say(line: str) -> None:
            f.write(line.encode() + b"\r\n")
            f.flush()
        try:
            say("220 sink ready")
            while True:
                raw = f.readline()
                if not raw:
                    return
                cmd = raw.decode("utf-8", "replace").strip()
                up = cmd.upper()
                if up.startswith(("EHLO", "HELO")):
                    f.write(b"250-sink\r\n250 SIZE 52428800\r\n")
                    f.flush()
                elif up.startswith("MAIL FROM"):
                    env["from"] = cmd.split(":", 1)[1].strip().split()[0].strip("<>")
                    say("250 ok")
                elif up.startswith("RCPT TO"):
                    env["to"].append(cmd.split(":", 1)[1].strip().strip("<>"))
                    say("250 ok")
                elif up == "DATA":
                    say("354 go ahead")
                    lines = []
                    while True:
                        line = f.readline()
                        if line in (b".\r\n", b".\n", b""):
                            break
                        lines.append(line[1:] if line.startswith(b"..") else line)
                    self.messages.append(email.message_from_bytes(b"".join(lines), policy=email.policy.default))
                    self.envelopes.append(dict(env))
                    env = {"from": None, "to": []}
                    say("250 queued")
                elif up == "QUIT":
                    say("221 bye")
                    return
                else:
                    say("250 ok")
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
