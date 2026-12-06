"""Bridge to LLMDyno. Run with LLMDyno's own Python, never the application's:

    <LLMDyno's python> da_server/llmdyno_helper.py <action>      (a JSON request on stdin, one JSON object on stdout)

LLMDyno is installed in an environment of its own (its dependency pins conflict with the application's), so the
gateway asks it questions through this script instead of importing it. This file therefore imports nothing from
the application, and the application imports nothing from here.

LLMDyno is where models live: local GGUF models and their launch settings, cloud providers with their keys,
budgets and prices, and the harness definitions. The Studio's Models panel is a front end to what is here.

    describe {"profile", "harness", "session_id", "proxy"}   how to run a profile: the llama-server command line
        (local) or the upstream, API style, key and prices for the proxy (cloud); and the harness's files,
        environment and per-turn commands
    overview {}                    profiles, providers, vendors, models on disk, harnesses
    provider_add / provider_update / provider_key / provider_test / provider_reset / provider_delete
    profile_cloud / profile_local / profile_update / profile_delete / profile_check / profile_defaults
    price {"vendor", "model"}      per 1M tokens, from OpenRouter's public catalogue
    local_servers {}               OpenAI-compatible servers answering on this machine (Ollama, LM Studio, …)
    hub_search / hub_repo / hub_estimate / recommended        Hugging Face GGUF models, and whether one fits
    download {"repo", "quant"}     blocks until the file is here (the gateway runs it detached and watches `models`)
    models {} / model_delete {"id", "files"}
    specs {}                       this machine: GPU, memory
    paths {}                       where LLMDyno keeps its proxy script and llama.cpp

A key is accepted (provider_add, provider_key, profile_cloud) and stored by LLMDyno: encrypted on Windows, in a
plain file elsewhere, which is why on macOS and Linux the gateway keeps the keys in its own vault and hands them over
with a request (`_keys`) for the call that needs one. Only `describe` and `provider_secret_take` ever return one, to
the gateway process.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path


def _call(op: str, **kw):
    from llmdyno.sdk._core import call
    return call(op, **kw)


def _db():
    from llmdyno import db
    if db.Session is None:
        db.init()
    return db


def _find_profile(ref: str) -> dict:
    rows = _call("profiles.list_profiles")
    hit = [p for p in rows if p["id"] == ref] or [p for p in rows if p["name"] == ref] or [p for p in rows if p["name"].lower() == str(ref).lower()]
    if not hit:
        raise LookupError(f"there is no model '{ref}' any more (models: "
                          + (", ".join(p["name"] for p in rows if not str(p["id"]).startswith("prof_sample")) or "none") + ")")
    return hit[0]


# ---------------------------------------------------------------------------------------------- how a Claude model thinks
_CLAUDE = re.compile(r"claude-(opus|sonnet|haiku)-(\d{1,2})(?:-(\d+))?(?:-|$)")
_ADAPTIVE_FROM = {"opus": (4, 7), "sonnet": (5, 0), "haiku": (5, 0)}


def thinks_adaptively_by_name(model: str) -> bool | None:
    """From the model's name alone: True (adaptive only), False (takes a budget), None (not a name known here)."""
    m = str(model or "").lower().rsplit("/", 1)[-1]
    if re.match(r"claude-(fable|mythos)", m):
        return True
    hit = _CLAUDE.match(m)
    if not hit:                                         # claude-3-5-sonnet-…: older naming, older thinking
        return None if not m.startswith("claude-") else False
    minor = hit.group(3) or "0"                         # claude-opus-5 is 5.0; claude-opus-4-20250514 is 4.0 with a date
    return (int(hit.group(2)), int(minor) if len(minor) <= 2 else 0) >= _ADAPTIVE_FROM[hit.group(1)]


def takes_thinking_budget(upstream: str, model: str, key: str, headers: dict | None = None) -> bool:
    """Does this model accept thinking with a token budget? That is what the harnesses send for a reasoning level.
    Claude's current models refuse it ("thinking.type.enabled is not supported for this model"): they think
    adaptively, steered by an effort level in a field the harnesses do not write. The provider's Models API is asked
    and the answer kept for a week; when it cannot be asked, the model's name decides."""
    from llmdyno import config
    cache = Path(config.DATA) / "cache" / "tharavu_thinking.json"
    try:
        known = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    hit = known.get(model)
    if isinstance(hit, dict) and time.time() - float(hit.get("at") or 0) < 7 * 86400:
        return bool(hit.get("budget"))
    try:
        import httpx
        from llmdyno.providers import registry
        base = registry.host_url(upstream).rstrip("/")
        url = f"{base}/models/{model}" if base.endswith("/v1") else f"{base}/v1/models/{model}"
        r = httpx.get(url, headers={"x-api-key": key, "anthropic-version": "2023-06-01", **(headers or {})}, timeout=10)
        r.raise_for_status()
        budget = bool(r.json()["capabilities"]["thinking"]["types"]["enabled"]["supported"])
        known[model] = {"at": time.time(), "budget": budget}
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(known), encoding="utf-8")
        return budget
    except Exception:  # noqa: BLE001 - no Models API there, no network, another shape: the name decides
        return thinks_adaptively_by_name(model) is not True


# ---------------------------------------------------------------------------------------------- running a profile
def describe(req: dict) -> dict:
    from llmdyno import config, profiles
    from llmdyno.harnesses import catalog
    from llmdyno.inference import llamacpp
    from llmdyno.runner import executor

    _db()
    prof, model, prov = executor.load_profile(_find_profile(req["profile"])["id"])
    harness = catalog.get(req["harness"], custom=executor.custom_harnesses())
    proxy = req.get("proxy", "tharavu-llm")
    p = prof["params"] or {}
    out: dict = {"ok": True, "kind": prof["kind"]}
    if prof["kind"] == "local":
        if not model:
            return {"ok": False, "error": f"the profile '{prof['name']}' has no model file any more"}
        paths = [str(Path(model["local_dir"]) / f) for f in model["files"]]
        if not Path(paths[0]).exists():
            return {"ok": False, "error": f"model file missing: {paths[0]}"}
        port = int(req.get("port") or config.get("llama_port"))
        try:                                    # the loopback, or with Docker Engine on Linux the bridge's gateway
            from llmdyno.runner import sandbox as dyno_sandbox
            host = dyno_sandbox.llama_bind_host() or "127.0.0.1"
        except Exception:  # noqa: BLE001
            host = "127.0.0.1"
        args = llamacpp.server_args(paths[0], profiles.launch_params(p), port, host)
        style = catalog.choose_api(harness, ["openai-chat", "openai-responses"], "openai-chat")
        if not style:
            return {"ok": False, "error": f"{harness.name} cannot talk to llama-server ({harness.apis})"}
        rc = catalog.RunCtx(model=executor.LOCAL_MODEL_NAME, base_url=f"http://{proxy}:8081", api_style=style, ctx=int(p.get("ctx") or 65536),
                            max_tokens=int(p.get("max_output_tokens") or 16384), reasoning=None,
                            temperature=(p.get("sampling") or {}).get("temperature"), local=True,
                            session_id=req.get("session_id") or "tharavu", display_name=prof["name"])
        out.update(profile={"id": prof["id"], "name": prof["name"], "kind": "local", "ctx": rc.ctx, "max_tokens": rc.max_tokens, "model": model["name"],
                            "quant": model.get("quant"), "model_path": paths[0], "params": p},
                   server={"args": args, "port": port, "host": host, "llama_dir": llamacpp.installed().get("dir")},
                   upstream=f"http://host.docker.internal:{port}", api_style=style, model_name=executor.LOCAL_MODEL_NAME)
    else:
        try:
            upstream, style, model_name, key = executor.endpoint(prof, model, prov, harness)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        vendor = (prov or {}).get("vendor")
        from llmdyno import llm
        from llmdyno.providers import registry
        if not key and vendor not in registry.KEYLESS:
            return {"ok": False, "error": f"no API key is saved for {prov['name']}: add it under Models → Providers"}
        extra = (req.get("provider_headers") or {}).get(prov["id"]) or {}
        thinking = None
        if style == "anthropic" and not takes_thinking_budget(upstream, model_name, key or "", extra):
            # the harness is given no reasoning level, so it writes no thinking field; the model then thinks adaptively
            # at its own default effort
            prof = {**prof, "params": {**p, "reasoning_effort": None}}
            thinking = "adaptive"
        rc = executor.run_ctx(prof, style, model_name, proxy, req.get("session_id") or "tharavu")
        ledgers = [{"name": f"provider_{prov['id']}", "budget": prov["budget_usd"]}] if prov and vendor != "custom" else []
        out.update(profile={"id": prof["id"], "name": prof["name"], "kind": "cloud", "ctx": rc.ctx, "max_tokens": rc.max_tokens, "model": prof["remote_model"],
                            "params": p, "vendor": vendor, "pricing": prof.get("pricing") or {}, "thinking": thinking,
                            "provider": {"id": prov["id"], "name": prov["name"], "vendor": vendor, "budget_usd": prov["budget_usd"],
                                         "spent_usd": llm.ledger_spent(prov["id"])}},
                   upstream=upstream, api_style=style, model_name=model_name, key=key or "", prices=prof.get("pricing") or {}, ledgers=ledgers,
                   ledger_dir=str(llm.ledger_dir()),
                   # what the proxy adds to every request besides the key: the provider's own extra headers (a workspace id …)
                   extra_headers={**({"HTTP-Referer": "https://github.com/speak2jerome/tharavu-labs", "X-Title": "Tharavu Labs"} if vendor == "openrouter" else {}),
                                  **extra})
    out["harness"] = {"id": harness.id, "name": harness.name, "version": harness.version, "image": harness.image(), "api_style": style,
                      "multi_stage": harness.multi_stage, "tool_style": harness.tool_style, "files": harness.files(rc), "env": harness.env(rc),
                      "home": catalog.HOME, "command_first": harness.command(rc, 1, 2), "command_continue": harness.command(rc, 2, 2)}
    return out


# ---------------------------------------------------------------------------------------------- what there is
def _public_profile(p: dict, providers: dict, models: dict) -> dict:
    params = p.get("params") or {}
    out = {"id": p["id"], "name": p["name"], "kind": p["kind"], "params": params, "ctx": params.get("ctx"),
           "max_output_tokens": params.get("max_output_tokens"), "pricing": p.get("pricing") or {}, "notes": p.get("notes") or "",
           "smoke": p.get("smoke") or {}}
    if p["kind"] == "cloud":
        prov = providers.get(p.get("provider_id")) or {}
        out.update(model=p.get("remote_model"), provider=prov.get("id"), provider_name=prov.get("name"), vendor=prov.get("vendor"))
        if prov.get("api_style") == "anthropic" and thinks_adaptively_by_name(p.get("remote_model")):
            out["thinking"] = "adaptive"             # the effort setting is not sent to it: it thinks at its own default
    else:
        m = models.get(p.get("model_id")) or {}
        out.update(model=m.get("name"), quant=m.get("quant"), size_bytes=m.get("size_bytes"), model_id=m.get("id"), model_status=m.get("status"),
                   repo=m.get("repo"))
    return out


def _public_provider(p: dict) -> dict:
    return {k: p.get(k) for k in ("id", "name", "vendor", "base_url", "api_style", "budget_usd", "spent_usd", "has_key")} | {
        "models": list(p.get("models_cache") or [])[:400], "last_test": p.get("last_test")}


def _public_model(m: dict) -> dict:
    return {k: m.get(k) for k in ("id", "name", "repo", "quant", "status", "size_bytes", "progress", "downloaded_bytes", "error", "local_dir",
                                  "params_b", "arch")}


def overview(_req: dict) -> dict:
    import llmdyno
    from llmdyno.harnesses import catalog
    _db()
    providers = {p["id"]: p for p in _call("providers.list_providers")}
    models = {m["id"]: m for m in _call("models.list_models")}
    profs = [p for p in _call("profiles.list_profiles") if not str(p["id"]).startswith("prof_sample")]
    return {"ok": True, "version": llmdyno.__version__,
            "profiles": [_public_profile(p, providers, models) for p in profs],
            "providers": [_public_provider(p) for p in providers.values()],
            "vendors": [{k: v.get(k) for k in ("id", "name", "base_url", "api_style", "styles", "keys_url", "notes", "key_optional")}
                        for v in _call("providers.list_vendors")],
            "models": [_public_model(m) for m in models.values()],
            "harnesses": [{"id": h.id, "name": h.name, "version": h.version, "apis": list(h.apis)} for h in catalog.BUILTIN]}


def models(_req: dict) -> dict:
    _db()
    return {"ok": True, "models": [_public_model(m) for m in _call("models.list_models")]}


def specs(_req: dict) -> dict:
    from llmdyno.system import specs as s
    d = s.detect()
    gb = 1024 ** 3
    mem = d.get("memory") or {}
    gpus = []
    for g in d.get("gpus") or []:
        vram = g.get("vram_total_bytes") or g.get("memory_total_bytes")
        mib = g.get("vram_total_mib") or g.get("memory_total_mib") or g.get("vram_mib")
        gpus.append({"name": g.get("name"), "vram_gb": round(vram / gb, 1) if vram else (round(mib / 1024, 1) if mib else None)})
    cpu = d.get("cpu") or {}
    ram = mem.get("total_bytes") or (mem.get("total_mib") or 0) * 1024 * 1024
    return {"ok": True, "os": d.get("os") if isinstance(d.get("os"), str) else (d.get("os") or {}).get("name"), "cpu": cpu.get("name") or cpu.get("model"),
            "threads": cpu.get("threads") or cpu.get("logical_cores"), "ram_gb": round(ram / gb, 1) if ram else None, "gpus": gpus}


def paths(_req: dict) -> dict:
    import llmdyno
    from llmdyno import config
    from llmdyno.harnesses import catalog
    from llmdyno.inference import llamacpp
    root = Path(llmdyno.__file__).resolve().parent
    return {"ok": True, "proxy_dir": str(root / "proxy"), "data": str(config.DATA), "version": llmdyno.__version__,
            "llama": llamacpp.installed(), "llama_port": int(config.get("llama_port")),
            "harnesses": [{"id": h.id, "name": h.name, "version": h.version, "image": h.image()} for h in catalog.BUILTIN]}


def list_profiles(_req: dict) -> dict:
    _db()
    out = []
    for r in _call("profiles.list_profiles"):
        if str(r["id"]).startswith("prof_sample"):
            continue
        out.append({"id": r["id"], "name": r["name"], "kind": r["kind"], "ctx": (r["params"] or {}).get("ctx"), "smoke": r.get("smoke") or {}})
    return {"ok": True, "profiles": out}


# ---------------------------------------------------------------------------------------------- providers
def provider_add(req: dict) -> dict:
    import llmdyno
    _db()
    p = llmdyno.add_provider(req["vendor"], api_key=req.get("api_key") or None, name=req.get("name") or None, base_url=req.get("base_url") or None,
                             api_style=req.get("api_style") or None, budget_usd=float(req.get("budget_usd") or 5.0))
    return {"ok": True, "provider": _public_provider(p.to_dict())}


def _provider(pid: str):
    import llmdyno
    _db()
    return llmdyno.provider(pid)


def provider_update(req: dict) -> dict:
    p = _provider(req["id"])
    p.update(name=req.get("name"), budget_usd=float(req["budget_usd"]) if req.get("budget_usd") is not None else None,
             api_style=req.get("api_style") or None, base_url=req.get("base_url") or None)
    return {"ok": True, "provider": _public_provider(p.refresh().to_dict())}


def provider_key(req: dict) -> dict:
    p = _provider(req["id"])
    if req.get("api_key"):
        p.set_key(req["api_key"])
    else:
        p.remove_key()
    return {"ok": True, "provider": _public_provider(p.refresh().to_dict())}


def provider_test(req: dict) -> dict:
    p = _provider(req["id"])
    extra = {str(k): str(v) for k, v in (req.get("headers") or {}).items()}
    if extra:                                        # LLMDyno's own test, with the provider's extra headers on the request
        from llmdyno.providers import registry
        plain = registry.auth_headers
        registry.auth_headers = lambda style, key: {**plain(style, key), **extra}
    r = p.test()
    return {"ok": True, "test": {"ok": bool(r.get("ok")), "error": r.get("error"), "latency_ms": r.get("latency_ms"), "models": list(r.get("models") or [])[:400]},
            "provider": _public_provider(p.to_dict())}


def provider_reset(req: dict) -> dict:
    p = _provider(req["id"])
    p.reset_spend()
    return {"ok": True, "provider": _public_provider(p.refresh().to_dict())}


def provider_secret_take(req: dict) -> dict:
    """The key LLMDyno holds for a provider, handed to the gateway and removed from LLMDyno's store. For systems where
    LLMDyno writes keys to a file unencrypted (every one but Windows): the gateway keeps it in its vault instead."""
    from llmdyno import secrets
    from llmdyno.providers import registry
    name = registry.secret_name(req["id"])
    key = secrets.get(name) or ""
    if key:
        secrets.delete(name)
    return {"ok": True, "key": key}


def provider_delete(req: dict) -> dict:
    _provider(req["id"]).delete()
    return {"ok": True}


def price(req: dict) -> dict:
    import llmdyno
    _db()
    return {"ok": True, "match": llmdyno.lookup_price(req["vendor"], req["model"])}


def local_servers(_req: dict) -> dict:
    import llmdyno
    _db()
    return {"ok": True, "servers": llmdyno.local_servers()}


# ---------------------------------------------------------------------------------------------- profiles
def _one_profile(pid: str) -> dict:
    providers = {p["id"]: p for p in _call("providers.list_providers")}
    mods = {m["id"]: m for m in _call("models.list_models")}
    return _public_profile(next(p for p in _call("profiles.list_profiles") if p["id"] == pid), providers, mods)


def profile_cloud(req: dict) -> dict:
    """A cloud model as a profile. `provider`: an existing provider's id (its vendor, endpoint and key are used);
    or `vendor` (+ `api_key`, `base_url`) to make the provider on the way."""
    import llmdyno
    _db()
    params = {k: v for k, v in (req.get("params") or {}).items() if v not in (None, "")}
    pricing = req.get("pricing") if req.get("pricing") is not None else "auto"
    if req.get("provider"):
        prov = next((p for p in _call("providers.list_providers") if p["id"] == req["provider"]), None)
        if prov is None:
            return {"ok": False, "error": "that provider no longer exists"}
        from llmdyno.sdk.profiles import _upsert_profile, profile_params
        if pricing == "auto":
            hit = _call("providers.pricing_lookup", vendor=prov["vendor"], model=req["model"]).get("match") if prov["vendor"] != "custom" else None
            pricing = {k: hit.get(k) for k in ("input", "output", "cached") if hit.get(k) is not None} if hit else {}
        vname = next((v["name"] for v in _call("providers.list_vendors") if v["id"] == prov["vendor"]), prov["name"]).split(" (")[0]
        name = req.get("name") or f"{req['model']} · {prov['name'] if prov['vendor'] in ('custom', 'litellm') else vname}"
        p = _upsert_profile({"kind": "cloud", "name": name, "provider_id": prov["id"], "remote_model": req["model"],
                             "params": profile_params("cloud", params), "pricing": pricing or {}})
    else:
        p = llmdyno.cloud_model(req["vendor"], req["model"], api_key=req.get("api_key") or None, name=req.get("name") or None,
                                base_url=req.get("base_url") or None, api_style=req.get("api_style") or None,
                                budget_usd=float(req["budget_usd"]) if req.get("budget_usd") is not None else None, pricing=pricing, **params)
    return {"ok": True, "profile": _one_profile(p.id)}


def profile_local(req: dict) -> dict:
    """A local profile for a model that is on disk already: by model id, by repo and quant, or by a path."""
    import llmdyno
    _db()
    params = {k: v for k, v in (req.get("params") or {}).items() if v not in (None, "")}
    if req.get("model_id"):
        p = llmdyno.model(req["model_id"]).profile(req.get("name") or None, **params)
    elif req.get("path"):
        p = llmdyno.local_model(path=req["path"], name=req.get("name") or None, quiet=True, **params)
    else:
        p = llmdyno.local_model(req["repo"], quant=req.get("quant") or None, name=req.get("name") or None, download=False, quiet=True, **params)
    return {"ok": True, "profile": _one_profile(p.id)}


def profile_update(req: dict) -> dict:
    import llmdyno
    _db()
    p = llmdyno.profile(req["id"])
    params = {k: v for k, v in (req.get("params") or {}).items() if v is not None}
    p.update(name=req.get("name") or None, notes=req.get("notes"), pricing=req.get("pricing"), remote_model=req.get("model") or None, **params)
    return {"ok": True, "profile": _one_profile(p.id)}


def profile_delete(req: dict) -> dict:
    import llmdyno
    _db()
    llmdyno.profile(req["id"]).delete()
    return {"ok": True}


def profile_check(req: dict) -> dict:
    import llmdyno
    _db()
    if req.get("id"):
        return {"ok": True, "check": llmdyno.profile(req["id"]).check(exact=bool(req.get("exact")))}
    from llmdyno.sdk.profiles import profile_params
    return {"ok": True, "check": _call("profiles.check_profile", body={"model_id": req["model_id"], "params": profile_params("local", req.get("params") or {}),
                                                                       "exact": False})}


def profile_defaults(req: dict) -> dict:
    _db()
    return {"ok": True, "defaults": _call("profiles.profile_defaults", kind=req.get("kind") or "local", model_id=req.get("model_id"))}


# ---------------------------------------------------------------------------------------------- the model hub
def hub_search(req: dict) -> dict:
    import llmdyno
    _db()
    return {"ok": True, "results": llmdyno.search_models(req.get("q") or "", sort=req.get("sort") or "downloads", limit=int(req.get("limit") or 25))}


def hub_repo(req: dict) -> dict:
    import llmdyno
    _db()
    return {"ok": True, "repo": llmdyno.repo_info(req["repo"])}


def hub_estimate(req: dict) -> dict:
    import llmdyno
    _db()
    return {"ok": True, "estimate": llmdyno.estimate(req["repo"], req["quant"], **(req.get("params") or {}))}


def recommended(_req: dict) -> dict:
    import llmdyno
    _db()
    return {"ok": True, "items": llmdyno.recommended_models()}


def download(req: dict) -> dict:
    import llmdyno
    _db()
    m = llmdyno.download_model(req["repo"], req["quant"], wait=True, quiet=True)
    return {"ok": True, "model": _public_model(m.to_dict())}


def model_delete(req: dict) -> dict:
    import llmdyno
    _db()
    return {"ok": True, "removed": llmdyno.model(req["id"]).delete(files=bool(req.get("files")))}


# ---------------------------------------------------------------------------------------------- benchmarks
def bench(req: dict) -> dict:
    """Run a benchmark plan and stay until it ends (started by the gateway as a process of its own, like a download).
    Prints {"plan_id": …} as soon as the plan exists, so that its progress can be followed, then the leaderboard."""
    import llmdyno
    _db()
    p = llmdyno.bench(req["profiles"], benchmarks=req.get("benchmarks") or ["da_branch_analytics"], harnesses=req.get("harnesses") or ["pi"],
                      iterations=int(req.get("iterations") or 1), name=req.get("name"), acknowledge_risks=True, wait=False, quiet=True)
    print(json.dumps({"plan_id": p.id}), flush=True)
    res = p.wait(quiet=True)
    return {"ok": True, "plan_id": p.id, "status": p.status, "leaderboard": res.leaderboard()}


def plan_status(req: dict) -> dict:
    """A plan's progress: status, counts, and its runs (status, profile, harness, benchmark, score, time)."""
    import llmdyno
    _db()
    p = llmdyno.plan(req["plan_id"])
    d = p._get()
    runs = [{k: r.get(k) for k in ("id", "status", "stage", "profile_id", "harness_id", "benchmark_id", "iteration", "correctness",
                                   "tests_passed", "tests_total", "wall_s", "decode_tps", "spill_detected", "error")} for r in d.get("runs") or []]
    out = {"ok": True, "plan_id": p.id, "name": d.get("name"), "status": d.get("status"), "counts": d.get("counts"), "runs": runs}
    if d.get("status") in ("done", "cancelled", "failed"):
        try:
            out["leaderboard"] = p.results().leaderboard()
        except Exception as e:  # noqa: BLE001 — a plan with no finished run has no results
            out["leaderboard"], out["note"] = [], str(e)[:200]
    return out


def plan_cancel(req: dict) -> dict:
    import llmdyno
    _db()
    llmdyno.plan(req["plan_id"]).cancel()
    return {"ok": True}


def quick_fit(req: dict) -> dict:
    """What fits this machine, before any download or test: its specs, and for each candidate (LLMDyno's recommended
    models, and models already on disk) the fit at the context asked for, from the model file's header."""
    import llmdyno
    _db()
    ctx = int(req.get("ctx") or 65536)
    out = {"ok": True, "specs": llmdyno.specs(), "candidates": []}
    for r in llmdyno.recommended_models()[: int(req.get("limit") or 8)]:
        item = {k: r.get(k) for k in ("repo", "family", "kind", "why", "downloaded")}
        try:
            info = llmdyno.repo_info(r["repo"])           # the quantisations, with their sizes
            variants = [v for v in info.get("variants") or [] if v.get("quant") not in (None, "other") and not v.get("mmproj")]
            item["variants"] = len(variants)
            # the largest quantisation whose estimate fits wholly on the card (bigger is better quality); else the
            # smallest, with its verdict. Only those the file listing calls likely to fit are estimated (one header read each).
            tried, best = 0, None
            for v in sorted(variants, key=lambda v: -(v.get("size_bytes") or 0)):
                if v.get("fits_hint") not in (None, "likely", "yes", "fits") or tried >= 4:
                    continue
                tried += 1
                c = (llmdyno.estimate(r["repo"], v["quant"], ctx=ctx).get("check") or {})
                cand = {"quant": v["quant"], "size_bytes": v.get("size_bytes"), "verdict": c.get("verdict"),
                        "decode_tps": c.get("decode_tps_estimate"), "headroom_mib": c.get("headroom_mib"), "warnings": c.get("warnings") or []}
                if c.get("verdict") == "fits":
                    best = cand
                    break
                best = cand
            item["best"] = _plausible_speed(best, r.get("kind"), out["specs"])
        except Exception as e:  # noqa: BLE001 — one model that cannot be estimated does not stop the rest
            item["error"] = str(e)[:200]
        out["candidates"].append(item)
    return out


SPEED_CEILING = 200          # tokens a second no model in this list writes on one consumer card (R-023: up to 3,626 seen)


def _plausible_speed(best: dict | None, kind: str | None, specs: dict) -> dict | None:
    """LLMDyno's projected writing speed, kept only when the card could reach it: a dense model reads all its weights
    for every token, so it cannot write faster than the memory bandwidth divided by its size; nothing here passes the
    ceiling. A projection beyond either is dropped with a note (the full benchmark measures it)."""
    if not best or not best.get("decode_tps"):
        return best
    bw = max((g.get("bandwidth_gbs") or 0) for g in (specs.get("gpus") or [{}]))
    size_gb = (best.get("size_bytes") or 0) / 1e9
    cap = SPEED_CEILING
    if kind == "dense" and bw and size_gb:
        cap = min(cap, 1.1 * bw / size_gb)
    if best["decode_tps"] > cap:
        best = {**best, "decode_tps": None, "speed_note": f"LLMDyno projected {round(best['decode_tps'])} tokens a second, more than this "
                                                        f"card can do (at most about {round(cap)}); the full benchmark measures it"}
    return best


ACTIONS = {"bench": bench, "plan_status": plan_status, "plan_cancel": plan_cancel, "quick_fit": quick_fit, "describe": describe, "profiles": list_profiles, "paths": paths, "overview": overview, "models": models, "specs": specs,
           "provider_add": provider_add, "provider_update": provider_update, "provider_key": provider_key, "provider_test": provider_test,
           "provider_reset": provider_reset, "provider_delete": provider_delete, "provider_secret_take": provider_secret_take, "price": price, "local_servers": local_servers,
           "profile_cloud": profile_cloud, "profile_local": profile_local, "profile_update": profile_update, "profile_delete": profile_delete,
           "profile_check": profile_check, "profile_defaults": profile_defaults, "hub_search": hub_search, "hub_repo": hub_repo,
           "hub_estimate": hub_estimate, "recommended": recommended, "download": download, "model_delete": model_delete}

if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ACTIONS:
        raise SystemExit(json.dumps({"ok": False, "error": f"actions: {', '.join(ACTIONS)}"}))
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        request = json.loads(raw) if raw.strip() else {}
        handed = request.pop("_keys", None) if isinstance(request, dict) else None
        if handed:
            # Keys the gateway keeps in its own vault (macOS, Linux): LLMDyno finds them where it looks for a key, for the
            # length of this one process, and nothing is written.
            from llmdyno import secrets as _secrets
            _get, _has = _secrets.get, _secrets.has
            _secrets.get = lambda name: handed.get(name) or _get(name)
            _secrets.has = lambda name: name in handed or _has(name)
        result = ACTIONS[action](request)
    except SystemExit:
        raise
    except Exception as e:                       # LLMDyno's own errors read well: pass them on as the answer
        plain = type(e).__name__.endswith("Error") and not isinstance(e, (KeyError, AttributeError, TypeError))
        result = {"ok": False, "error": str(e)[:600] if plain else f"{type(e).__name__}: {str(e)[:600]}"}
    print(json.dumps(result, default=str))
