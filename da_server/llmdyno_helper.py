"""Bridge to LLMDyno. Run with LLMDyno's own Python, never the application's:

    <LLMDyno's python> da_server/llmdyno_helper.py <action>      (a JSON request on stdin, one JSON object on stdout)

LLMDyno is installed in an environment of its own (`uv tool install llmdyno`), so the gateway asks it questions
through this script instead of importing it. This file imports nothing from the application, and the application
imports nothing from here.

Everything here goes through LLMDyno's public API (`llmdyno.__all__`, versioned by `llmdyno.API_VERSION`; see
LLMDyno's "Building on LLMDyno"). This file needs API 1.x, from LLMDyno 0.7.0, and refuses any other with a message
that says what to install. The one exception is `profile_check` for a model on disk that has no profile yet: the
public API has no call for it (OPEN_QUESTIONS U-7), so it uses LLMDyno's own check and, if that is ever gone, a table
of memory per context from the public API.

LLMDyno is where models live: local GGUF models and their launch settings, cloud providers with their keys,
budgets and prices, and the harness definitions. The Studio's Models panel is a front end to what is here.

    describe {"profile", "harness", "session_id", "proxy", "port"}   how to run a profile (Profile.launch_spec): the
        llama-server command line (local) or the upstream, API style, key, prices, budgets and Claude's thinking
        settings for the proxy (cloud); and the harness's files, environment and per-turn commands
    overview {}                    profiles, providers, vendors, models on disk, harnesses
    provider_add / provider_update / provider_key / provider_test / provider_reset / provider_delete
    profile_cloud / profile_local / profile_update / profile_delete / profile_check / profile_defaults
    price {"vendor", "model"}      per 1M tokens, from OpenRouter's public catalogue
    local_servers {}               OpenAI-compatible servers answering on this machine (Ollama, LM Studio, …)
    hub_search / hub_repo / hub_estimate / recommended        Hugging Face GGUF models, and whether one fits
    download {"repo", "quant"}     blocks until the file is here (the gateway runs it detached and watches `models`)
    models {} / model_delete {"id", "files"}
    specs {}                       this machine: GPU, memory (llmdyno.machine())
    paths {}                       LLMDyno's version, data folder, proxy script, llama.cpp and whether it is current

Keys: LLMDyno keeps a provider's key in the system's key store (DPAPI on Windows, the Keychain on macOS, the Secret
Service on Linux). Where the gateway keeps keys in its own vault (macOS and Linux, D-058) it hands them over with a
request (`_keys`, {provider id: key}) and they are given to LLMDyno with `llmdyno.session_keys()` for this one
process: nothing is written. Only `describe` ever returns a key, to the gateway process, for the proxy.
"""
from __future__ import annotations

import json
import sys

API_MAJOR = 1                       # LLMDyno's public API this file is written for (LLMDyno 0.7.0 and later)


class TooOld(Exception):
    pass


def _llmdyno():
    """LLMDyno, once its public API is known to be the one this file speaks."""
    import llmdyno
    have = str(getattr(llmdyno, "API_VERSION", "") or "")
    if not have or int(have.split(".")[0]) != API_MAJOR:
        raise TooOld(f"Tharavu Labs needs LLMDyno 0.7 or later (its public API {API_MAJOR}.x); this is LLMDyno "
                     f"{getattr(llmdyno, '__version__', '?')}" + (f" with API {have}" if have else "")
                     + ". Update it: uv tool upgrade llmdyno   (or: pipx upgrade llmdyno)")
    return llmdyno


def _find_profile(ref: str):
    llmdyno = _llmdyno()
    try:
        return llmdyno.profile(ref)
    except llmdyno.NotFoundError:
        names = [p["name"] for p in llmdyno.list_profiles() if not str(p["id"]).startswith("prof_sample")]
        raise LookupError(f"there is no model '{ref}' any more (models: {', '.join(names) or 'none'})") from None


# ---------------------------------------------------------------------------------------------- running a profile
def describe(req: dict) -> dict:
    llmdyno = _llmdyno()
    prof = _find_profile(req["profile"])
    try:
        spec = prof.launch_spec(req["harness"], proxy=req.get("proxy") or "tharavu-llm", session_id=req.get("session_id") or "tharavu",
                                port=int(req["port"]) if req.get("port") else None, include_key=True)
    except llmdyno.ConflictError as e:            # no key for the provider, a profile with no model file, …
        msg = str(e)
        if "no API key" in msg:
            msg += ": add it under Models → Providers"
        return {"ok": False, "error": msg}
    p = spec["profile"]
    proxy = spec["proxy"]
    penv = proxy.get("env") or {}
    out: dict = {"ok": True, "kind": spec["kind"], "llmdyno": spec.get("llmdyno_version"), "spec_version": spec.get("spec_version"),
                 # LLMDyno's settings for its proxy (Claude's thinking, effort, …); the gateway adds its own over them
                 "proxy_env": {k: str(v) for k, v in penv.items() if k != "UPSTREAM_API_KEY"}}
    if spec["kind"] == "local":
        loc = spec["local"] or {}
        server = loc.get("server") or {}
        if not loc.get("model_exists"):
            return {"ok": False, "error": f"model file missing: {loc.get('model_path')}"}
        if not server.get("args"):
            return {"ok": False, "error": server.get("error") or "llama.cpp is not installed: llmdyno setup"}
        support = loc.get("llama_cpp") or {}
        if support.get("supported") is False:          # LLMDyno 0.7: the installed llama.cpp cannot load this architecture
            return {"ok": False, "error": f"the installed llama.cpp cannot load this model ({', '.join(support.get('missing') or support.get('checked') or [])})"
                                          + (f": {support['note']}" if support.get("note") else "") + ". Update it: llmdyno update-llama-cpp"}
        out.update(profile={"id": p["id"], "name": p["name"], "kind": "local", "ctx": p["ctx"], "max_tokens": p["max_tokens"], "model": loc.get("model"),
                            "quant": loc.get("quant"), "model_path": loc.get("model_path"), "params": p.get("params") or {}},
                   server={"args": server["args"], "port": server.get("port"), "host": server.get("host"), "llama_dir": server.get("llama_dir")},
                   llama_cpp=support, upstream=proxy.get("upstream"), api_style=spec["api_style"], model_name=spec["model_name"])
    else:
        prov = spec.get("provider") or {}
        vendor = prov.get("vendor")
        extra = json.loads(penv.get("EXTRA_HEADERS") or "{}")          # the provider's own headers, kept by LLMDyno
        extra.update((req.get("provider_headers") or {}).get(prov.get("id")) or {})
        if vendor == "openrouter":
            extra = {"HTTP-Referer": "https://github.com/speak2jerome/tharavu-labs", "X-Title": "Tharavu Labs", **extra}
        out.update(profile={"id": p["id"], "name": p["name"], "kind": "cloud", "ctx": p["ctx"], "max_tokens": p["max_tokens"], "model": p.get("remote_model"),
                            "params": p.get("params") or {}, "vendor": vendor, "pricing": p.get("pricing") or {},
                            # Claude's newest models think adaptively; LLMDyno's proxy sends them that, with this effort
                            "thinking": spec.get("thinking"), "effort": spec.get("effort"), "provider": prov},
                   upstream=proxy.get("upstream"), api_style=spec["api_style"], model_name=spec["model_name"], key=proxy.get("key") or "",
                   prices=p.get("pricing") or {}, ledgers=json.loads(penv.get("LEDGERS") or "[]"), ledger_dir=proxy.get("ledger_dir"),
                   extra_headers=extra, thinking=spec.get("thinking"), effort=spec.get("effort"))
    h = spec["harness"]
    out["harness"] = {k: h.get(k) for k in ("id", "name", "version", "image", "api_style", "multi_stage", "tool_style", "files", "env", "home",
                                             "command_first", "command_continue")}
    return out


# ---------------------------------------------------------------------------------------------- what there is
KEYLESS = ("custom", "litellm")      # vendors that work without a key (a server on this computer, a gateway)


def _public_profile(p: dict, providers: dict, models: dict) -> dict:
    params = p.get("params") or {}
    out = {"id": p["id"], "name": p["name"], "kind": p["kind"], "params": params, "ctx": params.get("ctx"),
           "max_output_tokens": params.get("max_output_tokens"), "pricing": p.get("pricing") or {}, "notes": p.get("notes") or "",
           "smoke": p.get("smoke") or {}}
    if p["kind"] == "cloud":
        prov = providers.get(p.get("provider_id")) or {}
        out.update(model=p.get("remote_model"), provider=prov.get("id"), provider_name=prov.get("name"), vendor=prov.get("vendor"))
    else:
        m = models.get(p.get("model_id")) or {}
        out.update(model=m.get("name"), quant=m.get("quant"), size_bytes=m.get("size_bytes"), model_id=m.get("id"), model_status=m.get("status"),
                   repo=m.get("repo"))
    return out


def _public_provider(p: dict) -> dict:
    return {k: p.get(k) for k in ("id", "name", "vendor", "base_url", "api_style", "budget_usd", "spent_usd", "has_key", "key_source")} | {
        "headers": dict(p.get("headers") or {}), "models": list(p.get("models_cache") or [])[:400], "last_test": p.get("last_check")}


def _public_model(m: dict) -> dict:
    meta = m.get("meta") or {}
    out = {k: m.get(k) for k in ("id", "name", "repo", "quant", "status", "size_bytes", "progress", "error", "local_dir")}
    done = m.get("progress")                         # a fraction, 0 to 1
    out.update(downloaded_bytes=int(float(done) * m["size_bytes"]) if isinstance(done, (int, float)) and m.get("size_bytes") else None,
               params_b=round(meta["n_params"] / 1e9, 1) if meta.get("n_params") else None, arch=meta.get("arch"))
    return out


def _dicts(rows) -> list[dict]:
    return [r.to_dict() if hasattr(r, "to_dict") else dict(r) for r in rows]


def overview(_req: dict) -> dict:
    llmdyno = _llmdyno()
    providers = {p["id"]: p for p in _dicts(llmdyno.list_providers())}
    models = {m["id"]: m for m in _dicts(llmdyno.list_models())}
    profs = [p for p in _dicts(llmdyno.list_profiles()) if not str(p["id"]).startswith("prof_sample")]
    return {"ok": True, "version": llmdyno.__version__, "api_version": llmdyno.API_VERSION,
            "profiles": [_public_profile(p, providers, models) for p in profs],
            "providers": [_public_provider(p) for p in providers.values()],
            "vendors": [{**{k: v.get(k) for k in ("id", "name", "base_url", "api_style", "styles", "keys_url", "notes")},
                         "key_optional": v.get("id") in KEYLESS} for v in llmdyno.vendors()],
            "models": [_public_model(m) for m in models.values()],
            "harnesses": [{"id": h["id"], "name": h["name"], "version": h.get("version"), "apis": list(h.get("apis") or [])}
                          for h in _dicts(llmdyno.list_harnesses()) if h.get("builtin")]}


def models(_req: dict) -> dict:
    llmdyno = _llmdyno()
    return {"ok": True, "models": [_public_model(m) for m in _dicts(llmdyno.list_models())]}


def specs(_req: dict) -> dict:
    m = _llmdyno().machine()
    return {"ok": True, "os": (m.get("os") or {}).get("name"), "cpu": (m.get("cpu") or {}).get("name"), "threads": (m.get("cpu") or {}).get("threads"),
            "ram_gb": m.get("ram_gb"), "gpus": [{"name": g.get("name"), "vram_gb": g.get("vram_gb"), "bandwidth_gbs": g.get("bandwidth_gbs")}
                                                for g in m.get("gpus") or []],
            "docker": m.get("docker") or {}, "notes": m.get("notes") or []}


def paths(_req: dict) -> dict:
    llmdyno = _llmdyno()
    p = llmdyno.paths()
    out = {"ok": True, "version": p.get("llmdyno_version") or llmdyno.__version__, "api_version": p.get("api_version"),
           "proxy_dir": p["proxy_dir"], "data": p["data_dir"], "llama": p.get("llama_cpp") or {}, "llama_port": p.get("llama_port"),
           "harnesses": [{k: h.get(k) for k in ("id", "name", "version", "image")} for h in p.get("harnesses") or []]}
    try:                                   # how far behind llama.cpp is (asked of GitHub at most every six hours, by LLMDyno)
        s = llmdyno.llama_cpp_status()
        out["llama_status"] = {k: s.get(k) for k in ("version", "latest", "behind", "outdated", "note")}
    except Exception as e:  # noqa: BLE001 — offline, or no llama.cpp: the rest still holds
        out["llama_status"] = {"note": str(e)[:200]}
    return out


def list_profiles(_req: dict) -> dict:
    llmdyno = _llmdyno()
    return {"ok": True, "profiles": [{"id": r["id"], "name": r["name"], "kind": r["kind"], "ctx": (r.get("params") or {}).get("ctx"), "smoke": r.get("smoke") or {}}
                                     for r in _dicts(llmdyno.list_profiles()) if not str(r["id"]).startswith("prof_sample")]}


# ---------------------------------------------------------------------------------------------- providers
def provider_add(req: dict) -> dict:
    llmdyno = _llmdyno()
    p = llmdyno.add_provider(req["vendor"], api_key=req.get("api_key") or None, name=req.get("name") or None, base_url=req.get("base_url") or None,
                             api_style=req.get("api_style") or None, budget_usd=float(req.get("budget_usd") or 5.0),
                             headers={str(k): str(v) for k, v in (req.get("headers") or {}).items()} or None)
    return {"ok": True, "provider": _public_provider(p.to_dict())}


def _provider(pid: str):
    return _llmdyno().provider(pid)


def provider_update(req: dict) -> dict:
    p = _provider(req["id"])
    headers = {str(k): str(v) for k, v in req["headers"].items()} if isinstance(req.get("headers"), dict) else None
    p.update(name=req.get("name"), budget_usd=float(req["budget_usd"]) if req.get("budget_usd") is not None else None,
             api_style=req.get("api_style") or None, base_url=req.get("base_url") or None, headers=headers)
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
    if isinstance(req.get("headers"), dict):          # the provider's extra headers, kept by LLMDyno: its test sends them
        want = {str(k): str(v) for k, v in req["headers"].items()}
        if want != dict(p.to_dict().get("headers") or {}):
            p.update(headers=want)
    r = p.test()
    return {"ok": True, "test": {"ok": bool(r.get("ok")), "error": r.get("error"), "latency_ms": r.get("latency_ms"), "models": list(r.get("models") or [])[:400]},
            "provider": _public_provider(p.refresh().to_dict())}


def provider_reset(req: dict) -> dict:
    p = _provider(req["id"])
    p.reset_spend()
    return {"ok": True, "provider": _public_provider(p.refresh().to_dict())}


def provider_delete(req: dict) -> dict:
    _provider(req["id"]).delete()
    return {"ok": True}


def price(req: dict) -> dict:
    return {"ok": True, "match": _llmdyno().lookup_price(req["vendor"], req["model"])}


def local_servers(_req: dict) -> dict:
    return {"ok": True, "servers": _llmdyno().local_servers()}


# ---------------------------------------------------------------------------------------------- profiles
def _one_profile(pid: str) -> dict:
    llmdyno = _llmdyno()
    providers = {p["id"]: p for p in _dicts(llmdyno.list_providers())}
    mods = {m["id"]: m for m in _dicts(llmdyno.list_models())}
    return _public_profile(llmdyno.profile(pid).refresh().to_dict(), providers, mods)


def profile_cloud(req: dict) -> dict:
    """A cloud model as a profile. `provider`: an existing provider's id (its vendor, endpoint and key are used);
    or `vendor` (+ `api_key`, `base_url`) to make the provider on the way."""
    llmdyno = _llmdyno()
    params = {k: v for k, v in (req.get("params") or {}).items() if v not in (None, "")}
    pricing = req.get("pricing") if req.get("pricing") is not None else "auto"
    if req.get("provider"):
        try:
            prov = llmdyno.provider(req["provider"])
        except llmdyno.NotFoundError:
            return {"ok": False, "error": "that provider no longer exists"}
        if pricing == "auto" and prov["vendor"] in KEYLESS:
            pricing = {}                                  # a server of one's own: no catalogue price
        vname = next((v["name"] for v in llmdyno.vendors() if v["id"] == prov["vendor"]), prov["name"]).split(" (")[0]
        name = req.get("name") or f"{req['model']} · {prov['name'] if prov['vendor'] in KEYLESS else vname}"
        p = prov.cloud_model(req["model"], name=name, pricing=pricing, **params)
    else:
        p = llmdyno.cloud_model(req["vendor"], req["model"], api_key=req.get("api_key") or None, name=req.get("name") or None,
                                base_url=req.get("base_url") or None, api_style=req.get("api_style") or None,
                                budget_usd=float(req["budget_usd"]) if req.get("budget_usd") is not None else None, pricing=pricing, **params)
    return {"ok": True, "profile": _one_profile(p.id)}


def profile_local(req: dict) -> dict:
    """A local profile for a model that is on disk already: by model id, by repo and quant, or by a path."""
    llmdyno = _llmdyno()
    params = {k: v for k, v in (req.get("params") or {}).items() if v not in (None, "")}
    if req.get("model_id"):
        p = llmdyno.model(req["model_id"]).profile(req.get("name") or None, **params)
    elif req.get("path"):
        p = llmdyno.local_model(path=req["path"], name=req.get("name") or None, quiet=True, **params)
    else:
        p = llmdyno.local_model(req["repo"], quant=req.get("quant") or None, name=req.get("name") or None, download=False, quiet=True, **params)
    return {"ok": True, "profile": _one_profile(p.id)}


def profile_update(req: dict) -> dict:
    p = _llmdyno().profile(req["id"])
    params = {k: v for k, v in (req.get("params") or {}).items() if v is not None}
    p.update(name=req.get("name") or None, notes=req.get("notes"), pricing=req.get("pricing"), remote_model=req.get("model") or None, **params)
    return {"ok": True, "profile": _one_profile(p.id)}


def profile_delete(req: dict) -> dict:
    _llmdyno().profile(req["id"]).delete()
    return {"ok": True}


def profile_check(req: dict) -> dict:
    llmdyno = _llmdyno()
    if req.get("id"):
        return {"ok": True, "check": llmdyno.profile(req["id"]).check(exact=bool(req.get("exact")))}
    # A model on disk with settings that are not a profile yet. Not in the public API (U-7): LLMDyno's own check, the
    # same one its profile editor uses; failing that, the public table of memory per context for this model.
    try:
        from llmdyno.sdk._core import call
        from llmdyno.sdk.profiles import profile_params
        return {"ok": True, "check": call("profiles.check_profile", body={"model_id": req["model_id"], "params": profile_params("local", req.get("params") or {}),
                                                                          "exact": False})}
    except ImportError:
        return {"ok": True, "check": _check_from_contexts(llmdyno, req["model_id"], int((req.get("params") or {}).get("ctx") or 0))}


def _check_from_contexts(llmdyno, model_id: str, ctx: int) -> dict:
    """A rough verdict from Model.contexts() (GPU memory per context size) and the card's memory."""
    rows = llmdyno.model(model_id).contexts()
    row = min(rows, key=lambda r: abs(int(r.get("ctx") or 0) - ctx)) if rows else {}
    vram = ((llmdyno.machine().get("primary_gpu") or {}).get("vram_gb") or 0) * 1024
    need = row.get("gpu_total") or 0
    verdict = None if not need or not vram else "fits" if need <= vram - 1024 else "tight" if need <= vram else "spill"
    return {"verdict": verdict, "gpu_total_mib": need, "ctx": row.get("ctx"), "approximate": True,
            "warnings": ["an estimate from the memory table: save the profile for LLMDyno's full check"]}


def profile_defaults(req: dict) -> dict:
    return {"ok": True, "defaults": _llmdyno().profile_defaults(req.get("kind") or "local", model=req.get("model_id"))}


# ---------------------------------------------------------------------------------------------- the model hub
def hub_search(req: dict) -> dict:
    return {"ok": True, "results": _llmdyno().search_models(req.get("q") or "", sort=req.get("sort") or "downloads", limit=int(req.get("limit") or 25))}


def hub_repo(req: dict) -> dict:
    return {"ok": True, "repo": _llmdyno().repo_info(req["repo"])}


def hub_estimate(req: dict) -> dict:
    return {"ok": True, "estimate": _llmdyno().estimate(req["repo"], req["quant"], **(req.get("params") or {}))}


def recommended(_req: dict) -> dict:
    return {"ok": True, "items": _llmdyno().recommended_models()}


def download(req: dict) -> dict:
    m = _llmdyno().download_model(req["repo"], req["quant"], wait=True, quiet=True)
    return {"ok": True, "model": _public_model(m.to_dict())}


def model_delete(req: dict) -> dict:
    return {"ok": True, "removed": _llmdyno().model(req["id"]).delete(files=bool(req.get("files")))}


# ---------------------------------------------------------------------------------------------- benchmarks
def bench(req: dict) -> dict:
    """Run a benchmark plan and stay until it ends (started by the gateway as a process of its own, like a download).
    Prints {"plan_id": …} as soon as the plan exists, so that its progress can be followed, then the leaderboard."""
    llmdyno = _llmdyno()
    p = llmdyno.bench(req["profiles"], benchmarks=req.get("benchmarks") or ["da_branch_analytics"], harnesses=req.get("harnesses") or ["pi"],
                      iterations=int(req.get("iterations") or 1), name=req.get("name"), acknowledge_risks=True, wait=False, quiet=True)
    print(json.dumps({"plan_id": p.id}), flush=True)
    res = p.wait(quiet=True)
    return {"ok": True, "plan_id": p.id, "status": p.status, "leaderboard": res.leaderboard()}


def plan_status(req: dict) -> dict:
    """A plan's progress: status, counts, and its runs (status, profile, harness, benchmark, score, time)."""
    p = _llmdyno().plan(req["plan_id"]).refresh()
    d = p.to_dict()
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
    _llmdyno().plan(req["plan_id"]).cancel()
    return {"ok": True}


def quick_fit(req: dict) -> dict:
    """What fits this machine, before any download or test: its specs, and for each candidate (LLMDyno's recommended
    models, and models already on disk) the fit at the context asked for, from the model file's header. LLMDyno 0.7's
    projected speeds count a cost per layer and leave out draft heads; its check says whether the installed llama.cpp
    can load the model."""
    llmdyno = _llmdyno()
    ctx = int(req.get("ctx") or 65536)
    out = {"ok": True, "specs": llmdyno.specs(), "machine": llmdyno.machine(), "candidates": []}
    for r in llmdyno.recommended_models()[: int(req.get("limit") or 8)]:
        item = {k: r.get(k) for k in ("repo", "family", "kind", "why", "downloaded")}
        try:
            info = llmdyno.repo_info(r["repo"])           # the quantisations, with their sizes
            # draft heads (MTP, EAGLE) are listed apart, under "drafts", since LLMDyno 0.7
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
                support = c.get("llama_cpp") or {}
                cand = {"quant": v["quant"], "size_bytes": v.get("size_bytes"), "verdict": c.get("verdict"),
                        "decode_tps": c.get("decode_tps_estimate"), "headroom_mib": c.get("headroom_mib"), "warnings": c.get("warnings") or [],
                        "llama_cpp_ok": support.get("supported") is not False}
                if not cand["llama_cpp_ok"]:
                    cand["warnings"] = [*cand["warnings"], "the installed llama.cpp cannot load this model yet: llmdyno update-llama-cpp"]
                if c.get("verdict") == "fits":
                    best = cand
                    break
                best = cand
            item["best"] = best
        except Exception as e:  # noqa: BLE001 — one model that cannot be estimated does not stop the rest
            item["error"] = str(e)[:200]
        out["candidates"].append(item)
    return out


ACTIONS = {"bench": bench, "plan_status": plan_status, "plan_cancel": plan_cancel, "quick_fit": quick_fit, "describe": describe, "profiles": list_profiles,
           "paths": paths, "overview": overview, "models": models, "specs": specs,
           "provider_add": provider_add, "provider_update": provider_update, "provider_key": provider_key, "provider_test": provider_test,
           "provider_reset": provider_reset, "provider_delete": provider_delete, "price": price, "local_servers": local_servers,
           "profile_cloud": profile_cloud, "profile_local": profile_local, "profile_update": profile_update, "profile_delete": profile_delete,
           "profile_check": profile_check, "profile_defaults": profile_defaults, "hub_search": hub_search, "hub_repo": hub_repo,
           "hub_estimate": hub_estimate, "recommended": recommended, "download": download, "model_delete": model_delete}


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else ""
    if action not in ACTIONS:
        print(json.dumps({"ok": False, "error": f"actions: {', '.join(ACTIONS)}"}))
        return 2
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        request = json.loads(raw) if raw.strip() else {}
        handed = request.pop("_keys", None) if isinstance(request, dict) else None
        keys = {}
        if handed:
            # Keys the gateway keeps in its own vault (macOS, Linux), by provider id: LLMDyno uses them for this one
            # process and writes nothing (llmdyno.session_keys). Only for providers LLMDyno has: session_keys refuses
            # an id it does not know, and the vault can hold the key of a provider removed elsewhere or kept in another
            # LLMDyno data folder (CI, 2026-12-07).
            known = {p["id"] for p in _dicts(_llmdyno().list_providers())}
            keys = {str(k): str(v) for k, v in handed.items() if v and str(k) in known}
        if keys:
            with _llmdyno().session_keys(keys):
                result = ACTIONS[action](request)
        else:
            result = ACTIONS[action](request)
    except TooOld as e:
        result = {"ok": False, "error": str(e), "too_old": True}
    except Exception as e:                       # LLMDyno's own errors read well: pass them on as the answer
        plain = type(e).__name__.endswith("Error") and not isinstance(e, (KeyError, AttributeError, TypeError))
        result = {"ok": False, "error": str(e)[:600] if plain else f"{type(e).__name__}: {str(e)[:600]}"}
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
