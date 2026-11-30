"""Bridge to LLMDyno's internals. Run with LLMDyno's own Python, never the project's:

    %APPDATA%\\uv\\tools\\llmdyno\\Scripts\\python.exe scripts\\llmdyno_helper.py <action>   (JSON request on stdin)

LLMDyno is installed in an isolated environment (its dependency pins conflict with the app's), so the runtime asks
it questions through this script instead of importing it. Each action prints one JSON object.

    describe {"profile": "<id or name>", "harness": "<id>", "session_id": "...", "proxy": "localda-llm"}
        -> the llama-server command line for the profile, and the harness's config files, environment and
           per-turn commands, exactly as LLMDyno would run them in a benchmark
    profiles {}     -> the local profiles in the data folder
    paths {}        -> where LLMDyno keeps its proxy script and llama.cpp
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def _db():
    from llmdyno import db
    if db.Session is None:
        db.init()
    return db


def _profile(ref: str) -> dict:
    db = _db()
    with db.Session() as s:
        rows = [db.row(p) for p in s.query(db.Profile).all()]
        hit = next((p for p in rows if p["id"] == ref), None) or next((p for p in rows if p["name"] == ref), None)
        if hit is None:
            raise SystemExit(json.dumps({"ok": False, "error": f"no LLMDyno profile '{ref}'",
                                         "profiles": [p["name"] for p in rows if p["kind"] == "local"]}))
        model = s.get(db.Model, hit["model_id"]) if hit.get("model_id") else None
        hit["model"] = db.row(model) if model is not None else None
    return hit


def describe(req: dict) -> dict:
    from llmdyno import config, profiles
    from llmdyno.harnesses import catalog
    from llmdyno.inference import llamacpp
    from llmdyno.runner import executor

    prof = _profile(req["profile"])
    if prof["kind"] != "local" or not prof.get("model"):
        return {"ok": False, "error": "the runtime needs a local (llama.cpp) profile with a downloaded model"}
    model = prof["model"]
    paths = [str(Path(model["local_dir"]) / f) for f in model["files"]]
    if not Path(paths[0]).exists():
        return {"ok": False, "error": f"model file missing: {paths[0]}"}
    port = int(req.get("port") or config.get("llama_port"))
    params = profiles.launch_params(prof["params"])
    args = llamacpp.server_args(paths[0], params, port, "127.0.0.1")

    harness = catalog.get(req["harness"], custom=[])
    style = catalog.choose_api(harness, ["openai-chat", "openai-responses"], "openai-chat")
    if not style:
        return {"ok": False, "error": f"{harness.name} cannot talk to llama-server ({harness.apis})"}
    p = prof["params"]
    rc = catalog.RunCtx(model=executor.LOCAL_MODEL_NAME, base_url=f"http://{req.get('proxy', 'localda-llm')}:8081",
                        api_style=style, ctx=int(p.get("ctx") or 65536),
                        max_tokens=int(p.get("max_output_tokens") or 16384), reasoning=None,
                        temperature=(p.get("sampling") or {}).get("temperature"), local=True,
                        session_id=req.get("session_id") or "localda", display_name=prof["name"])
    return {
        "ok": True,
        "profile": {"id": prof["id"], "name": prof["name"], "ctx": rc.ctx, "max_tokens": rc.max_tokens,
                    "model": model["name"], "quant": model.get("quant"), "model_path": paths[0], "params": prof["params"]},
        "server": {"args": args, "port": port, "llama_dir": llamacpp.installed().get("dir")},
        "harness": {"id": harness.id, "name": harness.name, "version": harness.version, "image": harness.image(),
                    "api_style": style, "multi_stage": harness.multi_stage, "tool_style": harness.tool_style,
                    "files": harness.files(rc), "env": harness.env(rc), "home": catalog.HOME,
                    "command_first": harness.command(rc, 1, 2), "command_continue": harness.command(rc, 2, 2)},
        "model_name": executor.LOCAL_MODEL_NAME,
    }


def list_profiles(_req: dict) -> dict:
    db = _db()
    with db.Session() as s:
        out = []
        for p in s.query(db.Profile).all():
            r = db.row(p)
            if r["kind"] != "local" or str(r["id"]).startswith("prof_sample"):
                continue
            out.append({"id": r["id"], "name": r["name"], "ctx": (r["params"] or {}).get("ctx"), "smoke": r.get("smoke") or {}})
    return {"ok": True, "profiles": out}


def paths(_req: dict) -> dict:
    import llmdyno
    from llmdyno import config
    from llmdyno.harnesses import catalog
    from llmdyno.inference import llamacpp
    root = Path(llmdyno.__file__).resolve().parent
    return {"ok": True, "proxy_dir": str(root / "proxy"), "data": str(config.DATA), "version": llmdyno.__version__,
            "llama": llamacpp.installed(), "llama_port": int(config.get("llama_port")),
            "harnesses": [{"id": h.id, "name": h.name, "version": h.version, "image": h.image()} for h in catalog.BUILTIN]}


ACTIONS = {"describe": describe, "profiles": list_profiles, "paths": paths}

if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ACTIONS:
        raise SystemExit(json.dumps({"ok": False, "error": f"actions: {', '.join(ACTIONS)}"}))
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    print(json.dumps(ACTIONS[action](json.loads(raw) if raw.strip() else {}), default=str))
