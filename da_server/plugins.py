"""Plugins: what other people add to Tharavu Labs without changing it.

A plugin is a Python module with one function, `register(api)`. Through `api` it can add:

* **connectors**       a new kind of data source (`api.connector(MyConnector)`): the Connector SDK;
* **commands**         a new `da <verb>` the analyst can call, running here in the gateway, next to the data
                       (`@api.command("abtest", "…", [Arg(...)])`);
* **skills**           an analysis recipe that runs *in the sandbox*, as the built-in ones do (`api.skill(path)`);
* **guides**           a topic for `da guide <topic>`, and a line in the analyst's routing table that tells it
                       when to reach for the plugin (`api.guide(topic, text, route=(job, use, not))`);
* **deck themes**      a house style (`api.deck_theme(name, theme)`);
* **hooks**            `api.on_turn_end(fn)`.

Where plugins come from
-----------------------
1. A folder under the plugins directory (`<home>/plugins/<id>/plugin.py`, optional `plugin.toml`).
2. An installed Python package that declares an entry point in the group `tharavu_labs.plugins`.

What keeps this safe
--------------------
A plugin's code runs in the gateway, with the gateway's rights: it could read the vault. So:

* Nothing is ever loaded from a workspace. The plugins directory is outside every workspace and is not mounted
  into the sandbox: the analyst cannot install or change a plugin.
* A plugin does nothing until the **user** enables it (Studio → Settings → Extensions, or `tharavu plugins
  enable`). Enabling records a fingerprint of the code; if the code changes afterwards the plugin is held back
  until it is enabled again.
* What a plugin's command returns goes through the same scrubbing and the same audit log as every other command.
* A plugin that fails to load, or whose command raises, is reported and skipped; the rest carries on.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import re
import shutil
import sys
import threading
import time
import tomllib
from pathlib import Path

from . import commands as _commands
from . import config, guides

GROUP = "tharavu_labs.plugins"
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,40}$")
_lock = threading.RLock()
_loaded: dict[str, dict] = {}            # id -> {"provides": {...}, "error": str | None, "undo": [callables]}
_routes: dict[str, list[tuple[str, str, str]]] = {}
_done = False
BUILTIN_COMMANDS: set[str] = set()


class PluginError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------- what the user enabled
def _state_file() -> Path:
    return config.STATE / "plugins.json"


def _state() -> dict:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"enabled": {}}


def _save_state(data: dict) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(f)


def _fingerprint(folder: Path) -> str:
    """A hash of every source file of a folder plugin, so a change after enabling is noticed."""
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() in (".py", ".toml", ".json", ".md", ".txt", ".sql"):
            h.update(p.relative_to(folder).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:24]


# ---------------------------------------------------------------------------------------------- finding plugins
def _folder_plugins() -> list[dict]:
    out = []
    root = config.PLUGINS
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        entry = d / "plugin.py" if (d / "plugin.py").is_file() else (d / "__init__.py" if (d / "__init__.py").is_file() else None)
        if not d.is_dir() or entry is None or not ID_RE.match(d.name.lower()):
            continue
        meta = {}
        if (d / "plugin.toml").is_file():
            try:
                meta = tomllib.loads((d / "plugin.toml").read_text(encoding="utf-8"))
                meta = meta.get("plugin", meta)
            except (tomllib.TOMLDecodeError, OSError):
                meta = {}
        out.append({"id": d.name.lower(), "name": str(meta.get("name") or d.name), "version": str(meta.get("version") or ""),
                    "description": str(meta.get("description") or ""), "author": str(meta.get("author") or ""), "source": "folder",
                    "path": str(d), "entry": str(entry), "fingerprint": _fingerprint(d)})
    return out


def _package_plugins() -> list[dict]:
    from importlib import metadata
    out = []
    try:
        eps = metadata.entry_points(group=GROUP)
    except Exception:
        return out
    for ep in eps:
        pid = ep.name.lower()
        if not ID_RE.match(pid):
            continue
        dist = ep.dist
        md = dist.metadata if dist is not None else {}
        out.append({"id": pid, "name": str(md.get("Name") or ep.name), "version": str(getattr(dist, "version", "") or ""),
                    "description": str(md.get("Summary") or ""), "author": str(md.get("Author") or md.get("Author-email") or ""),
                    "source": "package", "path": ep.value, "entry": ep.value, "fingerprint": f"{md.get('Name')}=={getattr(dist, 'version', '')}",
                    "_ep": ep})
    return out


def discover() -> list[dict]:
    """Every plugin that could be enabled: folders first; a package of the same id is shadowed by the folder."""
    seen, out = set(), []
    for p in _folder_plugins() + _package_plugins():
        if p["id"] not in seen:
            seen.add(p["id"])
            out.append(p)
    return out


# ---------------------------------------------------------------------------------------------- the API a plugin gets
class PluginAPI:
    """What `register(api)` receives. Everything a plugin adds goes through here, so it can be listed and removed."""

    def __init__(self, plugin: dict):
        self.id, self.name, self.version = plugin["id"], plugin["name"], plugin["version"]
        self._folder = Path(plugin["path"]) if plugin["source"] == "folder" else None
        self.provides: dict[str, list[str]] = {"connectors": [], "commands": [], "skills": [], "guides": [], "themes": [], "hooks": []}
        self._undo: list = []

    # ---- adding things
    def connector(self, cls) -> type:
        """Add a kind of data source. `cls` subclasses tharavu_labs.sdk.Connector."""
        from . import connectors
        from .connectors.base import Connector
        if not (isinstance(cls, type) and issubclass(cls, Connector)):
            raise PluginError("api.connector takes a subclass of Connector")
        t = str(getattr(cls, "type", "") or "")
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", t):
            raise PluginError(f"a connector's `type` must be a lowercase word, got '{t}'")
        if t in connectors.TYPES and getattr(connectors.TYPES[t], "_plugin", None) != self.id:
            raise PluginError(f"there is already a connector of type '{t}'")
        if not getattr(cls, "label", ""):
            raise PluginError(f"connector '{t}' needs a `label` (what the user sees)")
        cls._plugin = self.id
        connectors.register(cls)
        self.provides["connectors"].append(t)
        self._undo.append(lambda: connectors.TYPES.pop(t, None))
        return cls

    def command(self, name: str, summary: str, args: list | None = None, group: str | None = None, examples: list[str] | None = None,
                stdin: str | None = None):
        """Add a `da <name>` command. The function returns `ok(...)` or `fail(...)` (tharavu_labs.sdk)."""
        name = " ".join(str(name).split()).lower()
        if not re.fullmatch(r"[a-z][a-z0-9_-]*( [a-z][a-z0-9_-]*)?", name):
            raise PluginError(f"'{name}' is not a command name (one or two lowercase words)")

        def deco(fn):
            existing = _commands.REGISTRY.get(name)
            if (existing is not None and getattr(existing.func, "_plugin", None) != self.id) or name.split()[0] in BUILTIN_COMMANDS:
                raise PluginError(f"the command 'da {name}' belongs to Tharavu Labs itself; pick another name")
            fn._plugin = self.id
            _commands.REGISTRY[name] = _commands.Command(name, fn, summary, list(args or []), group or self.name, list(examples or []), stdin)
            self.provides["commands"].append(name)
            self._undo.append(lambda: _commands.REGISTRY.pop(name, None))
            return fn
        return deco

    def skill(self, path: str | Path) -> str:
        """Add an analysis recipe that runs in the sandbox: a Python file whose docstring starts with
        `name: one line` (see da_client/skills). The analyst runs it with `da skill run <name>`."""
        p = Path(path)
        if not p.is_absolute() and self._folder is not None:
            p = self._folder / p
        if not p.is_file() or p.suffix != ".py" or not re.fullmatch(r"[a-z][a-z0-9_]*", p.stem):
            raise PluginError(f"a skill is a Python file with a lowercase name: {path}")
        if (config.ROOT / "da_client" / "skills" / p.name).exists():
            raise PluginError(f"there is already a built-in skill called '{p.stem}'")
        dest = config.SANDBOX_SHARE / "skills" / p.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)
        self.provides["skills"].append(p.stem)
        self._undo.append(lambda: dest.unlink(missing_ok=True))
        return p.stem

    def guide(self, topic: str, text: str, route: tuple[str, str, str] | None = None) -> None:
        """Add a topic to `da guide`. `route` = (the job, what to use, what not to do instead) puts one line in the
        analyst's standing instructions, so it knows when to reach for this plugin."""
        topic = str(topic).lower()
        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,30}", topic):
            raise PluginError(f"'{topic}' is not a guide topic (one lowercase word)")
        if guides.get(topic) is not None and topic not in [g for p in _loaded.values() for g in p["provides"]["guides"]]:
            raise PluginError(f"there is already a guide '{topic}'")
        guides.register(topic, str(text))
        self.provides["guides"].append(topic)
        if route:
            if len(route) != 3 or not all(isinstance(x, str) and x.strip() for x in route):
                raise PluginError("route is three short texts: (the job, what to use, what not to do instead)")
            _routes.setdefault(self.id, []).append(tuple(" ".join(x.split())[:160] for x in route))

        def undo():
            guides._GUIDES.pop(topic, None)
            if topic in guides.TOPICS:
                guides.TOPICS.remove(topic)
            _routes.pop(self.id, None)
        self._undo.append(undo)

    def deck_theme(self, name: str, theme: dict) -> None:
        """Add a look for decks, documents and workbooks ("about", "colors", "fonts", "style", "series")."""
        from .reports import deck_themes
        name = str(name).lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", name) or (name in deck_themes.THEMES and name not in self.provides["themes"]):
            raise PluginError(f"'{name}' cannot be used as a theme name (taken, or not a lowercase word)")
        problems = deck_themes.problems({"base": "light", **{k: v for k, v in theme.items() if k in ("colors", "fonts", "style", "series")}})
        if problems:
            raise PluginError("the theme is not valid: " + "; ".join(problems))
        deck_themes.register(name, theme)
        self.provides["themes"].append(name)
        self._undo.append(lambda: deck_themes.THEMES.pop(name, None))

    def on_turn_end(self, fn) -> None:
        """Call `fn(session id, turn number, status)` when a turn has ended. It must not raise or block for long."""
        from .runtime import runtime
        runtime().after_turn.append(fn)
        self.provides["hooks"].append(getattr(fn, "__name__", "turn_end"))
        self._undo.append(lambda: fn in runtime().after_turn and runtime().after_turn.remove(fn))

    # ---- what a command may use
    @property
    def workspace(self) -> Path:
        """The workspace of the chat that is calling (the only place a plugin should write files)."""
        return Path(config.WORKSPACE)

    def path(self, relative: str, must_exist: bool = False) -> Path:
        """A workspace path, refused when it would leave the workspace."""
        return config.in_workspace(relative, must_exist=must_exist)

    def sql(self, query: str):
        """Run DuckDB SQL over the analytics engine (cache.*, files.*, <connection>.<schema>.<table>): a pyarrow Table."""
        from .engine import engine
        table, _ = engine().run(query)
        return table

    def save_table(self, name: str, table, query: str | None = None) -> str:
        """Keep a pyarrow Table (or a pandas DataFrame) as cache.<name>."""
        import pyarrow as pa

        from .engine import engine
        if not isinstance(table, pa.Table):
            table = pa.Table.from_pandas(table, preserve_index=False)
        engine().store_table(name.lower(), table, source=None, kind="derived", query=query or f"plugin {self.id}")
        return f"cache.{name.lower()}"

    def setting(self, key: str, default=None):
        """A setting of Tharavu Labs (read only)."""
        return config.settings().get(key, default)

    def log(self, message: str) -> None:
        print(f"[plugin {self.id}] {message}", flush=True)


# ---------------------------------------------------------------------------------------------- loading
def _import(plugin: dict):
    if plugin["source"] == "package":
        return plugin["_ep"].load()
    entry = Path(plugin["entry"])
    name = f"tharavu_plugin_{plugin['id'].replace('-', '_')}"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, entry, submodule_search_locations=[str(entry.parent)] if entry.name == "__init__.py" else None)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _unload(pid: str) -> None:
    rec = _loaded.pop(pid, None)
    if rec:
        for undo in reversed(rec.get("undo") or []):
            try:
                undo()
            except Exception:
                pass
    _routes.pop(pid, None)


def _load_one(plugin: dict) -> None:
    api = PluginAPI(plugin)
    try:
        target = _import(plugin)
        register = target if callable(target) and not isinstance(target, type(sys)) else getattr(target, "register", None)
        if not callable(register):
            raise PluginError("it has no register(api) function")
        register(api)
        _loaded[plugin["id"]] = {"provides": api.provides, "error": None, "undo": api._undo, "at": time.time()}
    except Exception as e:
        for undo in reversed(api._undo):
            try:
                undo()
            except Exception:
                pass
        _routes.pop(plugin["id"], None)
        _loaded[plugin["id"]] = {"provides": {k: [] for k in api.provides}, "error": f"{type(e).__name__}: {str(e)[:300]}", "undo": [], "at": time.time()}
        print(f"[plugins] {plugin['id']} was not loaded: {type(e).__name__}: {e}", flush=True)


def load(force: bool = False) -> None:
    """Load every enabled plugin whose code is what the user enabled. Safe to call often."""
    global _done
    with _lock:
        if _done and not force:
            return
        _done = True
        _commands.load_optional()                    # every built-in command is registered before a plugin may add one
        if not BUILTIN_COMMANDS:
            BUILTIN_COMMANDS.update(n.split()[0] for n, c in _commands.REGISTRY.items() if not getattr(c.func, "_plugin", None))
        enabled = _state().get("enabled") or {}
        for pid in list(_loaded):
            _unload(pid)
        share = config.SANDBOX_SHARE / "skills"
        if share.is_dir():
            for f in share.glob("*.py"):
                f.unlink(missing_ok=True)
        for p in discover():
            rec = enabled.get(p["id"])
            if rec and rec.get("fingerprint") == p["fingerprint"]:
                _load_one(p)


def all_() -> list[dict]:
    """Every plugin found, with whether it is enabled, loaded, and what it adds."""
    load()
    enabled = _state().get("enabled") or {}
    out = []
    for p in discover():
        rec = enabled.get(p["id"])
        on = bool(rec)
        changed = on and rec.get("fingerprint") != p["fingerprint"]
        ld = _loaded.get(p["id"]) or {}
        out.append({"id": p["id"], "name": p["name"], "version": p["version"], "description": p["description"], "author": p["author"],
                    "source": p["source"], "path": p["path"], "enabled": on and not changed, "changed": bool(changed),
                    "loaded": bool(ld) and not ld.get("error"), "error": ld.get("error"),
                    "provides": ld.get("provides") or {"connectors": [], "commands": [], "skills": [], "guides": [], "themes": [], "hooks": []}})
    return out


def enable(pid: str) -> dict:
    """The user's decision to let a plugin run. Records the code as it is now."""
    with _lock:
        p = next((x for x in discover() if x["id"] == pid), None)
        if p is None:
            raise KeyError(pid)
        data = _state()
        data.setdefault("enabled", {})[pid] = {"at": time.time(), "fingerprint": p["fingerprint"], "source": p["source"]}
        _save_state(data)
        load(force=True)
    return next(x for x in all_() if x["id"] == pid)


def disable(pid: str) -> None:
    with _lock:
        data = _state()
        if pid not in (data.get("enabled") or {}):
            raise KeyError(pid)
        del data["enabled"][pid]
        _save_state(data)
        load(force=True)


@guides.section(15)
def _plugin_routes(sid: str | None) -> str | None:
    """One line per route a plugin registered, so the analyst knows the plugin exists and when to use it."""
    rows = [r for pid in sorted(_routes) for r in _routes[pid]][:12]
    if not rows:
        return None
    return ("## Added by plugins\n\n| The job | Use | Not |\n|---|---|---|\n" + "\n".join(f"| {a} | {b} | {c} |" for a, b, c in rows))


@_commands.command("plugins", "What plugins add here: their commands, sandbox skills, guides and source types.", group="Start here")
def cmd_plugins() -> dict:
    rows = []
    for p in all_():
        if not p["loaded"]:
            continue
        pr = p["provides"]
        adds = "; ".join(x for x in (("commands: " + ", ".join("da " + c for c in pr["commands"])) if pr["commands"] else "",
                                     ("skills: " + ", ".join(pr["skills"])) if pr["skills"] else "",
                                     ("guides: " + ", ".join(pr["guides"])) if pr["guides"] else "",
                                     ("source types: " + ", ".join(pr["connectors"])) if pr["connectors"] else "",
                                     ("deck themes: " + ", ".join(pr["themes"])) if pr["themes"] else "") if x)
        rows.append([p["name"], p["description"][:90], adds])
    if not rows:
        return _commands.ok("no plugins are enabled", hint="the user installs and enables plugins in the Studio (Settings → Extensions)")
    return _commands.ok(f"{len(rows)} plugin(s)", table=_commands.rows_table(["plugin", "what it is", "adds"], rows),
                        hint="da <command> --help · da skill run <skill> --help · da guide <topic>")


load()
