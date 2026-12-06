"""Ollama: models pulled and served by Ollama on this computer, used like any other model (R-023, Phase B).

What this adds to "a server already running here" (models.PRESETS["ollama"]):

* **Search** of Ollama's library (ollama.com has no search API: its search and tags pages are read, cached for a day,
  and the parser fails to "nothing found" with a note rather than to an error).
* **Pull** with progress (`POST /api/pull`, streamed), cancel, and **remove** (`DELETE /api/delete`).
* **A context that fits an analyst.** Ollama serves 4,096 tokens unless told otherwise, and its OpenAI-compatible
  endpoint (what the harnesses speak) cannot be told per request. So a model is used through a copy with `num_ctx`
  set (`/api/create` with `from` and `parameters`: no new download, the copy shares the original's files), named
  `tharavu/<model>-<n>k`. That copy is what the profile points at.
* **Fit**: the model's size plus its KV cache at that context, from `/api/show` (layers, KV heads, head size), against
  the graphics card.
* **The GPU is shared** with llama-server, which holds the default local model: runtime.ensure_model unloads one
  before the other loads (`unload()` here; `keep_alive: 0`).
"""
from __future__ import annotations

import html
import json
import re
import threading
import time
from pathlib import Path

import httpx

from . import config

URL = "http://127.0.0.1:11434"
DOCKER_URL = "http://host.docker.internal:11434/v1"
LIBRARY = "https://ollama.com"
COPY_PREFIX = "tharavu/"
_cache: dict[str, tuple[float, object]] = {}
_pulls: dict[str, dict] = {}
_lock = threading.RLock()


class OllamaError(RuntimeError):
    pass


def url() -> str:
    return (config.settings().get("ollama_url") or URL).rstrip("/")


def _get(path: str, timeout: float = 10) -> dict:
    try:
        r = httpx.get(url() + path, timeout=timeout)
    except httpx.HTTPError as e:
        raise OllamaError("Ollama is not running on this computer (nothing answers on port 11434): start it, or install it "
                          "from https://ollama.com/download") from e
    if r.status_code >= 400:
        raise OllamaError(f"Ollama answered {r.status_code}: {r.text[:300]}")
    return r.json()


def _post(path: str, body: dict, timeout: float = 120) -> dict:
    try:
        r = httpx.post(url() + path, json=body, timeout=timeout)
    except httpx.HTTPError as e:
        raise OllamaError(f"Ollama could not be reached: {e}") from e
    if r.status_code >= 400:
        try:
            msg = r.json().get("error") or r.text
        except ValueError:
            msg = r.text
        raise OllamaError(f"Ollama: {str(msg)[:300]}")
    try:
        return r.json()
    except ValueError:                              # a streamed answer: its last line is the result
        lines = [ln for ln in r.text.splitlines() if ln.strip()]
        return json.loads(lines[-1]) if lines else {}


def status() -> dict:
    """{"running", "version", "url"}; never raises."""
    try:
        return {"running": True, "version": _get("/api/version", 3).get("version"), "url": url()}
    except OllamaError:
        return {"running": False, "version": None, "url": url()}


# ---------------------------------------------------------------------------------------------- what is here
def models() -> list[dict]:
    """The models Ollama has: [{name, size, params, quant, family, modified, copy_of}], copies Tharavu made marked."""
    out = []
    for m in _get("/api/tags").get("models") or []:
        d = m.get("details") or {}
        name = m.get("name") or m.get("model")
        out.append({"name": name, "size": m.get("size"), "params": d.get("parameter_size"), "quant": d.get("quantization_level"),
                    "family": d.get("family"), "modified": m.get("modified_at"),
                    "tharavu_copy": name.startswith(COPY_PREFIX)})
    return sorted(out, key=lambda x: (x["tharavu_copy"], x["name"]))


def loaded() -> list[dict]:
    """Models in memory now: [{name, size, size_vram}]."""
    try:
        return [{"name": m.get("name"), "size": m.get("size"), "size_vram": m.get("size_vram")}
                for m in _get("/api/ps", 3).get("models") or []]
    except OllamaError:
        return []


def show(name: str) -> dict:
    """What a model is: its parameters, its native context, whether it can call tools, and the numbers its KV cache
    needs per token."""
    info = _post("/api/show", {"model": name}, timeout=30)
    mi = info.get("model_info") or {}
    arch = mi.get("general.architecture") or ""

    def k(key: str):
        return mi.get(f"{arch}.{key}")
    layers, heads = k("block_count"), k("attention.head_count")
    kv_heads = k("attention.head_count_kv") or heads
    head_dim = k("attention.key_length") or ((k("embedding_length") // heads) if k("embedding_length") and heads else None)
    if isinstance(kv_heads, list):                 # some architectures list it per layer
        kv_heads = max(kv_heads) if kv_heads else None
    kv_per_token = 2 * int(layers) * int(kv_heads) * int(head_dim) * 2 if layers and kv_heads and head_dim else None
    caps = info.get("capabilities") or []
    params = info.get("parameters") or ""
    m = re.search(r"num_ctx\s+(\d+)", params)
    return {"name": name, "architecture": arch, "native_ctx": k("context_length"), "num_ctx": int(m.group(1)) if m else None,
            "kv_bytes_per_token": kv_per_token, "tools": "tools" in caps, "vision": "vision" in caps, "thinking": "thinking" in caps,
            "capabilities": caps, "details": info.get("details") or {}}


def fit(name: str, ctx: int = 65536) -> dict:
    """Will it fit the graphics card at this context: {verdict, need_gb, vram_gb, model_gb, kv_gb, why}. Ollama puts what
    does not fit on the CPU, so "partly" works, more slowly."""
    size = next((m["size"] for m in models() if m["name"] == name), None)
    s = show(name)
    kv = (s["kv_bytes_per_token"] or 0) * ctx
    need = (size or 0) * 1.05 + kv + 0.6e9            # weights, the KV cache, and the runtime's own buffers
    from .runtime import runtime
    gpu = runtime().gpu() or {}
    vram = (gpu.get("vram_total_mib") or 0) * 1024 * 1024
    verdict = "unknown" if not vram or not size else "fits" if need <= vram * 0.95 else "partly" if size <= vram * 0.95 else "cpu"
    return {"verdict": verdict, "need_gb": round(need / 1e9, 1), "vram_gb": round(vram / 1e9, 1), "model_gb": round((size or 0) / 1e9, 1),
            "kv_gb": round(kv / 1e9, 1), "tools": s["tools"], "native_ctx": s["native_ctx"],
            "why": None if s["tools"] else "this model does not call tools, so it cannot work as the analyst"}


# ---------------------------------------------------------------------------------------------- the library
def _page(path: str) -> str:
    key = "page:" + path
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]  # type: ignore[return-value]
    r = httpx.get(LIBRARY + path, timeout=20, headers={"User-Agent": "tharavu-labs (model search)"}, follow_redirects=True)
    r.raise_for_status()
    _cache[key] = (time.time(), r.text)
    return r.text


def _text(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).strip()


CAPABILITIES = ("tools", "vision", "thinking", "embedding", "audio", "cloud")
_SIZE = re.compile(r"^(?:\d+x)?(?:e)?\d+(?:\.\d+)?[bm]$")      # 27b, e4b, 270m, 8x7b; not 8.4M (downloads)


def parse_search(page: str) -> list[dict]:
    """The models on a search page of ollama.com: [{name, description, capabilities, sizes, pulls, updated, tools}].
    Read from what is stable on the page (the /library/<name> link, the paragraph, the counts in titles, the words of
    the small labels), not from its CSS classes."""
    out, seen = [], set()
    for block in re.split(r"<li\b", page)[1:]:
        block = block.split("</li>", 1)[0]
        link = re.search(r'href="/library/([A-Za-z0-9._-]+)"', block)
        if not link or link.group(1) in seen:
            continue
        seen.add(link.group(1))
        desc = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        labels = [_text(s) for s in re.findall(r"<span[^>]*>([^<>]{1,24})</span>", block)]
        pulls = re.search(r'title="([\d,]+) downloads"', block)
        updated = re.search(r'title="Updated ([^"]+)"', block)
        caps = [x for x in labels if x.lower() in CAPABILITIES]
        out.append({"name": link.group(1), "description": _text(desc.group(1)) if desc else "",
                    "capabilities": caps, "sizes": [x for x in labels if _SIZE.match(x)],
                    "pulls": int(pulls.group(1).replace(",", "")) if pulls else None,
                    "updated": updated.group(1) if updated else None, "tools": "tools" in caps})
    return out


def search(q: str) -> dict:
    """Search Ollama's library: {"models": [...], "note": str | None}."""
    q = " ".join((q or "").split())[:80]
    try:
        page = _page(f"/search?q={httpx.QueryParams({'q': q})['q']}" if q else "/search")
    except httpx.HTTPError as e:
        return {"models": [], "note": f"Ollama's library could not be reached ({type(e).__name__}); search Hugging Face instead"}
    found = parse_search(page)
    note = None
    if not found:
        note = ("nothing found in Ollama's library" if "data-result-count=\"0\"" in page
                else "Ollama's library page could not be read (it may have changed); search Hugging Face instead")
    return {"models": found, "note": note}


def parse_tags(page: str, model: str) -> list[dict]:
    """The tags of a model on its tags page: [{tag, size, context, input}]."""
    out, seen = [], set()
    for m in re.finditer(rf'href="/library/{re.escape(model)}:([^"]+)"', page):
        tag = m.group(1)
        if tag in seen:
            continue
        seen.add(tag)
        after = page[m.end(): m.end() + 1500]
        size = re.search(r'(\d+(?:\.\d+)?\s*[KMGT]B)\b', after)
        ctx = re.search(r'(\d+K)\s*context', after)
        out.append({"tag": f"{model}:{tag}", "size": size.group(1) if size else None, "context": ctx.group(1) if ctx else None})
    return out


def tags(model: str) -> dict:
    model = model.split(":")[0].strip()
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", model):
        raise OllamaError("not a model name")
    try:
        page = _page(f"/library/{model}/tags")
    except httpx.HTTPError as e:
        return {"tags": [], "note": f"the tags page could not be read ({type(e).__name__})"}
    return {"tags": parse_tags(page, model), "note": None}


# ---------------------------------------------------------------------------------------------- pull, copy, remove
def pull(name: str) -> dict:
    """Start pulling a model in the background (gigabytes; Ollama resumes an interrupted pull)."""
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9._/:-]{1,120}", name):
        raise OllamaError("not a model name")
    status_ = status()
    if not status_["running"]:
        raise OllamaError("Ollama is not running on this computer: start it, or install it from https://ollama.com/download")
    with _lock:
        cur = _pulls.get(name)
        if cur and cur["state"] == "pulling":
            return public_pull(cur)
        job = {"name": name, "state": "pulling", "status": "starting", "total": None, "done": 0, "started": time.time(),
               "error": None, "cancel": threading.Event()}
        _pulls[name] = job
    threading.Thread(target=_pull, args=(job,), daemon=True, name=f"ollama-pull-{name}").start()
    return public_pull(job)


def _pull(job: dict) -> None:
    try:
        with httpx.stream("POST", url() + "/api/pull", json={"model": job["name"], "stream": True}, timeout=None) as r:
            if r.status_code >= 400:
                raise OllamaError(f"Ollama: {r.read().decode('utf-8', 'replace')[:300]}")
            for line in r.iter_lines():
                if job["cancel"].is_set():
                    job.update(state="cancelled", status="cancelled")
                    return
                if not line.strip():
                    continue
                ev = json.loads(line)
                if ev.get("error"):
                    raise OllamaError(ev["error"])
                job["status"] = ev.get("status") or job["status"]
                if ev.get("total"):
                    job["total"], job["done"] = ev["total"], ev.get("completed") or 0
        job.update(state="done", status="success")
    except Exception as e:  # noqa: BLE001 — the job says what went wrong; nothing else waits for it
        job.update(state="failed", error=str(e)[:400])


def public_pull(job: dict) -> dict:
    total = job.get("total")
    return {"name": job["name"], "state": job["state"], "status": job["status"], "total": total, "done": job.get("done") or 0,
            "progress": round((job.get("done") or 0) / total, 3) if total else None, "error": job.get("error"), "started": job["started"]}


def pulls() -> list[dict]:
    with _lock:
        for k in [k for k, j in _pulls.items() if j["state"] != "pulling" and time.time() - j["started"] > 86400]:
            del _pulls[k]
        return [public_pull(j) for j in _pulls.values()]


def cancel_pull(name: str) -> bool:
    with _lock:
        job = _pulls.get(name)
    if not job or job["state"] != "pulling":
        return False
    job["cancel"].set()
    return True


def copy_name(model: str, ctx: int) -> str:
    base = re.sub(r"[^a-z0-9._-]+", "-", model.lower().replace(":", "-")).strip("-")
    return f"{COPY_PREFIX}{base}-{max(1, ctx // 1024)}k"


def ensure_copy(model: str, ctx: int = 65536) -> str:
    """The copy of `model` served with a context of `ctx` tokens (made when missing). Returns its name."""
    name = copy_name(model, ctx)
    if any(m["name"] in (name, name + ":latest") for m in models()):
        return name
    _post("/api/create", {"model": name, "from": model, "parameters": {"num_ctx": int(ctx)}, "stream": False}, timeout=300)
    return name


def remove(name: str) -> None:
    """Delete a model from Ollama (its files, unless another model still uses them)."""
    try:
        r = httpx.request("DELETE", url() + "/api/delete", json={"model": name}, timeout=60)
    except httpx.HTTPError as e:
        raise OllamaError(f"Ollama could not be reached: {e}") from e
    if r.status_code >= 400:
        raise OllamaError(f"Ollama: {r.text[:300]}")


def unload(name: str | None = None) -> list[str]:
    """Let go of the video memory: unload one model, or every model Ollama has loaded. Returns the names unloaded."""
    gone = []
    for m in loaded():
        if name and m["name"] not in (name, name + ":latest"):
            continue
        try:
            _post("/api/generate", {"model": m["name"], "keep_alive": 0}, timeout=30)
            gone.append(m["name"])
        except OllamaError:
            pass
    return gone


def is_ollama_url(u: str | None) -> bool:
    return bool(u) and ":11434" in str(u)


def model_of_profile(desc: dict) -> str | None:
    """The Ollama model a described profile (runtime.desc) runs on, when it is one."""
    if (desc or {}).get("kind") == "cloud" and is_ollama_url(desc.get("upstream")):
        return (desc.get("profile") or {}).get("model") or desc.get("model")
    return None


# ---------------------------------------------------------------------------------------------- as a Studio model
def add(model: str, ctx: int = 65536, name: str | None = None) -> dict:
    """Make an Ollama model one the Studio can run: the context copy, the "Ollama (on this computer)" provider when
    there is none yet, and the profile. Returns the profile."""
    from . import models as mdl
    if not any(m["name"] in (model, model + ":latest") for m in models()):
        raise OllamaError(f"Ollama has no {model!r} yet: pull it first")
    s = show(model)
    if not s["tools"]:
        raise OllamaError(f"{model} does not call tools, so it cannot work as the analyst (Ollama lists its capabilities "
                          f"as: {', '.join(s['capabilities']) or 'none'})")
    copy = ensure_copy(model, ctx)
    prov = next((p for p in mdl.overview(fresh=True)["providers"] if p.get("preset") == "ollama"), None)
    if prov is None:
        prov = mdl.add_preset("ollama", {}, None, "Ollama")
    p = mdl.add_cloud(copy, provider=prov["id"], name=name or f"{model} · Ollama · {ctx // 1024}k",
                      params={"ctx": ctx}, pricing={"input": 0, "output": 0})
    return mdl.update_profile(p["id"], "cloud", notes=f"{NOTE}{model}")


NOTE = "ollama:"          # a profile's notes say which Ollama model it was made from


def base_of(profile: dict) -> str | None:
    notes = str(profile.get("notes") or "")
    return notes[len(NOTE):].split()[0] if notes.startswith(NOTE) else None


def forget(profile: dict, delete_model: bool = False) -> dict:
    """Take an Ollama model out of the Studio: its profile and the context copy; the model itself too when asked."""
    from . import models as mdl
    served = profile.get("model") or ""
    base = base_of(profile)
    mdl.delete_profile(profile["id"])
    removed = []
    if served.startswith(COPY_PREFIX):
        try:
            remove(served)
            removed.append(served)
        except OllamaError:
            pass
    if delete_model and base:
        remove(base)
        removed.append(base)
    return {"removed": removed}


def cache_dir() -> Path:
    return config.STATE / "ollama"
