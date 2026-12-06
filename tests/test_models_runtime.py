"""The analyst on a cloud model, end to end (R-012): the real sandbox, the real harness, LLMDyno's real proxy, and a
stand-in for the provider (tests/mock_llm.py) that records the key every request arrived with.

What this proves:
  * the provider's key reaches the provider, and is nowhere else: not in the sandbox, not in a harness file, not in
    an event, not in a log;
  * every response is priced, the cost lands in the events, the chat and today's ledger;
  * the limits hold: per turn (the analyst is told to wrap up), per day (the next turn does not start);
  * a chat can run on a model of its own, and the next chat on another, without restarting anything by hand;
  * the same over Anthropic's Messages API;
  * the gateway's own side calls go through the proxy too.

LLMDyno runs on a data folder of the tests' own: the real providers, keys and models are not touched.
"""
from __future__ import annotations

import json
import os
import threading
import time

import pytest

import httpx  # noqa: E402
import uvicorn  # noqa: E402

import mock_llm  # noqa: E402
from conftest import bind_host  # noqa: E402
from da_server import config, llm, llmdyno_bridge, models, redact, sandbox  # noqa: E402
from da_server import runtime as runtime_mod  # noqa: E402
from da_server.agent_api import create_app  # noqa: E402
from da_server.runtime import Runtime  # noqa: E402
from da_server.sessions import store  # noqa: E402

pytestmark = pytest.mark.sandbox
HARNESS = os.environ.get("THARAVU_TEST_HARNESS", "pi")
KEY = "sk-test-tharavu-runtime-7c1e90ab44d2"
PORT = 18182


def serve(app, port, path="/health"):
    server = uvicorn.Server(uvicorn.Config(app, host=bind_host(), port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(60):
        try:
            httpx.get(f"http://127.0.0.1:{port}{path}", timeout=1)
            return server
        except httpx.HTTPError:
            time.sleep(0.2)
    return server


@pytest.fixture(scope="module")
def cloud(tmp_path_factory):
    if not sandbox.docker_version():
        pytest.skip("Docker is not running")
    ok_, why = models.available()
    if not ok_:
        pytest.skip(why)
    assert sandbox.PREFIX == "tharavu-test" and config.MODEL_PORT == 18792
    scripted = os.environ.pop("THARAVU_LLM_UPSTREAM", None)       # other modules script the local model; here the proxy talks to a "provider"
    old_data, old_rt, old_settings = config.LLMDYNO_DATA, runtime_mod._runtime, config.settings()
    config.LLMDYNO_DATA = tmp_path_factory.mktemp("llmdyno")
    llmdyno_bridge._paths = None
    models._overview = (0.0, None)

    provider = mock_llm.create_app()
    servers = [serve(provider, PORT)]
    try:
        httpx.get(f"http://127.0.0.1:{config.AGENT_PORT}/agent/health", timeout=1)
    except httpx.HTTPError:
        servers.append(serve(create_app(), config.AGENT_PORT, "/agent/health"))

    prov = models.add_provider("custom", KEY, "Mock cloud", f"http://127.0.0.1:{PORT}/v1", "openai-chat", 5.0)
    large = models.add_cloud("mock-large", provider=prov["id"], name="Mock Large", pricing={"input": 3.0, "output": 15.0, "cached": 0.3},
                             params={"ctx": 200000, "max_output_tokens": 8000})
    small = models.add_cloud("mock-small", provider=prov["id"], name="Mock Small", pricing={"input": 0.25, "output": 1.25},
                             params={"ctx": 64000, "max_output_tokens": 4000})
    claude_prov = models.add_provider("custom", KEY, "Mock Anthropic", f"http://127.0.0.1:{PORT}", "anthropic", 5.0)
    claude = models.add_cloud("claude-mock", provider=claude_prov["id"], name="Mock Claude", pricing={"input": 5.0, "output": 25.0, "cached": 0.5},
                              params={"ctx": 200000, "max_output_tokens": 8000})
    signing = models.add_cloud("claude-opus-5-5", provider=claude_prov["id"], name="Mock Opus 5.5", pricing={"input": 4.0, "output": 20.0, "cached": 0.2},
                               params={"ctx": 200000, "max_output_tokens": 8000})
    config.save_settings({"profile": "Mock Large", "harness": HARNESS, "turn_max_cost_usd": 0, "daily_max_cost_usd": 50.0, "turn_max_tokens": 0,
                          "size_requests": False})
    rt = Runtime()
    runtime_mod._runtime = rt                                      # side calls (llm.py) ask the application's runtime
    rt.start_async()
    t0 = time.time()
    while rt.state == "starting" and time.time() - t0 < 900:
        time.sleep(0.5)
    if rt.state != "running":
        detail = rt.detail
        runtime_mod._runtime = old_rt
        pytest.fail(f"runtime did not start: {rt.state}: {detail}")
    yield {"rt": rt, "provider": provider, "prov": prov, "large": large, "small": small, "claude": claude, "signing": signing}
    rt.stop()
    sandbox.sh(["docker", "network", "rm", sandbox.NET])
    for s in servers:
        s.should_exit = True
    runtime_mod._runtime = old_rt
    config.LLMDYNO_DATA = old_data
    llmdyno_bridge._paths = None
    models._overview = (0.0, None)
    config.save_settings({k: old_settings.get(k) for k in ("profile", "harness", "turn_max_cost_usd", "daily_max_cost_usd", "turn_max_tokens",
                                                           "size_requests")})
    if scripted is not None:
        os.environ["THARAVU_LLM_UPSTREAM"] = scripted


def run_turn(rt, sid, text, timeout=240):
    number = rt.send(sid, text)
    t0 = time.time()
    while time.time() - t0 < timeout:
        evs = store().events(sid)
        if any(e["type"] == "turn_end" and e["turn"] == number for e in evs):
            first = next(i for i, e in enumerate(evs) if e["type"] == "turn_start" and e["turn"] == number)
            return evs[first:], number                      # blocks and messages carry no turn number: take the stretch
        time.sleep(0.3)
    raise AssertionError(f"turn did not finish in {timeout}s; events so far: {[e['type'] for e in store().events(sid)][-20:]}")


def end_of(evs):
    return next(e for e in evs if e["type"] == "turn_end")


def test_status_says_a_cloud_model_is_in_use(cloud):
    s = cloud["rt"].status()
    assert s["ready"] and s["model"]["kind"] == "cloud" and s["model"]["profile"] == "Mock Large" and s["model"]["provider"] == "Mock cloud"
    assert s["model"]["ctx"] == 200000
    llama = next(x for x in s["services"] if x["id"] == "llama")
    assert llama["label"] == "Model" and llama["state"] == "up" and "cloud" in llama["detail"]
    assert cloud["rt"].llama is None, "no local model is loaded for a cloud model"


def test_a_turn_on_a_cloud_model_is_priced_and_the_key_stays_in_the_proxy(cloud):
    rt, provider = cloud["rt"], cloud["provider"]
    before = models.spent_today()
    sid = store().create("Cloud turn")["id"]
    evs, n = run_turn(rt, sid, "Summarise the regional plan and chart it")
    end = end_of(evs)
    assert end["status"] == "done", end
    assert end["stats"]["requests"] >= 4 and end["stats"]["tool_calls"] == 3, end["stats"]
    assert end["stats"]["context_limit"] == 200000

    # the provider was called with the real key, for the model the profile names
    assert provider.state.keys and set(provider.state.keys) == {KEY}, set(provider.state.keys)
    assert set(provider.state.models) == {"mock-large"}

    # … and every response was priced
    cost = end["stats"]["cost_usd"]
    assert cost > 0
    priced = [e for e in evs if e["type"] == "message_end" and e.get("cost_usd")]
    assert priced and abs(sum(e["cost_usd"] for e in priced) - cost) < 1e-4
    assert abs(store().get(sid)["cost_usd"] - cost) < 1e-6
    assert models.spent_today() - before == pytest.approx(cost, abs=1e-4), "today's ledger is what the proxy booked"
    m = next(e for e in evs if e["type"] == "model")
    assert m["name"] == "Mock Large" and m["kind"] == "cloud" and m["provider"] == "Mock cloud"

    # the key is in the proxy's environment and nowhere else
    def env_of(name):
        r = sandbox.sh(["docker", "inspect", "-f", "{{json .Config.Env}}", name])
        return r.stdout
    assert KEY in env_of(sandbox.LLM_PROXY)
    assert KEY not in env_of(sandbox.AGENT) and KEY not in env_of(sandbox.EDGE)
    args = sandbox.sh(["docker", "inspect", "-f", "{{json .Args}} {{json .Config.Cmd}}", sandbox.LLM_PROXY]).stdout
    assert KEY not in args, "the key never travels on a command line"
    assert KEY not in json.dumps(store().events(sid))
    leaks = []
    for folder in (config.SANDBOX_HOME / sid, rt.proxy_logs, config.STATE / "sessions", config.WORKSPACE):
        for f in folder.rglob("*"):
            if f.is_file() and f.stat().st_size < 20_000_000 and KEY.encode() in f.read_bytes():
                leaks.append(str(f))
    assert not leaks, leaks
    # the harness in the sandbox holds only the placeholder
    home = "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in (config.SANDBOX_HOME / sid).rglob("*.json") if f.is_file())
    assert "proxy-injects-the-key" in home or "sk-" not in home


def test_the_gateways_own_side_calls_go_through_the_proxy(cloud):
    provider = cloud["provider"]
    b = llm.backend()
    assert b == {"kind": "cloud", "url": f"http://127.0.0.1:{config.MODEL_PORT}", "style": "openai-chat", "model": "mock-large"}
    before, spent = len(provider.state.requests), models.spent_today()
    r = llm.complete("You write short titles.", "Regional plan by headcount", max_tokens=30)
    assert r["text"] == "Regional plan summary"
    assert len(provider.state.requests) == before + 1 and provider.state.keys[-1] == KEY
    assert "chat_template_kwargs" not in provider.state.requests[-1], "llama.cpp's own switches are not sent to a provider"
    for _ in range(30):                                # the proxy books a response just after it has passed it on
        if models.spent_today() > spent:
            break
        time.sleep(0.1)
    assert models.spent_today() > spent, "a side call is paid for too, and counted"
    c = llm.choose("Pick one.", "A) small  B) large", 2)
    assert len(c["probs"]) == 2 and c["seconds"] >= 0


def test_another_chat_runs_on_another_model_and_the_first_goes_back(cloud):
    rt, provider = cloud["rt"], cloud["provider"]
    other = store().create("On the small model", model=cloud["small"]["id"])["id"]
    n0 = len(provider.state.models)
    evs, _ = run_turn(rt, other, "Summarise the regional plan and chart it")
    assert end_of(evs)["status"] == "done", end_of(evs)
    assert set(provider.state.models[n0:]) == {"mock-small"}
    m = next(e for e in evs if e["type"] == "model")
    assert m["name"] == "Mock Small"
    assert end_of(evs)["stats"]["context_limit"] == 64000
    assert any(e["type"] == "notice" and "Mock Small" in e["text"] and "sent to that provider" not in e["text"] for e in evs), \
        "a server on this computer is not called a provider the data is sent to"
    small_cost = end_of(evs)["stats"]["cost_usd"]

    first = store().create("Back on the default")["id"]
    n1 = len(provider.state.models)
    evs, _ = run_turn(rt, first, "Summarise the regional plan and chart it")
    assert end_of(evs)["status"] == "done"
    assert set(provider.state.models[n1:]) == {"mock-large"}
    assert end_of(evs)["stats"]["cost_usd"] > small_cost * 3, "the dearer model costs more for the same work"
    assert rt.status()["model"]["profile"] == "Mock Large"


def test_a_turn_over_anthropics_messages_api(cloud):
    rt, provider = cloud["rt"], cloud["provider"]
    sid = store().create("On Claude", model=cloud["claude"]["id"])["id"]
    n0 = len(provider.state.paths)
    evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it")
    end = end_of(evs)
    assert end["status"] == "done", end
    assert end["stats"]["tool_calls"] == 3 and end["stats"]["cost_usd"] > 0, end["stats"]
    assert all(p.startswith("/v1/messages") for p in provider.state.paths[n0:]), set(provider.state.paths[n0:])
    assert set(provider.state.keys[n0:]) == {KEY} and set(provider.state.models[n0:]) == {"claude-mock"}
    text = "".join(e["text"] for e in evs if e["type"] == "block_delta")
    assert "5 regions" in text
    assert (config.WORKSPACE / "outputs" / "plan.csv").exists()

    # the gateway's own calls to a Claude model go through Anthropic's SDK, to the proxy
    assert llm.backend()["style"] == "anthropic"
    r = llm.complete("You write short titles.", "Regional plan by headcount", max_tokens=30)
    assert r["text"] == "Regional plan summary" and provider.state.keys[-1] == KEY
    assert provider.state.paths[-1].startswith("/v1/messages")


def test_a_turn_the_provider_refuses_ends_as_an_error_that_says_why(cloud):
    """The first real run on Claude Haiku 5.5: the provider answered 400 to every request, and the turn ended "done"
    with nothing in it. A turn in which no request was answered is an error, in the provider's own words."""
    rt = cloud["rt"]
    sid = store().create("Refused", model=cloud["claude"]["id"])["id"]
    evs, _ = run_turn(rt, sid, "BADREQUEST: summarise the regional plan", timeout=300)
    end = end_of(evs)
    assert end["status"] == "error", end
    assert end["error"].startswith("Mock Anthropic refused the request for Mock Claude: ") and "thinking.type.enabled" in end["error"], end["error"]
    assert KEY not in json.dumps(evs) and end["stats"]["tool_calls"] == 0
    # the same chat works when the provider takes the request
    evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it")
    assert end_of(evs)["status"] == "done", end_of(evs)


def system_of(body: dict) -> str:
    s = body.get("system")
    return s if isinstance(s, str) else "".join(b.get("text", "") for b in s or [] if isinstance(b, dict))


def test_a_chat_on_a_model_that_signs_its_reasoning_survives_a_change_of_its_instructions(cloud):
    """UC-18 on Claude Opus 5.5: a definition was edited between two messages, and the third was refused: "Invalid
    `signature` in `thinking` block … The `system` prompt differs from the one this block was created with." The
    stand-in provider signs its reasoning with the system prompt and checks it on the way back, as Anthropic does."""
    rt, provider = cloud["rt"], cloud["provider"]
    notes = config.WORKSPACE / "notes" / "README.md"
    notes.parent.mkdir(parents=True, exist_ok=True)
    before = notes.read_text(encoding="utf-8") if notes.exists() else None
    sid = store().create("Signed reasoning", model=cloud["signing"]["id"])["id"]
    try:
        evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it")
        assert end_of(evs)["status"] == "done", end_of(evs)
        first = system_of(next(r for r in reversed(provider.state.requests) if r.get("model") == "claude-opus-5-5"))
        assert any(b.get("type") == "thinking" for r in provider.state.requests if r.get("model") == "claude-opus-5-5"
                   for m in r.get("messages") or [] if isinstance(m.get("content"), list) for b in m["content"]), "its reasoning was sent back to it"

        # the standing instructions change (the user's notes are part of them)
        notes.write_text((before or "") + "\n\nThe fiscal year starts in April: quarter one is April to June.\n", encoding="utf-8")
        n0 = len(provider.state.requests)
        evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it again")
        end = end_of(evs)
        assert end["status"] == "done", end
        mine = [r for r in provider.state.requests[n0:] if r.get("model") == "claude-opus-5-5" and r.get("tools")]
        assert mine and all(system_of(r) == first for r in mine), "the system prompt is the one its reasoning was signed under"
        asked = json.dumps(mine[0]["messages"][-1])
        assert "standing instructions (AGENTS.md) have changed" in asked and "The fiscal year starts in April" in asked, "what changed came with the message"
        assert any(e["type"] == "notice" and "standing instructions have changed" in e["text"] for e in evs)
        assert not any(e["type"] == "notice" and "sent again" in e["text"] for e in evs), "nothing was refused: nothing had to be recovered"
        n1 = len(provider.state.requests)
        evs, _ = run_turn(rt, sid, "And once more")
        assert end_of(evs)["status"] == "done" and "have changed" not in json.dumps([r["messages"][-1] for r in provider.state.requests[n1:] if r.get("tools")][0]), \
            "a change is told once"

        # a chat from before this rule (or a history the harness rewrote): the provider refuses the old notes. Since
        # LLMDyno 0.7 its proxy removes them and sends the request again by itself, so the turn goes on and the Studio's
        # own recovery (thinking.forget, "sent again") is not needed.
        for f in (config.SANDBOX_HOME / sid / ".turn").glob("standing_*.md"):
            f.unlink()
        notes.write_text((before or "") + "\n\nThe fiscal year starts in January after all.\n", encoding="utf-8")
        n2 = len(provider.state.requests)
        evs, _ = run_turn(rt, sid, "Summarise it one last time", timeout=300)
        end = end_of(evs)
        assert end["status"] == "done", end
        after = [r for r in provider.state.requests[n2:] if r.get("model") == "claude-opus-5-5" and r.get("tools")]
        assert system_of(after[-1]) != first and "January after all" in system_of(after[-1])

        def sigs(r: dict) -> set:
            return {b.get("signature") for m in r["messages"] if isinstance(m.get("content"), list) for b in m["content"] if b.get("type") == "thinking"}
        old_sigs = set().union(*(sigs(r) for r in mine))
        assert old_sigs and any(sigs(r) & old_sigs for r in after), "the old notes went out once and were refused"
        assert not (sigs(after[-1]) & old_sigs), "LLMDyno's proxy did not send them again"
        assert not any(e["type"] == "notice" and "sent again" in e["text"] for e in evs), "repaired before the Studio saw a refusal"
        assert sum(1 for m in after[-1]["messages"] if m.get("role") == "user" and "one last time" in json.dumps(m)) == 1, "the message is in the history once"
    finally:
        if before is None:
            notes.unlink(missing_ok=True)
        else:
            notes.write_text(before, encoding="utf-8")


def test_a_model_that_does_not_sign_gets_fresh_instructions_as_before(cloud):
    rt, provider = cloud["rt"], cloud["provider"]
    notes = config.WORKSPACE / "notes" / "README.md"
    notes.parent.mkdir(parents=True, exist_ok=True)
    before = notes.read_text(encoding="utf-8") if notes.exists() else None
    sid = store().create("Plain model", model=cloud["claude"]["id"])["id"]
    try:
        evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it")
        assert end_of(evs)["status"] == "done"
        notes.write_text((before or "") + "\n\nAmounts are in rupees.\n", encoding="utf-8")
        n0 = len(provider.state.requests)
        evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it again")
        assert end_of(evs)["status"] == "done"
        mine = [r for r in provider.state.requests[n0:] if r.get("model") == "claude-mock" and r.get("tools")]
        assert mine and "Amounts are in rupees." in system_of(mine[0]) and "have changed" not in json.dumps(mine[0]["messages"][-1])
        assert not (config.SANDBOX_HOME / sid / ".turn" / "standing_first.md").exists()
    finally:
        if before is None:
            notes.unlink(missing_ok=True)
        else:
            notes.write_text(before, encoding="utf-8")


def test_a_changed_key_is_used_from_the_next_message(cloud):
    rt, provider = cloud["rt"], cloud["provider"]
    new = "sk-test-tharavu-rotated-0a1b2c3d4e5f"
    models.set_key(cloud["prov"]["id"], new)
    sid = store().create("After the key changed")["id"]
    n0 = len(provider.state.keys)
    evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it")
    assert end_of(evs)["status"] == "done"
    assert set(provider.state.keys[n0:]) == {new}
    assert new not in json.dumps(store().events(sid)) and new not in redact.scrub_text(f"key={new}")
    models.set_key(cloud["prov"]["id"], KEY)


def test_the_cost_limit_of_one_request_winds_the_turn_down(cloud):
    rt = cloud["rt"]
    config.save_settings({"turn_max_cost_usd": 0.0005})
    try:
        sid = store().create("A costly loop")["id"]
        evs, _ = run_turn(rt, sid, "LOOP: keep checking the status")
        end = end_of(evs)
        assert end["status"] in ("done", "stopped"), end
        assert any(e["type"] == "notice" and "cost limit" in e["text"] for e in evs) or "cost limit" in (end.get("error") or ""), \
            [e["text"] for e in evs if e["type"] == "notice"]
        assert end["stats"]["tool_calls"] < 12, "it did not go on for long"
    finally:
        config.save_settings({"turn_max_cost_usd": 0})


def test_the_reason_is_shown_even_when_the_turn_ends_within_the_second(cloud, monkeypatch):
    """CI on Linux, 2026-12-01: the limit was reached, the analyst was told and wrapped up at once, and the turn was
    over before the once-a-second look at what the brakes had to say. The user saw a turn stop and not why."""
    rt = cloud["rt"]
    monkeypatch.setattr(rt, "_watch", lambda turn: None)          # as on a machine where the turn ends between two looks
    config.save_settings({"turn_max_cost_usd": 0.0005})
    try:
        sid = store().create("A costly loop, over quickly")["id"]
        evs, _ = run_turn(rt, sid, "LOOP: keep checking the status")
        end = end_of(evs)
        assert end["status"] == "done", end
        said = [e["text"] for e in evs if e["type"] == "notice"]
        assert any("cost limit" in t and "wrap up" in t for t in said), said
        assert [e["type"] for e in evs].index("notice") < [e["type"] for e in evs].index("turn_end")
    finally:
        config.save_settings({"turn_max_cost_usd": 0})


def test_the_days_limit_stops_the_next_turn_before_it_starts(cloud):
    rt, provider = cloud["rt"], cloud["provider"]
    spent = models.spent_today()
    assert spent > 0
    config.save_settings({"daily_max_cost_usd": round(spent / 2, 6)})
    try:
        sid = store().create("Over the day's limit")["id"]
        n0 = len(provider.state.requests)
        evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it")
        end = end_of(evs)
        assert end["status"] == "error" and end["error"].startswith("Today's limit on spend for cloud models"), end
        assert "RuntimeNotReady" not in end["error"], "the reason, not the name of a Python class"
        assert len(provider.state.requests) == n0, "the provider was not called"
        assert end["stats"]["cost_usd"] == 0
    finally:
        config.save_settings({"daily_max_cost_usd": 50.0})
    # with the limit raised the same chat works
    evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it")
    assert end_of(evs)["status"] == "done", end_of(evs)


def test_the_proxy_refuses_what_the_ledger_cannot_cover(cloud):
    """The limit is reached while a turn runs: the proxy, which holds the ledger, refuses the next request."""
    rt, provider = cloud["rt"], cloud["provider"]
    spent = models.spent_today()
    config.save_settings({"daily_max_cost_usd": round(spent + 0.0002, 6)})     # room for about one response
    try:
        sid = store().create("Runs out mid-turn")["id"]
        evs, _ = run_turn(rt, sid, "Summarise the regional plan and chart it", timeout=300)
        end = end_of(evs)
        said = " ".join(e["text"] for e in evs if e["type"] == "notice") + " " + (end.get("error") or "")
        assert "spending limit" in said.lower() or "limit" in said.lower(), (end, said)
        assert end["stats"]["requests"] < 4, "the work did not go on past the limit"
        assert models.spent_today() < spent + 0.01
    finally:
        config.save_settings({"daily_max_cost_usd": 50.0})
