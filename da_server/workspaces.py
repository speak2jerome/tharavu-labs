"""Workspaces: the folders the analyst works in, one per line of work.

A workspace is what the sandbox sees at /workspace: the user's files, what was attached, pulled data, outputs.
There is always one called `main` (the folder Tharavu Labs was first set up with); more are created from the
Studio, usually when a chat is started "in a new workspace". Each chat belongs to one workspace.

What is *not* per workspace: connections and their credentials, what is known about the sources, memory, the
knowledge base, the semantic layer, settings. Those belong to the user and a chat chooses how much of them it
carries (sessions.py); a workspace only separates files and pulled data.

`current()` answers "which workspace is this code working in right now":

1. the one named for this request or this turn (`use(...)`, a context variable), else
2. the workspace of the chat whose turn is running (commands arriving from the sandbox), else
3. `main`.
"""
from __future__ import annotations

import contextvars
import json
import re
import secrets
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import config, context

MAIN = "main"
_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("tharavu_workspace", default=None)
_lock = threading.RLock()


class WorkspaceError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- the registry
def _file() -> Path:
    return config.STATE / "workspaces.json"


def _read() -> tuple[dict, dict[str, dict]]:
    """(what the user called the main workspace, the other workspaces by id)."""
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        main = data.get("main") if isinstance(data.get("main"), dict) else {}
        return main, {w["id"]: w for w in data.get("workspaces", []) if w.get("id") and w["id"] != MAIN}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, {}


def _write(main: dict, items: dict[str, dict]) -> None:
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"main": main, "workspaces": list(items.values())}, indent=1), encoding="utf-8")
    tmp.replace(f)


def _main(meta: dict) -> dict:
    return {"id": MAIN, "name": meta.get("name") or "Main", "description": meta.get("description") or "",
            "path": str(config.DEFAULT_WORKSPACE), "created_at": None, "main": True}


def all_() -> list[dict]:
    """Every workspace, `main` first, then by name. `exists` is False when the folder was removed by hand."""
    with _lock:
        meta, items = _read()
    out = [_main(meta)] + sorted(({**w, "main": False} for w in items.values()), key=lambda w: w["name"].lower())
    for w in out:
        w["exists"] = Path(w["path"]).is_dir()
    return out


def get(wid: str | None) -> dict:
    wid = wid or MAIN
    with _lock:
        meta, items = _read()
    if wid == MAIN:
        return {**_main(meta), "exists": True}
    if wid not in items:
        raise KeyError(wid)
    return {**items[wid], "main": False, "exists": Path(items[wid]["path"]).is_dir()}


def exists(wid: str | None) -> bool:
    try:
        get(wid)
        return True
    except KeyError:
        return False


def path(wid: str | None) -> Path:
    """The folder of a workspace. KeyError when there is no such workspace."""
    if not wid or wid == MAIN:
        return config.DEFAULT_WORKSPACE
    return Path(get(wid)["path"])


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:28].strip("-")
    return s if s and s[0].isalpha() else ("w-" + s if s else "workspace")


def _clean_name(name: str | None, taken: set[str]) -> str:
    name = " ".join((name or "").split())[:60]
    if not name:
        raise WorkspaceError("a workspace needs a name")
    if name.lower() in taken:
        raise WorkspaceError(f"there is already a workspace called '{name}'")
    return name


def create(name: str, description: str = "", copy_data_from: str | None = None) -> dict:
    """A new workspace with the standard folders, empty. `copy_data_from`: start with a copy of another
    workspace's data/ folder (the user's input files) and nothing else."""
    with _lock:
        meta, items = _read()
        name = _clean_name(name, {w["name"].lower() for w in items.values()} | {_main(meta)["name"].lower()})
        base = wid = _slug(name)
        while wid == MAIN or wid in items or (config.WORKSPACES_ROOT / wid).exists():
            wid = f"{base}-{secrets.token_hex(2)}"
        folder = config.WORKSPACES_ROOT / wid
        config.ensure_layout(folder)
        if copy_data_from:
            src = path(copy_data_from) / "data"
            if src.is_dir():
                shutil.copytree(src, folder / "data", dirs_exist_ok=True)
        rec = {"id": wid, "name": name, "description": (description or "").strip()[:300], "path": str(folder),
               "created_at": time.time()}
        items[wid] = rec
        _write(meta, items)
    return {**rec, "main": False, "exists": True}


def update(wid: str, name: str | None = None, description: str | None = None) -> dict:
    with _lock:
        meta, items = _read()
        if wid != MAIN and wid not in items:
            raise KeyError(wid)
        rec = meta if wid == MAIN else items[wid]
        if name is not None:
            others = {w["name"].lower() for k, w in items.items() if k != wid}
            if wid != MAIN:
                others.add(_main(meta)["name"].lower())
            rec["name"] = _clean_name(name, others)
        if description is not None:
            rec["description"] = description.strip()[:300]
        _write(meta, items)
    return get(wid)


def delete(wid: str) -> None:
    """Remove a workspace and its files. `main` cannot be removed. The caller makes sure no turn is running in
    it and decides what happens to its chats."""
    if wid == MAIN:
        raise WorkspaceError("the main workspace cannot be deleted")
    with _lock:
        meta, items = _read()
        if wid not in items:
            raise KeyError(wid)
        folder = Path(items[wid]["path"]).resolve()
        del items[wid]
        _write(meta, items)
    try:
        from .engine import close_engine
        close_engine(folder)
    except Exception:
        pass
    root = config.WORKSPACES_ROOT.resolve()
    if folder.is_dir() and root in folder.parents:           # only ever a folder this module created
        shutil.rmtree(folder, ignore_errors=True)


def usage(wid: str, limit: int = 20000) -> dict:
    """How much is in a workspace: files and bytes (stops counting at `limit` files)."""
    n = size = 0
    try:
        for p in path(wid).rglob("*"):
            if p.is_file():
                n += 1
                try:
                    size += p.stat().st_size
                except OSError:
                    pass
                if n >= limit:
                    break
    except (OSError, KeyError):
        pass
    return {"files": n, "bytes": size, "more": n >= limit}


# ---------------------------------------------------------------------------------------------- the current one
def of_session(sid: str | None) -> str:
    """The workspace id a chat belongs to (`main` for chats from before workspaces existed)."""
    if not sid:
        return MAIN
    try:
        from .sessions import store
        return store().get(sid).get("workspace") or MAIN
    except KeyError:
        return MAIN


def current_id() -> str:
    wid = _current.get()
    if wid:
        return wid
    sid = context.session()
    return of_session(sid) if sid else MAIN


def current() -> Path:
    try:
        return path(current_id())
    except KeyError:                      # a workspace deleted under a chat: never a path into nowhere
        return config.DEFAULT_WORKSPACE


@contextmanager
def use(wid: str | None):
    """Work in this workspace for the duration of the block (this thread or task only)."""
    token = _current.set(wid or MAIN)
    try:
        yield
    finally:
        _current.reset(token)


def bind(wid: str | None):
    """Set the workspace for the rest of this thread or task (a request handler); returns the token to reset."""
    return _current.set(wid or MAIN)


def unbind(token) -> None:
    _current.reset(token)
