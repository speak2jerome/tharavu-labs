"""Ask LLMDyno (installed in its own isolated environment) about profiles, harnesses and paths.

See scripts/llmdyno_helper.py: it runs under LLMDyno's interpreter and answers in JSON.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import config


class LLMDynoError(RuntimeError):
    pass


def python() -> Path:
    """LLMDyno's own interpreter (the `uv tool` environment)."""
    env = os.environ.get("LLMDYNO_PYTHON")
    if env and Path(env).exists():
        return Path(env)
    cand = Path(os.environ.get("APPDATA", "")) / "uv" / "tools" / "llmdyno" / "Scripts" / "python.exe"
    if cand.exists():
        return cand
    exe = shutil.which("llmdyno")
    if exe:
        sibling = Path(exe).resolve().parent / "python.exe"
        if sibling.exists():
            return sibling
    raise LLMDynoError("LLMDyno is not installed (expected `uv tool install llmdyno`)")


def ask(action: str, request: dict | None = None, timeout: float = 120) -> dict:
    env = {**os.environ, "LLMDYNO_DATA": str(config.LLMDYNO_DATA), "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([str(python()), str(config.ROOT / "scripts" / "llmdyno_helper.py"), action],
                       input=json.dumps(request or {}), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, env=env,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    line = next((ln for ln in reversed(p.stdout.strip().splitlines()) if ln.startswith("{")), "")
    if not line:
        raise LLMDynoError(f"LLMDyno helper '{action}' failed: {(p.stderr or p.stdout).strip()[-400:]}")
    out = json.loads(line)
    if not out.get("ok", True):
        raise LLMDynoError(out.get("error", f"LLMDyno helper '{action}' failed"))
    return out


_paths: dict | None = None


def paths() -> dict:
    global _paths
    if _paths is None:
        _paths = ask("paths")
    return _paths
