"""The keeper that keeps the Studio running (scripts/keeper.py) and the task that starts it (scripts/autostart.py)."""
from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"scripts_{name}", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def keeper(tmp_path, monkeypatch):
    k = load("keeper")
    monkeypatch.setattr(k, "STATE", tmp_path)
    monkeypatch.setattr(k, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(k, "OFF", tmp_path / "keeper.off")
    monkeypatch.setattr(k, "LOCK", tmp_path / "keeper.lock")
    monkeypatch.setattr(k.time, "sleep", lambda s: None)
    monkeypatch.setattr(k, "docker_up", lambda env: True)
    return k


def keeper_log(k) -> str:
    return (k.LOGS / "keeper.log").read_text(encoding="utf-8")


def test_a_server_that_ends_is_started_again_until_stop_is_asked(keeper, monkeypatch):
    runs = []

    def serve(env):
        runs.append(1)
        if len(runs) < 3:
            return 1, 300.0                      # crashed after five minutes
        keeper.OFF.write_text("stop")            # the third time, stop.cmd is run
        return None, 5.0

    monkeypatch.setattr(keeper, "answers", lambda: False)
    monkeypatch.setattr(keeper, "serve", serve)
    assert keeper.main() == 0
    assert len(runs) == 3
    text = keeper_log(keeper)
    assert text.count("starting it again in 3 s") == 2 and "stopped on purpose" in text


def test_a_server_that_keeps_dying_at_once_is_retried_with_growing_pauses(keeper, monkeypatch):
    runs = []

    def serve(env):
        runs.append(1)
        if len(runs) == 9:
            keeper.OFF.write_text("stop")
            return None, 1.0
        return 3, 2.0                            # ends two seconds after it started

    monkeypatch.setattr(keeper, "answers", lambda: False)
    monkeypatch.setattr(keeper, "serve", serve)
    keeper.main()
    pauses = [int(ln.rsplit(" in ", 1)[1].split()[0]) for ln in keeper_log(keeper).splitlines() if "starting it again" in ln]
    assert pauses == [6, 12, 24, 48, 96, 120, 120, 120]      # never a tight loop, never longer than two minutes


def test_stopped_on_purpose_stays_stopped(keeper, monkeypatch):
    keeper.OFF.write_text("stopped with stop.cmd")
    monkeypatch.setattr(keeper, "serve", lambda env: pytest.fail("the server must not be started"))
    assert keeper.main() == 0
    assert not (keeper.LOGS / "keeper.log").exists()         # it leaves at once, every five minutes, without a trace


def test_a_second_keeper_leaves(keeper, monkeypatch):
    first = keeper.only_one()
    assert first is not None
    try:
        assert keeper.only_one() is None
        monkeypatch.setattr(keeper, "serve", lambda env: pytest.fail("a second keeper must not start a server"))
        assert keeper.main() == 0
    finally:
        first.close()
    again = keeper.only_one()                                # the lock goes with the process that held it
    assert again is not None
    again.close()


def test_it_does_not_fight_something_else_that_serves_the_port(keeper, monkeypatch):
    seen = []

    def answers():
        seen.append(1)
        if len(seen) == 4:
            keeper.OFF.write_text("stop")
        return True

    monkeypatch.setattr(keeper, "answers", answers)
    monkeypatch.setattr(keeper, "serve", lambda env: pytest.fail("the port is taken: no second server"))
    keeper.main()
    assert keeper_log(keeper).count("already served by something else") == 1      # said once, not every 15 seconds


def test_the_task_is_the_users_own_repeats_and_runs_at_normal_priority():
    a = load("autostart")
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    x = ET.fromstring(a.task_xml(r"MY-PC\me & co", True).split("?>", 1)[1])
    assert x.find("t:Triggers/t:LogonTrigger/t:UserId", ns).text == r"MY-PC\me & co"
    assert x.find("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", ns).text == "PT5M"
    assert x.find("t:Principals/t:Principal/t:RunLevel", ns).text == "LeastPrivilege"
    assert x.find("t:Principals/t:Principal/t:LogonType", ns).text == "InteractiveToken"
    s = x.find("t:Settings", ns)
    assert s.find("t:MultipleInstancesPolicy", ns).text == "IgnoreNew"
    assert s.find("t:ExecutionTimeLimit", ns).text == "PT0S"                      # never ended for running too long
    assert s.find("t:Priority", ns).text == "4"                                  # a task's default (7) is below normal: a slower model
    assert s.find("t:DisallowStartIfOnBatteries", ns).text == "false"
    cmd = x.find("t:Actions/t:Exec/t:Command", ns).text
    assert cmd.endswith("pythonw.exe") and "keeper.py" in x.find("t:Actions/t:Exec/t:Arguments", ns).text      # no window
    assert ET.fromstring(a.task_xml("me", False).split("?>", 1)[1]).find("t:Triggers/t:LogonTrigger", ns) is None
