"""The vision projector (mmproj) of the selected local model: is it there, and download it next to the model file.

    tharavu vision            download it (resumes; verifies the checksum)
    tharavu vision --check    say whether it is there

The projector lets the same model read images. Tharavu Labs runs it on the CPU (`--no-mmproj-offload`), so it costs
system RAM (about 0.9 GB for Qwen3.8-27B) and no VRAM. The file comes from the model's own Hugging Face repository;
its checksum is taken from LLMDyno's `repo-info` and verified after the download. The runtime starts with it the
next time it starts (Stop runtime, then Start).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

import httpx

from . import config, hostos, llmdyno_bridge

PREFER = ("mmproj-F16.gguf", "mmproj-BF16.gguf")


class VisionError(RuntimeError):
    pass


def _llmdyno(*args: str) -> dict:
    exe = shutil.which("llmdyno") or shutil.which("llmdyno", path=os.pathsep.join(hostos.user_bin()))
    if not exe:
        raise VisionError("the llmdyno command is not installed (`uv tool install llmdyno`)")
    env = {**os.environ, "LLMDYNO_DATA": str(config.LLMDYNO_DATA), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([exe, *args, "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, creationflags=hostos.NOWIN)
    if r.returncode != 0:
        raise VisionError(f"llmdyno {' '.join(args)} failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return json.loads(r.stdout[r.stdout.index("{"):])


def model_file() -> Path:
    """The selected local model's first file."""
    s = config.settings()
    if not s.get("profile") or not s.get("harness"):
        raise VisionError("no model is chosen yet: choose one under Models, or `tharavu use \"<model>\"`")
    d = llmdyno_bridge.ask("describe", {"profile": s["profile"], "harness": s["harness"]})
    if d.get("kind") != "local" or not (d.get("profile") or {}).get("model_path"):
        raise VisionError("the chosen model is not a local one: a cloud model brings its own vision")
    return Path(d["profile"]["model_path"])


def present(model: Path) -> Path | None:
    return next((model.parent / n for n in PREFER if (model.parent / n).exists()), None)


def fetch(model: Path, say: Callable[[str], None] = print) -> Path:
    """Download the projector of `model` next to it, resuming a partial download; the path of the verified file."""
    folder = model.parent
    repo = folder.name.replace("__", "/", 1)                 # LLMDyno stores owner__repo
    info = _llmdyno("repo-info", repo)
    variants = {v["id"]: v for v in info.get("variants", []) if v.get("mmproj")}
    name = next((n for n in PREFER if n in variants), None)
    if name is None:
        raise VisionError(f"{repo} has no vision projector: this model cannot read images")
    f = variants[name]["files"][0]
    target, part = folder / name, folder / (name + ".part")
    if target.exists() and target.stat().st_size == f["size"]:
        say(f"already there: {target}")
        return target
    url = f"https://huggingface.co/{repo}/resolve/main/{f['path']}"
    done = part.stat().st_size if part.exists() else 0
    say(f"downloading {name} ({f['size'] / 1e9:.2f} GB) from {url}" + (f", resuming at {done / 1e6:.0f} MB" if done else ""))
    headers = {"Range": f"bytes={done}-"} if done else {}
    t0, last = time.time(), 0.0
    with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=60) as r:
        if r.status_code not in (200, 206):
            raise VisionError(f"download failed: HTTP {r.status_code}")
        if r.status_code == 200:
            done = 0
        with open(part, "ab" if done else "wb") as out:
            for chunk in r.iter_bytes(1 << 20):
                out.write(chunk)
                done += len(chunk)
                if time.time() - last > 15:
                    last = time.time()
                    say(f"  {done / f['size']:.0%}  {done / 1e6:.0f} MB")
    h = hashlib.sha256()
    with open(part, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    if h.hexdigest() != f["sha256"]:
        raise VisionError(f"checksum mismatch: got {h.hexdigest()}, expected {f['sha256']}; "
                          f"the partial file is kept as {part.name}")
    part.replace(target)
    say(f"done in {time.time() - t0:.0f} s, checksum verified: {target}")
    return target
