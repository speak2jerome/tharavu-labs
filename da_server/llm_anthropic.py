"""Side calls to a Claude model, through the official Anthropic SDK.

The analyst's own conversation never passes through here: that goes harness → proxy → provider. This is for the
gateway's small jobs (size a request, summarise a finished chat, describe an image, pick one of a few labels) when
the model in use is served over Anthropic's Messages API.

The SDK is pointed at the logging proxy, not at the provider: the proxy replaces the placeholder key with the
real one, books the cost against the provider's budget and today's limit, and refuses when either is used up. This
process never holds the key.
"""
from __future__ import annotations

import base64
import time
from pathlib import Path

PLACEHOLDER_KEY = "proxy-injects-the-key"
# Models whose safety classifiers can decline a request with stop_reason "refusal": asked for with server-side
# fallbacks, so that a declined side call is re-run on the model the API picks instead of failing.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")


class Refused(RuntimeError):
    """The model declined the request (stop_reason "refusal")."""


def _client(base_url: str, timeout: float):
    import anthropic
    return anthropic.Anthropic(base_url=base_url, api_key=PLACEHOLDER_KEY, timeout=timeout, max_retries=1)


def complete(base_url: str, model: str, system: str, user: str, max_tokens: int = 300, timeout: float = 180,
             images: list[Path] | None = None) -> dict:
    """One short answer. Returns {"text", "seconds", "prompt_tokens", "output_tokens", "finish"}.

    Thinking is left to the model (on current models it cannot be switched off) and kept shallow with low effort;
    the output limit leaves room for it, because thinking counts against `max_tokens`."""
    import anthropic
    content: list | str = user
    if images:
        content = []
        for p in images:
            ext = Path(p).suffix.lower()
            media = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(ext, "image/jpeg")
            content.append({"type": "image", "source": {"type": "base64", "media_type": media,
                                                        "data": base64.standard_b64encode(Path(p).read_bytes()).decode("utf-8")}})
        content.append({"type": "text", "text": user})
    client = _client(base_url, timeout)
    kwargs = {"model": model, "max_tokens": max(1024, int(max_tokens) + 1024), "system": system,
              "messages": [{"role": "user", "content": content}]}
    use_fallback = model.startswith(FALLBACK_MODELS)
    t0 = time.time()

    def call(with_effort: bool):
        extra = {"output_config": {"effort": "low"}} if with_effort else {}
        if use_fallback:
            return client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs, **extra)
        return client.messages.create(**kwargs, **extra)

    try:
        try:
            response = call(True)
        except anthropic.BadRequestError:
            use_fallback = False                       # an older model: no effort setting, no fallbacks
            response = call(False)
    except anthropic.NotFoundError as e:
        raise RuntimeError(f"the provider does not know the model '{model}': {e.message}") from None
    except anthropic.AuthenticationError:
        raise RuntimeError("the provider rejected the API key: set it again under Models → Providers") from None
    except anthropic.RateLimitError as e:
        raise RuntimeError(f"the provider's rate limit or this application's spending limit was reached: {e.message}") from None
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"the provider answered HTTP {e.status_code}: {e.message}") from None
    except anthropic.APIConnectionError:
        raise RuntimeError("the provider could not be reached") from None
    if response.stop_reason == "refusal":
        raise Refused("the model declined this request")
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    return {"text": text, "seconds": round(time.time() - t0, 2), "finish": response.stop_reason,
            "prompt_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}
