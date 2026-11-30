"""Connector registry."""
from __future__ import annotations

import time

from .. import redact
from ..vault import vault
from .base import Connector, ConnectorError, Field, Result
from .delivery import Smtp
from .files import Files
from .nosql import Cassandra, MongoDB
from .rest import Rest
from .sql import MySQL, Oracle, Postgres, SQLiteFile, SqlServer

TYPES: dict[str, type[Connector]] = {c.type: c for c in (
    Postgres, MySQL, SqlServer, Oracle, Cassandra, MongoDB, Rest, Files, SQLiteFile, Smtp)}


def register(cls: type[Connector]) -> None:
    TYPES[cls.type] = cls


def describe_types() -> list[dict]:
    """The source types a user can add. Internal ones (the open Power BI model) are sources without credentials
    that exist on their own, not something to configure."""
    return [c.describe() for c in TYPES.values() if not getattr(c, "internal", False)]


def validate(type_: str, params: dict, secrets: dict, existing_secrets: set[str] = frozenset()) -> tuple[dict, dict]:
    """Split and check a submitted form: returns (params, secrets). Anything declared secret is moved to secrets
    even if it was sent as a parameter."""
    if type_ not in TYPES or getattr(TYPES[type_], "internal", False):
        valid = ", ".join(t for t, c in TYPES.items() if not getattr(c, "internal", False))
        raise ValueError(f"unknown connection type '{type_}'; valid types: {valid}")
    cls = TYPES[type_]
    merged = {**(params or {}), **(secrets or {})}
    out_p, out_s, missing = {}, {}, []
    for f in cls.fields:
        v = merged.get(f.key)
        if isinstance(v, str):
            v = v.strip() if not f.secret else v
        if v in (None, ""):
            if f.required and f.default is None and not (f.secret and f.key in existing_secrets):
                missing.append(f.label)
            continue
        if f.kind == "number":
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError(f"{f.label} must be a number") from None
        elif f.kind == "bool":
            v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
        elif f.kind == "select" and f.options and v not in f.options:
            raise ValueError(f"{f.label} must be one of: {', '.join(f.options)}")
        (out_s if f.secret else out_p)[f.key] = v
    if missing:
        raise ValueError("missing required field(s): " + ", ".join(missing))
    return out_p, out_s


def open_connector(name: str) -> Connector:
    """A ready connector for a stored connection. The caller closes it (use `with`)."""
    try:
        rec = vault().resolve(name)
    except KeyError:
        if name == "pbi" and "powerbi" in TYPES:           # the open Power BI model: no credentials, not in the vault
            return TYPES["powerbi"]("pbi", {}, {}, "read")
        known = ", ".join(c["name"] for c in vault().list()) or "none configured"
        raise ConnectorError(f"no connection named '{name}' (connections: {known})") from None
    return TYPES[rec["type"]](rec["name"], rec["params"], rec["secrets"], rec["mode"])


def test_connection(name: str) -> dict:
    t0 = time.time()
    try:
        with open_connector(name) as c:
            detail = c.test()
        result = {"ok": True, "at": time.time(), "latency_ms": int((time.time() - t0) * 1000),
                  "detail": redact.scrub_text(str(detail)), "error": None}
    except Exception as e:  # every driver has its own exception types; the message is what matters
        result = {"ok": False, "at": time.time(), "latency_ms": int((time.time() - t0) * 1000), "detail": None,
                  "error": redact.scrub_text(clean_error(e))}
    vault().record_test(name, result)
    return result


def clean_error(e: BaseException) -> str:
    """A driver exception as one readable line."""
    msg = str(e).strip() or type(e).__name__
    if isinstance(e, ConnectorError) or isinstance(e, PermissionError):
        return msg
    args = getattr(e, "args", ())
    if len(args) >= 2 and isinstance(args[0], int):          # (code, message) pairs: pymysql, pymssql
        tail = args[1].decode("utf-8", "replace") if isinstance(args[1], bytes) else str(args[1])
        msg = f"[{args[0]}] {tail}"
    msg = " ".join(msg.split())
    return f"{type(e).__name__}: {msg}"[:700]


__all__ = ["Connector", "ConnectorError", "Field", "Result", "TYPES", "describe_types", "open_connector",
           "test_connection", "validate", "register", "clean_error"]
