"""Models: what the analyst runs on, chosen and tuned in the Studio instead of by hand.

Two kinds, one list:

* **Local** models: GGUF files run by llama.cpp on this computer. The Studio searches Hugging Face, shows whether
  a model will fit this machine *before* it is downloaded, downloads it, and sets how it runs: context size, how
  much goes on the GPU, the KV-cache precision, thinking, sampling. Servers already running here (Ollama, LM
  Studio, vLLM) can be used as they are.
* **Cloud** models, through a provider's API: Anthropic, OpenAI, Google Gemini, DeepSeek, Moonshot (Kimi), Z.ai
  (GLM), Alibaba Qwen, MiniMax, xAI, Mistral, OpenRouter, Groq, Together, Fireworks, Cerebras; Amazon Bedrock,
  Microsoft Foundry and Google Vertex AI through their OpenAI-compatible endpoints; anything else through a custom
  endpoint or a LiteLLM proxy. Per model: context window, output-token limit, reasoning effort, prices.

All of it is kept by LLMDyno, the benchmarking tool this application is built on (profiles, providers, the model
hub): this module is the gateway's front end to it (llmdyno_bridge → llmdyno_helper, under LLMDyno's interpreter).

Where a key goes
----------------
The Studio sends a provider's API key here once; it is handed to LLMDyno, which stores it encrypted, and it is
never returned to the Studio. When a turn runs on a cloud model, the key travels from LLMDyno to the *proxy
container's environment* and nowhere else: not into the sandbox, not into a harness file, not into a log. The
sandbox keeps its placeholder ("proxy-injects-the-key"). Every value that passes through this process is also
added to the scrubber (redact.py), so it cannot appear in a command's output.

What a cloud model changes
--------------------------
With a local model nothing leaves the computer. With a cloud model the conversation — the request, the data the
analyst reads and the results it gets — is sent to that provider. The Studio says so where the model is chosen.

Limits on spend
---------------
* per provider: its budget (LLMDyno's ledger; the proxy refuses requests beyond it);
* per day, for everything: `daily_max_cost_usd` (a ledger of this application's own, same mechanism);
* per turn: `turn_max_cost_usd` (the watchdog winds the turn down), and `turn_max_tokens` likewise.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from . import config, hostos, llmdyno_bridge, redact
from .llmdyno_bridge import LLMDynoError

# Providers that are an OpenAI-compatible endpoint with a key: offered in the Studio by name, stored as "custom".
PRESETS = [
    {"id": "azure", "name": "Microsoft Foundry / Azure OpenAI", "vendor": "custom", "api_style": "openai-chat",
     "base_url": "https://<resource>.openai.azure.com/openai/v1",
     "fields": [{"key": "resource", "label": "Resource name", "help": "The name of your Azure OpenAI / Foundry resource"}],
     "keys_url": "https://ai.azure.com/",
     "notes": "The v1 endpoint of your resource. The model is your deployment's name. Models served by Foundry from other makers use "
              "https://<resource>.services.ai.azure.com/openai/v1 instead: paste that as the address."},
    {"id": "bedrock", "name": "Amazon Bedrock", "vendor": "custom", "api_style": "openai-chat",
     "base_url": "https://bedrock-mantle.<region>.api.aws/v1",
     "fields": [{"key": "region", "label": "AWS region", "help": "For example us-east-1"}],
     "keys_url": "https://console.aws.amazon.com/bedrock/home#/api-keys",
     "notes": "Bedrock's OpenAI-compatible endpoint (bedrock-mantle) with an Amazon Bedrock API key. Which models it serves depends on "
              "the region. To sign with IAM credentials instead, run a LiteLLM proxy and add that as the provider."},
    {"id": "vertex", "name": "Google Vertex AI", "vendor": "custom", "api_style": "openai-chat",
     "base_url": "https://<location->aiplatform.googleapis.com/v1/projects/<project>/locations/<location>/endpoints/openapi",
     "fields": [{"key": "project", "label": "Google Cloud project id"}, {"key": "location", "label": "Location", "help": "For example global or us-central1"}],
     "keys_url": "https://console.cloud.google.com/vertex-ai",
     "notes": "Vertex AI's OpenAI-compatible endpoint; models are named google/<model>. It takes a short-lived access token as the key "
              "(gcloud auth print-access-token), which expires within the hour. When Google's application-default credentials are set up on "
              "this computer the token is renewed for you before each request; otherwise paste a new one, or put a LiteLLM proxy in front."},
    {"id": "ollama", "name": "Ollama (on this computer)", "vendor": "custom", "api_style": "openai-chat",
     "base_url": "http://host.docker.internal:11434/v1", "fields": [], "keys_url": "https://ollama.com/", "key_optional": True, "local": True,
     "notes": "A model Ollama already serves here. Nothing leaves the computer."},
    {"id": "lmstudio", "name": "LM Studio (on this computer)", "vendor": "custom", "api_style": "openai-chat",
     "base_url": "http://host.docker.internal:1234/v1", "fields": [], "keys_url": "https://lmstudio.ai/", "key_optional": True, "local": True,
     "notes": "Start LM Studio's local server first. Nothing leaves the computer."},
]
CLOUD_PARAMS = ("ctx", "max_output_tokens", "reasoning_effort", "temperature", "top_p", "api_style", "extra_body")
LOCAL_PARAMS = ("ctx", "gpu_layers", "auto_fit", "n_cpu_moe", "flash_attn", "cache_k", "cache_v", "kv_cache", "threads", "batch", "ubatch", "mlock",
                "no_mmap", "thinking", "reasoning_budget", "max_output_tokens", "temperature", "top_p", "top_k", "min_p", "repeat_penalty",
                "presence_penalty", "extra_args")
EFFORTS = ("", "minimal", "low", "medium", "high", "xhigh", "max")
READS = ("overview", "models", "specs", "price", "local_servers", "hub_search", "hub_repo", "hub_estimate", "recommended", "profile_check",
         "profile_defaults", "describe", "paths", "profiles", "provider_test")
_lock = threading.RLock()
_overview: tuple[float, dict | None] = (0.0, None)
_downloads: dict[str, dict] = {}
_generation = 0


def generation() -> int:
    """Goes up whenever a provider or a profile is changed from here: the runtime then asks LLMDyno again how to run
    the model in use, so a new key, price or setting takes effect with the next message."""
    return _generation


# ---------------------------------------------------------------------------------------------- where a provider's key is kept
# LLMDyno encrypts a provider's key on Windows (DPAPI, bound to the Windows user) and writes it to a file as it is on
# every other system (readable by its owner only, not encrypted). So on macOS and Linux the key is kept here, in the
# vault (AES-GCM; the vault's own key in the Keychain or the keyring, see vault.py), LLMDyno is told nothing, and the
# helper that asks LLMDyno how to run a model is handed the key in memory for that one call (`_keys`, on its standard
# input: never on a command line, in the environment or on disk).
KEYED = ("describe", "provider_test")


def keys_here() -> bool:
    return not hostos.IS_WIN


def _key_name(pid: str) -> str:
    return f"provider:{pid}"


def provider_keys() -> dict:
    """{LLMDyno's name for a provider's secret: the key}, for the helper. Empty where LLMDyno keeps the keys itself."""
    if not keys_here():
        return {}
    from .vault import VaultError, vault
    out = {}
    for name in vault().kept_names("provider:"):
        try:
            out[name] = vault().kept(name)
        except VaultError:
            continue
    return out


def _ask(action: str, request: dict | None = None, timeout: float = 120) -> dict:
    global _overview, _generation
    if action in KEYED and keys_here():
        request = {**(request or {}), "_keys": provider_keys()}
    try:
        out = llmdyno_bridge.ask(action, request, timeout)
    finally:
        if action not in READS or action == "provider_test":
            with _lock:
                _overview = (0.0, None)
                if action not in READS:
                    _generation += 1
    return out


def available() -> tuple[bool, str]:
    try:
        llmdyno_bridge.python()
        return True, ""
    except LLMDynoError as e:
        return False, str(e)


def is_local_url(url: str) -> bool:
    return any(h in (url or "") for h in ("//host.docker.internal", "//localhost", "//127.0.0.1", "//[::1]"))


def overview(fresh: bool = False) -> dict:
    """Everything the Models panel shows. Cached for a few seconds: each question to LLMDyno starts a process."""
    global _overview
    with _lock:
        if not fresh and _overview[1] is not None and time.time() - _overview[0] < 15:
            data = _overview[1]
        else:
            data = _ask("overview", timeout=90)
            _overview = (time.time(), data)
    s = config.settings()
    providers = {p["id"]: p for p in data["providers"]}
    profiles = []
    for p in data["profiles"]:
        q = dict(p)
        if q["kind"] == "cloud":
            prov = providers.get(q.get("provider")) or {}
            q["on_this_computer"] = is_local_url(prov.get("base_url") or "")
        else:
            q["on_this_computer"] = True
        q["active"] = s.get("profile") in (q["id"], q["name"])
        profiles.append(q)
    tags = _tags()
    if keys_here():
        from .vault import vault
        for p in data["providers"]:
            name = _key_name(p["id"])
            if p.get("has_key") and not vault().keeps(name):       # a key LLMDyno holds in the clear (added there, or before this rule): moved here
                try:
                    taken = _ask("provider_secret_take", {"id": p["id"]}).get("key")
                    if taken:
                        redact.add_secret(taken)
                        vault().keep(name, taken)
                except LLMDynoError:
                    pass
            p["has_key"] = vault().keeps(name)
    for p in data["providers"]:
        p["on_this_computer"] = is_local_url(p.get("base_url") or "")
        p["preset"] = (tags.get(p["id"]) or {}).get("preset")
        p["headers"] = dict((tags.get(p["id"]) or {}).get("headers") or {})
    return {"ok": True, "llmdyno": data.get("version"), "profiles": profiles, "providers": data["providers"], "vendors": data["vendors"],
            "presets": PRESETS, "models": data["models"], "harnesses": data["harnesses"], "active": s.get("profile"), "harness": s.get("harness"),
            "downloads": downloads(), "efforts": list(EFFORTS),
            "limits": {k: s.get(k) for k in ("turn_max_cost_usd", "daily_max_cost_usd", "turn_max_tokens")}, "spend": spend(data["providers"])}


def profile(ref: str | None) -> dict | None:
    """A profile by id or name, from the overview."""
    if not ref:
        return None
    try:
        return next((p for p in overview()["profiles"] if ref in (p["id"], p["name"])), None)
    except LLMDynoError:
        return None


def choices() -> list[dict]:
    """The models a chat can be given, for the drop-down: [{id, name, kind, where, ctx, price}]."""
    try:
        o = overview()
    except LLMDynoError:
        return []
    out = []
    for p in o["profiles"]:
        if p["kind"] == "local" and p.get("model_status") not in (None, "ready"):
            continue
        price = p.get("pricing") or {}
        out.append({"id": p["id"], "name": p["name"], "kind": p["kind"], "local": bool(p["on_this_computer"]), "ctx": p.get("ctx"),
                    "model": p.get("model"), "vendor": p.get("vendor"), "provider": p.get("provider_name"), "default": bool(p["active"]),
                    "price": {k: price.get(k) for k in ("input", "output", "cached") if price.get(k) is not None}})
    return sorted(out, key=lambda x: (not x["default"], not x["local"], x["name"].lower()))


def harness_choices() -> list[dict]:
    """The agent harnesses a chat can be given, for the drop-down: [{id, name, version, default, hint}], the default
    first. Only those in config.CHAT_HARNESSES that LLMDyno has."""
    try:
        o = overview()
    except LLMDynoError:
        return []
    default = config.settings().get("harness") or "pi"
    order = list(config.CHAT_HARNESSES)
    out = [{"id": h["id"], "name": h["name"], "version": h.get("version"), "default": h["id"] == default,
            "hint": config.CHAT_HARNESSES[h["id"]]} for h in o.get("harnesses") or [] if h["id"] in config.CHAT_HARNESSES]
    return sorted(out, key=lambda x: (not x["default"], order.index(x["id"])))


# ---------------------------------------------------------------------------------------------- providers
def _clean_url(url: str | None) -> str | None:
    """An address as the proxy container can use it: a server on this computer is reached through Docker's host name."""
    if not url:
        return None
    url = url.strip().rstrip("/")
    for local in ("//localhost", "//127.0.0.1", "//0.0.0.0"):
        url = url.replace(local, "//host.docker.internal")
    return url


def preset_url(preset_id: str, values: dict | None) -> tuple[dict, str]:
    """(the preset, its address with the user's values filled in)."""
    p = next((x for x in PRESETS if x["id"] == preset_id), None)
    if p is None:
        raise ValueError(f"unknown kind of provider '{preset_id}'")
    url = p["base_url"]
    values = {k: str(v).strip() for k, v in (values or {}).items() if str(v or "").strip()}
    missing = [f["label"] for f in p["fields"] if f["key"] not in values]
    if missing:
        raise ValueError("needed: " + ", ".join(missing))
    loc = values.get("location", "")
    url = url.replace("<location->", "" if loc.lower() == "global" else f"{loc}-")
    for k, v in values.items():
        if not all(ch.isalnum() or ch in "-_." for ch in v):
            raise ValueError(f"'{v}' is not a valid value here")
        url = url.replace(f"<{k}>", v)
    return p, url


def _tags() -> dict:
    try:
        return json.loads((config.STATE / "model_providers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_tags(data: dict) -> None:
    f = config.STATE / "model_providers.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=1), encoding="utf-8")


def tag_provider(pid: str, preset_id: str | None) -> None:
    """Remember which preset a provider was made from (LLMDyno knows it only as a custom endpoint). None forgets
    everything kept here about the provider."""
    data = _tags()
    if preset_id:
        data[pid] = {**(data.get(pid) or {}), "preset": preset_id}
    else:
        data.pop(pid, None)
    _save_tags(data)


# Headers a provider is sent besides its key. Not secrets: a workspace id, an API version, an organisation. A key
# never goes here (it would be stored in the clear and shown in the Studio).
_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}$")
_NOT_HERE = ("authorization", "x-api-key", "api-key", "proxy-authorization", "cookie", "host", "content-length", "content-type",
             "transfer-encoding", "connection")
_KEY_SHAPED = re.compile(r"^(bearer\s|sk-|sk_|xai-|gsk_|AIza|ghp_|eyJ)", re.I)
WORKSPACE_HINT = ("this key works across workspaces, so the provider must be told which workspace to use: give this provider the header "
                  "anthropic-workspace-id with the workspace's ID (wrkspc_…: the Claude Console shows it under Settings → Workspaces), "
                  "or use a key that was made inside a workspace")


def clean_headers(headers: dict | None) -> dict:
    out = {}
    for k, v in (headers or {}).items():
        k, v = str(k).strip(), str(v if v is not None else "").strip()
        if not v:
            continue                                  # an empty value takes the header away
        if not _HEADER_NAME.match(k):
            raise ValueError(f"'{k}' is not a header's name")
        if k.lower() in _NOT_HERE or k.lower().endswith(("-key", "-token", "-secret")) or _KEY_SHAPED.match(v):
            raise ValueError(f"{k} cannot be set as an extra header: a key belongs in the provider's key, which is stored encrypted")
        if len(v) > 300 or any(ord(ch) < 32 or ord(ch) > 126 for ch in v):
            raise ValueError(f"the value of {k} must be one line of plain characters")
        out[k] = v
    if len(out) > 8:
        raise ValueError("at most eight extra headers")
    return out


def headers_of(pid: str) -> dict:
    return dict((_tags().get(pid) or {}).get("headers") or {})


def all_headers() -> dict:
    return {pid: dict(rec["headers"]) for pid, rec in _tags().items() if isinstance(rec, dict) and rec.get("headers")}


def set_headers(pid: str, headers: dict | None) -> dict:
    """Replace a provider's extra headers ({} or None: none). Takes effect with the next message."""
    global _overview, _generation
    clean = clean_headers(headers)
    data = _tags()
    rec = dict(data.get(pid) or {})
    if clean:
        rec["headers"] = clean
    else:
        rec.pop("headers", None)
    if rec:
        data[pid] = rec
    else:
        data.pop(pid, None)
    _save_tags(data)
    with _lock:
        _overview = (0.0, None)
        _generation += 1
    return clean


def renew_token(provider_id: str) -> bool:
    """A Vertex AI provider's access token lasts an hour. With Google's application-default credentials on this
    computer (and the google-auth package), get a new one and hand it to LLMDyno. True when it was renewed."""
    if (_tags().get(provider_id) or {}).get("preset") != "vertex":
        return False
    try:
        import google.auth
        import google.auth.transport.requests
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        creds.refresh(google.auth.transport.requests.Request())
    except Exception as e:                       # not installed, not signed in: the stored token is used as it is
        print(f"[models] Vertex AI token not renewed ({type(e).__name__}): the stored one is used", flush=True)
        return False
    set_key(provider_id, creds.token)
    return True


def add_provider(vendor: str, api_key: str | None = None, name: str | None = None, base_url: str | None = None, api_style: str | None = None,
                 budget_usd: float | None = None) -> dict:
    if api_key:
        redact.add_secret(api_key)
    mine = bool(api_key) and keys_here()
    p = _ask("provider_add", {"vendor": vendor, "api_key": None if mine else api_key, "name": name, "base_url": _clean_url(base_url),
                              "api_style": api_style, "budget_usd": 5.0 if budget_usd is None else float(budget_usd)})["provider"]
    if mine:
        from .vault import vault
        vault().keep(_key_name(p["id"]), api_key)
        p["has_key"] = True
    return p


def update_provider(pid: str, **patch) -> dict:
    if patch.get("base_url"):
        patch["base_url"] = _clean_url(patch["base_url"])
    return _ask("provider_update", {"id": pid, **{k: v for k, v in patch.items() if k in ("name", "budget_usd", "api_style", "base_url")}})["provider"]


def set_key(pid: str, api_key: str | None) -> dict:
    if api_key:
        redact.add_secret(api_key)
    if not keys_here():
        return _ask("provider_key", {"id": pid, "api_key": api_key or ""})["provider"]
    from .vault import vault
    p = _ask("provider_key", {"id": pid, "api_key": ""})["provider"]        # LLMDyno keeps none (and forgets one it had)
    vault().keep(_key_name(pid), api_key or None)
    p["has_key"] = bool(api_key)
    return p


def test_provider(pid: str) -> dict:
    t = _ask("provider_test", {"id": pid, "headers": headers_of(pid)}, timeout=60)["test"]
    if not t.get("ok") and "not scoped to a workspace" in str(t.get("error") or ""):
        t["error"] = WORKSPACE_HINT[0].upper() + WORKSPACE_HINT[1:]
    return t


def reset_spend(pid: str) -> dict:
    return _ask("provider_reset", {"id": pid})["provider"]


def delete_provider(pid: str) -> list[str]:
    """Remove a provider, its key and the models that are served by it. Returns the ids of the models removed.
    Refused while one of them is the model new chats run on."""
    mine = [p for p in overview(fresh=True)["profiles"] if p["kind"] == "cloud" and p.get("provider") == pid]
    active = next((p for p in mine if p["active"]), None)
    if active:
        raise ValueError(f"{active['name']} is the model new chats run on: choose another one first")
    for p in mine:
        _ask("profile_delete", {"id": p["id"]})
    _ask("provider_delete", {"id": pid})
    tag_provider(pid, None)
    if keys_here():
        from .vault import vault
        vault().keep(_key_name(pid), None)
    return [p["id"] for p in mine]


def add_preset(preset_id: str, values: dict | None, api_key: str | None = None, name: str | None = None, budget_usd: float | None = None) -> dict:
    """A provider from a preset: Microsoft Foundry, Amazon Bedrock, Google Vertex AI, Ollama, LM Studio."""
    p, url = preset_url(preset_id, values)
    if not api_key and not p.get("key_optional"):
        raise ValueError("an API key is needed")
    prov = add_provider("custom", api_key or None, name or p["name"].split(" (")[0], url, p["api_style"], budget_usd)
    tag_provider(prov["id"], preset_id)
    return prov


def price(vendor: str, model: str) -> dict | None:
    return _ask("price", {"vendor": vendor, "model": model}, timeout=60).get("match")


def local_servers() -> list[dict]:
    return _ask("local_servers", timeout=30)["servers"]


# ---------------------------------------------------------------------------------------------- profiles
def _params(kind: str, given: dict | None) -> dict:
    allowed = CLOUD_PARAMS if kind == "cloud" else LOCAL_PARAMS
    out = {}
    for k, v in (given or {}).items():
        if k not in allowed:
            raise ValueError(f"'{k}' is not a setting of a {kind} model; settings: {', '.join(allowed)}")
        if v in ("", None):
            continue
        if k in ("ctx", "max_output_tokens", "n_cpu_moe", "threads", "batch", "ubatch", "top_k", "reasoning_budget"):
            v = int(v)
        elif k in ("temperature", "top_p", "min_p", "repeat_penalty", "presence_penalty"):
            v = float(v)
        elif k == "gpu_layers" and str(v).lstrip("-").isdigit():
            v = int(v)
        elif k == "extra_body" and isinstance(v, str):
            v = json.loads(v)
        out[k] = v
    return out


def add_cloud(model: str, provider: str | None = None, vendor: str | None = None, api_key: str | None = None, base_url: str | None = None,
              name: str | None = None, pricing=None, params: dict | None = None, budget_usd: float | None = None, api_style: str | None = None) -> dict:
    if not (model or "").strip():
        raise ValueError("choose the model")
    if not provider and not vendor:
        raise ValueError("choose the provider")
    if api_key:
        redact.add_secret(api_key)
    if not provider and keys_here():                  # the provider is made first, so that its key goes to the vault and not to LLMDyno
        provider = add_provider(vendor, api_key, None, base_url, api_style, budget_usd)["id"]
        vendor = api_key = base_url = api_style = None
    return _ask("profile_cloud", {"model": model.strip(), "provider": provider, "vendor": vendor, "api_key": api_key, "base_url": _clean_url(base_url),
                                  "name": name, "pricing": pricing, "params": _params("cloud", params), "budget_usd": budget_usd,
                                  "api_style": api_style}, timeout=90)["profile"]


def add_local(model_id: str | None = None, repo: str | None = None, quant: str | None = None, path: str | None = None, name: str | None = None,
              params: dict | None = None) -> dict:
    return _ask("profile_local", {"model_id": model_id, "repo": repo, "quant": quant, "path": path, "name": name,
                                  "params": _params("local", params)}, timeout=120)["profile"]


def update_profile(pid: str, kind: str, name: str | None = None, pricing: dict | None = None, model: str | None = None, params: dict | None = None,
                   notes: str | None = None) -> dict:
    return _ask("profile_update", {"id": pid, "name": name, "pricing": pricing, "model": model, "notes": notes, "params": _params(kind, params)})["profile"]


def delete_profile(pid: str) -> None:
    s = config.settings()
    p = profile(pid)
    if p and p["active"]:
        raise ValueError("this is the model in use: choose another one first")
    _ask("profile_delete", {"id": pid})
    if p and s.get("profile") in (p["id"], p["name"]):
        config.save_settings({"profile": None})


def check(pid: str | None = None, model_id: str | None = None, params: dict | None = None, exact: bool = False) -> dict:
    """Will a local model fit this machine with these settings: verdict, projected memory, warnings."""
    return _ask("profile_check", {"id": pid, "model_id": model_id, "params": _params("local", params), "exact": exact}, timeout=180)["check"]


def defaults(kind: str = "local", model_id: str | None = None) -> dict:
    return _ask("profile_defaults", {"kind": kind, "model_id": model_id})["defaults"]


def use(pid: str) -> dict:
    """Make a profile the model new chats run on."""
    p = profile(pid)
    if p is None:
        raise KeyError(pid)
    if p["kind"] == "local" and p.get("model_status") not in (None, "ready"):
        raise ValueError("this model's file is not here yet: wait for the download")
    config.save_settings({"profile": p["name"]})
    global _overview
    with _lock:
        _overview = (0.0, None)
    return p


# ---------------------------------------------------------------------------------------------- the model hub
def hub_search(q: str, sort: str = "downloads", limit: int = 25) -> list[dict]:
    return _ask("hub_search", {"q": q, "sort": sort, "limit": limit}, timeout=60)["results"]


def hub_repo(repo: str) -> dict:
    return _ask("hub_repo", {"repo": repo}, timeout=90)["repo"]


def fit_of(estimate: dict) -> dict:
    """LLMDyno's estimate for a file that is not on this computer yet, in the shape of `check` (verdict, memory, gpu,
    warnings …), with the file's own facts, the settings assumed and the need at several context sizes beside it."""
    out = dict(estimate.get("check") or {})
    out.setdefault("verdict", "unknown")
    out.setdefault("warnings", [])
    out["memory"] = {"gpu_total": 0, "cpu_total": 0, "gpu_layers": 0, "n_layer": 0, **(out.get("memory") or {})}
    out["contexts"] = estimate.get("contexts") or out.get("contexts") or []
    meta = estimate.get("meta") or {}
    out["meta"] = {k: meta.get(k) for k in ("arch", "name", "size_label", "n_params", "n_layer", "ctx_train", "total_bytes", "chat_template_tools")}
    out["params"] = estimate.get("params") or {}
    return out


def hub_estimate(repo: str, quant: str, params: dict | None = None) -> dict:
    """Will this file of a Hugging Face repository fit this machine? Asked before it is downloaded."""
    return fit_of(_ask("hub_estimate", {"repo": repo, "quant": quant, "params": _params("local", params)}, timeout=120)["estimate"])


def recommended() -> list[dict]:
    return _ask("recommended", timeout=60)["items"]


def specs() -> dict:
    return _ask("specs", timeout=60)


def download(repo: str, quant: str) -> dict:
    """Start downloading a model file (gigabytes; it carries on in the background and resumes when interrupted)."""
    key = f"{repo}:{quant}".lower()
    with _lock:
        cur = _downloads.get(key)
        if cur and cur["proc"].poll() is None:
            return {"ok": True, "already": True, "key": key}
        log = config.STATE / "logs" / "model_downloads.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        _downloads[key] = {"repo": repo, "quant": quant, "started": time.time(), "proc": llmdyno_bridge.start("download", {"repo": repo, "quant": quant}, log)}
    return {"ok": True, "key": key}


def downloads() -> list[dict]:
    out = []
    with _lock:
        for key, d in list(_downloads.items()):
            code = d["proc"].poll()
            if code is not None and time.time() - d["started"] > 86400:
                _downloads.pop(key)
                continue
            out.append({"key": key, "repo": d["repo"], "quant": d["quant"], "started": d["started"],
                        "state": "running" if code is None else ("done" if code == 0 else "failed")})
    return out


def models_on_disk() -> list[dict]:
    return _ask("models", timeout=60)["models"]


def delete_model(mid: str, files: bool = False) -> dict:
    return _ask("model_delete", {"id": mid, "files": files})["removed"]


# ---------------------------------------------------------------------------------------------- spend
DAY_LEDGER = "tharavu_day_"


def _ledger_dir() -> Path | None:
    try:
        return Path(llmdyno_bridge.paths()["data"]) / "ledgers"
    except Exception:
        return None


def ledger_total(name: str) -> float:
    d = _ledger_dir()
    if d is None or not d.is_dir():
        return 0.0
    total = 0.0
    for f in list(d.glob(f"{name}.json")) + list(d.glob(f"{name}__*.json")):
        try:
            total += float(json.loads(f.read_text()).get("spent_usd", 0))
        except (OSError, ValueError):
            continue
    return total


def day_ledger(t: float | None = None) -> str:
    return DAY_LEDGER + time.strftime("%Y-%m-%d", time.localtime(t))


def spent_today() -> float:
    return ledger_total(day_ledger())


def spend(providers: list[dict] | None = None) -> dict:
    s = config.settings()
    return {"today_usd": round(spent_today(), 4), "daily_limit_usd": float(s.get("daily_max_cost_usd") or 0),
            "providers": [{"id": p["id"], "name": p["name"], "spent_usd": round(float(p.get("spent_usd") or 0), 4),
                           "budget_usd": float(p.get("budget_usd") or 0)} for p in providers or []]}


def ledgers_for_turn(desc: dict) -> list[dict]:
    """The spend ledgers the proxy enforces while a cloud model runs: the provider's own budget, and today's limit."""
    out = list(desc.get("ledgers") or [])
    priced = desc.get("kind") == "cloud" and any(v for v in (desc.get("prices") or {}).values())
    prov = (desc.get("profile") or {}).get("provider") or {}
    if priced and not out and prov.get("id"):
        # Azure, Bedrock, Vertex, any custom endpoint: LLMDyno keeps no ledger for those, so it is named here. One rule
        # for all: a model that has a price is counted against its provider, wherever the provider is.
        out.append({"name": f"provider_{prov['id']}", "budget": float(prov.get("budget_usd") or 0)})
    limit = float(config.settings().get("daily_max_cost_usd") or 0)
    if priced:
        out.append({"name": day_ledger(), "budget": limit if limit > 0 else 0})
    return out


def blocked_reason(desc: dict) -> str | None:
    """Why a turn on this model must not start now (a limit already reached), or None."""
    if desc.get("kind") != "cloud" or not any(v for v in (desc.get("prices") or {}).values()):
        return None                                  # a model with no price costs nothing as far as anyone here can tell
    limit = float(config.settings().get("daily_max_cost_usd") or 0)
    if limit > 0 and spent_today() >= limit:
        return (f"today's limit on spend for cloud models ({config.usd(limit)}) has been reached. Raise it under Models → Limits, "
                "or switch this chat to a model on this computer")
    prov = (desc.get("profile") or {}).get("provider") or {}
    if prov.get("budget_usd") and float(prov.get("spent_usd") or 0) >= float(prov["budget_usd"]):
        return (f"the budget of {prov['name']} ({config.usd(prov['budget_usd'])}) is used up. Raise it or reset its spend under "
                "Models → Providers")
    return None
