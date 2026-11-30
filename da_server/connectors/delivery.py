"""Delivery channels: where a scheduled report can be sent.

An e-mail account is kept in the vault like a data source: the password is encrypted, the analyst refers to the
channel by name and never sees the server or the login, and the Studio's Test button checks it. A channel has a
list of allowed recipients; nothing is ever sent to an address that is not on it, whoever asks.
"""
from __future__ import annotations

import mimetypes
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from .base import Connector, ConnectorError, Field

MAX_ATTACH_BYTES = 20 * 1024 * 1024
ATTACHABLE = {".pdf", ".pptx", ".xlsx", ".csv", ".png", ".jpg", ".jpeg", ".md", ".txt", ".docx", ".html", ".json"}


def addresses(value) -> list[str]:
    raw = value if isinstance(value, (list, tuple)) else str(value or "").replace(";", ",").replace("\n", ",").split(",")
    return [a.strip().lower() for a in raw if a and a.strip()]


class Smtp(Connector):
    type, label, icon, category = "smtp", "E-mail (SMTP)", "mail", "Delivery"
    query_language = "none"
    query_help = "A delivery channel, not a data source: scheduled reports can be sent through it."
    fields = [
        Field("host", "SMTP server", required=True, help="For example smtp.office365.com or smtp.gmail.com"),
        Field("port", "Port", "number", required=True, default=587),
        Field("security", "Security", "select", options=["starttls", "ssl", "none"], default="starttls"),
        Field("user", "User"),
        Field("password", "Password or app password", "password", secret=True),
        Field("sender", "From address", required=True),
        Field("recipients", "Allowed recipients", "textarea", required=True,
              help="Addresses a report may be sent to, separated by commas. Nothing is sent to anyone else."),
    ]

    def _open(self) -> smtplib.SMTP:
        host, port, sec = str(self.p("host")), int(self.p("port")), str(self.p("security") or "starttls")
        if sec == "ssl":
            s: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(host, port, timeout=30)
            s.ehlo()
            if sec == "starttls":
                s.starttls(context=ssl.create_default_context())
                s.ehlo()
        if self.p("user"):
            s.login(str(self.p("user")), self.s("password") or "")
        return s

    def test(self) -> str:
        s = self._open()
        try:
            code, _ = s.noop()
        finally:
            try:
                s.quit()
            except smtplib.SMTPException:
                pass
        allowed = addresses(self.p("recipients"))
        return f"SMTP server answered ({code}); {len(allowed)} allowed recipient(s)"

    def objects(self):
        return []

    def columns(self, schema, name):
        return []

    def query(self, query: str, max_rows: int):
        raise ConnectorError(f"'{self.name}' is a delivery channel, not a data source")

    read_object = query

    def allowed(self) -> list[str]:
        return addresses(self.p("recipients"))

    def send(self, to: list[str], subject: str, body: str, attachments: list[Path] | None = None) -> dict:
        """Send one message. Recipients outside the channel's list are refused, and so is an oversized or unusual
        attachment. Returns {"to", "attached": [names], "skipped": [reasons]}."""
        allowed = set(self.allowed())
        to = addresses(to)
        outside = [a for a in to if a not in allowed]
        if not to:
            raise ConnectorError("no recipient given")
        if outside:
            raise PermissionError(f"not on this channel's list of allowed recipients: {', '.join(outside)}")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = str(self.p("sender")), ", ".join(to), " ".join(subject.split())[:200]
        msg.set_content(body)
        attached, skipped, total = [], [], 0
        for f in attachments or []:
            f = Path(f)
            if f.suffix.lower() not in ATTACHABLE:
                skipped.append(f"{f.name}: this kind of file is not sent")
                continue
            size = f.stat().st_size
            if total + size > MAX_ATTACH_BYTES:
                skipped.append(f"{f.name}: would exceed {MAX_ATTACH_BYTES // (1024 * 1024)} MB of attachments")
                continue
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            major, minor = ctype.split("/", 1)
            msg.add_attachment(f.read_bytes(), maintype=major, subtype=minor, filename=f.name)
            attached.append(f.name)
            total += size
        s = self._open()
        try:
            s.send_message(msg)
        finally:
            try:
                s.quit()
            except smtplib.SMTPException:
                pass
        return {"to": to, "attached": attached, "skipped": skipped}
