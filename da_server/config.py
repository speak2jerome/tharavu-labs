"""Paths, ports and settings.

Two folders matter and they are deliberately separate:

* ``WORKSPACE`` is mounted into the agent's sandbox. Everything in it is visible to the agent.
* ``STATE`` holds the vault, session logs and runtime files. It is never mounted into the sandbox.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = Path(os.environ.get("LOCALDA_WORKSPACE") or ROOT / "workspace").resolve()
STATE = Path(os.environ.get("LOCALDA_STATE") or ROOT / "state").resolve()
# The agent's home folders (harness config and session history, one per conversation). Mounted into the sandbox,
# so it lives outside STATE on purpose: nothing under STATE is ever visible to the agent.
SANDBOX_HOME = Path(os.environ.get("LOCALDA_SANDBOX_HOME") or ROOT / "sandbox_home").resolve()

UI_PORT = int(os.environ.get("LOCALDA_UI_PORT", "8790"))
AGENT_PORT = int(os.environ.get("LOCALDA_AGENT_PORT", "8791"))
HOST = "127.0.0.1"

LLMDYNO_DATA = Path(os.environ.get("LLMDYNO_DATA") or r"C:\LocalDA\llmdyno")

WORKSPACE_DIRS = ("data", "cache", "outputs", "pbi", "notes")

DEFAULT_SETTINGS = {
    "powerbi_modeling_eula_accepted": False,
    "default_cache_ttl_hours": 24,
    "auto_pull_max_rows": 2_000_000,
    "pull_max_rows": 5_000_000,
    "query_timeout_s": 300,
    "preview_rows": 20,
    "auto_start_runtime": True,
    "theme": "system",
    # filled in by scripts/select_runtime.py from LLMDyno's results
    "profile": None,
    "harness": None,
    # --- brakes: a turn must not run away or hang (ledger D-024)
    "turn_max_minutes": 30,             # a turn is stopped after this long; 0 = no limit
    "turn_checkin_minutes": 8,          # after this long the analyst is told to wrap up or report
    "tool_max_seconds": 600,            # one tool call (a command, a script) is ended after this long; 0 = no limit
    "stall_seconds": 300,               # nothing happening at all for this long ends the turn; 0 = off
    "max_tool_calls": 150,              # hard stop for one turn; 0 = no limit
    "nudge_tool_calls": 45,             # the analyst is told it is running long after this many
    "loop_repeat_limit": 4,             # the same command with the same result this many times: warn; twice that: stop
    "wrap_up_grace_seconds": 150,       # after a hard limit: this long to answer before the turn is stopped
    "thinking_budget_tokens": 2048,     # tokens of thinking per response; -1 = unlimited
    "size_requests": True,              # size each request first (quick / analysis / build) and fit the soft limits to it
    # --- what is known about the sources (D-026)
    "schema_ttl_hours": 24,
    "profile_ttl_hours": 168,
    "data_map_max_lines": 90,
    "profile_on_start": True,           # measure tables that have no profile yet, in the background after start
    # --- memory (D-027)
    "memory_default": "facts",          # what a new chat starts with: "none" | "facts" | "recent"
    "memory_auto_summary": True,
    # --- the web, through the gateway (D-028)
    "web_access": "on",                 # "off" | "on" | "allowlist"
    "web_allow_domains": [],
    "web_search_engine": "auto",        # "auto" | "duckduckgo" | "bing" (served through Yahoo) | "brave" | "mojeek"
    "web_max_requests_per_turn": 30,
    # --- image reading (D-029)
    "vision": "auto",                   # "off" | "auto": the model's own projector, on the CPU, when it is installed
    # --- decisions (D-030)
    "decision_endpoint": "",            # base URL of a Jev-compatible server (/v1/systemone); empty = the loaded model
    "decision_model": "",
    # --- Studio
    "ui_expand_details": False,         # thinking, commands and output start collapsed
    # --- reaching the Studio from another device of the user's (D-040). "off": this computer only.
    "remote_access": "off",             # "off" | "tailscale": also answer under this machine's tailnet name, for its owner
}

# settings the Studio may change, with the values each accepts (None = any value of the default's type)
CHOICES = {"memory_default": ("none", "facts", "recent"), "web_access": ("off", "on", "allowlist"),
           "vision": ("off", "auto"), "theme": ("system", "light", "dark"), "remote_access": ("off", "tailscale"),
           "web_search_engine": ("auto", "bing", "duckduckgo", "brave", "mojeek", "yahoo")}

_lock = threading.RLock()


def ensure_dirs() -> None:
    for d in WORKSPACE_DIRS:
        (WORKSPACE / d).mkdir(parents=True, exist_ok=True)
    for d in ("vault", "sessions", "logs", "runtime"):
        (STATE / d).mkdir(parents=True, exist_ok=True)


def settings() -> dict:
    with _lock:
        path = STATE / "settings.json"
        data = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                data = {}
        return {**DEFAULT_SETTINGS, **data}


def save_settings(patch: dict) -> dict:
    with _lock:
        cur = settings()
        for k, v in patch.items():
            if k not in DEFAULT_SETTINGS:
                continue
            default = DEFAULT_SETTINGS[k]
            if k in CHOICES and v not in CHOICES[k]:
                raise ValueError(f"{k} must be one of: {', '.join(CHOICES[k])}")
            if isinstance(default, bool):
                v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
            elif isinstance(default, int) and v is not None:
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise ValueError(f"{k} must be a whole number") from None
            elif isinstance(default, list) and not isinstance(v, list):
                v = [x.strip() for x in str(v or "").replace("\n", ",").split(",") if x.strip()]
            cur[k] = v
        STATE.mkdir(parents=True, exist_ok=True)
        tmp = STATE / "settings.json.tmp"
        # Only what differs from the defaults is written, so a default that improves later reaches an installation
        # whose user never chose otherwise.
        chosen = {k: v for k, v in cur.items() if k not in DEFAULT_SETTINGS or v != DEFAULT_SETTINGS[k]}
        tmp.write_text(json.dumps(chosen, indent=2), encoding="utf-8")
        tmp.replace(STATE / "settings.json")
        return cur


def agent_token() -> str:
    """The bearer token the sandbox presents to the agent API. It only ever grants agent-level calls (none of which
    returns a secret), so it is safe for the agent to see; it exists to keep other local processes from using the
    agent API by accident."""
    with _lock:
        path = STATE / "runtime" / "agent_token"
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        path.parent.mkdir(parents=True, exist_ok=True)
        tok = secrets.token_urlsafe(24)
        path.write_text(tok, encoding="utf-8")
        return tok


def in_workspace(rel: str | os.PathLike, must_exist: bool = False) -> Path:
    """Resolve a workspace-relative path and refuse anything that escapes the workspace (.., absolute paths,
    drive letters, symlinks pointing out)."""
    raw = str(rel).replace("\\", "/").strip()
    if raw.startswith("/workspace/"):
        raw = raw[len("/workspace/"):]
    elif raw == "/workspace":
        raw = ""
    p = Path(raw)
    if p.is_absolute() or p.drive or raw.startswith("/"):
        raise PermissionError(f"path must be relative to the workspace: {rel}")
    full = (WORKSPACE / p).resolve()
    if full != WORKSPACE and WORKSPACE not in full.parents:
        raise PermissionError(f"path is outside the workspace: {rel}")
    if must_exist and not full.exists():
        raise FileNotFoundError(f"no such file in the workspace: {raw}")
    return full


def rel(path: Path) -> str:
    """Workspace-relative path with forward slashes."""
    return path.resolve().relative_to(WORKSPACE).as_posix()
