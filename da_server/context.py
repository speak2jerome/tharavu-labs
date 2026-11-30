"""What the gateway is doing right now, for code that must not import the runtime (commands, plans, memory).

One turn runs at a time, so "the current session" is simply the session of the running turn. The runtime sets it
when a turn starts and clears it when the turn ends; commands called outside a turn (tests, the Studio) see None.
"""
from __future__ import annotations

import threading

_lock = threading.RLock()
_current: dict = {"sid": None, "turn": None, "watch": None}


def begin(sid: str, turn: int, watch=None) -> None:
    with _lock:
        _current.update(sid=sid, turn=turn, watch=watch)


def end() -> None:
    with _lock:
        _current.update(sid=None, turn=None, watch=None)


def session() -> str | None:
    return _current["sid"]


def turn() -> int | None:
    return _current["turn"]


def watch():
    """The running turn's Watch (da_server.watchdog), or None."""
    return _current["watch"]
