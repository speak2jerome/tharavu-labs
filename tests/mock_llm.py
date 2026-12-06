"""A scripted stand-in for llama-server, for testing the runtime without a GPU.

It speaks enough of the OpenAI Chat Completions API (streaming, reasoning, tool calls, usage, timings) for a real
harness to run a real turn against it: the harness executes the tool calls this script asks for, in the real
sandbox, and sends the results back. What it "decides" depends only on how many tool results follow the last
user message, so a turn is fully deterministic.

    step 0   thinks, then runs      da status
    step 1   runs                   da sql … --out outputs/plan.csv
    step 2   runs a Python one-liner that saves outputs/mock_chart.png
    step 3   answers in Markdown

A user message containing SLOW makes step 0 run `sleep 120` instead (for testing Stop). A request without tools
(title generation and similar housekeeping) gets a short plain answer.

It also stands in for a hosted provider (tests/test_models*.py): the same script over Anthropic's Messages API
(/v1/messages), the key every request arrived with (app.state.keys), and the model each asked for (app.state.models).
"""
from __future__ import annotations

import json
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

SHELL_NAMES = ("bash", "shell", "run_shell_command", "execute_command", "terminal")
CHART = ("python3 -c \"import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; "
         "plt.bar(['North','South'],[310,395]); plt.title('Headcount plan'); "
         "plt.savefig('/workspace/outputs/mock_chart.png', dpi=80)\" && echo chart saved")
STEPS = [
    ("I should look at what data is available before answering.", "da status"),
    ("The plan is a CSV in the workspace. Query it.",
     'da sql "SELECT region, headcount_plan FROM files.regional_plan ORDER BY 1" --out outputs/plan.csv'),
    ("A small chart will help.", CHART),
]
FINAL = ("The regional plan covers **5 regions**.\n\n| Region | Headcount plan |\n|---|---|\n| South | 395 |\n| West | 380 |\n\n"
         "Files: `outputs/plan.csv`, `outputs/mock_chart.png`.")


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def plan(body: dict) -> dict:
    """What to answer: {"thinking", "tool": (name, args)} or {"text"}."""
    tools = body.get("tools") or []
    if not tools:
        return {"text": "Regional plan summary"}
    names = [(t.get("function") or t).get("name") for t in tools]
    shell = next((n for n in names if n in SHELL_NAMES), names[0])
    msgs = body.get("messages") or []
    # a harness's own reminder sent as a user message (Qwen Code adds one after every tool result) is not a question
    last_user = max((i for i, m in enumerate(msgs) if m.get("role") == "user"
                     and not _text(m.get("content")).lstrip().startswith("<system-reminder>")), default=-1)
    step = sum(1 for m in msgs[last_user + 1:] if m.get("role") == "tool")
    user_text = _text(msgs[last_user].get("content")) if last_user >= 0 else ""
    last_result = next((_text(m.get("content")) for m in reversed(msgs[last_user + 1:]) if m.get("role") == "tool"), "")
    if "SLOW" in user_text and step == 0:
        return {"thinking": "This will take a while.", "tool": (shell, {"command": "sleep 120"})}
    if "LOOP" in user_text:
        # the same command for ever; an obedient model stops when the supervisor says so, a deaf one does not
        if "STOP NOW" in last_result and "DEAF" not in user_text:
            return {"text": "Stopped as instructed. I kept getting the same status; nothing more was done."}
        return {"thinking": "Check the status again.", "tool": (shell, {"command": "da status"})}
    if "HANG" in user_text and step == 0:
        return {"thinking": "Start the long job.", "tool": (shell, {"command": "sleep 300; echo finished"})}
    if "PLAN" in user_text:
        plan_steps = ['da plan set --goal "Summarise the regional plan" "Look at the data | Answer"', "da plan next --note looked"]
        if step < len(plan_steps):
            return {"thinking": "Keep the task list current.", "tool": (shell, {"command": plan_steps[step]})}
        return {"text": "The plan is done."}
    if step < len(STEPS):
        return {"thinking": STEPS[step][0], "tool": (shell, {"command": STEPS[step][1]})}
    return {"text": FINAL}


def from_anthropic(body: dict) -> dict:
    """An Anthropic Messages request in the shape plan() reads: tool results as messages of their own."""
    msgs = []
    for m in body.get("messages") or []:
        c = m.get("content")
        results = [b for b in c if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(c, list) else []
        if results:
            msgs += [{"role": "tool", "content": _text(b.get("content"))} for b in results]
        else:
            msgs.append({"role": m.get("role"), "content": c})
    return {"tools": body.get("tools") or [], "messages": msgs}


def create_app() -> FastAPI:
    app = FastAPI()
    app.state.requests = []
    app.state.keys = []            # the credential each request carried (Authorization: Bearer …, or x-api-key)
    app.state.models = []
    app.state.paths = []
    app.state.headers = []
    app.state.listed_with = []     # the headers each request for the list of models carried (without the credential)
    app.state.list_keys = []       # … and the credential each of them carried

    def note(request: Request, body: dict) -> None:
        auth = request.headers.get("authorization") or ""
        app.state.keys.append(request.headers.get("x-api-key") or (auth[7:] if auth.lower().startswith("bearer ") else auth))
        app.state.models.append(body.get("model"))
        app.state.paths.append(str(request.url.path) + ("?" + request.url.query if request.url.query else ""))
        app.state.headers.append({k.lower(): v for k, v in request.headers.items() if k.lower().startswith("anthropic")})

    def system_text(body: dict) -> str:
        s = body.get("system")
        return s if isinstance(s, str) else "".join(b.get("text", "") for b in s or [] if isinstance(b, dict))

    def signature(body: dict) -> str:
        """What a reasoning block of this conversation is signed with: here, the system prompt alone."""
        import hashlib
        return "sig-" + hashlib.sha256(system_text(body).encode("utf-8")).hexdigest()[:24]

    def notes_refused(body: dict):
        """Anthropic's check on reasoning that comes back (5.5 models): a block signed under another system prompt is
        refused, in its words."""
        if "5-5" not in str(body.get("model")):
            return None
        for i, m in enumerate(body.get("messages") or []):
            for j, b in enumerate(m.get("content") if isinstance(m.get("content"), list) else []):
                if isinstance(b, dict) and b.get("type") == "thinking" and b.get("signature") != signature(body):
                    return JSONResponse({"type": "error", "error": {"type": "invalid_request_error", "message":
                                         f"messages.{i}.content.{j}: Invalid `signature` in `thinking` block. The block is bound to a different conversation. "
                                         'Remove the block, or set `thinking.block_binding.prefix_mismatch_behavior` to "drop_block". That setting requires the '
                                         "`thinking-binding-controls-2026-08-01` value in the `anthropic-beta` header. The `system` prompt differs from the one "
                                         "this block was created with."}, "request_id": "req_mock"}, status_code=400)
        return None

    def refused(body: dict):
        """A provider that will not have the request, the way Anthropic words it: when the user's text says BADREQUEST,
        or when a model that only thinks adaptively is sent a thinking budget."""
        asked = [m for m in body.get("messages") or [] if isinstance(m, dict) and m.get("role") == "user"]
        said = json.dumps(asked[-1].get("content")) if asked else ""          # the newest message only: the chat goes on afterwards
        old_thinking = isinstance(body.get("thinking"), dict) and body["thinking"].get("type") == "enabled" and "5-5" in str(body.get("model"))
        if "BADREQUEST" in said or old_thinking:
            return JSONResponse({"type": "error", "error": {"type": "invalid_request_error", "message":
                                 '"thinking.type.enabled" is not supported for this model. Use "thinking.type.adaptive" and '
                                 '"output_config.effort" to control thinking behavior.'}, "request_id": "req_mock"}, status_code=400)
        return None

    @app.get("/v1/models/{model_id}")
    def one_model(model_id: str):
        """Anthropic's Models API for one model: what it can do. The 5.5 generation thinks adaptively only."""
        adaptive_only = "5-5" in model_id
        return {"id": model_id, "display_name": model_id, "max_input_tokens": 1000000, "max_tokens": 128000,
                "capabilities": {"image_input": {"supported": True},
                                 "thinking": {"supported": True, "types": {"enabled": {"supported": not adaptive_only}, "adaptive": {"supported": True}}}}}

    @app.post("/v1/messages")
    async def messages(request: Request):
        """Anthropic's Messages API: the same script, in its events."""
        body = await request.json()
        app.state.requests.append(body)
        note(request, body)
        no = refused(body) or notes_refused(body)
        if no is not None:
            return no
        p = plan(from_anthropic(body))
        said = _text(body["messages"][-1].get("content")) if body.get("messages") else ""
        refuse = "REFUSE" in said
        mid, model = "msg_" + uuid.uuid4().hex[:16], body.get("model", "mock")
        in_tokens = sum(len(json.dumps(m)) for m in body.get("messages") or []) // 4
        out_chars = len(p.get("text", "")) + len(json.dumps(p["tool"][1]) if "tool" in p else "")
        out_tokens = max(1, out_chars // 4)
        usage = {"input_tokens": max(1, in_tokens // 10), "cache_read_input_tokens": in_tokens - in_tokens // 10,
                 "cache_creation_input_tokens": 0, "output_tokens": out_tokens}
        stop = "refusal" if refuse else ("tool_use" if "tool" in p else "end_turn")
        blocks = []
        if "5-5" in str(model) and not refuse:        # the 5.5 generation always thinks; the text is withheld, the signature is not
            blocks.append({"type": "thinking", "thinking": "", "signature": signature(body)})
        if refuse:
            pass
        elif "tool" in p:
            blocks.append({"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:14], "name": p["tool"][0], "input": p["tool"][1]})
        else:
            blocks.append({"type": "text", "text": p["text"]})
        if not body.get("stream"):
            return JSONResponse({"id": mid, "type": "message", "role": "assistant", "model": model, "content": blocks,
                                 "stop_reason": stop, "stop_sequence": None, "usage": usage})

        def ev(name: str, data: dict) -> str:
            return f"event: {name}\ndata: " + json.dumps({"type": name, **data}) + "\n\n"

        def gen():
            yield ev("message_start", {"message": {"id": mid, "type": "message", "role": "assistant", "model": model, "content": [],
                                                   "stop_reason": None, "stop_sequence": None, "usage": {**usage, "output_tokens": 1}}})
            for i, b in enumerate(blocks):
                if b["type"] == "thinking":
                    yield ev("content_block_start", {"index": i, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
                    yield ev("content_block_delta", {"index": i, "delta": {"type": "signature_delta", "signature": b["signature"]}})
                elif b["type"] == "text":
                    yield ev("content_block_start", {"index": i, "content_block": {"type": "text", "text": ""}})
                    for part in [b["text"][k:k + 14] for k in range(0, len(b["text"]), 14)]:
                        time.sleep(0.02)
                        yield ev("content_block_delta", {"index": i, "delta": {"type": "text_delta", "text": part}})
                else:
                    yield ev("content_block_start", {"index": i, "content_block": {"type": "tool_use", "id": b["id"], "name": b["name"], "input": {}}})
                    js = json.dumps(b["input"])
                    for part in [js[k:k + 18] for k in range(0, len(js), 18)]:
                        time.sleep(0.02)
                        yield ev("content_block_delta", {"index": i, "delta": {"type": "input_json_delta", "partial_json": part}})
                yield ev("content_block_stop", {"index": i})
            yield ev("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": out_tokens}})
            yield ev("message_stop", {})

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/props")
    def props():
        return {"model_path": "mock.gguf"}

    @app.get("/v1/models")
    def models(request: Request):
        app.state.listed_with.append({k.lower(): v for k, v in request.headers.items() if k.lower() not in ("authorization", "x-api-key")})
        auth = request.headers.get("authorization") or ""
        app.state.list_keys.append(request.headers.get("x-api-key") or (auth[7:] if auth.lower().startswith("bearer ") else auth))
        return {"object": "list", "data": [{"id": "local-model", "object": "model"}, {"id": "mock-large", "object": "model"},
                                           {"id": "mock-small", "object": "model"}]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        body = await request.json()
        app.state.requests.append(body)
        note(request, body)
        no = refused(body)
        if no is not None:
            return no
        p = plan(body)
        cid, model = "chatcmpl-" + uuid.uuid4().hex[:12], body.get("model", "local-model")
        prompt_tokens = sum(len(json.dumps(m)) for m in body.get("messages") or []) // 4
        call_id = "call_" + uuid.uuid4().hex[:10]
        out_chars = len(p.get("text", "")) + len(p.get("thinking", "")) + len(json.dumps(p["tool"][1]) if "tool" in p else "")
        usage = {"prompt_tokens": prompt_tokens, "completion_tokens": max(1, out_chars // 4),
                 "total_tokens": prompt_tokens + max(1, out_chars // 4),
                 "prompt_tokens_details": {"cached_tokens": int(prompt_tokens * 0.9)}}
        timings = {"predicted_per_second": 64.2, "prompt_per_second": 2100.0, "predicted_n": usage["completion_tokens"],
                   "prompt_n": prompt_tokens}
        if not body.get("stream"):
            message = {"role": "assistant", "content": p.get("text")}
            if "thinking" in p:
                message["reasoning_content"] = p["thinking"]
            if "tool" in p:
                message["tool_calls"] = [{"id": call_id, "type": "function",
                                          "function": {"name": p["tool"][0], "arguments": json.dumps(p["tool"][1])}}]
            return JSONResponse({"id": cid, "object": "chat.completion", "model": model, "usage": usage, "timings": timings,
                                 "choices": [{"index": 0, "message": message,
                                              "finish_reason": "tool_calls" if "tool" in p else "stop"}]})

        def chunk(delta: dict, finish=None) -> str:
            return "data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "model": model,
                                          "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"

        def pieces(s: str, n: int = 14):
            return [s[i:i + n] for i in range(0, len(s), n)]

        def gen():
            yield chunk({"role": "assistant"})
            for part in pieces(p.get("thinking", "")):
                time.sleep(0.02)
                yield chunk({"reasoning_content": part})
            for part in pieces(p.get("text", "")):
                time.sleep(0.02)
                yield chunk({"content": part})
            if "tool" in p:
                name, args = p["tool"]
                yield chunk({"tool_calls": [{"index": 0, "id": call_id, "type": "function",
                                             "function": {"name": name, "arguments": ""}}]})
                for part in pieces(json.dumps(args), 18):
                    time.sleep(0.02)
                    yield chunk({"tool_calls": [{"index": 0, "function": {"arguments": part}}]})
            yield chunk({}, "tool_calls" if "tool" in p else "stop")
            yield "data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "model": model, "choices": [],
                                         "usage": usage, "timings": timings}) + "\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    return app
