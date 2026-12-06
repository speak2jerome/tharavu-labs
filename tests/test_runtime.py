"""The runtime end to end, with a real harness in the real sandbox and a scripted stand-in for the model.

What is real here: Docker network and proxies, LLMDyno's proxy and transcript, the harness (Pi) making tool calls,
`da` reaching the gateway, files appearing in the workspace, the event stream the UI consumes.
What is not: the model's choices (tests/mock_llm.py scripts them). Model quality is tested separately on the GPU.
"""
from __future__ import annotations

import os
import threading
import time

import pytest

os.environ.setdefault("THARAVU_PREFIX", "tharavu-test")
os.environ["THARAVU_LLM_UPSTREAM"] = "http://host.docker.internal:18181"

import httpx  # noqa: E402
import uvicorn  # noqa: E402

import mock_llm  # noqa: E402
from conftest import bind_host  # noqa: E402
from da_server import config, sandbox  # noqa: E402
from da_server.agent_api import create_app  # noqa: E402
from da_server.runtime import Runtime  # noqa: E402
from da_server.sessions import store  # noqa: E402

pytestmark = pytest.mark.sandbox
HARNESS = os.environ.get("THARAVU_TEST_HARNESS", "pi")
PROFILE = os.environ.get("THARAVU_TEST_PROFILE", "DA Qwen3.8-27B Q2_K_XL 64k")


def serve(app, port):
    server = uvicorn.Server(uvicorn.Config(app, host=bind_host(), port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(60):
        try:
            httpx.get(f"http://127.0.0.1:{port}/health", timeout=1)
            return server
        except httpx.HTTPError:
            time.sleep(0.2)
    return server


@pytest.fixture(scope="module")
def rt():
    if not sandbox.docker_version():
        pytest.skip("Docker is not running")
    assert sandbox.PREFIX == "tharavu-test"
    assert config.AGENT_PORT == 18791, "tests must not use the live agent API port"
    from da_server import models
    if not models.available()[0] or not models.profile(PROFILE):
        pytest.skip(f"these turns run a local model's launch settings from LLMDyno: there is no model '{PROFILE}' set up on this computer "
                    "(THARAVU_TEST_PROFILE names another)")
    llm = mock_llm.create_app()
    servers = [serve(llm, 18181)]
    try:
        httpx.get(f"http://127.0.0.1:{config.AGENT_PORT}/agent/health", timeout=1)
    except httpx.HTTPError:
        servers.append(serve(create_app(), config.AGENT_PORT))
    config.save_settings({"profile": PROFILE, "harness": HARNESS})
    runtime = Runtime()
    runtime.mock = llm
    runtime.start_async()
    t0 = time.time()
    while runtime.state == "starting" and time.time() - t0 < 900:
        time.sleep(0.5)
    if runtime.state != "running":
        pytest.fail(f"runtime did not start: {runtime.state}: {runtime.detail}")
    yield runtime
    runtime.stop()
    sandbox.sh(["docker", "network", "rm", sandbox.NET])
    for s in servers:
        s.should_exit = True


def run_turn(rt, sid, text, timeout=240):
    number = rt.send(sid, text)
    t0 = time.time()
    while time.time() - t0 < timeout:
        evs = store().events(sid)
        if any(e["type"] == "turn_end" and e["turn"] == number for e in evs):
            return [e for e in evs if e.get("turn") == number or e["type"] not in ("turn_start", "turn_end")], number
        time.sleep(0.3)
    raise AssertionError(f"turn did not finish in {timeout}s; events so far: {[e['type'] for e in store().events(sid)][-20:]}")


def test_status_while_running(rt):
    s = rt.status()
    assert s["ready"] and s["runtime"] == "running"
    assert s["harness"]["id"] == HARNESS and s["model"]["ctx"] == 65536
    assert {x["id"]: x["state"] for x in s["services"]}["sandbox"] == "up"
    # the analyst's instructions are written for each chat into its home, never into the workspace (R-023)
    assert not (config.WORKSPACE / "AGENTS.md").exists()


def test_a_turn_produces_the_event_stream_the_ui_needs(rt):
    sid = store().create()["id"]
    evs, n = run_turn(rt, sid, "Summarise the regional plan and chart it")
    types = [e["type"] for e in evs]
    assert types[0] == "turn_start" and evs[0]["text"].startswith("Summarise")
    end = next(e for e in evs if e["type"] == "turn_end")
    assert end["status"] == "done", end
    assert end["stats"]["requests"] >= 4 and end["stats"]["tool_calls"] == 3, end["stats"]
    assert end["stats"]["context_limit"] == 65536 and end["stats"]["context_tokens"] > 0

    # blocks: thinking streamed, three tool calls with complete JSON arguments, a final text
    blocks: dict[tuple, dict] = {}
    for e in evs:
        if e["type"] == "block_start":
            blocks[(e["msg"], e["index"])] = {"kind": e["kind"], "name": e.get("name"), "id": e.get("id"), "text": ""}
        elif e["type"] == "block_meta":
            blocks[(e["msg"], e["index"])]["name"] = e["name"]
        elif e["type"] == "block_delta":
            blocks[(e["msg"], e["index"])]["text"] += e["text"]
    main = {m["msg"] for m in evs if m["type"] == "message_start" and not m["aux"]}
    mine = [b for (msg, _), b in blocks.items() if msg in main]
    thinking = [b for b in mine if b["kind"] == "thinking"]
    calls = [b for b in mine if b["kind"] == "tool_call"]
    texts = [b for b in mine if b["kind"] == "text" and b["text"].strip()]
    assert any("what data is available" in b["text"] for b in thinking)
    assert len(calls) == 3 and all(c["id"] and c["name"] for c in calls)
    import json
    commands = [json.loads(c["text"])["command"] for c in calls]
    assert commands[0] == "da status" and commands[1].startswith("da sql ") and commands[2].startswith("python3 -c")
    assert "5 regions" in texts[-1]["text"]

    # every tool call got its result, and the results are what the real tools printed
    results = {e["id"]: e["text"] for e in evs if e["type"] == "tool_result"}
    assert set(results) == {c["id"] for c in calls}
    assert "ok: status" in results[calls[0]["id"]] and "workspace: /workspace" in results[calls[0]["id"]]
    assert "region | headcount_plan" in results[calls[1]["id"]] and "saved: outputs/plan.csv" in results[calls[1]["id"]]
    assert "chart saved" in results[calls[2]["id"]]

    # ordering the UI relies on: a result never precedes its call; message_end closes each message
    pos = {e["seq"]: i for i, e in enumerate(evs)}
    for c in calls:
        start = next(e for e in evs if e["type"] == "block_start" and e.get("id") == c["id"])
        res = next(e for e in evs if e["type"] == "tool_result" and e["id"] == c["id"])
        assert pos[start["seq"]] < pos[res["seq"]]
    ends = [e for e in evs if e["type"] == "message_end"]
    assert len(ends) == len([e for e in evs if e["type"] == "message_start"])
    assert all(e["usage"]["input"] > 0 and e["speed"]["decode_tps"] == 64.2 for e in ends)
    assert [e["seq"] for e in evs] == sorted(e["seq"] for e in evs)

    # files the agent made are real, and reported
    assert (config.WORKSPACE / "outputs" / "plan.csv").read_text().startswith("region,headcount_plan")
    assert (config.WORKSPACE / "outputs" / "mock_chart.png").stat().st_size > 1500
    arts = {e["path"]: e["kind"] for e in evs if e["type"] == "artifact"}
    assert arts.get("outputs/plan.csv") == "table" and arts.get("outputs/mock_chart.png") == "image", arts

    meta = store().get(sid)
    assert meta["status"] == "idle" and meta["turns"] == 1 and "5 regions" in meta["last_text"]
    assert meta["title"].startswith("Summarise the regional plan")


def test_second_turn_continues_the_same_conversation(rt):
    sid = store().create()["id"]
    run_turn(rt, sid, "First question about the plan")
    before = len(rt.mock.state.requests)
    evs, n = run_turn(rt, sid, "And a follow-up")
    assert n == 2 and next(e for e in evs if e["type"] == "turn_end" and e["turn"] == 2)["status"] == "done"
    follow_up = [r for r in rt.mock.state.requests[before:] if r.get("tools")]
    users = [m for m in follow_up[0]["messages"] if m["role"] == "user"]
    assert len(users) >= 2, "the follow-up request did not carry the earlier conversation"
    assert "First question" in str(users[0]["content"]) and "follow-up" in str(users[-1]["content"])


@pytest.mark.parametrize("other", [h for h in config.CHAT_HARNESSES if h != HARNESS])
def test_a_chat_can_change_harness(rt, other):
    """R-022: a chat moves to another harness and back. Each turn runs in that harness's own sandbox image; a harness
    that joins part-way is handed what was said in the turns it did not run, and one that comes back continues its
    own history."""
    sid = store().create()["id"]
    run_turn(rt, sid, "First question about the plan")
    store().update(sid, harness=other)
    before = len(rt.mock.state.requests)
    evs, n = run_turn(rt, sid, "And a follow-up", timeout=1500)          # the first time, its sandbox image is built
    end = next(e for e in evs if e["type"] == "turn_end" and e["turn"] == 2)
    assert end["status"] == "done", end
    # the analyst's own conversation made the three scripted calls (Qwen Code then runs a memory helper of its own,
    # a side conversation with tools of its own, which the scripted model also answers)
    main = {e["msg"] for e in evs if e["type"] == "message_start" and e.get("main") and e["turn"] == 2}
    assert sum(1 for e in evs if e["type"] == "block_start" and e["kind"] == "tool_call" and e["msg"] in main) == 3
    model = next(e for e in evs if e["type"] == "model" and e["turn"] == 2)
    assert model["harness"] == rt.desc["harness"]["name"] and rt.desc["harness"]["id"] == other
    assert any("now runs on" in t and "the 1 turn it was not part of" in t for t in notices(evs)), notices(evs)
    assert rt.image.startswith(f"tharavu-agent:{other}-") and sandbox.status()[sandbox.AGENT] == "running"
    first = next(r for r in rt.mock.state.requests[before:] if r.get("tools"))
    said = str([m for m in first["messages"] if m["role"] == "user"])
    assert "First question about the plan" in said and "5 regions" in said and "And a follow-up" in said, said[:2000]
    assert "Earlier in this conversation" in said
    assert "5 regions" in store().get(sid)["last_text"]

    store().update(sid, harness=None)                                     # back to the default harness
    before = len(rt.mock.state.requests)
    evs, n = run_turn(rt, sid, "A third one", timeout=600)
    assert next(e for e in evs if e["type"] == "turn_end" and e["turn"] == 3)["status"] == "done"
    assert rt.desc["harness"]["id"] == HARNESS and rt.image.startswith(f"tharavu-agent:{HARNESS}-")
    first = next(r for r in rt.mock.state.requests[before:] if r.get("tools"))
    users = [str(m["content"]) for m in first["messages"] if m["role"] == "user"]
    assert "First question about the plan" in users[0] and "Earlier in this conversation" not in users[0]   # its own history
    assert "And a follow-up" in users[-1] and "A third one" in users[-1]                                 # turn 2, handed over
    assert Runtime.harness_turns(sid, 4) == {1: HARNESS, 2: other, 3: HARNESS}


@pytest.mark.parametrize("harness", list(config.CHAT_HARNESSES))
def test_a_turn_in_a_folder_of_the_users(rt, harness, tmp_path):
    """R-023 Phase A: a folder of the user's as the workspace, on each harness. Its files are the data (found where
    they are), the analyst's instructions reach the model from the harness's home (not a file in the folder), the
    user's own AGENTS.md is left alone, and the folder gains only .tharavu/ and outputs/."""
    import json
    import shutil

    from da_server import workspaces
    root = tmp_path / "Plans 2026"
    (root / "inputs").mkdir(parents=True)
    shutil.copy(config.DEFAULT_WORKSPACE / "data" / "regional_plan.csv", root / "inputs" / "regional_plan.csv")
    (root / "AGENTS.md").write_text("# The user's own notes for their repository\n", encoding="utf-8")
    before = sorted(p.name for p in root.iterdir())
    w = workspaces.add_folder(root)
    try:
        sid = store().create(workspace=w["id"], harness=harness)["id"]
        n0 = len(rt.mock.state.requests)
        evs, n = run_turn(rt, sid, "Summarise the regional plan and chart it", timeout=1500)
        end = next(e for e in evs if e["type"] == "turn_end" and e["turn"] == 1)
        assert end["status"] == "done", end
        assert (root / "outputs" / "plan.csv").read_text().startswith("region,headcount_plan")     # found in inputs/
        assert (root / "outputs" / "mock_chart.png").stat().st_size > 1500
        assert (root / "AGENTS.md").read_text(encoding="utf-8") == "# The user's own notes for their repository\n"
        assert sorted(p.name for p in root.iterdir()) == sorted(before + [".tharavu", "outputs"])
        first = next(r for r in rt.mock.state.requests[n0:] if r.get("tools"))
        sent = json.dumps(first["messages"])
        assert "A folder of the user's (Plans 2026)" in sent and "Pick the right tool for the job" in sent, \
            f"{harness} did not read the analyst's instructions from its home"
        arts = {e["path"] for e in evs if e["type"] == "artifact"}
        assert "outputs/plan.csv" in arts and not any(a.startswith(".tharavu/") for a in arts)

        # read-only: the user's files cannot be changed, outputs/ can
        workspaces.update(w["id"], read_only=True)
        evs, n = run_turn(rt, sid, "And again, briefly", timeout=600)
        assert next(e for e in evs if e["type"] == "turn_end" and e["turn"] == 2)["status"] == "done"
        r = sandbox.exec_in_agent(["sh", "-c", "touch /workspace/inputs/x 2>/dev/null; echo $?; touch /workspace/outputs/y; echo $?; "
                                               "touch /workspace/.tharavu/notes/z; echo $?"])
        assert r.stdout.split() == ["1", "0", "0"], r.stdout
    finally:
        rt._mount(config.DEFAULT_WORKSPACE)
        workspaces.delete(w["id"])
    assert (root / "inputs" / "regional_plan.csv").is_file()                                      # forgotten, not deleted


def test_sessions_do_not_share_history(rt):
    a, b = store().create()["id"], store().create()["id"]
    run_turn(rt, a, "Alpha conversation")
    before = len(rt.mock.state.requests)
    run_turn(rt, b, "Beta conversation")
    first = next(r for r in rt.mock.state.requests[before:] if r.get("tools"))
    assert "Alpha" not in str(first["messages"]), "a new session saw another session's messages"


def test_stop_interrupts_a_running_tool(rt):
    sid = store().create()["id"]
    n = rt.send(sid, "SLOW please")
    t0 = time.time()
    while time.time() - t0 < 60 and not any(e["type"] == "block_start" and e["kind"] == "tool_call" for e in store().events(sid)):
        time.sleep(0.2)
    time.sleep(1.5)
    assert rt.status()["busy_session"] == sid
    assert rt.stop_turn(sid)
    t1 = time.time()
    while time.time() - t1 < 40 and not any(e["type"] == "turn_end" for e in store().events(sid)):
        time.sleep(0.2)
    end = next(e for e in store().events(sid) if e["type"] == "turn_end")
    assert end["status"] == "stopped" and time.time() - t1 < 30, end
    r = sandbox.exec_in_agent(["bash", "-c", "pgrep -fx 'sleep 120' | wc -l; ps -eo pid,args --no-headers | wc -l"])
    survivors, total = r.stdout.split()
    assert survivors == "0", "the tool's process survived Stop"
    assert int(total) <= 4, f"processes left in the sandbox after Stop: {total}"      # PID 1 + this check's shell, ps, wc
    assert rt.status()["busy_session"] is None
    evs, _ = run_turn(rt, sid, "Now a normal question")            # the session is still usable afterwards
    assert next(e for e in evs if e["type"] == "turn_end" and e["turn"] == 2)["status"] == "done"


@pytest.fixture()
def limits():
    """Tight brakes for one test; the defaults come back afterwards."""
    keep = {k: config.settings()[k] for k in ("loop_repeat_limit", "wrap_up_grace_seconds", "tool_max_seconds", "turn_max_minutes")}

    def set_(**kw):
        config.save_settings(kw)
    yield set_
    config.save_settings(keep)


def notices(evs):
    return [e["text"] for e in evs if e["type"] == "notice"]


def test_a_looping_turn_is_told_to_stop_and_stops_gracefully(rt, limits):
    limits(loop_repeat_limit=2, wrap_up_grace_seconds=120)
    sid = store().create()["id"]
    evs, n = run_turn(rt, sid, "LOOP on the status please")
    end = next(e for e in evs if e["type"] == "turn_end")
    assert end["status"] == "done" and 4 <= end["stats"]["tool_calls"] <= 7, end
    said = " | ".join(notices(evs))
    assert "same command 2 times with the same result" in said and "told to wrap up" in said, said
    results = [e["text"] for e in evs if e["type"] == "tool_result"]
    assert any("attention: you have now run this same command 2 times" in r for r in results)
    assert any("attention: STOP NOW" in r for r in results)
    assert "Stopped as instructed" in store().get(sid)["last_text"]


def test_a_turn_that_ignores_the_supervisor_is_stopped(rt, limits):
    limits(loop_repeat_limit=2, wrap_up_grace_seconds=6)
    sid = store().create()["id"]
    t0 = time.time()
    evs, n = run_turn(rt, sid, "LOOP and be DEAF", timeout=120)
    end = next(e for e in evs if e["type"] == "turn_end")
    assert end["status"] == "stopped" and "Stopped by the watchdog" in end["error"] and "same result" in end["error"], end
    assert time.time() - t0 < 90
    assert rt.turn is None and rt.status()["busy_session"] is None
    evs, _ = run_turn(rt, sid, "Now a normal question")            # and the chat is still usable
    assert next(e for e in evs if e["type"] == "turn_end" and e["turn"] == 2)["status"] == "done"


def test_a_hung_tool_is_ended_and_the_turn_carries_on(rt, limits):
    limits(tool_max_seconds=6)
    sid = store().create()["id"]
    t0 = time.time()
    n = rt.send(sid, "HANG on a long job, then summarise the plan")
    seen_process = False
    while time.time() - t0 < 120 and not any(e["type"] == "turn_end" for e in store().events(sid)):
        snap = rt.status()["turn"]
        if snap and any("sleep 300" in p["command"] for p in snap["processes"]):
            seen_process = True
        time.sleep(0.5)
    evs = store().events(sid)
    end = next(e for e in evs if e["type"] == "turn_end")
    assert end["status"] == "done" and time.time() - t0 < 100, end        # not 300 s: the sleep was cut short
    assert seen_process, "the running tool never showed up in the status"
    assert any("ran for more than 6 seconds and was ended" in t for t in notices(evs))
    r = sandbox.exec_in_agent(["bash", "-c", "pgrep -f '[s]leep 300' | wc -l"])      # [s]: do not match this check itself
    assert r.stdout.strip() == "0"
    assert "5 regions" in store().get(sid)["last_text"]                  # the rest of the scripted turn still ran


def test_the_task_list_reaches_the_stream(rt):
    sid = store().create()["id"]
    evs, n = run_turn(rt, sid, "PLAN this small job")
    plans = [e for e in evs if e["type"] == "plan"]
    assert len(plans) == 2 and plans[0]["goal"] == "Summarise the regional plan"
    assert [s["status"] for s in plans[0]["steps"]] == ["in_progress", "pending"]
    assert [s["status"] for s in plans[1]["steps"]] == ["completed", "in_progress"] and plans[1]["steps"][0]["note"] == "looked"
    assert next(e for e in evs if e["type"] == "turn_end")["status"] == "done"


def test_a_scheduled_run_is_a_real_turn_whose_result_is_filed_and_mailed(rt, monkeypatch):
    """The whole path of "send me the report at 9": due → a chat of its own → a turn in the sandbox → the files
    it made → an e-mail to an allowed recipient, with the attachment."""
    import da_server.runtime as runtime_mod
    from da_server import schedules
    from da_server.connectors import validate
    from da_server.vault import vault
    from smtp_sink import Sink
    monkeypatch.setattr(runtime_mod, "_runtime", rt)                    # the schedule clock uses the application's runtime
    with Sink() as sink:
        p, s = validate("smtp", {"host": "127.0.0.1", "port": sink.port, "security": "none", "sender": "reports@example.com",
                                 "recipients": "cfo@example.com"}, {})
        if vault().exists("mail_rt"):
            vault().delete("mail_rt")
        vault().put("mail_rt", "smtp", p, s)
        try:
            rec = schedules.create("Plan summary", "Summarise the regional plan and chart it.", "09:00", "daily", channel="mail_rt",
                                   to="cfo@example.com", by="user", attach="outputs/plan.csv")
            out = schedules.run(rec["id"], "run now", wait_s=240)
            assert out["status"] == "done" and out["session"], out
            assert out["delivered"]["ok"] and out["delivered"]["attached"] == ["plan.csv"], out
            folder = next(f for f in out["files"] if f.endswith("summary.md")).rsplit("/", 1)[0]
            assert folder.startswith("outputs/scheduled/plan_summary/")
            assert "5 regions" in (config.WORKSPACE / folder / "summary.md").read_text(encoding="utf-8")
            chat = store().get(out["session"])
            assert chat["title"].startswith("⏱ Plan summary") and chat["origin"] == f"schedule:{rec['id']}"
            first = next(e for e in store().events(out["session"]) if e["type"] == "turn_start")
            assert first["text"].startswith("Summarise the regional plan") and "scheduled run" in first["text"] and folder in first["text"]
            assert len(sink.messages) == 1
            msg = sink.messages[0]
            assert msg["To"] == "cfo@example.com" and msg["Subject"].startswith("Plan summary — ")
            assert "5 regions" in msg.get_body(preferencelist=("plain",)).get_content()
            assert [a.get_filename() for a in msg.iter_attachments()] == ["plan.csv"]
            after = schedules.get(rec["id"])
            assert after["last_run"]["status"] == "done" and after["next_run"] > time.time() and len(after["runs"]) == 1
        finally:
            for x in schedules.all_():
                schedules.delete(x["id"])
            vault().delete("mail_rt")


def test_only_one_turn_at_a_time(rt):
    from da_server.runtime import Busy
    sid, other = store().create()["id"], store().create()["id"]
    rt.send(sid, "SLOW please")
    with pytest.raises(Busy):
        rt.send(other, "me too")
    rt.stop_turn(sid)
    t0 = time.time()
    while rt.turn is not None and time.time() - t0 < 40:
        time.sleep(0.2)
    assert rt.turn is None


def test_messages_sent_while_a_turn_runs_wait_their_turn(rt):
    """One model on one GPU: a second chat queues instead of being refused, runs when the first ends, in the order
    sent; a waiting message can be cancelled; a chat deleted while it waits is skipped."""
    a, b, c, d = (store().create()["id"] for _ in range(4))
    assert rt.submit(a, "SLOW please") == {"turn": 1}                      # nothing running: starts at once
    q1 = rt.submit(b, "Beta's question")
    q2 = rt.submit(c, "Gamma's question")
    q3 = rt.submit(a, "Alpha's follow-up")                                 # the same chat can queue a follow-up too
    q4 = rt.submit(d, "Delta's question")
    assert [q["position"] for q in (q1, q2, q3, q4)] == [1, 2, 3, 4] and all(q["queued"].startswith("q_") for q in (q1, q2, q3, q4))
    st = rt.status()
    assert st["busy_session"] == a and [(q["session"], q["text"]) for q in st["queue"]] == [
        (b, "Beta's question"), (c, "Gamma's question"), (a, "Alpha's follow-up"), (d, "Delta's question")]
    assert not any(e["type"] == "turn_start" for e in store().events(b)), "a queued message started while another turn was running"

    assert rt.cancel_queued(qid=q2["queued"]) == 1 and rt.cancel_queued(qid=q2["queued"]) == 0     # Gamma changes their mind
    store().delete(d)                                                      # Delta's chat is deleted while it waits
    rt.stop_turn(a)

    def ended(sid, turn):
        return next((e for e in store().events(sid) if e["type"] == "turn_end" and e["turn"] == turn), None)

    t0 = time.time()
    while time.time() - t0 < 240 and not (ended(b, 1) and ended(a, 2) and rt.turn is None):
        time.sleep(0.3)
    assert ended(a, 1)["status"] == "stopped"
    assert ended(b, 1)["status"] == "done" and ended(a, 2)["status"] == "done"
    assert not store().events(c), "the cancelled message ran"
    starts = sorted((e["t"], s) for s in (a, b) for e in store().events(s) if e["type"] == "turn_start")
    assert [s for _, s in starts] == [a, b, a]                             # first come, first served
    assert rt.queue == [] and rt.turn is None and rt.status()["queue"] == []
