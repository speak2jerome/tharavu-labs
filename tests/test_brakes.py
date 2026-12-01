"""The brakes on a turn (watchdog.py) and the task list (plans.py), without a model or a sandbox."""
from __future__ import annotations

import pytest

from da_server import commands, context, guides, watchdog
from da_server.runtime import command_text
from da_server.sessions import store
from da_server.watchdog import Watch, family

LIMITS = {"turn_max_minutes": 30, "turn_checkin_minutes": 8, "tool_max_seconds": 600, "stall_seconds": 300,
          "max_tool_calls": 150, "nudge_tool_calls": 45, "loop_repeat_limit": 4}


def watch(**over) -> Watch:
    return Watch({**LIMITS, **over})


def run(w: Watch, command: str, result: str = "ok: done", error: bool = False, n: int = 1) -> None:
    for i in range(n):
        cid = f"c{w.calls}_{i}"
        w.on_tool_call(cid, "bash", command)
        w.on_tool_result(cid, result, error)


# ------------------------------------------------------------------------------------------------ the watchdog
def test_a_normal_turn_is_left_alone():
    w = watch()
    for i in range(20):
        run(w, f"da sql 'SELECT {i}'")
    assert w.take_nudges() == [] and w.take_notices() == [] and w.tick() is None and w.wrap_up_at is None


def test_the_same_command_again_and_again_is_called_out_then_stopped(monkeypatch):
    w = watch()
    run(w, 'da pbi open "pbi/x.pbip"', n=3)
    assert w.take_nudges() == []
    run(w, 'da pbi   open  "pbi/x.pbip"')                     # whitespace does not make it a different command
    nudges = w.take_nudges()
    assert len(nudges) == 1 and "same command 4 times" in nudges[0] and "what blocks you" in nudges[0]
    assert [lvl for lvl, _ in w.take_notices()] == ["warn"]
    run(w, 'da pbi open "pbi/x.pbip"', n=3)
    assert w.take_nudges() == [] and w.wrap_up_at is None       # said once, not on every repeat
    run(w, 'da pbi open "pbi/x.pbip"')
    assert w.wrap_up_at is not None and "8 times" in w.stop_reason
    assert any(n.startswith("STOP NOW") for n in w.take_nudges())
    assert w.tick() is None                                     # grace period: not stopped yet
    monkeypatch.setattr(watchdog.time, "time", lambda: w.wrap_up_at + 1)
    assert "8 times" in w.tick()


def test_failures_in_a_row_and_failures_of_one_kind():
    w = watch()
    run(w, "da sql 'SELECT a'", "error: Binder Error: a", n=1)
    run(w, "da sql 'SELECT b'", "error: Binder Error: b", n=1)
    assert w.take_nudges() == []
    run(w, "python3 x.py", "Traceback (most recent call last):\n boom\nCommand exited with code 1")
    assert "three commands in a row have failed" in w.take_nudges()[0]
    run(w, "da status")                                         # a success resets the streak
    assert w.streak == 0
    w = watch()
    for i in range(5):
        run(w, f'da pbi open "pbi/v{i}.pbip"', "error: the report could not be opened\nCommand exited with code 1")
        run(w, f"da sql 'SELECT {i}'")
    said = " ".join(w.take_nudges())
    assert "`da pbi open` has now failed 5 times" in said
    for i in range(5, 9):
        run(w, f'da pbi open "pbi/v{i}.pbip"', "error: the report could not be opened")
        run(w, f"da sql 'SELECT {i}'")
    assert w.wrap_up_at is not None and "da pbi open" in w.stop_reason


def test_a_tool_call_stuck_inside_the_harness_stops_the_turn_and_says_what_hung(monkeypatch, tmp_path):
    """UC-16 with the real model: a command reading a named pipe was ended after its limit, twice; then the analyst
    used the harness's own file reader on the same pipe. That runs inside the harness: there is no process to end,
    and the turn sat silent for five minutes until the general stall rule fired."""
    clock = [1000.0]
    monkeypatch.setattr(watchdog.time, "time", lambda: clock[0])
    w = watch()
    run(w, "cat /tmp/status.txt", "(no output)\n\nCommand exited with code 143")
    w.on_tool_call("r1", "read", "/tmp/status.txt")                    # the built-in reader: no process appears
    clock[0] += 60
    assert w.tick(lambda: []) is None                                 # a minute is not yet proof
    clock[0] += 31
    reason = w.tick(lambda: [])
    assert reason and "did not return for 90 seconds" in reason and "read /tmp/status.txt" in reason and "no process" in reason

    pid_file = tmp_path / "pid"                                        # a shell command that runs long is not this case
    pid_file.write_text("100")
    w = Watch(LIMITS, pid_file)
    w.on_tool_call("c1", "bash", "python3 notes/fit.py")
    procs = [{"pid": 100, "ppid": 90, "pgid": 100, "seconds": 500, "cpu": 2.0, "mem_mb": 300, "command": "node pi"},
             {"pid": 200, "ppid": 100, "pgid": 200, "seconds": 200, "cpu": 99.0, "mem_mb": 300, "command": "python3 notes/fit.py"}]
    for _ in range(40):
        clock[0] += 5
        assert w.tick(lambda: procs) is None
    w.on_tool_result("c1", "done", False)

    w = watch()                                                        # nor is a harness that is busy talking to the model
    w.on_tool_call("e1", "edit", "notes/a.py")
    for _ in range(40):
        clock[0] += 5
        w.activity()                                                   # transcript records keep arriving (a compaction, say)
        assert w.tick(lambda: []) is None
    clock[0] += 91                                                     # then silence
    assert "edit notes/a.py" in w.tick(lambda: [])


def test_polling_is_not_a_loop_until_it_is_excessive():
    w = watch()
    for i in range(11):
        run(w, "da pbi status", f"ok: a report is open\npage: {i}")      # same command, the answer changes
    assert w.take_nudges() == [] and w.wrap_up_at is None
    run(w, "da pbi status", "ok: a report is open\npage: 12")
    assert "12 times" in w.take_nudges()[0] and w.wrap_up_at is None
    w = watch()
    for i in range(4):
        run(w, "da pbi status", f"ok: a report is open · {i * 7} ms")      # timings do not make it a new result
    assert "with the same result" in w.take_nudges()[0]


def test_working_around_a_refusal_is_called_out():
    w = watch()
    run(w, 'da pbi open "a.pbip"', "error: this Power BI project contains data access or scripts that the analyst may not use: x")
    assert w.take_nudges() == []
    run(w, "da model call connection_operations '{}'", "error: connection_operations is not available to the analyst")
    said = w.take_nudges()
    assert len(said) == 1 and "A refusal is a decision" in said[0] and "do not edit the user's files" in said[0]


def test_long_turns_get_a_check_in_then_a_limit(monkeypatch):
    w = watch(turn_checkin_minutes=8, turn_max_minutes=30)
    t0 = w.t0
    monkeypatch.setattr(watchdog.time, "time", lambda: t0 + 8 * 60 + 1)
    w.activity()
    assert w.tick() is None and "running for 8 minutes" in w.take_nudges()[0]
    monkeypatch.setattr(watchdog.time, "time", lambda: t0 + 30 * 60 + 1)
    w.activity()
    assert w.tick() is None and "time limit of 30 minutes" in w.stop_reason
    monkeypatch.setattr(watchdog.time, "time", lambda: t0 + 30 * 60 + w.grace_s + 5)
    assert "time limit" in w.tick()


def test_tool_call_budget():
    w = watch(nudge_tool_calls=5, max_tool_calls=8)
    for i in range(5):
        run(w, f"da sql 'SELECT {i}'")
    assert "5 tool calls" in w.take_nudges()[0]
    for i in range(5, 8):
        run(w, f"da sql 'SELECT {i}'")
    assert "limit of 8 tool calls" in w.stop_reason


def test_a_stuck_tool_is_ended_but_the_turn_goes_on(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    pid_file.write_text("100")
    w = Watch({**LIMITS, "tool_max_seconds": 60}, pid_file)
    harness = [{"pid": 90, "ppid": 0, "pgid": 90, "seconds": 500, "cpu": 0, "mem_mb": 1, "command": "setsid --wait bash run.sh"},
               {"pid": 100, "ppid": 90, "pgid": 100, "seconds": 500, "cpu": 2.0, "mem_mb": 300, "command": "node pi"}]
    quick = {"pid": 200, "ppid": 100, "pgid": 200, "seconds": 5, "cpu": 90.0, "mem_mb": 120, "command": "bash -c python3 fit.py"}
    child = {"pid": 201, "ppid": 200, "pgid": 200, "seconds": 5, "cpu": 95.0, "mem_mb": 400, "command": "python3 fit.py"}
    ours = {"pid": 300, "ppid": 0, "pgid": 300, "seconds": 0, "cpu": 0, "mem_mb": 1, "command": "bash -c kill"}
    w._poll(harness + [quick, child, ours])
    assert [p["pgid"] for p in w.procs] == [200] and w.procs[0]["processes"] == 2 and w.procs[0]["mem_mb"] == 520
    assert w.take_kills() == []
    w._poll(harness + [{**quick, "seconds": 61}, {**child, "seconds": 61}])
    kills = w.take_kills()
    assert [k["pgid"] for k in kills] == [200]
    assert "was ended by the watchdog" in w.take_nudges()[0] and w.take_notices()[0][0] == "warn"
    w._poll(harness + [{**quick, "seconds": 65}])                # not killed twice
    assert w.take_kills() == [] and w.wrap_up_at is None


def test_nothing_happening_ends_the_turn_unless_a_tool_is_running(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    pid_file.write_text("100")
    w = Watch({**LIMITS, "stall_seconds": 120}, pid_file)
    t0 = w.t0
    monkeypatch.setattr(watchdog.time, "time", lambda: t0 + 121)
    assert "nothing happened for 120 seconds" in w.tick()
    w = Watch({**LIMITS, "stall_seconds": 120}, pid_file)
    t0 = w.t0
    monkeypatch.setattr(watchdog.time, "time", lambda: t0 + 121)
    busy = [{"pid": 100, "ppid": 90, "pgid": 100, "seconds": 500, "cpu": 2.0, "mem_mb": 300, "command": "node pi"},
            {"pid": 200, "ppid": 100, "pgid": 200, "seconds": 119, "cpu": 99.0, "mem_mb": 120, "command": "python3 fit.py"}]
    assert w.tick(lambda: busy) is None


def test_limits_of_zero_switch_a_brake_off(monkeypatch):
    w = watch(turn_max_minutes=0, turn_checkin_minutes=0, stall_seconds=0, max_tool_calls=0, nudge_tool_calls=0)
    t0 = w.t0
    monkeypatch.setattr(watchdog.time, "time", lambda: t0 + 10 * 3600)
    for i in range(400):
        run(w, f"da sql 'SELECT {i}'")
    assert w.tick() is None and w.take_nudges() == []


def test_command_family_and_command_text():
    assert family('cd /workspace && da pbi open "pbi/x y.pbip" 2>&1') == "da pbi open"
    assert family("da sql 'SELECT 1'") == "da sql" and family("python3 notes/a.py --x") == "python3"
    assert command_text('{"command": "da status"}') == "da status"
    assert command_text('{"path": "notes/a.py", "content": "print(1)"}') == "notes/a.py"
    assert command_text("not json") == "not json"


# ------------------------------------------------------------------------------------------------ the task list
@pytest.fixture()
def chat():
    s = store().create("plan test")
    context.begin(s["id"], 1, watch())
    yield s["id"]
    context.end()
    store().delete(s["id"])


def test_plan_set_next_add_drop(chat, da):
    r = da("plan set", {"steps": "Check the sources | Clean the branch master\n3. Join and aggregate | - Answer",
                        "goal": "Fee income by region, H1 2026, as a table"})
    assert r["ok"] and "4 steps" in r["summary"], r
    assert r["text"].splitlines() == ["goal: Fee income by region, H1 2026, as a table", "1. [>] Check the sources",
                                      "2. [ ] Clean the branch master", "3. [ ] Join and aggregate", "4. [ ] Answer"]
    r = da("plan next", {"note": "6 sources ok"})
    assert "step 2 of 4 started" in r["summary"] and "1. [x] Check the sources  — 6 sources ok" in r["text"]
    r = da("plan add", {"step": "Check the orphan branches"})
    assert r["text"].splitlines()[3] == "3. [ ] Check the orphan branches"
    r = da("plan drop", {"number": 2, "why": "already clean"})
    assert "2. [-] Clean the branch master  — already clean" in r["text"] and "3. [>] Check the orphan branches" in r["text"]
    for _ in range(3):
        r = da("plan next", {})
    assert r["summary"] == "all 4 steps done" and "give the user the answer" in r["hint"]
    assert da("plan show", {})["summary"] == "4 of 5 steps done"
    plans = [e for e in store().events(chat) if e["type"] == "plan"]
    assert len(plans) == 7 and plans[-1]["steps"][-1] == {"text": "Answer", "status": "completed"}
    assert plans[0]["goal"].startswith("Fee income") and plans[0]["turn"] == 1


def test_plan_refuses_nonsense(chat, da):
    assert not da("plan next", {})["ok"]
    assert not da("plan set", {"steps": "  |  "})["ok"]
    assert "too many" in da("plan set", {"steps": " | ".join(f"s{i}" for i in range(13))})["error"]
    assert da("plan set", {"steps": "one | two"})["ok"]
    assert not da("plan drop", {"number": 9})["ok"]


def test_plan_needs_a_running_request(da):
    context.end()
    assert "no running request" in da("plan set", {"steps": "a | b"})["error"]


def test_a_finished_plan_is_cleared_for_the_next_request(chat, da):
    from da_server import plans
    da("plan set", {"steps": "one | two"})
    plans.clear_if_finished(chat)
    assert plans.load(chat) is not None                          # not finished: it stays
    da("plan next", {})
    da("plan next", {})
    plans.clear_if_finished(chat)
    assert plans.load(chat) is None


def test_the_watchdog_speaks_through_the_next_command_and_only_to_the_analyst(chat):
    w = context.watch()
    run(w, "da status", n=4)
    assert "attention" not in commands.dispatch("status", {})                 # the Studio's own calls: nothing
    r = commands.dispatch("status", {}, agent=True)
    assert r["ok"] and len(r["attention"]) == 1 and "same command 4 times" in r["attention"][0]
    assert "attention" not in commands.dispatch("status", {}, agent=True)      # delivered once
    import sys
    sys.path.insert(0, str(__import__("da_server.config", fromlist=["x"]).CLIENT_DIR))
    import da as client
    text = client.render({**r, "attention": ["slow down"]})
    assert text.splitlines()[0].startswith("ok: status") and text.splitlines()[-1] == "attention: slow down"
    assert client.render({"ok": False, "error": "x", "attention": ["stop"]}).splitlines() == ["error: x", "attention: stop"]


# ------------------------------------------------------------------------------------------------ instructions
def test_standing_instructions_carry_the_rules_that_were_missing():
    text = guides.standing(None)
    for needle in ("First, size the request", "A vague request does not get a vague answer", "Stay inside the request",
                   "A refusal is a decision", "never rewrite, repair or replace them", "da plan set", "attention:",
                   "What you can do here",
                   # how an answer is written (R-007): a short report, not a file list
                   "The finding first", "Each chart where you discuss it", "![what it shows](outputs/name.png)",
                   "tables the reader can copy", "Do not list the files you made"):
        assert needle in text, needle
    assert "da skill run drivers" in text and "writing the model or the test yourself" in text     # recipes named, not only listed (T-034)
    # it is read on every turn: keep it small. 7,400 until documents and workbooks got their two rows (D-053): about 1,950 tokens
    assert len(guides.get("start")) < 7800


def test_standing_instructions_include_the_users_notes_and_survive_a_broken_section(ws_notes):
    assert "fiscal year starts in April" in guides.standing(None)

    @guides.section(99)
    def broken(sid):
        raise RuntimeError("boom")
    try:
        assert "fiscal year starts in April" in guides.standing("s_x")
    finally:
        guides.SECTIONS[:] = [x for x in guides.SECTIONS if x[1] is not broken]


@pytest.fixture()
def ws_notes():
    from da_server import config
    p = config.WORKSPACE / "notes" / "README.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("Our fiscal year starts in April.\n", encoding="utf-8")
    yield
    p.unlink()


def test_a_model_still_reading_a_long_request_is_not_a_stall(monkeypatch):
    """CI on a four-core machine without a GPU, 2026-12-01: the turn's first request took more than five minutes to
    be read, nothing was streamed back meanwhile, and the stall rule stopped a turn whose model was working. The
    runtime now asks the local model server whether it is busy; a model that has really stopped still is a stall."""
    import threading

    from da_server import runtime as rtm
    rt = rtm.Runtime.__new__(rtm.Runtime)
    rt.desc = {"kind": "local", "server": {"port": 18999}}
    monkeypatch.setattr(rt, "llama_host", lambda: "127.0.0.1", raising=False)
    for k in ("THARAVU_LLM_UPSTREAM", "LOCALDA_LLM_UPSTREAM"):
        monkeypatch.delenv(k, raising=False)
    busy = {"now": True}

    class Slots:
        status_code = 200

        def json(self):
            return [{"id": 0, "is_processing": busy["now"]}]
    monkeypatch.setattr(rtm.httpx, "get", lambda url, timeout=3: Slots())
    monkeypatch.setattr(rtm.sandbox, "processes", lambda: [])

    class FakeTurn:
        number, stop_reason, _busy_asked = 1, None, 0.0

        def __init__(self):
            self.watch = Watch({"stall_seconds": 300})
            self.stop_requested = threading.Event()
            self.events = []

        def emit(self, typ, **f):
            self.events.append((typ, f))

    t = FakeTurn()
    t.watch.last_activity -= 400                      # more than five minutes without a token
    rt._watch(t)
    assert not t.stop_requested.is_set(), t.events

    busy["now"] = False                               # the server is idle and nothing comes: that is a stall
    t._busy_asked = 0.0
    t.watch.last_activity -= 400
    rt._watch(t)
    assert t.stop_requested.is_set() and "nothing happened for 300 seconds" in (t.stop_reason or "")

    rt.desc = {"kind": "cloud"}                       # a cloud model is not asked: there is no server of ours to ask
    assert rt._model_busy() is False
