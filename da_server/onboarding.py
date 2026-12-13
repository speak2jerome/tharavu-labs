"""The first run (R-023, Phase G): who the user is, what this computer can do, which model and harness to start with,
the default folder, the knowledge base, and whether to run the full benchmark. The Studio shows it as a few short
steps; everything here is what those steps ask the server for.

State in settings: `user_name`, and `onboarding` = {"done_at", "skipped": [step ids], "choice": {...}}. An installation
that was set up before onboarding existed (a model chosen and chats made) counts as done, so nobody is sent through
it twice; "Run setup again" in the Studio clears `done_at`.
"""
from __future__ import annotations

import shutil
import time

from . import config, guides


def state() -> dict:
    s = config.settings()
    ob = dict(s.get("onboarding") or {})
    existing = bool(s.get("profile")) and _has_chats()
    return {"done": bool(ob.get("done_at")) or (existing and "done_at" not in ob), "existing": existing,
            "user_name": s.get("user_name") or "", "onboarding": ob}


def _has_chats() -> bool:
    try:
        from .sessions import store
        return bool(store().list())
    except Exception:  # noqa: BLE001
        return False


def save(patch: dict) -> dict:
    """Save what a step decided: `user_name`, `done` (True: finished now; False: show it again), `skipped`, `choice`."""
    s = config.settings()
    ob = dict(s.get("onboarding") or {})
    out = {}
    if "user_name" in patch:
        out["user_name"] = " ".join(str(patch["user_name"] or "").split())[:60]
    if "done" in patch:
        ob["done_at"] = time.time() if patch["done"] else None
    for k in ("skipped", "choice"):
        if k in patch:
            ob[k] = patch[k]
    out["onboarding"] = ob
    config.save_settings(out)
    return state()


# ---------------------------------------------------------------------------------------------- this computer
def checks() -> dict:
    """The machine and what the Studio needs, each with what to do when it is missing: {"machine", "items": [{id,
    label, ok, detail, fix}]}."""
    from . import models, ollama, sandbox
    from .runtime import runtime
    items = []
    docker = sandbox.docker_version()
    items.append({"id": "docker", "label": "Docker", "ok": bool(docker), "detail": docker or "not running",
                  "fix": None if docker else "Start Docker Desktop (or install it from docker.com); the analyst's sandbox runs in it."})
    ok, why = models.available()
    fix = "uv tool install llmdyno && llmdyno setup"
    slow = None
    if ok:                                   # installed: is it one whose public API this application speaks (0.7 and later)?
        from . import llmdyno_bridge
        try:
            p = llmdyno_bridge.paths()
            why = f"version {p.get('version')}"
            slow = llmdyno_bridge.slow_reason(p.get("api_version"))
        except llmdyno_bridge.LLMDynoError as e:
            ok, why, fix = False, str(e)[:240], "uv tool upgrade llmdyno"
    items.append({"id": "llmdyno", "label": "LLMDyno", "ok": ok, "detail": why,
                  "fix": None if ok else fix})
    if slow:                                 # works, but local models would run slower than they can (LLMDyno before 0.9)
        items.append({"id": "llmdyno_speed", "label": "LLMDyno 0.9 or later (faster local models)", "ok": False, "optional": True,
                      "detail": slow, "fix": "Update LLMDyno: uv tool upgrade llmdyno"})
    gpu = runtime().gpu()
    items.append({"id": "gpu", "label": "Graphics card", "ok": bool(gpu),
                  "detail": f"{gpu['name']}, {gpu['vram_total_mib'] / 1024:.0f} GB" if gpu else "none found: models run on the processor, slowly",
                  "fix": None if gpu else "A model in the cloud is an option (Models › Add a provider)."})
    try:
        free = shutil.disk_usage(config.HOME).free
    except OSError:
        free = 0
    items.append({"id": "disk", "label": "Free disk space", "ok": free > 40e9, "detail": f"{free / 1e9:.0f} GB free",
                  "fix": None if free > 40e9 else "A local model takes 10–35 GB: free some space, or use a cloud model."})
    image = None
    try:
        h = next((x for x in models.overview()["harnesses"] if x["id"] == (config.settings().get("harness") or "pi")), None)
        image = f"tharavu-agent:{h['id']}-{h['version']}" if h else None
    except Exception:  # noqa: BLE001
        pass
    if docker and image:
        built = sandbox.image_exists(image)
        items.append({"id": "sandbox", "label": "The analyst's sandbox", "ok": True,
                      "detail": "ready" if built else "built the first time the runtime starts (a few minutes, once)", "fix": None})
    o = ollama.status()
    items.append({"id": "ollama", "label": "Ollama", "ok": True, "optional": True,
                  "detail": f"version {o['version']}" if o["running"] else "not running (optional)",
                  "fix": None if o["running"] else "Optional: Ollama's models can be used too (ollama.com/download)."})
    try:
        machine = models.specs()
    except Exception:  # noqa: BLE001
        machine = {}
    return {"machine": machine, "items": items, "ready": all(i["ok"] for i in items if not i.get("optional"))}


def recommend(fit: dict) -> dict:
    """From a quick fit (bench.quick_fit): the model to start with and the harness, with the reasons in words.
    Prefers a model already on this computer that fits, then LLMDyno's recommended order, largest quantisation that
    fits wholly on the card. Harness: Pi (fastest, the one the Studio is tuned on)."""
    from . import models
    reasons = []
    on_disk = []
    try:
        on_disk = [p for p in models.overview()["profiles"] if p["kind"] == "local" and p.get("model_status") == "ready"]
    except Exception:  # noqa: BLE001
        pass
    pick = None
    # fits the card, and the llama.cpp here can load it (LLMDyno 0.7 says when it cannot: a model newer than the build)
    fitting = [c for c in fit.get("candidates") or [] if (c.get("best") or {}).get("verdict") == "fits"
               and (c.get("best") or {}).get("llama_cpp_ok") is not False]
    for c in fitting:
        mine = next((p for p in on_disk if (p.get("repo") or "") == c["repo"]), None)
        if mine:
            pick = {"kind": "profile", "profile": mine["id"], "name": mine["name"], "repo": c["repo"], "quant": mine.get("quant")}
            reasons.append(f"{mine['name']} is already on this computer and fits the graphics card.")
            break
    if pick is None and fitting:
        c = fitting[0]
        pick = {"kind": "download", "repo": c["repo"], "quant": c["best"]["quant"], "name": f"{c.get('family') or c['repo']} {c['best']['quant']}",
                "size_bytes": c["best"].get("size_bytes"), "decode_tps": c["best"].get("decode_tps")}
        reasons.append(f"{pick['name']} fits the graphics card wholly at 64k context"
                       + (f" and should write about {round(c['best']['decode_tps'])} tokens a second" if c["best"].get("decode_tps") else "")
                       + (f"; {c['why']}" if c.get("why") else "."))
    if pick is None:
        reasons.append("No local model fits this computer well; a cloud model is the better start (Models › Add a provider).")
    reasons.append("Harness: Pi, the fastest in the benchmarks and the one the Studio is tuned and tested on. OpenCode and "
                   "Qwen Code can be chosen per chat.")
    return {"model": pick, "harness": "pi", "reasons": reasons}


@guides.section(5)
def _user_name(sid: str | None) -> str | None:
    name = (config.settings().get("user_name") or "").strip()
    return f"## Who you work for\n\nThe user's name is {name}." if name else None
