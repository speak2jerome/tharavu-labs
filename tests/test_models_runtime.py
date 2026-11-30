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
from da_server import config, llm, llmdyno_bridge, models, redact, sandbox  # noqa: E402
from da_server import runtime as runtime_mod  # noqa: E402
from da_server.agent_api import create_app  # noqa: E402
from da_server.runtime import Runtime  # noqa: E402
from da_server.sessions import store  # noqa: E402

pytestmark = pytest.mark.sandbox
HARNESS = os.environ.get("LOCALDA_TEST_HARNESS", "pi")
KEY = "sk-test-tharavu-runtime-7c1e90ab44d2"
PORT = 18182


def serve(app, port, path="/health"):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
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
    assert sandbox.PREFIX == "localda-test" and config.MODEL_PORT == 18792
    scripted = os.environ.pop("LOCALDA_LLM_UPSTREAM", None)       # other modules script the local model; here the proxy talks to a "provider"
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
    yield {"rt": rt, "provider": provider, "prov": prov, "large": large, "small": small, "claude": claude}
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
        os.environ["LOCALDA_LLM_UPSTREAM"] = scripted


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
