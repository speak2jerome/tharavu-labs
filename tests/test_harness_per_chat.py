"""A harness per chat (R-022): the choice is stored and checked, offered from LLMDyno's catalog, and a harness that joins
a chat part-way is handed what was said in the turns it did not run. The turns themselves on each harness, in the real
sandbox, are in test_runtime.py (test_a_chat_can_change_harness)."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from da_server import config, models, runtime as rt_mod
from da_server.runtime import Runtime, exchanges, handover_text
from da_server.sessions import store
from da_server.ui_api import create_app


@pytest.fixture(scope="module")
def ui():
    return TestClient(create_app())


CATALOG = [{"id": "pi", "name": "Pi", "version": "1.4.0"}, {"id": "opencode", "name": "OpenCode", "version": "1.19.4"},
           {"id": "codex", "name": "Codex CLI", "version": "0.164.0"}, {"id": "qwen-code", "name": "Qwen Code", "version": "0.26.1"}]


def test_a_chat_keeps_its_harness(ui):
    chat = ui.post("/api/sessions", json={"title": "On OpenCode", "harness": "opencode"}).json()
    assert chat["harness"] == "opencode"
    assert store().get(chat["id"])["harness"] == "opencode"
    assert ui.patch(f"/api/sessions/{chat['id']}", json={"harness": "qwen-code"}).json()["harness"] == "qwen-code"
    assert ui.patch(f"/api/sessions/{chat['id']}", json={"title": "Renamed"}).json()["harness"] == "qwen-code"   # untouched
    assert ui.patch(f"/api/sessions/{chat['id']}", json={"harness": None}).json()["harness"] is None              # the default again
    assert ui.patch(f"/api/sessions/{chat['id']}", json={"harness": ""}).json()["harness"] is None
    assert ui.post("/api/sessions", json={}).json()["harness"] is None


def test_only_the_offered_harnesses_are_accepted(ui):
    r = ui.post("/api/sessions", json={"harness": "codex"})          # in LLMDyno, not tested in the Studio
    assert r.status_code == 400 and "pi" in r.json()["detail"]
    chat = ui.post("/api/sessions", json={}).json()
    assert ui.patch(f"/api/sessions/{chat['id']}", json={"harness": "no-such"}).status_code == 400
    assert store().get(chat["id"])["harness"] is None


def test_the_choices_come_from_the_catalog_default_first(ui, monkeypatch):
    monkeypatch.setattr(models, "overview", lambda *a, **k: {"harnesses": CATALOG, "profiles": []})
    old = config.settings().get("harness")
    try:
        config.save_settings({"harness": "opencode"})
        got = ui.get("/api/harnesses/choices").json()
        assert [h["id"] for h in got] == ["opencode", "pi", "qwen-code"]            # codex is not offered
        assert got[0]["default"] and not any(h["default"] for h in got[1:])
        assert all(h["hint"] and h["name"] and h["version"] for h in got)
        config.save_settings({"harness": None})
        assert [h["id"] for h in ui.get("/api/harnesses/choices").json()][0] == "pi"   # no setting: Pi
    finally:
        config.save_settings({"harness": old})


def _turn(sid: str, n: int, asked: str, answer: str | None, aux_text: str = "") -> None:
    s = store()
    s.append(sid, "turn_start", turn=n, text=asked)
    if aux_text:                                       # a side request (a title, a summary) is not the answer
        s.append(sid, "message_start", turn=n, msg=f"t{n}a", conv="aux", aux=True, main=False)
        s.append(sid, "block_start", msg=f"t{n}a", index="0", kind="text")
        s.append(sid, "block_delta", msg=f"t{n}a", index="0", text=aux_text)
        s.append(sid, "message_end", msg=f"t{n}a", finish="stop")
    s.append(sid, "message_start", turn=n, msg=f"t{n}m1", conv="c", aux=False, main=True)
    s.append(sid, "block_start", msg=f"t{n}m1", index="0", kind="thinking")
    s.append(sid, "block_delta", msg=f"t{n}m1", index="0", text="private reasoning")
    s.append(sid, "block_start", msg=f"t{n}m1", index="1", kind="tool_call", name="bash", id=f"call{n}")
    s.append(sid, "block_delta", msg=f"t{n}m1", index="1", text='{"command": "da sql \\"select 1\\""}')
    s.append(sid, "message_end", msg=f"t{n}m1", finish="tool_calls")
    if answer is not None:
        s.append(sid, "message_start", turn=n, msg=f"t{n}m2", conv="c", aux=False, main=True)
        s.append(sid, "block_start", msg=f"t{n}m2", index="0", kind="text")
        for part in (answer[: len(answer) // 2], answer[len(answer) // 2:]):
            s.append(sid, "block_delta", msg=f"t{n}m2", index="0", text=part)
        s.append(sid, "message_end", msg=f"t{n}m2", finish="stop")
    s.append(sid, "turn_end", turn=n, status="done" if answer is not None else "stopped")


def test_exchanges_are_the_questions_and_the_final_answers():
    sid = store().create()["id"]
    _turn(sid, 1, "Fee income by region for H1?", "West leads with 2.55M.", aux_text="Fee income by region")
    _turn(sid, 2, "And against target?", None)
    ex = exchanges(sid)
    assert ex[1] == {"asked": "Fee income by region for H1?", "answer": "West leads with 2.55M."}
    assert ex[2] == {"asked": "And against target?", "answer": ""}


def test_the_handover_names_the_turns_and_leaves_out_the_working():
    sid = store().create()["id"]
    _turn(sid, 1, "Fee income by region for H1?", "West leads with 2.55M.")
    _turn(sid, 2, "And against target?", None)
    _turn(sid, 3, "Chart it", "Saved outputs/fees.png.")
    text = handover_text(sid, [1, 2], "OpenCode")
    assert "you now run on OpenCode" in text and text.endswith("[The user's new message:]\n\n")
    assert "### Turn 1" in text and "West leads with 2.55M." in text and "### Turn 2" in text
    assert "(no answer: the turn was stopped or failed)" in text
    assert "Chart it" not in text                                  # turn 3 was not asked for
    assert "private reasoning" not in text and "select 1" not in text
    assert handover_text(sid, [], "Pi") == "" and handover_text(sid, [9], "Pi") == ""


def test_a_long_handover_keeps_the_newest_turns(monkeypatch):
    monkeypatch.setattr(rt_mod, "HANDOVER_MAX_CHARS", 1200)
    sid = store().create()["id"]
    for n in range(1, 9):
        _turn(sid, n, f"Question {n}", f"Answer {n} " + "x" * 300)
    text = handover_text(sid, list(range(1, 9)), "Pi")
    assert "### Turn 8" in text and "### Turn 1\n" not in text
    assert "earlier turns left out for length" in text
    long = store().create()["id"]
    _turn(long, 1, "Q", "y" * 9000)
    assert len(handover_text(long, [1], "Pi")) < 4000             # one answer is cut, not the whole handover dropped


def _rt(hid: str) -> Runtime:
    r = Runtime()
    r.desc = {"harness": {"id": hid, "name": hid}, "profile": {"id": "p", "name": "p"}, "kind": "local"}
    return r


def test_which_harness_has_seen_which_turn():
    sid = store().create()["id"]
    (config.SANDBOX_HOME / sid / ".turn").mkdir(parents=True)
    pi, oc = _rt("pi"), _rt("opencode")
    assert Runtime.harness_turns(sid, 1) == {}
    assert pi._catch_up(sid, 1) == (True, [])                    # a new chat: nothing to hand over
    Runtime._record_harness(sid, 1, "pi")
    Runtime._record_harness(sid, 2, "pi")
    assert oc._catch_up(sid, 3) == (True, [1, 2])                # OpenCode joins: both turns handed over, a first command
    Runtime._record_harness(sid, 3, "opencode")
    assert pi._catch_up(sid, 4) == (False, [3])                  # back to Pi: it continues, and is told about turn 3 only
    Runtime._record_harness(sid, 4, "pi")
    assert oc._catch_up(sid, 5) == (False, [4])
    assert pi._catch_up(sid, 5) == (False, [])
    rec = json.loads((config.SANDBOX_HOME / sid / ".turn" / "harnesses.json").read_text(encoding="utf-8"))
    assert rec == {"by_turn": {"1": "pi", "2": "pi", "3": "opencode", "4": "pi"}}


def test_a_chat_from_before_ran_on_the_default_harness():
    sid = store().create()["id"]
    d = config.SANDBOX_HOME / sid / ".turn"
    d.mkdir(parents=True)
    (d / "started").write_text("1", encoding="utf-8")            # what a chat's home held before harnesses per chat
    old = config.settings().get("harness")
    try:
        config.save_settings({"harness": "pi"})
        assert Runtime.harness_turns(sid, 4) == {1: "pi", 2: "pi", 3: "pi"}
        assert _rt("pi")._catch_up(sid, 4) == (False, [])
        assert _rt("qwen-code")._catch_up(sid, 4) == (True, [1, 2, 3])
        Runtime._record_harness(sid, 4, "qwen-code")
        assert Runtime.harness_turns(sid, 5) == {1: "pi", 2: "pi", 3: "pi", 4: "qwen-code"}
    finally:
        config.save_settings({"harness": old})


def test_qwen_codes_own_memory_is_off_in_the_chats_home():
    """Qwen Code's memory helper ran after every turn (UC-28: 210 s for a chart); the Studio has its own memory."""
    sid = store().create()["id"]
    r = Runtime()
    settings = {"model": {"name": "local-model"}, "memory": {"enableTeamMemory": False}}
    r.desc = {"harness": {"id": "qwen-code", "name": "Qwen Code", "home": "/home/agent", "env": {},
                          "files": {".qwen/settings.json": json.dumps(settings)},
                          "command_first": "qwen -p \"$PROMPT\"", "command_continue": "qwen -c -p \"$PROMPT\""}}
    r._prepare_home(sid, "hello", True)
    got = json.loads((config.SANDBOX_HOME / sid / ".qwen" / "settings.json").read_text(encoding="utf-8"))
    assert got["memory"] == {"enableTeamMemory": False, "enableManagedAutoMemory": False, "enableManagedAutoDream": False}
    assert got["model"] == {"name": "local-model"}                          # the rest is LLMDyno's, untouched
    r.desc["harness"].update(id="pi", files={".pi/agent/settings.json": "{\"x\": 1}"})
    r._prepare_home(sid, "hello", True)
    assert json.loads((config.SANDBOX_HOME / sid / ".pi" / "agent" / "settings.json").read_text(encoding="utf-8")) == {"x": 1}


def test_qwen_codes_result_lines_are_not_failures():
    """Qwen Code reports every command with "Error: (none)" and "Exit Code: 0"; the brakes took those for failures and
    stopped a turn after nine successful commands of one kind (T-067)."""
    from da_server.watchdog import FAILED
    ok = "Command: da status\nDirectory: (root)\nOutput: ok: status\nError: (none)\nExit Code: 0\nSignal: (none)"
    bad = "Command: da sql \"select x\"\nDirectory: (root)\nOutput: \nError: no such column: x\nExit Code: 1\nSignal: (none)"
    exit_only = "Command: python3 a.py\nDirectory: (root)\nOutput: (empty)\nError: (none)\nExit Code: 2"
    assert not FAILED.search(ok)
    assert FAILED.search(bad) and FAILED.search(exit_only)
    assert FAILED.search("error: no such table") and FAILED.search("ok\nERROR: refused")          # as before
    assert FAILED.search("Command exited with code 1") and FAILED.search("Traceback (most recent call last):\n")


def test_condensed_is_said_only_when_the_history_was_condensed():
    from da_server.runtime import Turn
    sid = store().create()["id"]
    turn = Turn(Runtime(), sid, 1, "q")

    def req(seq, n, **kw):
        turn.on_transcript({"ev": "request", "seq": seq, "conv": "c1", "tools": ["bash"], "n_messages": n, "new": [], **kw})

    req(1, 2, new_conv=True, system="sys")
    req(2, 4)
    req(3, 6, reset=True, kept=3)            # only the last message changed (Qwen Code's reminder moved): nothing said
    req(4, 8, reset=True, kept=5)
    req(5, 3, reset=True, kept=1)            # most of it replaced: condensed
    said = [e["text"] for e in store().events(sid) if e["type"] == "notice"]
    assert said == ["Earlier messages were condensed to free up context."]


def test_only_another_harness_is_described_again_with_the_scripted_model(monkeypatch):
    """With the scripted model (tests), a chat's harness still changes what runs the turn."""
    asked = []
    monkeypatch.setenv("THARAVU_LLM_UPSTREAM", "http://example.invalid")
    r = _rt("pi")
    monkeypatch.setattr(r, "_describe", lambda profile, harness=None: asked.append((profile, harness)) or
                        {"harness": {"id": harness, "name": harness}, "profile": {"id": profile, "name": profile}, "kind": "local"})
    monkeypatch.setattr(config, "settings", lambda: {"profile": "p", "harness": "pi"})
    r.ensure_model(None)
    assert asked == []                                            # the default harness is the one in use
    r.ensure_model(None, harness="opencode")
    assert asked == [("p", "opencode")] and r.desc["harness"]["id"] == "opencode"
    r.ensure_model("p", harness="opencode")
    assert len(asked) == 1
