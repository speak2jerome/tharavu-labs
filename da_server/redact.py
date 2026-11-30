"""Scrub secret values out of anything that is about to leave the gateway towards the agent.

Connectors are written not to put secrets into results, but drivers put connection details into error messages in
ways nobody fully controls. So every agent-API response passes through here as a last line of defence: any stored
secret value that appears anywhere in the response is replaced, in its plain, URL-encoded and JSON-escaped forms.
"""
from __future__ import annotations

import json
import time
import urllib.parse
from typing import Any

from .vault import vault

MASK = "[redacted]"
_cache: tuple[float, list[str]] = (0.0, [])
_extra: set[str] = set()            # secrets that are not in the vault: a model provider's key on its way to the proxy


def add_secret(value: str | None) -> None:
    """Scrub this value from everything that leaves the gateway, from now on."""
    global _cache
    if value and len(str(value)) >= 8 and value not in _extra:
        _extra.add(str(value))
        _cache = (0.0, [])


def _needles() -> list[str]:
    global _cache
    now = time.time()
    if now - _cache[0] < 5.0:
        return _cache[1]
    out: set[str] = set()
    for s in list(vault().secret_values()) + list(_extra):
        if len(s) < 4:              # too short to match safely; such a value is not a secret worth the name
            continue
        out.add(s)
        out.add(urllib.parse.quote(s, safe=""))
        out.add(urllib.parse.quote_plus(s))
        out.add(json.dumps(s)[1:-1])
    needles = sorted(out, key=len, reverse=True)
    _cache = (now, needles)
    return needles


def invalidate() -> None:
    global _cache, _id_cache
    _cache = (0.0, [])
    _id_cache = (0.0, [])


HIDDEN = "[hidden]"
_id_cache: tuple[float, list] = (0.0, [])


GENERIC = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "root", "admin", "postgres", "user", "test", "guest", "oracle",
           "mysql", "system", "default"}


def identity_values() -> set[str]:
    """The host and login names of every connection (raw values)."""
    values: set[str] = set()
    for c in vault().list():
        p = c.get("params") or {}
        for key in ("host", "hosts", "user"):
            for part in str(p.get(key) or "").split(","):
                if len(part.strip()) >= 3:
                    values.add(part.strip())
        url = str(p.get("base_url") or "")
        if url:
            host = urllib.parse.urlsplit(url).hostname
            if host and len(host) >= 3:
                values.add(host)
    return values


def names_a_connection(text: str) -> bool:
    """Does text that is about to leave the machine (a web search, an address) contain a connection's host or
    login? Names that are also ordinary words in documentation (localhost, postgres, admin …) do not count."""
    import re
    low = text.lower()
    for v in identity_values():
        if v.lower() in GENERIC:
            continue
        if re.search(r"(?<![a-z0-9_])" + re.escape(v.lower()) + r"(?![a-z0-9_])", low):
            return True
    return False


def _identity_patterns() -> list:
    """Host and login names of every connection, as whole-token patterns."""
    import re
    global _id_cache
    now = time.time()
    if now - _id_cache[0] < 5.0:
        return _id_cache[1]
    values: set[str] = set()
    for c in vault().list():
        p = c.get("params") or {}
        for key in ("host", "hosts", "user"):
            for part in str(p.get(key) or "").split(","):
                if len(part.strip()) >= 3:
                    values.add(part.strip())
        url = str(p.get("base_url") or "")
        if url:
            host = urllib.parse.urlsplit(url).hostname
            if host and len(host) >= 3:
                values.add(host)
    pats = [re.compile(r"(?<![A-Za-z0-9_])" + re.escape(v) + r"(?![A-Za-z0-9_])", re.I)
            for v in sorted(values, key=len, reverse=True)]
    _id_cache = (now, pats)
    return pats


def scrub_identity(text: str) -> str:
    """Remove host and login names from a *message* (an error, a hint, a test result). Not for data: a login called
    `sales` would blank the word wherever it occurs, which is harmless in an error and wrong in a result table."""
    for rx in _identity_patterns():
        text = rx.sub(HIDDEN, text)
    return text


def scrub_text(text: str) -> str:
    for n in _needles():
        if n in text:
            text = text.replace(n, MASK)
    return text


def scrub(obj: Any) -> Any:
    """Recursively scrub strings in JSON-like data (keys included)."""
    if isinstance(obj, str):
        return scrub_text(obj)
    if isinstance(obj, dict):
        return {(scrub_text(k) if isinstance(k, str) else k): scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    return obj
