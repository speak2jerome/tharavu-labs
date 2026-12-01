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
    for folder in (config.LLMDYNO_DATA, config.STATE):          # LLMDyno's store (Windows) and this application's vault (macOS, Linux)
        for f in folder.rglob("*"):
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
    # asked the way the gateway asks: on macOS and Linux the key is kept in the vault and handed over with the question
    d = models._ask("describe", {"profile": p["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm"})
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


# ---------------------------------------------------------------------------------------------- where a key is kept
def test_where_llmdyno_would_write_a_key_in_the_clear_it_is_kept_in_the_vault(dyno, anthropic_mock, monkeypatch):
    """The first CI run on Linux (2026-12-01): `secrets.json` in LLMDyno's folder held a provider's key as it is.
    LLMDyno encrypts keys with Windows DPAPI and has nothing of the kind elsewhere. On macOS and Linux the key is
    therefore kept in this application's vault, LLMDyno is told nothing, and the one process that asks it how to run a
    model is handed the key in memory."""
    from da_server.vault import vault
    kept, replaced = "sk-test-tharavu-vaulted-77aa88bb99cc", "sk-test-tharavu-vaulted-00ddeeff1122"

    def in_llmdyno(key: str) -> list[str]:
        return [f.name for f in config.LLMDYNO_DATA.rglob("*") if f.is_file() and f.stat().st_size < 5_000_000 and key.encode() in f.read_bytes()]

    def llmdyno_secrets() -> dict:
        f = config.LLMDYNO_DATA / "secrets.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}

    monkeypatch.setattr(models, "keys_here", lambda: True)                 # as on macOS and Linux
    p = models.add_provider("custom", kept, "Kept in the vault", "http://127.0.0.1:18184/v1", "openai-chat", 1.0)
    name = f"provider:{p['id']}"
    assert p["has_key"] and not in_llmdyno(kept) and name not in llmdyno_secrets(), "LLMDyno was told nothing"
    assert vault().keeps(name) and vault().kept(name) == kept
    assert not any(kept.encode() in f.read_bytes() for f in vault().folder.rglob("*") if f.is_file()), "and in the vault it is encrypted"
    assert kept in vault().secret_values(), "so that it is scrubbed from whatever is written"
    assert next(x for x in models.overview(fresh=True)["providers"] if x["id"] == p["id"])["has_key"]

    # the provider is reached with it: its list of models, and what the runtime starts the proxy with
    t = models.test_provider(p["id"])
    assert t["ok"] and anthropic_mock.state.list_keys[-1] == kept, t
    prof = models.add_cloud("mock-large", provider=p["id"], name="On a vaulted key", pricing={"input": 1.0, "output": 2.0})
    d = models._ask("describe", {"profile": prof["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm"})
    assert d["key"] == kept and kept not in json.dumps(d["harness"]) and not in_llmdyno(kept)
    assert models.provider_keys()[name] == kept

    # replaced, then removed
    assert models.set_key(p["id"], replaced)["has_key"] and vault().kept(name) == replaced and not in_llmdyno(replaced)
    assert models._ask("describe", {"profile": prof["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm"})["key"] == replaced
    assert not models.set_key(p["id"], None)["has_key"] and not vault().keeps(name)
    gone = models._ask("describe", {"profile": prof["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm"})
    assert not gone["key"], "an address of one's own may need no key: it is described without one, not with the old one"

    # a provider made on the way of adding a model: its key goes the same way
    m = models.add_cloud("mock-small", vendor="custom", api_key=replaced, base_url="http://127.0.0.1:18184/v1", api_style="openai-chat", name="Made on the way")
    assert vault().kept(f"provider:{m['provider']}") == replaced and not in_llmdyno(replaced)

    # a key that LLMDyno holds itself (added there, or before this rule) is moved here the first time it is seen
    monkeypatch.setattr(models, "keys_here", lambda: False)
    q = models.add_provider("custom", kept, "Held by LLMDyno", "http://127.0.0.1:18184/v1", "openai-chat", 1.0)
    assert f"provider:{q['id']}" in llmdyno_secrets()
    monkeypatch.setattr(models, "keys_here", lambda: True)
    assert next(x for x in models.overview(fresh=True)["providers"] if x["id"] == q["id"])["has_key"]
    assert vault().kept(f"provider:{q['id']}") == kept and f"provider:{q['id']}" not in llmdyno_secrets() and not in_llmdyno(kept)

    # removing a provider forgets its key
    for pid in (p["id"], m["provider"], q["id"]):
        models.delete_provider(pid)
        assert not vault().keeps(f"provider:{pid}")

    # the other tests' providers were moved too (every key LLMDyno held was): hand them back, as it was before this test
    monkeypatch.setattr(models, "keys_here", lambda: False)
    for other in vault().kept_names("provider:"):
        models._ask("provider_key", {"id": other.split(":", 1)[1], "api_key": vault().kept(other)})
        vault().keep(other, None)
    assert models.provider_keys() == {} and vault().kept_names("provider:") == []


# ---------------------------------------------------------------------------------------------- headers that are not keys
def test_a_provider_can_be_sent_headers_that_are_not_keys(client, provider, anthropic_mock, monkeypatch):
    """R-014: a key that works across an organisation's workspaces is refused by Anthropic unless each request names
    the workspace in a header. A workspace id is not a secret; it is kept with the provider and sent with every request.
    A key must never get in by this door."""
    ws = {"anthropic-workspace-id": "wrkspc_01TESTtest0000000000000"}
    for bad in ({"Authorization": "x"}, {"x-api-key": "abc"}, {"X-Upstream-Token": "abc"}, {"anthropic-workspace-id": "sk-ant-api03-abcdef"},
                {"x-org": "Bearer abc"}, {"bad name": "x"}, {"x-a": "two\nlines"}, {f"x-{i}": "v" for i in range(9)}):
        with pytest.raises(ValueError):
            models.clean_headers(bad)
    assert models.clean_headers({"anthropic-workspace-id": "  wrkspc_01TESTtest0000000000000 ", "x-gone": ""}) == ws

    g = models.generation()
    assert models.set_headers(provider["id"], ws) == ws
    assert models.generation() > g, "the proxy must be started again with the header"
    mine = next(p for p in models.overview()["providers"] if p["id"] == provider["id"])
    assert mine["headers"] == ws and models.all_headers()[provider["id"]] == ws

    # what the runtime is given to start the proxy with
    p = models.add_cloud("mock-large", provider=provider["id"], name="Mock With Header", pricing={"input": 1.0, "output": 2.0})
    d = llmdyno_bridge.ask("describe", {"profile": p["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm",
                                        "provider_headers": models.all_headers()})
    assert d["extra_headers"] == ws and KEY not in json.dumps(d["extra_headers"])
    models.delete_profile(p["id"])

    # the test of the provider (its list of models) carries the header too
    there = models.add_provider("custom", KEY, "Mock with a workspace", "http://127.0.0.1:18184/v1", "openai-chat", 1.0)
    models.set_headers(there["id"], ws)
    n = len(anthropic_mock.state.listed_with)
    t = models.test_provider(there["id"])
    assert t["ok"] and "mock-large" in t["models"], t
    assert anthropic_mock.state.listed_with[n:] and anthropic_mock.state.listed_with[-1].get("anthropic-workspace-id") == ws["anthropic-workspace-id"]
    assert models.set_headers(there["id"], {}) == {} and there["id"] not in models.all_headers()
    n = len(anthropic_mock.state.listed_with)
    assert models.test_provider(there["id"])["ok"] and "anthropic-workspace-id" not in anthropic_mock.state.listed_with[-1]

    # through the Studio's API: set, shown, removed; a key is refused with the reason
    r = client.put(f"/api/models/providers/{there['id']}", json={"headers": ws})
    assert r.status_code == 200 and r.json()["headers"] == ws, r.text
    assert next(x for x in client.get("/api/models", params={"fresh": True}).json()["providers"] if x["id"] == there["id"])["headers"] == ws
    r = client.put(f"/api/models/providers/{there['id']}", json={"headers": {"x-api-key": "sk-test-0000000000000000"}})
    assert r.status_code == 400 and "stored encrypted" in r.json()["detail"]
    assert client.put(f"/api/models/providers/{there['id']}", json={"headers": {}}).json()["headers"] == {}
    made = client.post("/api/models/providers", json={"vendor": "custom", "name": "With a header from the start", "base_url": "http://127.0.0.1:18184/v1",
                                                      "api_style": "openai-chat", "api_key": KEY, "headers": ws})
    assert made.status_code == 200 and made.json()["headers"] == ws, made.text
    assert client.post("/api/models/providers", json={"vendor": "custom", "name": "No", "base_url": "http://127.0.0.1:18184/v1",
                                                      "api_style": "openai-chat", "headers": {"cookie": "a=b"}}).status_code == 400
    models.delete_provider(made.json()["id"])
    models.delete_provider(there["id"])
    assert there["id"] not in models._tags(), "nothing is kept about a provider that is gone"
    models.set_headers(provider["id"], None)

    # the provider's own words for the missing workspace become what to do about it
    monkeypatch.setattr(models, "_ask", lambda *a, **k: {"test": {"ok": False, "error": "400 from https://api.anthropic.com/v1/models: {\"type\":\"error\","
                                                                   "\"error\":{\"message\":\"This API key is not scoped to a workspace, so this request must include\"}}"}})
    said = models.test_provider(provider["id"])["error"]
    assert "anthropic-workspace-id" in said and "wrkspc_" in said and said[0].isupper()


def test_the_provider_command_sets_and_shows_headers(dyno, provider, capsys, monkeypatch):
    from tharavu_labs import cli
    monkeypatch.setattr(cli, "running", lambda: False)
    assert cli.main(["provider", "header", "Mock cloud"]) == 0 and "no extra headers" in capsys.readouterr().out
    assert cli.main(["provider", "header", "Mock cloud", "--header", "anthropic-workspace-id=wrkspc_01CLI", "--header", "x-team=data"]) == 0
    assert models.headers_of(provider["id"]) == {"anthropic-workspace-id": "wrkspc_01CLI", "x-team": "data"}
    assert cli.main(["provider", "header", "Mock cloud"]) == 0 and "anthropic-workspace-id: wrkspc_01CLI" in capsys.readouterr().out
    assert cli.main(["provider", "header", "Mock cloud", "--header", "x-team="]) == 0                      # an empty value takes one away
    assert models.headers_of(provider["id"]) == {"anthropic-workspace-id": "wrkspc_01CLI"}
    assert cli.main(["provider", "header", "Mock cloud", "--header", "authorization=Bearer x"]) == 1
    assert "stored encrypted" in capsys.readouterr().out and models.headers_of(provider["id"]) == {"anthropic-workspace-id": "wrkspc_01CLI"}
    models.set_headers(provider["id"], None)


# ---------------------------------------------------------------------------------------------- will it fit, before downloading
REAL_ESTIMATE = {     # what LLMDyno answered for Qwen/Qwen2.5-1.5B-Instruct-GGUF Q4_K_M on this machine (2026-12-01), shortened
    "meta": {"arch": "qwen2", "name": "qwen2.5-1.5b-instruct", "size_label": "1.8B", "n_params": 1777088000, "n_layer": 28, "ctx_train": 32768,
             "total_bytes": 1111370240, "chat_template_tools": True, "tensor_types": {"Q4_K": 756781056}},
    "params": {"ctx": 32768, "gpu_layers": "all"},
    "check": {"verdict": "tight", "memory": {"gpu_total": 2024, "cpu_total": 518, "gpu_layers": 28, "n_layer": 28, "source": "estimate"},
              "gpu": {"name": "NVIDIA GeForce RTX 5080", "total_mib": 16303.0, "free_mib": 2147.0}, "headroom_mib": 123, "decode_tps_estimate": 607.3,
              "warnings": [{"level": "warning", "code": "tight", "text": "Only 123 MiB of VRAM would remain.", "fix": {"label": "Offload 18 layers to CPU", "params": {"gpu_layers": 10}}}]},
    "contexts": [{"ctx": 4096, "gpu_total": 1580, "kv": 60}, {"ctx": 32768, "gpu_total": 2024, "kv": 476}],
}


def test_the_fit_of_a_file_not_yet_downloaded_has_the_shape_of_every_other_fit(monkeypatch, client):
    """Clicking "Check" beside a file on Hugging Face blanked the whole Studio (2026-12-01): LLMDyno nests the verdict
    under "check", the page read `memory.gpu_total` at the top, and nothing caught the error. The Studio's own stand-in
    had the flat shape, so no test saw it."""
    fit = models.fit_of(REAL_ESTIMATE)
    assert fit["verdict"] == "tight" and fit["memory"]["gpu_total"] == 2024 and fit["gpu"]["total_mib"] == 16303.0 and fit["headroom_mib"] == 123
    assert fit["warnings"][0]["fix"]["params"] == {"gpu_layers": 10}
    assert [c["ctx"] for c in fit["contexts"]] == [4096, 32768] and fit["meta"]["size_label"] == "1.8B" and "tensor_types" not in fit["meta"]
    empty = models.fit_of({})                          # an answer with nothing in it still has what the page reads
    assert empty["verdict"] == "unknown" and empty["memory"]["gpu_total"] == 0 and empty["warnings"] == [] and empty["contexts"] == []
    monkeypatch.setattr(models, "_ask", lambda action, req=None, timeout=0: {"estimate": REAL_ESTIMATE} if action == "hub_estimate" else {})
    r = client.post("/api/models/hub/estimate", json={"repo": "Qwen/Qwen2.5-1.5B-Instruct-GGUF", "quant": "Q4_K_M"})
    assert r.status_code == 200 and r.json()["memory"]["gpu_total"] == 2024 and "check" not in r.json(), r.text


# ---------------------------------------------------------------------------------------------- how a Claude model thinks
def test_a_claude_model_that_only_thinks_adaptively_is_not_sent_a_budget(dyno, anthropic_mock):
    """The first real run on Claude Haiku 5.5 (R-014): every request came back 400, "thinking.type.enabled is not
    supported for this model". The harness writes a thinking budget whenever it is given a reasoning level; the
    current Claude models think adaptively and refuse one. The provider's Models API says which is which."""
    from da_server import llmdyno_helper as helper
    by_name = helper.thinks_adaptively_by_name
    assert all(by_name(m) is True for m in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-4-8", "claude-opus-4-7",
                                             "claude-sonnet-5", "claude-fable-5-2", "anthropic/claude-opus-5-5"))
    assert all(by_name(m) is False for m in ("claude-sonnet-4-6", "claude-opus-4-6", "claude-haiku-4-5-20251001", "claude-opus-4-5-20251101",
                                              "claude-3-5-sonnet-20241022"))
    assert by_name("gpt-6-luna") is None and by_name("") is None

    prov = models.add_provider("custom", KEY, "Mock Anthropic for thinking", "http://127.0.0.1:18184", "anthropic", 1.0)
    new = models.add_cloud("claude-opus-5-5", provider=prov["id"], name="Opus that thinks by itself", pricing={"input": 4.0, "output": 20.0},
                           params={"reasoning_effort": "high"})
    old = models.add_cloud("claude-sonnet-4-6", provider=prov["id"], name="Sonnet that takes a budget", pricing={"input": 3.0, "output": 15.0},
                           params={"reasoning_effort": "high"})
    ask = lambda p: llmdyno_bridge.ask("describe", {"profile": p["id"], "harness": "pi", "session_id": "s1", "proxy": "localda-test-llm"})   # noqa: E731
    d_new, d_old = ask(new), ask(old)
    assert d_new["profile"]["thinking"] == "adaptive" and "--thinking" not in d_new["harness"]["command_first"], d_new["harness"]["command_first"]
    assert '"reasoning": false' in json.dumps(d_new["harness"]["files"]).replace('\\"', '"'), "the harness is told the model takes no reasoning level"
    assert d_old["profile"]["thinking"] is None and "--thinking high" in d_old["harness"]["command_first"]
    # what the Studio shows beside the effort setting
    shown = {p["name"]: p.get("thinking") for p in models.overview(fresh=True)["profiles"]}
    assert shown["Opus that thinks by itself"] == "adaptive" and shown["Sonnet that takes a budget"] is None
    # the answer is remembered: the provider is not asked again for a week
    cache = json.loads((config.LLMDYNO_DATA / "cache" / "tharavu_thinking.json").read_text(encoding="utf-8"))
    assert cache["claude-opus-5-5"]["budget"] is False and cache["claude-sonnet-4-6"]["budget"] is True
    # a provider that has no Models API (a gateway): the model's name decides
    blind = models.add_provider("custom", KEY, "A gateway with no list", "http://127.0.0.1:9/nothing", "anthropic", 1.0)
    via = models.add_cloud("claude-haiku-5-5", provider=blind["id"], name="Haiku through a gateway", pricing={"input": 0.1, "output": 0.5},
                           params={"reasoning_effort": "medium"})
    assert ask(via)["profile"]["thinking"] == "adaptive"
    for p in (prov, blind):
        models.delete_provider(p["id"])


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
