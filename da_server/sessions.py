"""Conversations and their event logs.

A session is a folder under STATE/sessions: `session.json` (metadata) and `events.jsonl` (every event, in order).
Events are appended from worker threads (the turn runner, the transcript tailer) and fanned out to WebSocket
subscribers on the server's event loop.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import shutil
import threading
import time
from pathlib import Path

from . import config


class SessionStore:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder or config.STATE / "sessions")
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._meta: dict[str, dict] = {}
        self._seq: dict[str, int] = {}
        self._subs: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        for d in self.folder.iterdir():
            f = d / "session.json"
            if d.is_dir() and f.exists():
                try:
                    meta = json.loads(f.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                interrupted = meta.get("status") == "running"    # the server stopped mid-turn
                if interrupted:
                    meta["status"] = "idle"
                self._meta[meta["id"]] = meta
                if interrupted:
                    self._close_interrupted(meta["id"])

    def _close_interrupted(self, sid: str) -> None:
        """A turn that was running when the server went away has no end in its log, and a chat without one looks
        busy for ever. Give it one: stopped, with what happened, and what it had done kept."""
        evs = self.events(sid)
        started = [e for e in evs if e["type"] == "turn_start"]
        if started:
            last = started[-1]
            if not any(e["type"] == "turn_end" and e.get("turn") == last["turn"] for e in evs):
                after = [e for e in evs if e["seq"] > last["seq"]]
                self.append(sid, "turn_end", turn=last["turn"], status="stopped",
                            wall_s=round(max(0.0, evs[-1]["t"] - last["t"]), 1),
                            error="Tharavu Labs was closed while this turn was running. What it had done by then is "
                                  "kept; send a message to carry on.",
                            stats={"requests": sum(1 for e in after if e["type"] == "message_end"),
                                   "tool_calls": sum(1 for e in after if e["type"] == "block_start" and e.get("kind") == "tool_call"),
                                   "output_tokens": 0, "context_tokens": 0, "context_limit": 0})
        self._save(self._meta[sid])

    # ------------------------------------------------------------------ metadata
    def _save(self, meta: dict) -> None:
        d = self.folder / meta["id"]
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "session.json.tmp"
        tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        tmp.replace(d / "session.json")

    def list(self) -> list[dict]:
        with self._lock:
            return sorted((dict(m) for m in self._meta.values()), key=lambda m: m["updated_at"], reverse=True)

    def get(self, sid: str) -> dict:
        with self._lock:
            if sid not in self._meta:
                raise KeyError(sid)
            return dict(self._meta[sid])

    def create(self, title: str | None = None, memory: str | None = None, save_memory: bool = True,
               continue_from: str | None = None, origin: str | None = None, workspace: str | None = None,
               kb: list[str] | None = None, semantic: dict | None = None, model: str | None = None,
               harness: str | None = None) -> dict:
        """What a chat carries over from what the user has built up, chosen when it starts (R-011.7):

        `workspace`: the workspace it works in (None = main).
        `memory`: what it starts with ("none" | "facts" | "recent"; None = the default in the settings).
        `kb`: the knowledge-base collections it may search (a list of ids; [] = none; None = every collection that
        is on by default).
        `semantic`: {"spaces": ["user", "model"], "domains": [...] | None}: which part of the semantic layer is in
        force (None = all of it; {"spaces": []} = none).
        `model`: the model profile it runs on (None = the default model, whatever that is when a message is sent).
        `harness`: the agent harness it runs on (None = the default harness, likewise).
        `save_memory`: whether this chat is itself remembered. `continue_from`: an earlier chat to start from.
        `origin`: who started it when it was not the user typing ("schedule:<id>")."""
        now = time.time()
        meta = {"id": "s_" + secrets.token_hex(4), "title": (title or "").strip() or "New conversation",
                "created_at": now, "updated_at": now, "status": "idle", "turns": 0, "last_text": "", "auto_title": not title,
                "memory": memory, "save_memory": bool(save_memory), "continue_from": continue_from or None, "origin": origin,
                "workspace": workspace or "main", "kb": kb, "semantic": semantic, "model": model or None,
                "harness": harness or None, "cost_usd": 0.0}
        with self._lock:
            self._meta[meta["id"]] = meta
            self._save(meta)
        return dict(meta)

    def update(self, sid: str, **patch) -> dict:
        with self._lock:
            meta = self._meta[sid]
            meta.update(patch)
            meta["updated_at"] = time.time()
            self._save(meta)
            return dict(meta)

    def delete(self, sid: str) -> None:
        with self._lock:
            if sid not in self._meta:
                raise KeyError(sid)
            del self._meta[sid]
            self._seq.pop(sid, None)
            self._subs.pop(sid, None)
        shutil.rmtree(self.folder / sid, ignore_errors=True)
        shutil.rmtree(config.SANDBOX_HOME / sid, ignore_errors=True)

    # ------------------------------------------------------------------ events
    def events(self, sid: str, after: int = 0) -> list[dict]:
        path = self.folder / sid / "events.jsonl"
        if not path.exists():
            return []
        out = []
        with self._lock, open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("seq", 0) > after:
                    out.append(ev)
        return out

    def _next_seq(self, sid: str) -> int:
        if sid not in self._seq:
            evs = self.events(sid)
            self._seq[sid] = evs[-1]["seq"] if evs else 0
        self._seq[sid] += 1
        return self._seq[sid]

    def append(self, sid: str, type_: str, **fields) -> dict:
        """Persist an event and push it to live subscribers. Safe to call from any thread."""
        with self._lock:
            if sid not in self._meta:
                return {}
            ev = {"seq": self._next_seq(sid), "t": time.time(), "type": type_, **fields}
            d = self.folder / sid
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "events.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
            subs = list(self._subs.get(sid, []))
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, ev)
            except RuntimeError:                              # the subscriber's loop is gone
                self.unsubscribe(sid, queue)
        return ev

    def subscribe(self, sid: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subs.setdefault(sid, []).append((asyncio.get_running_loop(), queue))
        return queue

    def unsubscribe(self, sid: str, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subs[sid] = [(lp, q) for lp, q in self._subs.get(sid, []) if q is not queue]


_store: SessionStore | None = None


def store() -> SessionStore:
    global _store
    if _store is None:
        _store = SessionStore()
    return _store
