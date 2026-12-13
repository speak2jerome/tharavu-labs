"""Ask LLMDyno (installed in its own isolated environment) about profiles, providers, models, harnesses and paths.

See llmdyno_helper.py: it runs under LLMDyno's interpreter and answers in JSON.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import config

HELPER = Path(__file__).resolve().parent / "llmdyno_helper.py"
NOWIN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class LLMDynoError(RuntimeError):
    pass


def python() -> Path:
    """LLMDyno's own interpreter: where `uv tool install llmdyno` or `pipx install llmdyno` put it, or the one the
    `llmdyno` command on the PATH starts."""
    env = os.environ.get("LLMDYNO_PYTHON")
    if env and Path(env).exists():
        return Path(env)
    home = Path.home()
    exe = "python.exe" if os.name == "nt" else "python"
    bindir = "Scripts" if os.name == "nt" else "bin"
    places = []
    if os.name == "nt":
        places.append(Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "uv" / "tools" / "llmdyno" / bindir / exe)
        places.append(home / "pipx" / "venvs" / "llmdyno" / bindir / exe)
    else:
        data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
        places += [data / "uv" / "tools" / "llmdyno" / bindir / exe, data / "pipx" / "venvs" / "llmdyno" / bindir / exe,
                   home / ".local" / "pipx" / "venvs" / "llmdyno" / bindir / exe, home / "Library" / "Application Support" / "uv" / "tools" / "llmdyno" / bindir / exe]
    for p in places:
        if p.exists():
            return p
    cmd = shutil.which("llmdyno")
    if cmd:
        c = Path(cmd)
        sibling = c.resolve().parent / exe
        if sibling.exists():
            return sibling
        if os.name != "nt":                         # a script: its first line names the interpreter
            try:
                first = c.read_bytes()[:300].split(b"\n", 1)[0].decode("utf-8", "replace")
                if first.startswith("#!") and Path(first[2:].strip().split(" ")[0]).exists():
                    return Path(first[2:].strip().split(" ")[0])
            except OSError:
                pass
    try:                                            # installed into the application's own environment
        import importlib.util
        if importlib.util.find_spec("llmdyno") is not None:
            return Path(sys.executable)
    except (ImportError, ValueError):
        pass
    raise LLMDynoError("LLMDyno is not installed. It runs the models: `uv tool install llmdyno` (or `pipx install llmdyno`), "
                       "then `llmdyno setup`; see `tharavu doctor`")


def environment() -> dict:
    return {**os.environ, "LLMDYNO_DATA": str(config.LLMDYNO_DATA), "PYTHONIOENCODING": "utf-8"}


def ask(action: str, request: dict | None = None, timeout: float = 120) -> dict:
    p = subprocess.run([str(python()), str(HELPER), action], input=json.dumps(request or {}), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, env=environment(), creationflags=NOWIN)
    line = next((ln for ln in reversed(p.stdout.strip().splitlines()) if ln.startswith("{")), "")
    if not line:
        raise LLMDynoError(f"LLMDyno helper '{action}' failed: {(p.stderr or p.stdout).strip()[-400:]}")
    out = json.loads(line)
    if not out.get("ok", True):
        raise LLMDynoError(out.get("error", f"LLMDyno helper '{action}' failed"))
    return out


def start(action: str, request: dict | None = None, log: Path | None = None) -> subprocess.Popen:
    """Run a long action (a download) without waiting for it. Its output goes to `log`."""
    out = open(log, "ab") if log else subprocess.DEVNULL
    proc = subprocess.Popen([str(python()), str(HELPER), action], stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT,
                            env=environment(), creationflags=NOWIN)
    proc.stdin.write(json.dumps(request or {}).encode("utf-8"))
    proc.stdin.close()
    return proc


_paths: dict | None = None


def paths() -> dict:
    global _paths
    if _paths is None:
        _paths = ask("paths")
    return _paths


FAST_API = (1, 2)                     # LLMDyno 0.9.0: MTP drafting, the GPU expert cache, and an answer that holds while loaded
UPDATE = "uv tool upgrade llmdyno   (or: pipx upgrade llmdyno)"


def slow_reason(api_version) -> str | None:
    """Why the installed LLMDyno runs local models slower than it could, or None. LLMDyno 0.8 added MTP drafting and
    the GPU expert cache (about twice as fast on a 16 GB card); 0.9 stopped it from answering with a slower layout
    while the model is loaded, which made the Studio reload the model that way (R-033 … R-037)."""
    try:
        have = tuple(int(x) for x in str(api_version).split(".")[:2])
    except ValueError:
        return None
    if len(have) < 2 or have[0] != FAST_API[0] or have >= FAST_API:
        return None
    if have < (1, 1):
        return "no MTP drafting or GPU expert cache: local models run at about half the speed LLMDyno 0.9 gives"
    return "it can give a slower layout while a model is loaded, and the Studio then reloads the model that way"
