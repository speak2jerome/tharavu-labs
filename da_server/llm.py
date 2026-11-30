"""Side calls to the model that is already loaded: short, single-purpose requests made by the gateway itself.

The analyst's own conversation goes harness → proxy → model server. Besides that, the gateway sometimes needs the
model for a small job of its own: summarise a finished chat for memory, describe an image, answer a typed
question in one token. Those go straight to the model server from the host, with thinking switched off and a
tight output limit, and they never touch the analyst's conversation.

Cost: the model server has one slot. A side call takes it for a moment; llama.cpp keeps the idle conversation in
its host-memory prompt cache (`--cache-ram`, on by default) and restores it when the analyst's next request
arrives, so the analyst's context is not recomputed. Nothing extra is loaded on the GPU.
"""
from __future__ import annotations

import base64
import math
import os
import threading
import time
from pathlib import Path

import httpx

_lock = threading.Lock()            # one side call at a time: they share the single slot with the analyst


class LlmUnavailable(RuntimeError):
    pass


def base_url() -> str:
    """The model server as seen from the host."""
    override = os.environ.get("LOCALDA_LLM_UPSTREAM")
    if override:
        return override.replace("host.docker.internal", "127.0.0.1").rstrip("/")
    from .runtime import runtime
    rt = runtime()
    if rt.state != "running" or not rt.desc:
        raise LlmUnavailable("the model is not loaded: start the runtime in the Studio")
    return f"http://127.0.0.1:{rt.desc['server']['port']}"


def available() -> bool:
    try:
        return httpx.get(base_url() + "/health", timeout=3).status_code == 200
    except (LlmUnavailable, httpx.HTTPError):
        return False


def _post(body: dict, timeout: float) -> dict:
    url = base_url() + "/v1/chat/completions"
    with _lock:
        try:
            r = httpx.post(url, json=body, timeout=timeout)
        except httpx.HTTPError as e:
            raise LlmUnavailable(f"the model server did not answer ({type(e).__name__})") from None
    if r.status_code != 200:
        detail = ""
        try:
            detail = str((r.json().get("error") or {}).get("message") or r.text)[:300]
        except ValueError:
            detail = r.text[:300]
        raise LlmUnavailable(f"the model server answered HTTP {r.status_code}: {detail}")
    return r.json()


def complete(system: str, user: str, max_tokens: int = 300, temperature: float = 0.2, timeout: float = 180,
             images: list[Path] | None = None) -> dict:
    """One answer, no thinking. Returns {"text", "seconds", "prompt_tokens", "output_tokens"}.
    `images` are sent with the user message (the server must have been started with its vision projector)."""
    content: list | str = user
    if images:
        content = [{"type": "text", "text": user}]
        for p in images:
            mime = "image/png" if Path(p).suffix.lower() == ".png" else "image/jpeg"
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(Path(p).read_bytes()).decode()}})
    body = {"model": "local-model", "max_tokens": int(max_tokens), "temperature": temperature,
            "chat_template_kwargs": {"enable_thinking": False}, "cache_prompt": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
    t0 = time.time()
    j = _post(body, timeout)
    choice = (j.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = j.get("usage") or {}
    return {"text": (msg.get("content") or "").strip(), "seconds": round(time.time() - t0, 2), "finish": choice.get("finish_reason"),
            "prompt_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens")}


LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def choose(system: str, user: str, n_options: int, timeout: float = 60) -> dict:
    """Ask for one option letter and read the probability of each from the first token's distribution.
    Returns {"probs": [p_A, p_B, …] (normalised over the options), "mass": share of probability that fell on the
    options at all, "seconds"}. One forward pass, one token."""
    if not 2 <= n_options <= len(LETTERS):
        raise ValueError(f"2 to {len(LETTERS)} options")
    body = {"model": "local-model", "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 20,
            "chat_template_kwargs": {"enable_thinking": False}, "cache_prompt": True,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    t0 = time.time()
    j = _post(body, timeout)
    ch = (j.get("choices") or [{}])[0]
    top = ((ch.get("logprobs") or {}).get("content") or [{}])[0].get("top_logprobs") or []
    probs = [0.0] * n_options
    for t in top:
        tok = str(t.get("token") or "").strip().upper()
        if len(tok) == 1 and tok in LETTERS[:n_options]:
            probs[LETTERS.index(tok)] += math.exp(float(t.get("logprob", -99)))
    mass = sum(probs)
    if mass <= 0:                                    # no logprobs came back: fall back to the letter it wrote
        letter = ((ch.get("message") or {}).get("content") or "").strip().upper()[:1]
        if letter in LETTERS[:n_options]:
            probs[LETTERS.index(letter)] = 1.0
            mass = 1.0
    return {"probs": [p / mass for p in probs] if mass > 0 else probs, "mass": round(mass, 4), "seconds": round(time.time() - t0, 3)}
