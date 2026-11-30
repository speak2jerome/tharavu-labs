"""Models (R-012): cloud providers and local models, managed through LLMDyno and set in the Studio.

These tests use LLMDyno as it is installed, on a data folder of their own: nothing here touches the models, the
providers or the keys of the real installation. No provider is contacted; where one is needed, tests/mock_llm.py
answers. The runtime on a cloud model, in the real sandbox, is in test_models_runtime.py.
"""
from __future__ import annotations

import json
from pathlib import Path
import threading
import time

import httpx
import pytest
import uvicorn

import mock_llm
from da_server import config, llmdyno_bridge, models, redact, watchdog

KEY = "sk-test-tharavu-9f3a61c0d2e44b7a"
NEW_KEY = "sk-test-tharavu-replaced-55aa77cc"


@pytest.fixture(scope="module")
def dyno(tmp_path_factory):
    ok_, why = models.available()
    if not ok_:
        pytest.skip(why)
    data = tmp_path_factory.mktemp("llmdyno")
    old = config.LLMDYNO_DATA
    config.LLMDYNO_DATA = data
    llmdyno_bridge._paths = None
    models._overview = (0.0, None)
    yield data
    config.LLMDYNO_DATA = old
    llmdyno_bridge._paths = None
    models._overview = (0.0, None)


@pytest.fixture(scope="module")
def provider(dyno):
    return models.add_provider("custom", KEY, "Mock cloud", "http://127.0.0.1:18183/v1", "openai-chat", 2.5)


# ---------------------------------------------------------------------------------------------- addresses
def test_preset_addresses_are_the_ones_their_makers_document():
    assert models.preset_url("azure", {"resource": "contoso"})[1] == "https://contoso.openai.azure.com/openai/v1"
    assert models.preset_url("bedrock", {"region": "us-east-1"})[1] == "https://bedrock-mantle.us-east-1.api.aws/v1"
    assert models.preset_url("vertex", {"project": "acme-1", "location": "global"})[1] == \
        "https://aiplatform.googleapis.com/v1/projects/acme-1/locations/global/endpoints/openapi"
    assert models.preset_url("vertex", {"project": "acme-1", "location": "us-central1"})[1] == \
        "https://us-central1-aiplatform.googleapis.com/v1/projects/acme-1/locations/us-central1/endpoints/openapi"
    assert models.preset_url("ollama", {})[1] == "http://host.docker.internal:11434/v1"
    with pytest.raises(ValueError, match="AWS region"):
        models.preset_url("bedrock", {})
    with pytest.raises(ValueError, match="not a valid value"):
        models.preset_url("azure", {"resource": "evil.example/path?x="})
    with pytest.raises(ValueError, match="unknown kind"):
        models.preset_url("nope", {})


def test_a_server_on_this_computer_is_reached_through_dockers_host_name():
    assert models._clean_url("http://localhost:11434/v1/") == "http://host.docker.internal:11434/v1"
    assert models._clean_url("http://127.0.0.1:1234/v1") == "http://host.docker.internal:1234/v1"
    assert models._clean_url("https://api.example.com/v1") == "https://api.example.com/v1"
    assert models.is_local_url("http://host.docker.internal:11434/v1") and not models.is_local_url("https://api.openai.com/v1")


# ---------------------------------------------------------------------------------------------- providers and keys
def test_a_key_is_taken_and_never_given_back(provider):
    assert provider["has_key"] and provider["budget_usd"] == 2.5
    assert provider["base_url"] == "http://host.docker.internal:18183/v1"
    o = models.overview(fresh=True)
    text = json.dumps(o)
    assert KEY not in text
    mine = next(p for p in o["providers"] if p["id"] == provider["id"])
    assert mine["has_key"] and mine["on_this_computer"]
    assert not {"api_key", "key", "secret"} & set(mine), "a provider is described without its key"
    # whatever this process does with the key from now on, it cannot be printed
    assert KEY not in redact.scrub_text(f"Authorization: Bearer {KEY}")
    # on disk it is not readable either
    for f in config.LLMDYNO_DATA.rglob("*"):
        if f.is_file() and f.stat().st_size < 5_000_000:
            assert KEY.encode() not in f.read_bytes(), f"the key is readable in {f.name}"


def test_a_key_can_be_replaced_and_removed(provider):
    g = models.generation()
    assert models.set_key(provider["id"], NEW_KEY)["has_key"]
    assert models.generation() > g, "the runtime must ask again how to run the model after a key changed"
    assert NEW_KEY not in redact.scrub_text(NEW_KEY + " in a log line")
    assert not models.set_key(provider["id"], None)["has_key"]
    assert models.set_key(provider["id"], KEY)["has_key"]


def test_a_preset_becomes_a_provider_and_is_remembered_as_one(dyno):
    p = models.add_preset("azure", {"resource": "contoso"}, "az-key-000111222333", budget_usd=10)
    assert p["base_url"] == "https://contoso.openai.azure.com/openai/v1" and p["vendor"] == "custom"
    mine = next(x for x in models.overview(fresh=True)["providers"] if x["id"] == p["id"])
    assert mine["preset"] == "azure" and not mine["on_this_computer"]
    with pytest.raises(ValueError, match="API key"):
        models.add_preset("bedrock", {"region": "eu-west-1"})
    local = models.add_preset("ollama", {})                       # a server on this computer needs no key
    assert local["base_url"].endswith(":11434/v1")
    models.delete_provider(p["id"])
    models.delete_provider(local["id"])
    assert p["id"] not in models._tags()
    assert all(x["id"] != p["id"] for x in models.overview(fresh=True)["providers"])


def test_the_vendors_the_request_named_are_all_there(dyno):
    o = models.overview()
    vendors = {v["id"] for v in o["vendors"]}
    assert {"anthropic", "openai", "google", "deepseek", "moonshot", "zai", "qwen", "minimax", "custom"} <= vendors, vendors
    assert {"azure", "bedrock", "vertex"} <= {p["id"] for p in o["presets"]}


def test_a_key_is_taken_from_a_file_or_the_environment(tmp_path, monkeypatch, capsys, dyno):
    """`tharavu provider add openai --key-file …`: the key never has to be typed, pasted or shown."""
    from tharavu_labs import cli
    (tmp_path / "a.ini").write_text("OPEN_AI_KEY = sk-file-aaaa1111bbbb\n", encoding="utf-8")
    (tmp_path / "b.env").write_text('# the keys\nexport OPENAI_API_KEY="sk-file-bbbb2222cccc"\nREGION=eu\n', encoding="utf-8")
    (tmp_path / "c.txt").write_text("sk-file-cccc3333dddd\n", encoding="utf-8")
    (tmp_path / "d.ini").write_text("[keys]\nA_KEY = one\nB_KEY = two\n", encoding="utf-8")
    assert cli.read_key(str(tmp_path / "a.ini"), None, None) == "sk-file-aaaa1111bbbb"
    assert cli.read_key(str(tmp_path / "a.ini"), None, "open_ai_key") == "sk-file-aaaa1111bbbb", "the entry's name in any case"
    assert cli.read_key(str(tmp_path / "b.env"), None, None) == "sk-file-bbbb2222cccc", "the one entry that is a key"
    assert cli.read_key(str(tmp_path / "c.txt"), None, None) == "sk-file-cccc3333dddd", "a file that holds nothing but the key"
    assert cli.read_key(str(tmp_path / "d.ini"), None, "B_KEY") == "two"
    for bad, why in (((str(tmp_path / "d.ini"), None, None), "several entries"), ((str(tmp_path / "nope.ini"), None, None), "no file"),
                     ((str(tmp_path / "a.ini"), None, "OTHER"), "no entry named"), ((None, "THARAVU_NO_SUCH_VAR", None), "not set"),
                     ((None, None, None), "say where the key is")):
        with pytest.raises(ValueError, match=why):
            cli.read_key(*bad)
    monkeypatch.setenv("THARAVU_TEST_KEY", "sk-env-eeee4444ffff")
    assert cli.read_key(None, "THARAVU_TEST_KEY", None) == "sk-env-eeee4444ffff"

    # end to end, with the Studio not running: straight into LLMDyno's store
    monkeypatch.setattr(cli, "running", lambda: False)
    assert cli.main(["provider", "add", "deepseek", "--key-file", str(tmp_path / "a.ini"), "--budget", "3", "--name", "From a file"]) == 0
    out = capsys.readouterr().out
    assert "From a file added" in out and "budget $3.00" in out and "stored encrypted" in out
    assert "sk-file" not in out, "the key is never printed"
    p = next(x for x in models.overview(fresh=True)["providers"] if x["name"] == "From a file")
    assert p["has_key"] and p["budget_usd"] == 3.0 and p["vendor"] == "deepseek"
    assert cli.main(["provider", "budget", "From a file", "--budget", "1.5"]) == 0
    assert next(x for x in models.overview(fresh=True)["providers"] if x["id"] == p["id"])["budget_usd"] == 1.5
    assert cli.main(["provider", "list"]) == 0 and "From a file" in capsys.readouterr().out
    assert cli.main(["model", "add", "From a file", "deepseek-chat", "--name", "DS", "--ctx", "64000", "--price-in", "0.3", "--price-out", "1.1"]) == 0
    assert "DS added" in capsys.readouterr().out
    assert cli.main(["provider", "add", "deepseek", "--key-file", str(tmp_path / "d.ini")]) == 1, "an unclear key file adds nothing"
    assert cli.main(["provider", "budget", "No such provider", "--budget", "1"]) == 1
    # removing a provider takes its models with it, but not while one of them is the default
    ds = next(x for x in models.choices() if x["name"] == "DS")
    before = config.settings().get("profile")
    models.use(ds["id"])
    with pytest.raises(ValueError, match="new chats run on"):
        models.delete_provider(p["id"])
    config.save_settings({"profile": before})
    assert models.delete_provider(p["id"]) == [ds["id"]]
    assert all(x["name"] != "DS" for x in models.choices()) and all(x["id"] != p["id"] for x in models.overview(fresh=True)["providers"])


# ---------------------------------------------------------------------------------------------- cloud models
def test_a_cloud_model_with_its_settings(provider):
    p = models.add_cloud("mock-large", provider=provider["id"], name="Mock Large", pricing={"input": 3.0, "output": 15.0, "cached": 0.3},
                         params={"ctx": 200000, "max_output_tokens": 8000, "reasoning_effort": "high", "temperature": "0.2"})
    assert p["kind"] == "cloud" and p["model"] == "mock-large" and p["ctx"] == 200000 and p["max_output_tokens"] == 8000
    assert p["params"]["reasoning_effort"] == "high" and p["pricing"] == {"input": 3.0, "output": 15.0, "cached": 0.3}
    c = next(x for x in models.choices() if x["id"] == p["id"])
    assert c["name"] == "Mock Large" and c["kind"] == "cloud" and c["price"]["output"] == 15.0 and c["ctx"] == 200000

    q = models.update_profile(p["id"], "cloud", params={"ctx": 128000, "max_output_tokens": 4000}, pricing={"input": 1.0, "output": 5.0})
    assert q["ctx"] == 128000 and q["max_output_tokens"] == 4000 and q["pricing"]["input"] == 1.0
    with pytest.raises(ValueError, match="not a setting of a cloud model"):
        models.update_profile(p["id"], "cloud", params={"gpu_layers": 99})
    with pytest.raises(ValueError, match="choose the model"):
        models.add_cloud("  ", provider=provider["id"])

    assert models.use(p["id"])["name"] == "Mock Large"
    assert config.settings()["profile"] == "Mock Large"
    assert next(x for x in models.choices() if x["id"] == p["id"])["default"]
    with pytest.raises(ValueError, match="in use"):
        models.delete_profile(p["id"])
    other = models.add_cloud("mock-small", provider=provider["id"], name="Mock Small", pricing={"input": 0.1, "output": 0.4})
    models.use(other["id"])
    models.delete_profile(p["id"])
    assert all(x["id"] != p["id"] for x in models.choices())


def test_describe_hands_the_key_to_the_gateway_for_the_proxy_only(provider):
    """What the runtime gets to start the proxy with: the address, the format, the prices, the budgets, the key."""
    p = models.add_cloud("mock-large", provider=provider["id"], name="Mock Described", pricing={"input": 3.0, "output": 15.0})
    d = llmdyno_bridge.ask("describe", {"profile": p["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm"})
    assert d["kind"] == "cloud" and d["key"] == KEY and d["api_style"] == "openai-chat" and d["model_name"] == "mock-large"
    assert d["upstream"].startswith("http://host.docker.internal:18183")
    assert d["prices"]["output"] == 15.0 and d["profile"]["provider"]["budget_usd"] == 2.5
    # nothing the sandbox gets (the harness's files, environment and command lines) contains it
    assert KEY not in json.dumps(d["harness"])
    assert "localda-test-llm:8081" in json.dumps(d["harness"])
    models.delete_profile(p["id"])


# ---------------------------------------------------------------------------------------------- local models
def a_model_file() -> Path | None:
    """A GGUF file that is already on this computer (in LLMDyno's real folder), to register by its path: read, never changed."""
    real = config._llmdyno_data() / "models"
    files = sorted(real.glob("*/*.gguf"), key=lambda f: f.stat().st_size) if real.is_dir() else []
    return next((f for f in files if "mmproj" not in f.name.lower()), None)


def test_a_local_model_is_set_up_checked_and_tuned(dyno):
    """The file is on disk already: the Studio makes a model of it, says whether it fits, and changes how it runs."""
    gguf = a_model_file()
    if gguf is None:
        pytest.skip("no GGUF model file on this computer")
    p = models.add_local(path=str(gguf), name="Local test", params={"ctx": 8192, "gpu_layers": "all", "cache_k": "q8_0", "cache_v": "q8_0", "thinking": "auto",
                                                                   "max_output_tokens": 2048, "temperature": 0.7, "top_p": 0.9, "top_k": 40})
    assert p["kind"] == "local" and p["ctx"] == 8192 and p["max_output_tokens"] == 2048 and p["model_status"] in (None, "ready")
    assert (p["params"].get("sampling") or p["params"]).get("temperature") == 0.7
    assert gguf.stat().st_size > 0, "the file itself is untouched"
    c = next(x for x in models.choices() if x["id"] == p["id"])
    assert c["kind"] == "local" and c["local"] and c["price"] == {}

    fit = models.check(model_id=p["model_id"], params={"ctx": 8192, "gpu_layers": "all", "cache_k": "q8_0", "cache_v": "q8_0"})
    assert fit["verdict"] and fit["memory"]["gpu_total"] > 0, "the settings in the form are checked before they are saved"
    bigger = models.check(model_id=p["model_id"], params={"ctx": 131072, "gpu_layers": "all", "cache_k": "f16", "cache_v": "f16"})
    assert bigger["memory"]["gpu_total"] > fit["memory"]["gpu_total"], "a longer context at full precision needs more memory"

    q = models.update_profile(p["id"], "local", name="Local test 16k", params={"ctx": 16384, "thinking": "off", "top_k": 20})
    assert q["name"] == "Local test 16k" and q["ctx"] == 16384 and q["params"]["thinking"] == "off"
    with pytest.raises(ValueError, match="not a setting of a local model"):
        models.update_profile(p["id"], "local", params={"reasoning_effort": "high"})

    try:
        d = llmdyno_bridge.ask("describe", {"profile": p["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm"})
    except llmdyno_bridge.LLMDynoError as e:
        # the scratch folder of the tests has no llama.cpp in it: what matters is that this is said plainly
        assert "llama.cpp is not installed" in str(e)
    else:
        assert d["kind"] == "local" and d["server"]["host"] and str(gguf) in d["server"]["args"] and "16384" in d["server"]["args"]
        assert d["upstream"].endswith(str(d["server"]["port"])) and "key" not in d
    models.delete_profile(p["id"])
    assert gguf.exists()


# ---------------------------------------------------------------------------------------------- limits
def desc(prices=None, budget=2.5, spent=0.0, upstream="https://api.example.com/v1", ledgers=None, vendor="custom"):
    return {"kind": "cloud", "upstream": upstream, "prices": {"input": 3.0, "output": 15.0} if prices is None else prices, "ledgers": ledgers or [],
            "profile": {"id": "prof_x", "name": "X", "provider": {"id": "prov_x", "name": "Example", "vendor": vendor, "budget_usd": budget,
                                                                "spent_usd": spent}}}


def test_the_budgets_the_proxy_enforces(monkeypatch):
    config.save_settings({"daily_max_cost_usd": 20.0})
    day = models.day_ledger()
    assert day.startswith("tharavu_day_") and len(day) == len("tharavu_day_2026-01-01")
    # a custom endpoint (Azure, Bedrock, Vertex): its own budget, and today's limit
    assert models.ledgers_for_turn(desc()) == [{"name": "provider_prov_x", "budget": 2.5}, {"name": day, "budget": 20.0}]
    # a vendor LLMDyno knows: LLMDyno names the provider's ledger itself
    known = desc(ledgers=[{"name": "provider_prov_x", "budget": 2.5}], vendor="openai")
    assert models.ledgers_for_turn(known) == [{"name": "provider_prov_x", "budget": 2.5}, {"name": day, "budget": 20.0}]
    # no limit for the day: the ledger is still kept (budget 0 = count, never refuse)
    config.save_settings({"daily_max_cost_usd": 0})
    assert models.ledgers_for_turn(desc())[-1] == {"name": day, "budget": 0}
    # a model without a price, or one served on this computer, has nothing to count
    assert models.ledgers_for_turn(desc(prices={})) == []
    assert [g["name"] for g in models.ledgers_for_turn(desc(upstream="http://host.docker.internal:11434/v1"))] == ["provider_prov_x", day], \
        "a price on a model served on this computer is the user's wish to have it counted"
    assert models.ledgers_for_turn(desc(budget=0))[0] == {"name": "provider_prov_x", "budget": 0}, "no budget: counted, never refused"
    assert models.ledgers_for_turn({"kind": "local"}) == []
    config.save_settings({"daily_max_cost_usd": 20.0})


def test_a_turn_does_not_start_when_a_limit_is_already_reached(monkeypatch):
    config.save_settings({"daily_max_cost_usd": 20.0})
    monkeypatch.setattr(models, "spent_today", lambda: 3.0)
    assert models.blocked_reason(desc()) is None
    assert "budget of Example ($2.50) is used up" in models.blocked_reason(desc(spent=2.5))
    monkeypatch.setattr(models, "spent_today", lambda: 20.0)
    assert "today's limit on spend for cloud models ($20.00)" in models.blocked_reason(desc())
    assert models.blocked_reason({"kind": "local"}) is None
    assert models.blocked_reason(desc(prices={})) is None, "a model with no price cannot be counted, so it is not blocked"
    config.save_settings({"daily_max_cost_usd": 0})
    assert models.blocked_reason(desc()) is None


def test_settings_take_money_as_numbers():
    s = config.save_settings({"turn_max_cost_usd": "1.5", "daily_max_cost_usd": 12, "turn_max_tokens": "40000"})
    assert s["turn_max_cost_usd"] == 1.5 and s["daily_max_cost_usd"] == 12.0 and s["turn_max_tokens"] == 40000
    with pytest.raises(ValueError):
        config.save_settings({"turn_max_cost_usd": "a lot"})
    config.save_settings({"turn_max_cost_usd": 2.0, "daily_max_cost_usd": 20.0, "turn_max_tokens": 0})


def test_a_turn_is_wound_down_at_its_cost_limit_and_stopped_well_past_it():
    w = watchdog.Watch({"turn_max_cost_usd": 0.10})
    w.spend(0.04, 500)
    assert not w.pending and w.tick() is None
    w.spend(0.07, 500)                                             # 0.11: over the limit
    assert any("STOP NOW" in m and "cost limit of $0.10" in m for m in w.pending), w.pending
    assert w.tick() is None, "it gets the chance to answer"
    w.spend(0.05, 100)                                             # 0.16: half again past it
    assert "cost limit" in (w.tick() or "")
    assert w.snapshot()["cost_usd"] == 0.16 and w.snapshot()["limits"]["max_cost_usd"] == 0.10


def test_a_turn_is_wound_down_at_its_token_limit():
    w = watchdog.Watch({"turn_max_tokens": 1000})
    w.spend(None, 600)
    assert not w.pending
    w.spend(None, 600)
    assert any("1,000 output tokens" in m for m in w.pending), w.pending
    free = watchdog.Watch({})                                      # no limits set: nothing is counted against anything
    free.spend(50.0, 10_000_000)
    assert not free.pending and free.tick() is None


# ---------------------------------------------------------------------------------------------- the Studio's API
@pytest.fixture()
def client(dyno):
    from fastapi.testclient import TestClient

    from da_server.ui_api import create_app
    return TestClient(create_app())


def test_the_api_for_providers_models_and_the_chats_model(client, provider):
    o = client.get("/api/models", params={"fresh": True}).json()
    assert o["ok"] and KEY not in json.dumps(o)
    assert set(o["limits"]) == {"turn_max_cost_usd", "daily_max_cost_usd", "turn_max_tokens"}
    assert "today_usd" in o["spend"] and o["in_use"] is None

    r = client.post("/api/models/providers", json={"preset": "vertex", "values": {"project": "acme-1", "location": "europe-west4"},
                                                   "api_key": "ya29.token-0123456789abcdef", "budget_usd": 7})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["base_url"].startswith("https://europe-west4-aiplatform.googleapis.com/") and "api_key" not in v and v["has_key"]
    assert client.post("/api/models/providers", json={"preset": "vertex", "values": {}}).status_code == 400
    assert client.post("/api/models/providers", json={}).status_code == 400
    r = client.put(f"/api/models/providers/{v['id']}", json={"budget_usd": 9.5, "name": "Vertex (acme)"})
    assert r.json()["budget_usd"] == 9.5 and r.json()["name"] == "Vertex (acme)"
    assert client.put(f"/api/models/providers/{v['id']}", json={"api_key": ""}).json()["has_key"] is False
    assert client.put(f"/api/models/providers/{v['id']}", json={}).status_code == 400

    r = client.post("/api/models/profiles", json={"kind": "cloud", "provider": v["id"], "model": "google/gemini-x", "name": "Gemini on Vertex",
                                                  "pricing": {"input": 1.25, "output": 10}, "params": {"ctx": 1000000, "max_output_tokens": 32000}})
    assert r.status_code == 200, r.text
    prof = r.json()
    assert prof["model"] == "google/gemini-x" and prof["ctx"] == 1000000
    assert client.post("/api/models/profiles", json={"kind": "cloud", "provider": v["id"], "model": ""}).status_code == 400
    assert client.post("/api/models/profiles", json={"kind": "other"}).status_code == 400
    r = client.put(f"/api/models/profiles/{prof['id']}", json={"params": {"reasoning_effort": "low"}, "name": "Gemini (Vertex)"})
    assert r.status_code == 200 and r.json()["params"]["reasoning_effort"] == "low" and r.json()["name"] == "Gemini (Vertex)"
    assert client.put(f"/api/models/profiles/{prof['id']}", json={"params": {"gpu_layers": 12}}).status_code == 400
    assert client.put("/api/models/profiles/nope", json={"name": "x"}).status_code == 404
    assert any(c["id"] == prof["id"] for c in client.get("/api/models/choices").json())

    # a chat can be given a model of its own, and be put back on the default
    chat = client.post("/api/sessions", json={"title": "On Vertex", "model": prof["id"]}).json()
    assert chat["model"] == prof["id"] and chat["cost_usd"] == 0
    assert client.post("/api/sessions", json={"model": "no-such-model"}).status_code == 400
    assert client.patch(f"/api/sessions/{chat['id']}", json={"model": None}).json()["model"] is None
    assert client.patch(f"/api/sessions/{chat['id']}", json={"model": "Gemini (Vertex)"}).json()["model"] == prof["id"], "by name too"
    assert client.patch(f"/api/sessions/{chat['id']}", json={"model": "Gemini on Vertex"}).status_code == 400, "its old name is gone"
    assert client.patch(f"/api/sessions/{chat['id']}", json={"title": "Renamed"}).json()["model"] == prof["id"], "a rename leaves it"

    # removing the model puts its chats back on the default
    assert client.delete(f"/api/models/profiles/{prof['id']}").json()["ok"]
    assert client.get(f"/api/sessions/{chat['id']}").json()["session"]["model"] is None
    assert client.delete(f"/api/models/providers/{v['id']}").json()["ok"]
    assert all(p["id"] != v["id"] for p in client.get("/api/models", params={"fresh": True}).json()["providers"])


def test_the_api_says_what_this_machine_can_run(client):
    m = client.get("/api/models/machine").json()
    assert m["ok"] and (m["ram_gb"] or 0) > 1 and isinstance(m["gpus"], list)
    d = client.get("/api/models/defaults", params={"kind": "cloud"}).json()
    assert isinstance(d, dict)


def test_limits_are_settings(client):
    r = client.put("/api/settings", json={"turn_max_cost_usd": 0.5, "daily_max_cost_usd": 5, "turn_max_tokens": 20000})
    assert r.status_code == 200
    assert client.get("/api/models").json()["limits"] == {"turn_max_cost_usd": 0.5, "daily_max_cost_usd": 5.0, "turn_max_tokens": 20000}
    assert client.put("/api/settings", json={"daily_max_cost_usd": "x"}).status_code == 400
    client.put("/api/settings", json={"turn_max_cost_usd": 2.0, "daily_max_cost_usd": 20.0, "turn_max_tokens": 0})


# ---------------------------------------------------------------------------------------------- Claude, through Anthropic's SDK
@pytest.fixture(scope="module")
def anthropic_mock():
    pytest.importorskip("anthropic")
    app = mock_llm.create_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18184, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(60):
        try:
            httpx.get("http://127.0.0.1:18184/health", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.2)
    yield app
    server.should_exit = True


def test_side_calls_to_claude_use_anthropics_sdk(anthropic_mock):
    from da_server import llm_anthropic
    app = anthropic_mock
    r = llm_anthropic.complete("http://127.0.0.1:18184", "claude-opus-5-5", "You label requests.", "Summarise the plan", max_tokens=100)
    assert r["text"] == "Regional plan summary" and r["finish"] == "end_turn" and r["output_tokens"] >= 1
    body = app.state.requests[-1]
    assert body["model"] == "claude-opus-5-5" and body["system"] == "You label requests."
    assert body["output_config"] == {"effort": "low"} and body["max_tokens"] >= 1124, "room for the thinking that counts as output"
    assert "temperature" not in body and "thinking" not in body, "current Claude models reject both"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback" in app.state.headers[-1].get("anthropic-beta", "")
    assert app.state.keys[-1] == llm_anthropic.PLACEHOLDER_KEY, "this process has no key: the proxy puts the real one in"

    # an older model: plain Messages, no beta
    llm_anthropic.complete("http://127.0.0.1:18184", "claude-haiku-4-5", "s", "hello")
    assert "fallbacks" not in app.state.requests[-1] and "anthropic-beta" not in app.state.headers[-1]

    with pytest.raises(llm_anthropic.Refused):
        llm_anthropic.complete("http://127.0.0.1:18184", "claude-haiku-4-5", "s", "REFUSE this")


def test_an_image_goes_to_claude_as_an_image_block(anthropic_mock, tmp_path):
    from PIL import Image

    from da_server import llm_anthropic
    png = tmp_path / "chart.png"
    Image.new("RGB", (8, 8), "white").save(png)
    llm_anthropic.complete("http://127.0.0.1:18184", "claude-haiku-4-5", "s", "What does this show?", images=[png])
    content = anthropic_mock.state.requests[-1]["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/png" and content[-1]["type"] == "text"
