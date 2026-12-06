"""Ollama (R-023 Phase B) and benchmarks from the Studio: the library pages read, the context copy, the fit, a model
added and forgotten, the graphics card handed over between llama-server and Ollama, a benchmark started, followed and
cancelled. Everything here is faked at the HTTP or helper boundary; the live checks are in the ledger (T-068)."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from da_server import bench, config, llmdyno_bridge, ollama, ui_api
from da_server.runtime import Runtime

SEARCH = """<div hidden data-result-count="2"></div><ul>
<li class="x"><a href="/library/qwen3.8"><h2><span>qwen3.8</span></h2><span title="Updated December 2, 2026">3d</span>
<span class="c">vision</span><span class="c">tools</span><span class="c">thinking</span>
<p class="d">Qwen3.8 delivers substantial gains.</p><span title="8,431,445 downloads"><svg></svg><span>8.4M</span></span>
<span><span>13 tags</span></span><span class="s">27b</span></a></li>
<li class="x"><a href="/library/gemma3"><h2><span>gemma3</span></h2><span class="c">vision</span>
<p>The current, most capable model that runs on a single GPU.</p><span title="42,415,858 downloads"><span>42.4M</span></span>
<span class="s">270m</span><span class="s">4b</span><span class="s">12b</span></a></li></ul>"""
TAGS = """<a href="/library/qwen3:latest">latest</a> <p>5.2GB · 40K context window · Text</p>
<a href="/library/qwen3:latest">latest</a><a href="/library/qwen3:0.6b">0.6b</a><p>523MB · 40K context window</p>
<a href="/library/qwen3:4b">4b</a><p>2.5GB · 256K context window</p>"""


def test_the_library_pages_are_read_from_what_is_stable():
    found = ollama.parse_search(SEARCH)
    assert [m["name"] for m in found] == ["qwen3.8", "gemma3"]
    q = found[0]
    assert q["tools"] and q["capabilities"] == ["vision", "tools", "thinking"] and q["sizes"] == ["27b"]
    assert q["pulls"] == 8431445 and q["updated"] == "December 2, 2026" and q["description"].startswith("Qwen3.8 delivers")
    assert not found[1]["tools"] and found[1]["sizes"] == ["270m", "4b", "12b"]          # not "42.4M" (downloads)
    assert ollama.parse_tags(TAGS, "qwen3") == [{"tag": "qwen3:latest", "size": "5.2GB", "context": "40K"},
                                                {"tag": "qwen3:0.6b", "size": "523MB", "context": "40K"},
                                                {"tag": "qwen3:4b", "size": "2.5GB", "context": "256K"}]


def test_search_says_why_when_nothing_is_found(monkeypatch):
    monkeypatch.setattr(ollama, "_page", lambda p: '<div data-result-count="0"></div>')
    assert ollama.search("nothing")["note"] == "nothing found in Ollama's library"
    monkeypatch.setattr(ollama, "_page", lambda p: "<html>a page that changed</html>")
    assert "could not be read" in ollama.search("x")["note"]
    with pytest.raises(ollama.OllamaError):
        ollama.tags("bad name;rm -rf")


class FakeOllama:
    """Ollama's API, in memory: tags, show, create, delete, ps, generate (unload)."""

    def __init__(self):
        self.models = {"gpt-oss:latest": 13_793_441_244, "gemma3:12b": 8_149_190_253}
        self.loaded: list[str] = []
        self.created: list[dict] = []

    def get(self, path, timeout=10):
        if path == "/api/version":
            return {"version": "0.40.21"}
        if path == "/api/tags":
            return {"models": [{"name": n, "size": s, "details": {"parameter_size": "20.9B", "quantization_level": "MXFP4"}} for n, s in self.models.items()]}
        if path == "/api/ps":
            return {"models": [{"name": n, "size": self.models.get(n, 1), "size_vram": 1} for n in self.loaded]}
        raise AssertionError(path)

    def post(self, path, body, timeout=120):
        if path == "/api/show":
            tools = not body["model"].startswith("gemma3")
            return {"capabilities": ["completion"] + (["tools"] if tools else []), "parameters": "",
                    "model_info": {"general.architecture": "gptoss", "gptoss.block_count": 24, "gptoss.attention.head_count": 64,
                                   "gptoss.attention.head_count_kv": 8, "gptoss.attention.key_length": 64, "gptoss.context_length": 131072}}
        if path == "/api/create":
            self.created.append(body)
            self.models[body["model"]] = self.models[body["from"]]
            return {"status": "success"}
        if path == "/api/generate":
            self.loaded.remove(body["model"])
            return {"done": True}
        raise AssertionError(path)


@pytest.fixture()
def fake(monkeypatch):
    f = FakeOllama()
    monkeypatch.setattr(ollama, "_get", f.get)
    monkeypatch.setattr(ollama, "_post", f.post)
    monkeypatch.setattr(ollama, "remove", lambda name: f.models.pop(name, None))
    return f


def test_a_context_copy_is_made_once(fake):
    name = ollama.ensure_copy("gpt-oss:latest", 65536)
    assert name == "tharavu/gpt-oss-latest-64k"
    assert fake.created == [{"model": name, "from": "gpt-oss:latest", "parameters": {"num_ctx": 65536}, "stream": False}]
    assert ollama.ensure_copy("gpt-oss:latest", 65536) == name and len(fake.created) == 1


def test_the_fit_counts_the_kv_cache_and_says_when_a_model_cannot_be_the_analyst(fake, monkeypatch):
    from da_server import runtime as rt_mod
    monkeypatch.setattr(rt_mod.runtime(), "gpu", lambda: {"vram_total_mib": 16303})
    f = ollama.fit("gpt-oss:latest", 65536)
    assert f["kv_gb"] == round(2 * 24 * 8 * 64 * 2 * 65536 / 1e9, 1) and f["tools"] and f["why"] is None
    assert f["verdict"] in ("fits", "partly") and f["model_gb"] == 13.8
    assert ollama.fit("gemma3:12b")["why"] == "this model does not call tools, so it cannot work as the analyst"


def test_adding_and_forgetting_an_ollama_model(fake, monkeypatch):
    from da_server import models
    made = {}
    monkeypatch.setattr(models, "overview", lambda fresh=False: {"providers": [{"id": "prov_o", "preset": "ollama"}], "profiles": []})
    monkeypatch.setattr(models, "add_cloud", lambda model, provider=None, name=None, params=None, pricing=None, **k:
                        made.update(model=model, provider=provider, name=name, params=params) or {"id": "prof_x", "model": model})
    monkeypatch.setattr(models, "update_profile", lambda pid, kind, notes=None, **k: {"id": pid, "model": made["model"], "notes": notes})
    p = ollama.add("gpt-oss:latest", 32768)
    assert made == {"model": "tharavu/gpt-oss-latest-32k", "provider": "prov_o", "name": "gpt-oss:latest · Ollama · 32k", "params": {"ctx": 32768}}
    assert ollama.base_of(p) == "gpt-oss:latest"
    with pytest.raises(ollama.OllamaError, match="does not call tools"):
        ollama.add("gemma3:12b")
    with pytest.raises(ollama.OllamaError, match="pull it first"):
        ollama.add("llama9:1t")
    monkeypatch.setattr(models, "delete_profile", lambda pid: None)
    assert ollama.forget(p) == {"removed": ["tharavu/gpt-oss-latest-32k"]}
    assert "gpt-oss:latest" in fake.models                                        # the user's model stays
    fake.models["tharavu/gpt-oss-latest-32k"] = 1
    assert ollama.forget(p, delete_model=True)["removed"] == ["tharavu/gpt-oss-latest-32k", "gpt-oss:latest"]


def test_the_graphics_card_is_handed_over(fake, monkeypatch):
    """Loading llama-server unloads the Studio's Ollama copies, not the user's own; an Ollama chat puts llama away."""
    fake.loaded = ["tharavu/gpt-oss-latest-64k", "gemma3:12b"]
    Runtime._unload_ollama()
    assert fake.loaded == ["gemma3:12b"]
    desc = {"kind": "cloud", "upstream": "http://host.docker.internal:11434/v1", "profile": {"model": "tharavu/x-64k"}}
    assert ollama.model_of_profile(desc) == "tharavu/x-64k"
    assert ollama.model_of_profile({"kind": "cloud", "upstream": "https://api.anthropic.com", "profile": {}}) is None
    r = Runtime()
    stopped = []
    r.desc = {"kind": "local", "profile": {"id": "p_local", "name": "Local 27B"}, "harness": {"id": "pi"}}
    monkeypatch.setattr(r, "_describe", lambda ref, hid=None: {**desc, "kind": "cloud", "profile": {"id": "p_oll", "name": "gpt-oss · Ollama", "model": "tharavu/x-64k"},
                                                               "harness": {"id": "pi"}})
    monkeypatch.setattr(r, "_llama_ours", lambda: True)
    monkeypatch.setattr(r, "_stop_llama", lambda: stopped.append(True))
    monkeypatch.setattr(r, "_start_llm_proxy", lambda: None)
    monkeypatch.setattr(r, "_proxy_signature", lambda: ("x",))
    from da_server import models
    monkeypatch.setattr(models, "blocked_reason", lambda d: None)
    monkeypatch.delenv("THARAVU_LLM_UPSTREAM", raising=False)
    said = []
    r.ensure_model("p_oll", say=said.append)
    assert stopped == [True] and any("put away to make room" in s for s in said)


def test_the_api_passes_ollama_errors_on(fake, monkeypatch):
    api = TestClient(ui_api.create_app())
    r = api.post("/api/ollama/add", json={"name": "gemma3:12b"})
    assert r.status_code == 400 and "does not call tools" in r.json()["detail"]
    st = api.get("/api/ollama").json()
    assert st["running"] and {m["name"] for m in st["models"]} >= {"gpt-oss:latest", "gemma3:12b"}


# ---------------------------------------------------------------------------------------------- benchmarks
class FakeProc:
    def __init__(self, log, lines):
        self.log, self.lines, self.pid, self.done = log, lines, 4242, False

    def poll(self):
        if not self.done:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write("\n".join(self.lines) + "\n")
            self.done = True
            return None
        return 0

    def terminate(self):
        self.done = True


def test_a_benchmark_stops_the_runtime_and_starts_it_again(monkeypatch):
    from da_server import runtime as rt_mod
    rt = rt_mod.runtime()
    calls = []
    monkeypatch.setattr(rt, "state", "running")
    monkeypatch.setattr(rt, "turn", None)
    monkeypatch.setattr(rt, "stop", lambda: calls.append("stop"))
    monkeypatch.setattr(rt, "start_async", lambda: calls.append("start"))
    started = {}

    def fake_start(action, req, log):
        started.update(action=action, req=req)
        return FakeProc(log, ['{"plan_id": "plan_test1"}', json.dumps({"ok": True, "plan_id": "plan_test1", "leaderboard": []})])
    monkeypatch.setattr(llmdyno_bridge, "start", fake_start)
    monkeypatch.setattr(llmdyno_bridge, "ask", lambda action, req, timeout=0: {"ok": True, "status": "done", "runs": [], "leaderboard": [{"rank": 1}]})
    monkeypatch.setattr(bench, "_job", None)
    j = bench.start(["prof_a"], ["pi", "opencode"])
    assert j["state"] == "running" and calls == ["stop"]
    assert started["action"] == "bench" and started["req"]["benchmarks"] == list(bench.BENCHMARKS)
    with pytest.raises(ValueError, match="already running"):
        bench.start(["prof_a"])
    t0 = time.time()
    while bench._job["state"] == "running" and time.time() - t0 < 15:
        time.sleep(0.2)
    s = bench.status()
    assert s["state"] == "done" and s["plan_id"] == "plan_test1" and s["plan"]["leaderboard"] == [{"rank": 1}]
    assert calls == ["stop", "start"]                                               # the runtime came back
    with pytest.raises(ValueError, match="no such harness"):
        bench.start(["prof_a"], ["codex"])
    with pytest.raises(ValueError, match="at least one model"):
        bench.start([])
    (config.STATE / "bench.json").unlink(missing_ok=True)


def test_impossible_speed_projections_are_dropped():
    from da_server.llmdyno_helper import _plausible_speed
    specs = {"gpus": [{"bandwidth_gbs": 960}, {"bandwidth_gbs": None}]}
    ok = _plausible_speed({"quant": "UD-IQ3_XXS", "size_bytes": 11.2e9, "decode_tps": 56.6}, "dense", specs)
    assert ok["decode_tps"] == 56.6 and "speed_note" not in ok
    gemma = _plausible_speed({"quant": "Q8_0", "size_bytes": 12.7e9, "decode_tps": 3626.4}, "dense", specs)
    assert gemma["decode_tps"] is None and "at most about 83" in gemma["speed_note"]
    moe = _plausible_speed({"quant": "Q2", "size_bytes": 13e9, "decode_tps": 343.8}, "moe", specs)
    assert moe["decode_tps"] is None and "at most about 200" in moe["speed_note"]
    assert _plausible_speed(None, "dense", specs) is None
