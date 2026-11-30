"""Download the vision projector (mmproj) that belongs to the selected model, next to the model file.

    .venv\\Scripts\\python.exe scripts\\get_vision_projector.py            download (resumes; verifies sha256)
    .venv\\Scripts\\python.exe scripts\\get_vision_projector.py --check    say whether it is there

The projector lets the same model read images. Tharavu Labs runs it on the CPU (`--no-mmproj-offload`), so it costs
system RAM (about 0.9 GB) and no VRAM. The file comes from the same Hugging Face repository as the model; its
checksum is taken from LLMDyno's `repo-info` and verified after the download.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PREFER = ("mmproj-F16.gguf", "mmproj-BF16.gguf")


def llmdyno(*args: str) -> dict:
    exe = shutil.which("llmdyno") or str(Path.home() / ".local" / "bin" / "llmdyno.exe")
    env = {**os.environ, "LLMDYNO_DATA": os.environ.get("LLMDYNO_DATA", r"C:\LocalDA\llmdyno"), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([exe, *args, "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if r.returncode != 0:
        raise SystemExit(f"llmdyno {' '.join(args)} failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return json.loads(r.stdout[r.stdout.index("{"):])


def model_file() -> Path:
    from da_server import config, llmdyno_bridge
    s = config.settings()
    d = llmdyno_bridge.ask("describe", {"profile": s["profile"], "harness": s["harness"]})
    return Path(d["profile"]["model_path"])


def main() -> int:
    model = model_file()
    folder = model.parent
    have = next((folder / n for n in PREFER if (folder / n).exists()), None)
    if "--check" in sys.argv:
        print(f"model: {model.name}\nprojector: {have or 'not downloaded'}")
        return 0 if have else 1
    repo = folder.name.replace("__", "/", 1)                 # LLMDyno stores owner__repo
    info = llmdyno("repo-info", repo)
    variants = {v["id"]: v for v in info["variants"] if v.get("mmproj")}
    name = next((n for n in PREFER if n in variants), None)
    if name is None:
        print(f"{repo} has no vision projector: this model cannot read images")
        return 1
    f = variants[name]["files"][0]
    target, part = folder / name, folder / (name + ".part")
    if target.exists() and target.stat().st_size == f["size"]:
        print(f"already there: {target}")
        return 0
    url = f"https://huggingface.co/{repo}/resolve/main/{f['path']}"
    done = part.stat().st_size if part.exists() else 0
    print(f"downloading {name} ({f['size'] / 1e9:.2f} GB) from {url}" + (f", resuming at {done / 1e6:.0f} MB" if done else ""), flush=True)
    headers = {"Range": f"bytes={done}-"} if done else {}
    t0, last = time.time(), 0.0
    with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=60) as r:
        if r.status_code not in (200, 206):
            print(f"download failed: HTTP {r.status_code}")
            return 1
        if r.status_code == 200:
            done = 0
        with open(part, "ab" if done else "wb") as out:
            for chunk in r.iter_bytes(1 << 20):
                out.write(chunk)
                done += len(chunk)
                if time.time() - last > 15:
                    last = time.time()
                    print(f"  {done / f['size']:.0%}  {done / 1e6:.0f} MB", flush=True)
    h = hashlib.sha256()
    with open(part, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    if h.hexdigest() != f["sha256"]:
        print(f"checksum mismatch: got {h.hexdigest()}, expected {f['sha256']}; the partial file is kept as {part.name}")
        return 1
    part.replace(target)
    print(f"done in {time.time() - t0:.0f} s, checksum verified: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
