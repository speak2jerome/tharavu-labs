"""Workspaces: the folders the analyst works in. Like a coding agent's project folder, a workspace can be any folder
on the computer that the user picks; Tharavu remembers the folders used, which are pinned, and one default.

There are two kinds (`layout`):

* ``standard`` — a folder Tharavu made: `main` (the folder Tharavu Labs was first set up with) and those made with
  "New workspace". They have the friendly layout: data/, uploads/, cache/, outputs/, documents/, pbi/, notes/.
* ``folder`` — a folder of the user's, added with "Open folder". Its files are the data, wherever they are in it.
  Tharavu keeps its own working files in a hidden `.tharavu/` there (cache/, uploads/, notes/); what the analyst
  makes goes in outputs/, documents/ and pbi/, made when first needed. Forgetting such a workspace never deletes a
  file of the user's.

`sub(kind)` is where one of those working folders is in the current workspace; everything that reads or writes
them asks it, never joins the names itself.

A chat belongs to one workspace. What is *not* per workspace: connections and their credentials, memory, the
knowledge base, the semantic layer, settings (sessions.py says how a chat chooses how much of them it carries).

`current()` answers "which workspace is this code working in right now":

1. the one named for this request or this turn (`use(...)`, a context variable), else
2. the workspace of the chat whose turn is running (commands arriving from the sandbox), else
3. `main`.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import os
import re
import secrets
import shutil
import string
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import config, context

MAIN = "main"
STANDARD, FOLDER = "standard", "folder"
HIDDEN = ".tharavu"                                     # Tharavu's own working files in a user's folder
HIDDEN_KINDS = ("cache", "uploads", "notes")            # … which of them go there
# never walked when a user's folder is read for data or for what changed
IGNORED_DIRS = {HIDDEN, ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env", ".tox", ".idea",
                ".vscode", ".ipynb_checkpoints", "$RECYCLE.BIN", "System Volume Information", ".Trash"}
_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("tharavu_workspace", default=None)
_lock = threading.RLock()


class WorkspaceError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- the registry
def _file() -> Path:
    return config.STATE / "workspaces.json"


_cache: tuple[int, dict, dict[str, dict], str | None] | None = None


def _read() -> tuple[dict, dict[str, dict], str | None]:
    """(what the user called the main workspace, the other workspaces by id, the default's id)."""
    global _cache
    f = _file()
    try:
        mtime = f.stat().st_mtime_ns
    except OSError:
        return {}, {}, None
    if _cache is not None and _cache[0] == mtime:
        return dict(_cache[1]), {k: dict(v) for k, v in _cache[2].items()}, _cache[3]
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        main = data.get("main") if isinstance(data.get("main"), dict) else {}
        items = {w["id"]: w for w in data.get("workspaces", []) if w.get("id") and w["id"] != MAIN}
        default = data.get("default") if isinstance(data.get("default"), str) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, {}, None
    _cache = (mtime, main, items, default)
    return dict(main), {k: dict(v) for k, v in items.items()}, default


def _write(main: dict, items: dict[str, dict], default: str | None = None) -> None:
    global _cache
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": 2, "main": main, "default": default, "workspaces": list(items.values())}, indent=1),
                   encoding="utf-8")
    tmp.replace(f)
    _cache = None


def _main(meta: dict) -> dict:
    return {"id": MAIN, "name": meta.get("name") or "Main", "description": meta.get("description") or "",
            "path": str(config.DEFAULT_WORKSPACE), "created_at": None, "layout": STANDARD,
            "pinned": bool(meta.get("pinned", True)), "last_used": meta.get("last_used"), "read_only": False}


def _public(w: dict, default: str | None) -> dict:
    out = {"layout": STANDARD, "pinned": False, "last_used": None, "read_only": False, **w}
    out["main"] = out["id"] == MAIN
    out["default"] = out["id"] == (default or MAIN)
    out["exists"] = Path(out["path"]).is_dir()
    return out


def all_() -> list[dict]:
    """Every workspace: `main` first, then pinned, then the most recently used. `exists` is False when the folder
    is gone (removed by hand, or a drive that is not connected)."""
    with _lock:
        meta, items, default = _read()
    rest = sorted(items.values(), key=lambda w: (not w.get("pinned"), -(w.get("last_used") or w.get("created_at") or 0), w["name"].lower()))
    return [_public(_main(meta), default)] + [_public(w, default) for w in rest]


def get(wid: str | None) -> dict:
    wid = wid or MAIN
    with _lock:
        meta, items, default = _read()
    if wid == MAIN:
        return _public(_main(meta), default)
    if wid not in items:
        raise KeyError(wid)
    return _public(items[wid], default)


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


def default_id() -> str:
    """The workspace a new chat starts in unless another is chosen."""
    with _lock:
        _, items, default = _read()
    return default if default and (default == MAIN or default in items) else MAIN


def set_default(wid: str) -> dict:
    with _lock:
        meta, items, _ = _read()
        if wid != MAIN and wid not in items:
            raise KeyError(wid)
        _write(meta, items, wid)
    return get(wid)


def touch(wid: str | None) -> None:
    """Remember that a workspace was used just now (the order of the list); at most once a minute."""
    wid = wid or MAIN
    with _lock:
        meta, items, default = _read()
        now = time.time()
        rec = meta if wid == MAIN else items.get(wid)
        if rec is None or now - float(rec.get("last_used") or 0) < 60:
            return
        rec["last_used"] = now
        _write(meta, items, default)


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


def _key(p: Path) -> str:
    return os.path.normcase(str(Path(p).resolve()))


def create(name: str, description: str = "", copy_data_from: str | None = None, parent: str | None = None) -> dict:
    """A new, empty workspace with the standard folders: under Tharavu's workspaces folder, or in `parent` (a folder
    the user chose, where it gets the workspace's name). `copy_data_from`: start with a copy of another workspace's
    data files (its data/ folder, or for a user's folder the tabular files at its top level) and nothing else."""
    with _lock:
        meta, items, default = _read()
        name = _clean_name(name, {w["name"].lower() for w in items.values()} | {_main(meta)["name"].lower()})
        base = wid = _slug(name)
        while wid == MAIN or wid in items or (config.WORKSPACES_ROOT / wid).exists():
            wid = f"{base}-{secrets.token_hex(2)}"
        if parent:
            root = Path(parent).expanduser().resolve()
            why = refused(root / "x")
            if why or not root.is_dir():
                raise WorkspaceError(why or f"there is no folder {root}")
            folder = root / re.sub(r'[<>:"/\\|?*]+', "-", name).strip(" .")
            if folder.exists() and any(folder.iterdir()):
                raise WorkspaceError(f"{folder} already exists and is not empty: open it as a folder instead")
        else:
            folder = config.WORKSPACES_ROOT / wid
        config.ensure_layout(folder)
        if copy_data_from:
            src = path(copy_data_from)
            if get(copy_data_from)["layout"] == STANDARD:
                if (src / "data").is_dir():
                    shutil.copytree(src / "data", folder / "data", dirs_exist_ok=True)
            else:
                from .connectors.files import EXCEL_EXT, JSON_EXT, PARQUET_EXT, TEXT_EXT
                tabular = set(TEXT_EXT) | set(JSON_EXT) | set(PARQUET_EXT) | set(EXCEL_EXT)
                for f in src.iterdir():
                    if f.is_file() and f.suffix.lower() in tabular:
                        shutil.copy2(f, folder / "data" / f.name)
        now = time.time()
        rec = {"id": wid, "name": name, "description": (description or "").strip()[:300], "path": str(folder),
               "created_at": now, "last_used": now, "layout": STANDARD, "made_by_tharavu": True}
        items[wid] = rec
        _write(meta, items, default)
    return get(wid)


# ---------------------------------------------------------------------------------------------- a user's folder
def _system_folders() -> list[Path]:
    out = [config.STATE, config.SANDBOX_HOME, config.SANDBOX_SHARE]
    if sys.platform == "win32":
        for var in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
            if os.environ.get(var):
                out.append(Path(os.environ[var]))
    else:
        out += [Path(p) for p in ("/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/sbin", "/sys", "/usr", "/var", "/System", "/Library")]
    return out


def _in_own_temp(p: Path) -> bool:
    """Is p in this user's temporary folder? On macOS that is under /private/var/folders, inside the system folder
    /var, yet it is the user's own: a folder in it may be a workspace (Tharavu's own state there is still refused)."""
    try:
        tmp = Path(tempfile.gettempdir()).resolve()
    except OSError:
        return False
    return tmp.parent != tmp and (_key(p) == _key(tmp) or tmp in p.parents)


def refused(folder: Path) -> str | None:
    """Why a folder cannot be a workspace (None: it can). Not a drive's root and not the home folder itself (both too
    big to read as data, and full of things that are not), not a system folder, not Tharavu's own state."""
    try:
        p = Path(folder).expanduser().resolve()
    except (OSError, RuntimeError):
        return "that is not a folder that can be opened"
    if p.parent == p:
        return f"{p} is the whole drive: choose a folder in it"
    if _key(p) == _key(Path.home()):
        return "your home folder is too big to work in as a whole: choose a folder in it (Documents\\Analysis, say)"
    own = {_key(Path(s).resolve()) for s in (config.STATE, config.SANDBOX_HOME, config.SANDBOX_SHARE)}
    in_temp = _in_own_temp(p)
    for s in _system_folders():
        try:
            sp = s.resolve()
        except OSError:
            continue
        if in_temp and _key(sp) not in own:
            continue                                # the user's own temporary folder, though the system's /var holds it
        if _key(p) == _key(sp) or sp in p.parents:
            return f"{p} is a system folder or holds Tharavu's own state; choose another"
    return None


def folder_id(folder: Path) -> str:
    return "f-" + hashlib.sha1(_key(folder).encode("utf-8")).hexdigest()[:8]


def find(folder: Path) -> dict | None:
    """The workspace of this folder, if it is one."""
    k = _key(folder)
    return next((w for w in all_() if _key(Path(w["path"])) == k), None)


def add_folder(folder: str | Path, name: str | None = None, read_only: bool = False) -> dict:
    """Open a folder of the user's as a workspace (or return it, when it is one already)."""
    p = Path(folder).expanduser()
    if not p.is_absolute():
        raise WorkspaceError("give the folder's full path")
    p = p.resolve()
    if not p.is_dir():
        raise WorkspaceError(f"there is no folder {p}")
    why = refused(p)
    if why:
        raise WorkspaceError(why)
    known = find(p)
    if known:
        touch(known["id"])
        return get(known["id"])
    with _lock:
        meta, items, default = _read()
        taken = {w["name"].lower() for w in items.values()} | {_main(meta)["name"].lower()}
        want = " ".join((name or p.name or "Folder").split())[:60]
        label, i = want, 2
        while label.lower() in taken:
            label, i = f"{want} ({i})", i + 1
        wid = folder_id(p)
        now = time.time()
        items[wid] = {"id": wid, "name": label, "description": "", "path": str(p), "created_at": now,
                      "last_used": now, "layout": FOLDER, "read_only": bool(read_only)}
        _write(meta, items, default)
    return get(wid)


def update(wid: str, name: str | None = None, description: str | None = None, pinned: bool | None = None,
           read_only: bool | None = None) -> dict:
    with _lock:
        meta, items, default = _read()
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
        if pinned is not None:
            rec["pinned"] = bool(pinned)
        if read_only is not None:
            if wid == MAIN or rec.get("layout", STANDARD) != FOLDER:
                raise WorkspaceError("only a folder of yours can be opened read-only")
            rec["read_only"] = bool(read_only)
        _write(meta, items, default)
    return get(wid)


def delete(wid: str, files: bool = True) -> dict:
    """Take a workspace off the list. One Tharavu made is deleted with its files (unless `files` is False); a folder
    of the user's is only forgotten: its files stay, always. `main` cannot be removed. The caller makes sure no turn
    is running in it and decides what happens to its chats. Returns {"files_deleted": bool}."""
    if wid == MAIN:
        raise WorkspaceError("the main workspace cannot be deleted")
    with _lock:
        meta, items, default = _read()
        if wid not in items:
            raise KeyError(wid)
        rec = items.pop(wid)
        _write(meta, items, MAIN if default == wid else default)
    folder = Path(rec["path"]).resolve()
    try:
        from .engine import close_engine
        close_engine(folder)
    except Exception:
        pass
    made_here = rec.get("layout", STANDARD) == STANDARD and (config.WORKSPACES_ROOT.resolve() in folder.parents
                                                             or rec.get("made_by_tharavu"))
    if files and made_here and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
        return {"files_deleted": True}
    return {"files_deleted": False}


def walk(root: Path, limit: int = 20000, skip: set[str] | None = None, max_depth: int = 12):
    """The files under a folder, leaving out what is never data (IGNORED_DIRS, hidden folders and files) and
    stopping after `limit` files: a user's folder may be large."""
    skip = IGNORED_DIRS | (skip or set())
    n = 0
    base = len(Path(root).parts)
    for here, dirs, files in os.walk(root):
        depth = len(Path(here).parts) - base
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".") and depth < max_depth]
        for f in files:
            if f.startswith("."):
                continue
            yield Path(here) / f
            n += 1
            if n >= limit:
                return


def usage(wid: str, limit: int = 20000) -> dict:
    """How much is in a workspace: files and bytes (stops counting at `limit` files)."""
    n = size = 0
    try:
        for p in walk(path(wid), limit=limit):
            n += 1
            try:
                size += p.stat().st_size
            except OSError:
                pass
    except (OSError, KeyError):
        pass
    return {"files": n, "bytes": size, "more": n >= limit}


# ---------------------------------------------------------------------------------------------- the working folders
def layout_of(folder: Path) -> str:
    """The layout of the workspace at this folder (a folder that is not one: standard)."""
    k = _key(folder)
    if k == _key(config.DEFAULT_WORKSPACE):
        return STANDARD
    with _lock:
        _, items, _ = _read()
    for w in items.values():
        if _key(Path(w["path"])) == k:
            return w.get("layout") or STANDARD
    return STANDARD


def sub(kind: str, folder: Path | None = None) -> Path:
    """Where one of the working folders (config.WORKSPACE_DIRS) is in a workspace (None: the current one). In a
    user's folder Tharavu's own (cache, uploads, notes) are under .tharavu/, and "data" is the folder itself."""
    folder = Path(folder) if folder is not None else current()
    if layout_of(folder) == FOLDER:
        if kind in HIDDEN_KINDS:
            return folder / HIDDEN / kind
        if kind == "data":
            return folder
    return folder / kind


def sub_rel(kind: str, folder: Path | None = None) -> str:
    """`sub` as the analyst sees it: relative to the workspace, with forward slashes ("." for the folder itself)."""
    folder = Path(folder) if folder is not None else current()
    return sub(kind, folder).relative_to(folder).as_posix() or "."


def ensure(kind: str, folder: Path | None = None) -> Path:
    p = sub(kind, folder)
    p.mkdir(parents=True, exist_ok=True)
    return p


def prepare(folder: Path) -> None:
    """What a workspace needs before the sandbox is put on it: the standard folders for one Tharavu made; for a
    user's folder only .tharavu/ and outputs/ (a read-only folder's writable parts must exist to be mounted)."""
    if layout_of(folder) == STANDARD:
        config.ensure_layout(folder)
        return
    for kind in HIDDEN_KINDS:
        ensure(kind, folder)
    ensure("outputs", folder)


# ---------------------------------------------------------------------------------------------- picking a folder
def drives() -> list[str]:
    if sys.platform != "win32":
        return ["/"]
    return [f"{d}:\\" for d in string.ascii_uppercase if os.path.isdir(f"{d}:\\")]


def list_dirs(where: str | None) -> dict:
    """The folders in a folder, for the Studio's folder picker: names only, never a file's contents. With no folder:
    the home folder's usual places and the drives."""
    if not where:
        home = Path.home()
        places = [p for p in (home / "Documents", home / "Desktop", home / "Downloads", home / "OneDrive", home) if p.is_dir()]
        return {"path": None, "parent": None, "refused": None, "workspace": None,
                "dirs": [{"name": str(p), "path": str(p)} for p in places + [Path(d) for d in drives()]]}
    p = Path(where).expanduser()
    if not p.is_absolute() or not p.is_dir():
        raise WorkspaceError(f"there is no folder {where}")
    p = p.resolve()
    out = []
    try:
        for e in sorted(os.scandir(p), key=lambda e: e.name.lower()):
            try:
                if e.is_dir() and not e.name.startswith((".", "$")) and e.name not in IGNORED_DIRS:
                    out.append({"name": e.name, "path": str(Path(e.path))})
            except OSError:
                continue
            if len(out) >= 500:
                break
    except PermissionError:
        raise WorkspaceError(f"{p} cannot be read") from None
    return {"path": str(p), "parent": str(p.parent) if p.parent != p else None, "dirs": out, "refused": refused(p),
            "workspace": (find(p) or {}).get("id")}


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
