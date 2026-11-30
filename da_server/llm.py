"""Side calls to the model that is in use: short, single-purpose requests made by the gateway itself.

The analyst's own conversation goes harness → proxy → model. Besides that, the gateway sometimes needs the model
for a small job of its own: summarise a finished chat for memory, describe an image, answer a typed question in
one token. Those never touch the analyst's conversation.

Where they go depends on the model in use (runtime.desc):

* **a local model** (llama.cpp): straight to the model server on this computer, with thinking switched off and a
  tight output limit. The server has one slot; llama.cpp keeps the idle conversation in its host-memory prompt
  cache and restores it when the analyst's next request arrives, so nothing is recomputed and nothing extra is
  loaded on the GPU.
* **a cloud model**: through the logging proxy, which is the only place that has the provider's key, and which
  books the cost against the provider's budget and today's limit. An OpenAI-compatible provider is asked in that
  format; a Claude model over Anthropic's Messages API is asked through Anthropic's SDK (llm_anthropic.py).
"""
from __future__ import annotations

import base64
import math
import os
import threading
import time
from pathlib import Path

import httpx

from . import config

_lock = threading.Lock()            # one side call at a time: a local model has a single slot, shared with the analyst


class LlmUnavailable(RuntimeError):
    pass


def backend() -> dict:
    """What is serving: {"kind": "local" | "cloud", "url", "style", "model"}."""
    override = os.environ.get("LOCALDA_LLM_UPSTREAM")
    if override:
        return {"kind": "local", "url": override.replace("host.docker.internal", "127.0.0.1").rstrip("/"), "style": "openai-chat", "model": "local-model"}
    from .runtime import runtime
    rt = runtime()
    if rt.state != "running" or not rt.desc:
        raise LlmUnavailable("the model is not loaded: start the runtime in the Studio")
    d = rt.desc
    if d.get("kind") == "cloud":
        return {"kind": "cloud", "url": f"http://127.0.0.1:{config.MODEL_PORT}", "style": d.get("api_style") or "openai-chat",
                "model": d.get("model_name") or (d.get("profile") or {}).get("model") or ""}
    return {"kind": "local", "url": f"http://{d['server'].get('host') or '127.0.0.1'}:{d['server']['port']}", "style": "openai-chat",
            "model": "local-model"}


def base_url() -> str:
    """The model server as seen from the host."""
    return backend()["url"]


def available() -> bool:
    try:
        b = backend()
        if b["kind"] == "cloud":
            return True                     # the proxy answers; whether the provider does is known when it is asked
        return httpx.get(b["url"] + "/health", timeout=3).status_code == 200
    except (LlmUnavailable, httpx.HTTPError):
        return False


def _post(b: dict, body: dict, timeout: float) -> dict:
    url = b["url"] + "/v1/chat/completions"
    with _lock:
        for attempt in range(3):
            try:
                r = httpx.post(url, json=body, timeout=timeout)
            except httpx.HTTPError as e:
                raise LlmUnavailable(f"the model server did not answer ({type(e).__name__})") from None
            if r.status_code == 200:
                return r.json()
            try:
                detail = str((r.json().get("error") or {}).get("message") or r.text)[:300]
            except (ValueError, AttributeError):
                detail = r.text[:300]
            low = detail.lower()
            # providers differ in what they accept: adapt once per complaint, then give up
            if r.status_code == 400 and b["kind"] == "cloud":
                if "max_completion_tokens" in low and "max_tokens" in body:
                    body["max_completion_tokens"] = body.pop("max_tokens")
                    continue
                if "temperature" in low and "temperature" in body:
                    body.pop("temperature")
                    continue
                if "logprobs" in low and "logprobs" in body:
                    body.pop("logprobs", None), body.pop("top_logprobs", None)
                    continue
            if r.status_code == 429 and "budget" in low:
                raise LlmUnavailable("the spending limit for cloud models has been reached (Models → Limits)")
            raise LlmUnavailable(f"the model answered HTTP {r.status_code}: {detail}")
    raise LlmUnavailable("the model did not accept the request")


def complete(system: str, user: str, max_tokens: int = 300, temperature: float = 0.2, timeout: float = 180,
             images: list[Path] | None = None) -> dict:
    """One answer, no thinking where that can be asked for. Returns {"text", "seconds", "prompt_tokens",
    "output_tokens"}. `images` are sent with the user message (the model must be able to see: a local model needs
    its vision projector)."""
    b = backend()
    if b["style"] == "anthropic":
        from . import llm_anthropic
        with _lock:
            try:
                return llm_anthropic.complete(b["url"], b["model"], system, user, max_tokens, timeout, images)
            except RuntimeError as e:
                raise LlmUnavailable(str(e)) from None
    content: list | str = user
    if images:
        content = [{"type": "text", "text": user}]
        for p in images:
            mime = "image/png" if Path(p).suffix.lower() == ".png" else "image/jpeg"
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(Path(p).read_bytes()).decode()}})
    body = {"model": b["model"], "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
    if b["kind"] == "local":
        body.update(max_tokens=int(max_tokens), temperature=temperature, chat_template_kwargs={"enable_thinking": False}, cache_prompt=False)
    else:                                       # a model that reasons spends output tokens on it: leave room
        body.update(max_tokens=int(max_tokens) + 1024, temperature=temperature)
    t0 = time.time()
    j = _post(b, body, timeout)
    choice = (j.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = j.get("usage") or {}
    return {"text": (msg.get("content") or "").strip(), "seconds": round(time.time() - t0, 2), "finish": choice.get("finish_reason"),
            "prompt_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens")}


LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def choose(system: str, user: str, n_options: int, timeout: float = 60) -> dict:
    """Ask for one option letter and read the probability of each from the first token's distribution.
    Returns {"probs": [p_A, p_B, …] (normalised over the options), "mass": share of probability that fell on the
    options at all, "seconds"}. One forward pass, one token, where the model gives token probabilities; where it
    does not (most cloud models), the letter it answers with gets all of the probability."""
    if not 2 <= n_options <= len(LETTERS):
        raise ValueError(f"2 to {len(LETTERS)} options")
    b = backend()
    t0 = time.time()
    probs = [0.0] * n_options
    if b["style"] == "anthropic" or b["kind"] == "cloud":
        r = complete(system + "\nAnswer with the single letter of the option and nothing else.", user, max_tokens=8, timeout=timeout)
        letter = next((ch for ch in r["text"].upper() if ch in LETTERS[:n_options]), "")
        if letter:
            probs[LETTERS.index(letter)] = 1.0
        return {"probs": probs, "mass": 1.0 if letter else 0.0, "seconds": round(time.time() - t0, 3)}
    body = {"model": b["model"], "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 20,
            "chat_template_kwargs": {"enable_thinking": False}, "cache_prompt": True,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    j = _post(b, body, timeout)
    ch = (j.get("choices") or [{}])[0]
    top = ((ch.get("logprobs") or {}).get("content") or [{}])[0].get("top_logprobs") or []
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
