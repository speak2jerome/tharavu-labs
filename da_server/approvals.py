"""Decisions that are the user's, not the analyst's.

Some things the analyst may do only when the user says so: open a Power BI report that carries the user's own
queries or scripts, read a report the user has open, create a schedule, put a small model in charge of a
decision. The gateway does not refuse these outright (a refusal with no way forward is what sent the first real
chat into a 22-minute workaround) and does not allow them silently. It asks: an approval request appears in the
Studio, the command waits a short while for the answer, and if none comes it tells the analyst to tell the user
and stop.

A decision can be remembered as a *grant* (kind + key): approving a report approves that exact content, so the
same file opens without asking again, and a changed file asks again.
"""
from __future__ import annotations

import json
import secrets
import threading
import time

from . import config, context
from .sessions import store

WAIT_S = 75                         # how long a command waits for the user's click before giving up for now


class NeedsApproval(PermissionError):
    """The user has not (yet) approved. `.hint` tells the analyst what to do: tell the user, and stop."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint or ("an approval request is waiting in the Studio. Tell the user what you need approved and "
                             "why, then end your turn. Do not try another way to do the same thing.")


class Approvals:
    def __init__(self):
        self._lock = threading.RLock()
        self._events: dict[str, threading.Event] = {}

    # ------------------------------------------------------------------ storage
    def _path(self):
        return config.STATE / "approvals.json"

    def _load(self) -> dict:
        try:
            return json.loads(self._path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"requests": {}, "grants": {}}

    def _save(self, data: dict) -> None:
        p = self._path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    # ------------------------------------------------------------------ grants
    def granted(self, kind: str, key: str) -> bool:
        with self._lock:
            return key in self._load()["grants"].get(kind, {})

    def grant(self, kind: str, key: str, note: str = "") -> None:
        with self._lock:
            data = self._load()
            data["grants"].setdefault(kind, {})[key] = {"at": time.time(), "note": note[:200]}
            self._save(data)

    def revoke(self, kind: str, key: str) -> None:
        with self._lock:
            data = self._load()
            data["grants"].get(kind, {}).pop(key, None)
            self._save(data)

    def grants(self) -> list[dict]:
        with self._lock:
            return [{"kind": k, "key": key, **v} for k, items in self._load()["grants"].items() for key, v in items.items()]

    # ------------------------------------------------------------------ requests
    def list(self, pending_only: bool = True) -> list[dict]:
        with self._lock:
            items = list(self._load()["requests"].values())
        items.sort(key=lambda r: r["created_at"], reverse=True)
        return [r for r in items if r["state"] == "pending"] if pending_only else items[:100]

    def get(self, aid: str) -> dict | None:
        with self._lock:
            return self._load()["requests"].get(aid)

    def request(self, kind: str, action: str, detail: str = "", key: str | None = None, payload: dict | None = None) -> dict:
        """Create a request (or return the pending one for the same kind and key) and show it in the chat."""
        sid, turn = context.session(), context.turn()
        with self._lock:
            data = self._load()
            for r in data["requests"].values():
                if r["state"] == "pending" and r["kind"] == kind and key and r.get("key") == key:
                    return r
            rec = {"id": "ap_" + secrets.token_hex(4), "kind": kind, "action": action[:300], "detail": detail[:4000],
                   "key": key, "payload": payload or {}, "state": "pending", "session": sid, "turn": turn,
                   "created_at": time.time(), "resolved_at": None}
            data["requests"][rec["id"]] = rec
            # keep the file small: resolved requests older than a month go
            cutoff = time.time() - 30 * 86400
            data["requests"] = {i: r for i, r in data["requests"].items() if r["state"] == "pending" or r["created_at"] > cutoff}
            self._save(data)
            self._events[rec["id"]] = threading.Event()
        self._announce(rec)
        return rec

    def _announce(self, rec: dict) -> None:
        if rec.get("session"):
            store().append(rec["session"], "approval", turn=rec.get("turn"), id=rec["id"], kind=rec["kind"],
                           action=rec["action"], detail=rec["detail"], state=rec["state"])

    def decide(self, aid: str, decision: str) -> dict:
        if decision not in ("allow", "deny"):
            raise ValueError("decision must be 'allow' or 'deny'")
        with self._lock:
            data = self._load()
            rec = data["requests"].get(aid)
            if rec is None:
                raise KeyError(aid)
            if rec["state"] != "pending":
                return rec
            rec["state"] = "allowed" if decision == "allow" else "denied"
            rec["resolved_at"] = time.time()
            if rec["state"] == "allowed" and rec.get("key"):
                data["grants"].setdefault(rec["kind"], {})[rec["key"]] = {"at": time.time(), "note": rec["action"][:200]}
            self._save(data)
            ev = self._events.get(aid)
        self._announce(rec)
        if ev:
            ev.set()
        for fn in list(HANDLERS.get(rec["kind"], [])):          # e.g. a schedule becomes active when approved
            try:
                fn(rec)
            except Exception as e:
                print(f"[approvals] handler for {rec['kind']} failed: {type(e).__name__}: {e}", flush=True)
        return rec

    def wait(self, aid: str, timeout: float = WAIT_S) -> str:
        """'allowed', 'denied' or 'pending' after waiting at most `timeout` seconds."""
        with self._lock:
            ev = self._events.setdefault(aid, threading.Event())
        t0 = time.time()
        while time.time() - t0 < timeout:
            rec = self.get(aid)
            if rec is None:
                return "denied"
            if rec["state"] != "pending":
                return rec["state"]
            ev.wait(1.0)
        rec = self.get(aid) or {}
        return rec.get("state", "pending")

    def require(self, kind: str, key: str, action: str, detail: str = "", wait_s: float | None = None,
                payload: dict | None = None) -> None:
        """Return when the user has allowed this (now or earlier); raise NeedsApproval otherwise."""
        if self.granted(kind, key):
            return
        rec = self.request(kind, action, detail, key=key, payload=payload)
        state = self.wait(rec["id"], WAIT_S if wait_s is None else wait_s)
        if state == "allowed":
            return
        if state == "denied":
            raise NeedsApproval(f"the user declined: {action}", "the user said no. Do not try another way; tell them what "
                                                               "you cannot do as a result, and carry on with the rest.")
        raise NeedsApproval(f"this needs the user's approval: {action}")


HANDLERS: dict[str, list] = {}       # kind -> callables(request record), run once when a request is decided
_approvals: Approvals | None = None


def approvals() -> Approvals:
    global _approvals
    if _approvals is None:
        _approvals = Approvals()
    return _approvals


def on_decided(kind: str):
    def deco(fn):
        HANDLERS.setdefault(kind, []).append(fn)
        return fn
    return deco
