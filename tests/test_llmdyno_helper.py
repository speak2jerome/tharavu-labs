"""The bridge to LLMDyno (da_server/llmdyno_helper.py) against a stand-in for LLMDyno's public API 1.x, so that it runs
everywhere, without LLMDyno. tests/test_models.py runs the same bridge against the real LLMDyno where it is installed.

What is checked: the bridge refuses an LLMDyno whose public API is not 1.x, with what to install; Profile.launch_spec
becomes the answer the gateway reads (local and cloud); the keys a vault hands over reach LLMDyno through
session_keys and only for the call; the proxy is started with LLMDyno's settings under the gateway's own."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import types
from pathlib import Path

import pytest

from da_server import llmdyno_helper as helper

KEY = "sk-test-helper-5f5f5f5f5f5f"


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


class Obj(dict):
    """Like LLMDyno's objects for stored things: obj["field"], .to_dict(), .refresh()."""

    def to_dict(self):
        return dict(self)

    def refresh(self):
        return self

    @property
    def id(self):
        return self["id"]


def spec_local(**over) -> dict:
    s = {"spec_version": 1, "llmdyno_version": "0.7.0", "kind": "local", "api_style": "openai-chat", "model_name": "local-model",
         "local": {"model_path": "C:/m/q.gguf", "model_exists": True, "model": "Q-27B", "quant": "IQ3_XXS",
                   "server": {"args": ["llama-server", "-m", "C:/m/q.gguf"], "error": None, "host": "127.0.0.1", "port": 18180, "llama_dir": "C:/l"},
                   "llama_cpp": {"supported": True, "checked": ["qwen35"], "missing": []}},
         "provider": None, "thinking": None, "effort": None,
         "proxy": {"upstream": "http://host.docker.internal:18180", "ledger_dir": "C:/d/ledgers",
                   "env": {"UPSTREAM": "http://host.docker.internal:18180", "COMPAT_LOCAL": "1", "ANTHROPIC_THINKING": "", "EFFORT": "",
                           "LEDGERS": "[]", "EXTRA_HEADERS": "{}"}},
         "profile": {"id": "prof_l", "name": "Local", "kind": "local", "params": {"ctx": 65536}, "pricing": {}, "remote_model": None,
                     "ctx": 65536, "max_tokens": 16384},
         "harness": {"id": "pi", "name": "Pi", "version": "1.4.0", "image": "llmdyno-harness-pi:1.4.0", "api_style": "openai-chat", "apis": ["openai-chat"],
                     "multi_stage": "resume", "tool_style": "native", "home": "/home/agent", "workspace": "/workspace", "files": {"a": "b"}, "env": {},
                     "command_first": "pi -- \"$PROMPT\"", "command_continue": "pi --continue -- \"$PROMPT\""}}
    for k, v in over.items():
        s[k] = v
    return s


def spec_cloud(vendor="anthropic", headers=None) -> dict:
    s = spec_local()
    s.update(kind="cloud", api_style="anthropic", model_name="claude-haiku-5-5", local=None, thinking="adaptive", effort="medium",
             provider={"id": "prov_a", "name": "Anthropic", "vendor": vendor, "budget_usd": 10.0, "spent_usd": 1.5})
    s["proxy"] = {"upstream": "https://api.anthropic.com", "ledger_dir": "C:/d/ledgers", "key": KEY,
                  "env": {"UPSTREAM": "https://api.anthropic.com", "API_STYLE": "anthropic", "COMPAT_LOCAL": "0", "ANTHROPIC_THINKING": "adaptive",
                          "EFFORT": "medium", "LEDGERS": json.dumps([{"name": "provider_prov_a", "budget": 10.0}]),
                          "EXTRA_HEADERS": json.dumps(headers or {}), "PRICE_INPUT": "0.1"}}
    s["profile"] = {"id": "prof_c", "name": "Haiku", "kind": "cloud", "params": {"reasoning_effort": "medium"}, "pricing": {"input": 0.1, "output": 0.5},
                    "remote_model": "claude-haiku-5-5", "ctx": 100000, "max_tokens": 16000}
    return s


@pytest.fixture
def dyno(monkeypatch):
    """A stand-in `llmdyno` with API 1.0; `dyno.spec` is what launch_spec answers (or raises)."""
    m = types.ModuleType("llmdyno")
    m.__version__, m.API_VERSION = "0.7.0", "1.0"
    m.NotFoundError, m.ConflictError = NotFoundError, ConflictError
    m.spec = spec_local()
    m.keys_seen = []              # the keys LLMDyno had while launch_spec ran
    m.held = {}

    class Profile(Obj):
        def launch_spec(self, harness="pi", *, proxy="llmdyno-proxy", session_id="llmdyno", port=None, include_key=False):
            m.keys_seen.append(dict(m.held))
            if isinstance(m.spec, Exception):
                raise m.spec
            s = json.loads(json.dumps(m.spec))
            if not include_key:
                s["proxy"].pop("key", None)
            return s

    profiles = [Profile(id="prof_l", name="Local", kind="local", params={"ctx": 65536}, model_id="m1"),
                Profile(id="prof_sample_1", name="Sample", kind="local", params={}),
                Profile(id="prof_c", name="Haiku", kind="cloud", params={}, provider_id="prov_a", remote_model="claude-haiku-5-5")]

    def profile(ref):
        hit = [p for p in profiles if ref in (p["id"], p["name"])]
        if not hit:
            raise NotFoundError(ref)
        return hit[0]

    @contextlib.contextmanager
    def session_keys(keys):
        for pid in keys:                     # as LLMDyno 0.7 does: a key for a provider it does not have is refused
            if pid not in {p["id"] for p in m.list_providers()}:
                raise Exception(f"no provider {pid!r} to give a key to")
        m.held = dict(keys)
        try:
            yield
        finally:
            m.held = {}

    m.profile, m.list_profiles, m.session_keys = profile, lambda kind=None: profiles, session_keys
    m.list_providers = lambda vendor=None: [Obj(id="prov_a", name="Anthropic", vendor="anthropic", has_key=True, key_source="dpapi", headers={"x-w": "1"},
                                                models_cache=["claude-haiku-5-5"], last_check={"ok": True})]
    m.list_models = lambda status=None: [Obj(id="m1", name="Q-27B", repo="u/q", quant="IQ3_XXS", status="downloading", size_bytes=10_000,
                                             progress=0.25, meta={"n_params": 27_300_000_000, "arch": "qwen35"})]
    m.vendors = lambda: [{"id": v, "name": v.title(), "base_url": None, "api_style": "openai-chat", "styles": {}, "keys_url": None, "notes": ""}
                         for v in ("openai", "anthropic", "custom", "litellm")]
    m.list_harnesses = lambda ready=None: [Obj(id="pi", name="Pi", version="1.4.0", apis=["openai-chat"], builtin=True),
                                           Obj(id="mine", name="Mine", version="0", apis=[], builtin=False)]
    m.machine = lambda refresh=False: {"os": {"name": "Windows 11"}, "cpu": {"name": "Ryzen", "threads": 24}, "ram_gb": 61.6,
                                       "primary_gpu": {"vram_gb": 16}, "gpus": [{"name": "RTX 5080", "vram_gb": 15.9, "bandwidth_gbs": 960}],
                                       "docker": {"buildx": "v0.35"}, "notes": []}
    m.model = lambda ref: Obj(id="m1", contexts=None) if False else types.SimpleNamespace(
        contexts=lambda: [{"ctx": 32768, "gpu_total": 13_000}, {"ctx": 65536, "gpu_total": 15_800}])
    monkeypatch.setitem(sys.modules, "llmdyno", m)
    return m


def run_main(action: str, request: dict, monkeypatch) -> dict:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        helper.main(["helper", action])
    return json.loads(out.getvalue())


# ---------------------------------------------------------------------------------------------- the API's version
@pytest.mark.parametrize("api", [None, "0.9", "2.0"])
def test_an_llmdyno_whose_public_api_is_not_1_is_refused_with_what_to_install(dyno, monkeypatch, api):
    if api is None:
        del dyno.API_VERSION                     # LLMDyno 0.6 had no public API version at all
        dyno.__version__ = "0.6.3"
    else:
        dyno.API_VERSION = api
    r = run_main("paths", {}, monkeypatch)
    assert r["ok"] is False and r["too_old"] is True
    assert "needs LLMDyno 0.7 or later" in r["error"] and "uv tool upgrade llmdyno" in r["error"], r["error"]


# ---------------------------------------------------------------------------------------------- running a profile
def test_a_local_profile_is_described_from_its_launch_spec(dyno):
    d = helper.describe({"profile": "Local", "harness": "pi", "session_id": "s1", "proxy": "tharavu-llm"})
    assert d["ok"] and d["kind"] == "local" and d["spec_version"] == 1
    assert d["server"] == {"args": ["llama-server", "-m", "C:/m/q.gguf"], "port": 18180, "host": "127.0.0.1", "llama_dir": "C:/l"}
    assert d["profile"]["model_path"] == "C:/m/q.gguf" and d["profile"]["ctx"] == 65536 and d["upstream"] == "http://host.docker.internal:18180"
    assert d["harness"]["command_first"].startswith("pi") and "workspace" not in d["harness"] and d["proxy_env"]["COMPAT_LOCAL"] == "1"
    assert "key" not in d


@pytest.mark.parametrize("change,says", [
    (lambda s: s["local"].update(model_exists=False), "model file missing: C:/m/q.gguf"),
    (lambda s: s["local"]["server"].update(args=None, error="llama.cpp is not installed"), "llama.cpp is not installed"),
    (lambda s: s["local"].update(llama_cpp={"supported": False, "missing": ["qwen4"], "note": "needs b13100"}), "llmdyno update-llama-cpp"),
])
def test_a_local_profile_that_cannot_run_says_why(dyno, change, says):
    change(dyno.spec)
    d = helper.describe({"profile": "Local", "harness": "pi"})
    assert d["ok"] is False and says in d["error"], d


def test_a_cloud_profile_is_described_with_its_key_budgets_headers_and_claudes_thinking(dyno):
    dyno.spec = spec_cloud(headers={"anthropic-workspace-id": "wrk_1"})
    d = helper.describe({"profile": "prof_c", "harness": "pi", "provider_headers": {"prov_a": {"x-route": "eu"}}})
    assert d["ok"] and d["kind"] == "cloud" and d["key"] == KEY
    assert d["thinking"] == "adaptive" and d["effort"] == "medium" and d["profile"]["thinking"] == "adaptive"
    assert d["proxy_env"]["ANTHROPIC_THINKING"] == "adaptive" and d["proxy_env"]["EFFORT"] == "medium"
    assert KEY not in json.dumps(d["proxy_env"]) and KEY not in json.dumps(d["harness"]) and KEY not in json.dumps(d["profile"])
    assert d["ledgers"] == [{"name": "provider_prov_a", "budget": 10.0}] and d["prices"] == {"input": 0.1, "output": 0.5}
    assert d["extra_headers"] == {"anthropic-workspace-id": "wrk_1", "x-route": "eu"}, "LLMDyno's headers and the gateway's"
    assert d["profile"]["provider"]["spent_usd"] == 1.5


def test_openrouter_is_told_who_is_calling(dyno):
    dyno.spec = spec_cloud(vendor="openrouter")
    d = helper.describe({"profile": "prof_c", "harness": "pi"})
    assert d["extra_headers"]["X-Title"] == "Tharavu Labs" and "HTTP-Referer" in d["extra_headers"]


def test_a_cloud_profile_with_no_key_says_where_to_add_one(dyno):
    dyno.spec = ConflictError("no API key is saved for Anthropic")
    d = helper.describe({"profile": "prof_c", "harness": "pi"})
    assert d["ok"] is False and d["error"] == "no API key is saved for Anthropic: add it under Models → Providers"


def test_a_profile_that_is_gone_lists_the_ones_there_are(dyno, monkeypatch):
    r = run_main("describe", {"profile": "Nope", "harness": "pi"}, monkeypatch)
    assert r["ok"] is False and "there is no model 'Nope' any more" in r["error"] and "Local, Haiku" in r["error"] and "Sample" not in r["error"]


# ---------------------------------------------------------------------------------------------- keys from a vault
def test_keys_handed_over_reach_llmdyno_for_that_call_only(dyno, monkeypatch):
    dyno.spec = spec_cloud()
    r = run_main("describe", {"profile": "prof_c", "harness": "pi", "_keys": {"prov_a": KEY, "prov_empty": "", "prov_gone": "sk-old"}}, monkeypatch)
    assert r["ok"] and dyno.keys_seen[-1] == {"prov_a": KEY}, "by provider id; empty ones, and ones of providers LLMDyno has not, left out"
    assert dyno.held == {}, "and dropped when the call ends"
    run_main("describe", {"profile": "prof_c", "harness": "pi"}, monkeypatch)
    assert dyno.keys_seen[-1] == {}, "no _keys: LLMDyno uses its own store"


# ---------------------------------------------------------------------------------------------- what there is
def test_the_overview_comes_from_the_public_lists(dyno):
    o = helper.overview({})
    assert o["version"] == "0.7.0" and o["api_version"] == "1.0"
    assert [p["name"] for p in o["profiles"]] == ["Local", "Haiku"], "LLMDyno's sample profiles are left out"
    assert {v["id"]: v["key_optional"] for v in o["vendors"]} == {"openai": False, "anthropic": False, "custom": True, "litellm": True}
    assert [h["id"] for h in o["harnesses"]] == ["pi"], "LLMDyno's own harnesses, not ones made elsewhere"
    prov = o["providers"][0]
    assert prov["headers"] == {"x-w": "1"} and prov["key_source"] == "dpapi" and prov["last_test"] == {"ok": True}
    m = o["models"][0]
    assert m["downloaded_bytes"] == 2500 and m["params_b"] == 27.3 and m["arch"] == "qwen35", "a fraction of the size; the header's numbers"
    assert "thinking" not in o["profiles"][1], "the effort setting reaches every model now: nothing to warn about"


def test_specs_come_from_the_machine_summary(dyno):
    s = helper.specs({})
    assert s["cpu"] == "Ryzen" and s["threads"] == 24 and s["gpus"][0] == {"name": "RTX 5080", "vram_gb": 15.9, "bandwidth_gbs": 960}


def test_a_fit_for_settings_not_yet_saved_has_a_fallback(dyno):
    """U-7: no public call checks a model on disk with settings that are not a profile yet. Without LLMDyno's own
    check (here: the stand-in has none) the answer is an estimate from the public memory table, and says so."""
    r = helper.profile_check({"model_id": "m1", "params": {"ctx": 60000}})
    c = r["check"]
    assert c["approximate"] and c["ctx"] == 65536 and c["gpu_total_mib"] == 15_800 and c["verdict"] == "tight", c


# ---------------------------------------------------------------------------------------------- the proxy
def test_the_proxy_starts_with_llmdyno_settings_under_the_gateways_own(monkeypatch, tmp_path):
    from da_server import sandbox
    seen = {}

    def fake_sh(args, *a, **k):
        if "--env-file" in args:
            seen["env"] = dict(line.split("=", 1) for line in Path(args[args.index("--env-file") + 1]).read_text(encoding="utf-8").splitlines())
        return types.SimpleNamespace(returncode=0, stdout="proxy : listening", stderr="")

    monkeypatch.setattr(sandbox, "sh", fake_sh)
    monkeypatch.setattr(sandbox, "remove", lambda name: None)
    monkeypatch.setattr(sandbox, "container_state", lambda name: "running")
    settings = {"ANTHROPIC_THINKING": "adaptive", "EFFORT": "high", "UPSTREAM": "https://elsewhere", "UPSTREAM_API_KEY": "not-this-one",
                "PRICE_INPUT": "99", "NEW_IN_A_LATER_LLMDYNO": "1"}
    sandbox.start_proxy("tharavu-llm", "https://api.anthropic.com", tmp_path, str(tmp_path), transcript=True, api_style="anthropic", key=KEY,
                        prices={"input": 0.1}, settings=settings)
    env = seen["env"]
    assert env["ANTHROPIC_THINKING"] == "adaptive" and env["EFFORT"] == "high" and env["NEW_IN_A_LATER_LLMDYNO"] == "1"
    assert env["UPSTREAM"] == "https://api.anthropic.com" and env["PRICE_INPUT"] == "0.1", "the gateway's own values win"
    assert env["UPSTREAM_API_KEY"] == KEY, "the key is the one handed to the proxy, never one from the settings"
