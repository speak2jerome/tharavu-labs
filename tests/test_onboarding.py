"""The first run (R-023 Phase G): its state (an installation from before counts as done), what a step saves, the checks
of this computer, the recommendation from a quick fit, and the user's name given to the analyst."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from da_server import config, guides, models, onboarding, ui_api
from da_server.sessions import store


@pytest.fixture()
def clean_settings():
    keep = {k: config.settings().get(k) for k in ("user_name", "onboarding", "profile")}
    yield
    config.save_settings(keep)


def test_state_and_saving(clean_settings, monkeypatch):
    config.save_settings({"onboarding": None, "user_name": "", "profile": None})
    monkeypatch.setattr(onboarding, "_has_chats", lambda: False)
    assert onboarding.state()["done"] is False                                  # a fresh installation
    s = onboarding.save({"user_name": "  Sam   Rao ", "choice": {"harness": "pi"}})
    assert s["user_name"] == "Sam Rao" and s["onboarding"]["choice"] == {"harness": "pi"} and not s["done"]
    assert onboarding.save({"done": True})["done"]
    assert onboarding.save({"done": False})["done"] is False                  # "Run setup again"
    config.save_settings({"onboarding": None, "profile": "Some model"})
    monkeypatch.setattr(onboarding, "_has_chats", lambda: True)
    st = onboarding.state()
    assert st["done"] and st["existing"]                                       # set up before onboarding existed


def test_the_analyst_is_told_the_users_name(clean_settings):
    config.save_settings({"user_name": "Sam"})
    assert "## Who you work for\n\nThe user's name is Sam." in guides.standing(None)
    config.save_settings({"user_name": ""})
    assert "Who you work for" not in guides.standing(None)


def test_checks_say_what_to_do(monkeypatch):
    from da_server import ollama, sandbox
    monkeypatch.setattr(sandbox, "docker_version", lambda: None)
    monkeypatch.setattr(models, "available", lambda: (False, "LLMDyno is not installed"))
    monkeypatch.setattr(models, "specs", lambda: {"cpu": "Test CPU"})
    monkeypatch.setattr(ollama, "status", lambda: {"running": False, "version": None, "url": ""})
    c = onboarding.checks()
    items = {i["id"]: i for i in c["items"]}
    assert not items["docker"]["ok"] and "Docker" in items["docker"]["fix"]
    assert not items["llmdyno"]["ok"] and "llmdyno setup" in items["llmdyno"]["fix"]
    assert items["ollama"]["optional"] and items["ollama"]["ok"]
    assert c["ready"] is False and c["machine"] == {"cpu": "Test CPU"}


FIT = {"candidates": [
    {"repo": "org/Too-Big-GGUF", "family": "Too Big", "best": {"quant": "Q2_K", "size_bytes": 9e10, "verdict": "spill", "decode_tps": 3}},
    {"repo": "org/Good-GGUF", "family": "Good 27B", "why": "best in the benchmarks", "best": {"quant": "IQ3_XXS", "size_bytes": 1.1e10, "verdict": "fits", "decode_tps": 54}},
]}


def test_the_recommendation(monkeypatch):
    monkeypatch.setattr(models, "overview", lambda fresh=False: {"profiles": []})
    r = onboarding.recommend(FIT)
    assert r["model"]["kind"] == "download" and r["model"]["repo"] == "org/Good-GGUF" and r["model"]["quant"] == "IQ3_XXS"
    assert r["harness"] == "pi" and any("54 tokens a second" in x for x in r["reasons"])
    monkeypatch.setattr(models, "overview", lambda fresh=False: {"profiles": [
        {"id": "prof_g", "name": "Good 27B 64k", "kind": "local", "model_status": "ready", "repo": "org/Good-GGUF", "quant": "IQ3_XXS"}]})
    r = onboarding.recommend(FIT)
    assert r["model"] == {"kind": "profile", "profile": "prof_g", "name": "Good 27B 64k", "repo": "org/Good-GGUF", "quant": "IQ3_XXS"}
    assert "already on this computer" in r["reasons"][0]
    r = onboarding.recommend({"candidates": [FIT["candidates"][0]]})
    assert r["model"] is None and "cloud model" in r["reasons"][0]
    # a model that fits but that the llama.cpp here cannot load yet (LLMDyno 0.7's check) is passed over
    monkeypatch.setattr(models, "overview", lambda fresh=False: {"profiles": []})
    newer = {"repo": "org/Newer-GGUF", "family": "Newer", "kind": "dense", "downloaded": False,
             "best": {"quant": "Q4", "size_bytes": 9e9, "verdict": "fits", "decode_tps": 60.0, "headroom_mib": 2000, "warnings": [], "llama_cpp_ok": False}}
    r = onboarding.recommend({"candidates": [newer, *FIT["candidates"]]})
    assert r["model"]["repo"] == "org/Good-GGUF", "not the one llama.cpp cannot load"


def test_the_api(clean_settings, monkeypatch):
    api = TestClient(ui_api.create_app())
    assert api.put("/api/onboarding", json={"user_name": "Ana", "done": True}).json()["done"]
    got = api.get("/api/onboarding").json()
    assert got["user_name"] == "Ana" and got["done"]
    from da_server import bench
    monkeypatch.setattr(bench, "quick_fit", lambda ctx=65536, limit=6, free_gpu=True: {**FIT, "note": None, "ctx": ctx})
    monkeypatch.setattr(models, "overview", lambda fresh=False: {"profiles": []})
    r = api.post("/api/onboarding/recommend", json={}).json()
    assert r["model"]["repo"] == "org/Good-GGUF" and r["fit"]["ctx"] == 65536
    assert store() is not None
