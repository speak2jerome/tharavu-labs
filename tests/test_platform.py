"""What differs between Windows, macOS and Linux (R-011.3): processes tied to the server, the vault's key, starting at
sign-in, the sandbox's build, the `tharavu` command. Each test runs on whichever system the suite runs on; where a
piece belongs to another system its text is generated and checked here, and its behaviour is checked there.
"""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from da_server import autostart, config, hostos, keeper, sandbox
from da_server import vault as vault_mod
from da_server.vault import Vault, VaultError

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------------------------- processes
def test_a_child_started_tied_ends_when_its_parent_is_killed(tmp_path):
    """The model server must not outlive a server that crashed or was killed: it would keep the GPU."""
    parent_code = (
        "import sys, time\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from da_server import hostos\n"
        "proc, tie = hostos.popen_tied([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        "print(proc.pid, flush=True)\n"
        "time.sleep(120)\n")
    parent = subprocess.Popen([sys.executable, "-c", parent_code], stdout=subprocess.PIPE, text=True, creationflags=hostos.NOWIN)
    try:
        child_pid = int(parent.stdout.readline().strip())
        assert psutil.pid_exists(child_pid)
        parent.kill()                                   # no chance to clean up
        parent.wait(10)
        def gone() -> bool:
            try:
                return psutil.Process(child_pid).status() == psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:
                return True
        t0 = time.time()
        while time.time() - t0 < 12 and not gone():
            time.sleep(0.3)
        if not gone():
            psutil.Process(child_pid).kill()
            pytest.fail("the child outlived its killed parent")
    finally:
        if parent.poll() is None:
            parent.kill()


def test_a_child_started_from_a_thread_lives_while_its_process_does(tmp_path):
    """The runtime starts the model server from a thread that ends once the runtime is up. On Linux the tie used to
    be PR_SET_PDEATHSIG, whose signal comes when that *thread* ends: the server was killed three seconds after it
    had loaded (CI, 2026-12-01). The child must live as long as the process, and still end with it."""
    parent_code = (
        "import sys, threading, time\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from da_server import hostos\n"
        "keep = []\n"
        "def start():\n"
        "    keep.append(hostos.popen_tied([sys.executable, '-c', 'import time; time.sleep(120)']))\n"
        "t = threading.Thread(target=start)\n"
        "t.start(); t.join()\n"
        "print(keep[0][0].pid, flush=True)\n"
        "time.sleep(120)\n")
    parent = subprocess.Popen([sys.executable, "-c", parent_code], stdout=subprocess.PIPE, text=True, creationflags=hostos.NOWIN)
    try:
        child_pid = int(parent.stdout.readline().strip())
        time.sleep(4)                                   # the thread has long ended
        alive = psutil.pid_exists(child_pid) and psutil.Process(child_pid).status() != psutil.STATUS_ZOMBIE
        assert alive, "the child died with the thread that started it"
        parent.kill()
        parent.wait(10)

        def gone() -> bool:
            try:
                return psutil.Process(child_pid).status() == psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:
                return True
        t0 = time.time()
        while time.time() - t0 < 12 and not gone():
            time.sleep(0.3)
        if not gone():
            psutil.Process(child_pid).kill()
            pytest.fail("the child outlived its killed parent")
    finally:
        if parent.poll() is None:
            parent.kill()


def test_one_instance_at_a_time(tmp_path):
    first = hostos.lock_file(tmp_path / "x.lock")
    assert first is not None
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r}); from pathlib import Path; from da_server import hostos; "
            f"print('held' if hostos.lock_file(Path({str(tmp_path / 'x.lock')!r})) is None else 'free')")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "held"
    first.close()
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "free"


def test_this_machine_is_described():
    d = hostos.describe()
    assert d["system"] in ("Windows", "macOS", "Linux") and d["sandbox_host"]
    tz = hostos.timezone()
    assert tz == "UTC" or "/" in tz, tz
    import zoneinfo
    zoneinfo.ZoneInfo(tz)                               # a name the sandbox's Linux knows


def test_where_the_sandbox_reaches_this_computer(monkeypatch):
    monkeypatch.delenv("THARAVU_SANDBOX_HOST", raising=False)
    monkeypatch.setattr(hostos, "IS_LINUX", True)
    monkeypatch.setattr(hostos, "docker_desktop", lambda: False)
    monkeypatch.setattr(hostos, "bridge_gateway", lambda: "172.17.0.1")
    assert hostos.sandbox_host() == "172.17.0.1", "Docker Engine on Linux: the bridge's gateway, never 0.0.0.0"
    monkeypatch.setattr(hostos, "docker_desktop", lambda: True)
    assert hostos.sandbox_host() == "127.0.0.1", "Docker Desktop forwards host.docker.internal to the loopback"
    monkeypatch.setenv("THARAVU_SANDBOX_HOST", "192.168.5.2")
    assert hostos.sandbox_host() == "192.168.5.2"


# ---------------------------------------------------------------------------------------------- the vault's key
def test_the_vault_key_is_kept_by_this_system(tmp_path):
    v = Vault(tmp_path / "vault")
    v.put("shop", "postgres", {"host": "h", "port": 5432, "database": "d", "user": "u"}, {"password": "s3cret-pw-1"})
    p = v.protection()
    if hostos.IS_WIN:
        assert p["wrap"] == "dpapi" and not p["weak"]
    else:
        assert p["wrap"] in ("keyring", "file")
        assert oct((tmp_path / "vault" / "master.key").stat().st_mode & 0o777) == "0o600"
    assert b"s3cret-pw-1" not in b"".join(f.read_bytes() for f in (tmp_path / "vault").rglob("*") if f.is_file())
    assert Vault(tmp_path / "vault").resolve("shop")["secrets"]["password"] == "s3cret-pw-1"


class FakeKeyring:
    priority = 5

    def __init__(self):
        self.store: dict = {}

    def set_password(self, service, account, value):
        self.store[(service, account)] = value

    def get_password(self, service, account):
        return self.store.get((service, account))


def test_on_macos_and_linux_the_key_goes_to_the_keyring(tmp_path, monkeypatch):
    kr = FakeKeyring()
    monkeypatch.setattr(hostos, "IS_WIN", False)
    monkeypatch.setattr(vault_mod, "_keyring", lambda: kr)
    v = Vault(tmp_path / "vault")
    v.put("shop", "postgres", {"host": "h", "port": 5432, "database": "d", "user": "u"}, {"password": "s3cret-pw-2"})
    assert v.protection() == {"wrap": "keyring", "text": vault_mod.PROTECTION["keyring"], "weak": False}
    rec = json.loads((tmp_path / "vault" / "master.key").read_text())
    assert rec["wrap"] == "keyring" and "key" not in rec, "the key itself is not in the file"
    assert len(kr.store) == 1
    assert Vault(tmp_path / "vault").resolve("shop")["secrets"]["password"] == "s3cret-pw-2"
    kr.store.clear()                                    # another user, another machine
    with pytest.raises(VaultError, match="not in this user's keyring"):
        Vault(tmp_path / "vault").resolve("shop")
    monkeypatch.setattr(vault_mod, "_keyring", lambda: None)
    with pytest.raises(VaultError, match="keyring, which is not available"):
        Vault(tmp_path / "vault").resolve("shop")


def test_without_a_keyring_the_key_is_a_file_and_the_vault_says_it_is_weaker(tmp_path, monkeypatch):
    monkeypatch.setattr(hostos, "IS_WIN", False)
    monkeypatch.setattr(vault_mod, "_keyring", lambda: None)
    v = Vault(tmp_path / "vault")
    v.put("shop", "postgres", {"host": "h", "port": 5432, "database": "d", "user": "u"}, {"password": "s3cret-pw-3"})
    p = v.protection()
    assert p["wrap"] == "file" and p["weak"] and "weaker" in p["text"]
    assert b"s3cret-pw-3" not in (tmp_path / "vault" / "connections.json").read_bytes() if (tmp_path / "vault" / "connections.json").exists() else True
    assert Vault(tmp_path / "vault").resolve("shop")["secrets"]["password"] == "s3cret-pw-3"


def test_a_vault_made_on_windows_says_so_elsewhere(tmp_path, monkeypatch):
    (tmp_path / "vault").mkdir()
    (tmp_path / "vault" / "master.key").write_bytes(b"\x01\x00\x00\x00\xd0\x8c\x9d\xdf" + b"\x00" * 40)      # a DPAPI blob begins like this
    monkeypatch.setattr(hostos, "IS_WIN", False)
    with pytest.raises(VaultError, match="created on Windows"):
        Vault(tmp_path / "vault")._master_key()


# ---------------------------------------------------------------------------------------------- at sign-in
def test_the_three_systems_each_get_their_own_entry():
    xml = autostart.task_xml("PC\\user", True)
    assert "<Arguments>-m da_server.keeper</Arguments>" in xml and "<LogonTrigger>" in xml and "LeastPrivilege" in xml
    assert "<LogonTrigger>" not in autostart.task_xml("PC\\user", False)

    plist = plistlib.loads(autostart.launchd_plist().encode("utf-8"))
    assert plist["Label"] == "com.tharavu.labs" and plist["ProgramArguments"][1:] == ["-m", "da_server.keeper"]
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] == {"SuccessfulExit": False}
    assert Path(plist["WorkingDirectory"]) == (config.ROOT if config.SOURCE else config.HOME)
    assert "PATH" in plist["EnvironmentVariables"]

    unit = autostart.systemd_unit()
    assert "-m da_server.keeper" in unit and "Restart=on-failure" in unit and "WantedBy=default.target" in unit
    assert f"WorkingDirectory={config.ROOT if config.SOURCE else config.HOME}" in unit

    s = autostart.status()
    assert s["kind"] in ("scheduled task", "launchd agent", "systemd user unit") and isinstance(s["installed"], bool)


def test_the_keeper_stays_out_of_the_way(tmp_path, monkeypatch):
    monkeypatch.setattr(keeper, "STATE", tmp_path)
    monkeypatch.setattr(keeper, "OFF", tmp_path / "keeper.off")
    monkeypatch.setattr(keeper, "LOCK", tmp_path / "keeper.lock")
    monkeypatch.setattr(keeper, "LOGS", tmp_path / "logs")
    (tmp_path / "keeper.off").write_text("stopped", encoding="utf-8")
    assert keeper.main() == 0 and not (tmp_path / "logs" / "keeper.log").exists(), "stopped on purpose: it does nothing"
    (tmp_path / "keeper.off").unlink()
    held = hostos.lock_file(tmp_path / "keeper.lock")
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r}); from pathlib import Path; from da_server import keeper; "
            f"keeper.STATE = Path({str(tmp_path)!r}); keeper.OFF = keeper.STATE / 'keeper.off'; keeper.LOCK = keeper.STATE / 'keeper.lock'; "
            "keeper.LOGS = keeper.STATE / 'logs'; print(keeper.main())")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env={**os.environ, "THARAVU_HOME": str(tmp_path)})
    assert r.stdout.strip() == "0" and not (tmp_path / "logs" / "keeper.log").exists(), "a second keeper leaves at once: " + r.stderr[-300:]
    held.close()
    if hostos.IS_WIN:
        exe = Path(sys.executable)
        monkeypatch.setattr(sys, "executable", str(exe.parent / "pythonw.exe"))
        if (exe.parent / "pythonw.exe").exists():
            assert Path(keeper.python()).name.lower() == "python.exe", "the server gets the console interpreter"


# ---------------------------------------------------------------------------------------------- the sandbox image
def test_the_sandbox_image_is_built_from_the_client_alone(monkeypatch):
    seen = {}

    def fake(args, timeout=120, **kw):
        ctx = Path(args[-1])
        seen["files"] = sorted(str(p.relative_to(ctx)).replace("\\", "/") for p in ctx.rglob("*") if p.is_file())
        seen["args"] = args
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(sandbox, "sh", fake)
    sandbox.build_agent_image("x:1", "base:1")
    assert seen["files"] == ["Dockerfile", "da_client/da.py"], "nothing else of this computer is sent to Docker"
    assert "BASE=base:1" in seen["args"] and not Path(seen["args"][-1]).exists()
    text = config.DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY da_client/da.py /opt/da/da.py" in text


# ---------------------------------------------------------------------------------------------- the command
def test_the_command_line(tmp_path, capsys):
    from tharavu_labs import cli
    assert cli.main(["version"]) == 0 and capsys.readouterr().out.strip().count(".") == 2
    assert cli.main(["where"]) == 0
    out = capsys.readouterr().out
    assert str(config.HOME) in out and "plugins" in out
    assert cli.main([]) == 0 and "tharavu" in capsys.readouterr().out

    assert cli.main(["plugins", "new", "fee_tools"]) == 0
    made = config.PLUGINS / "fee_tools"
    assert (made / "plugin.py").exists() and 'name = "fee_tools"' in (made / "plugin.toml").read_text()
    assert cli.main(["plugins", "new", "fee_tools"]) == 1 and cli.main(["plugins", "new", "9 bad"]) == 1
    capsys.readouterr()
    assert cli.main(["plugins"]) == 0 and "fee_tools" in capsys.readouterr().out
    assert cli.main(["plugins", "enable", "fee_tools"]) == 0
    from da_server import commands
    r = commands.dispatch("fee_tools hello", {"name": "Asha"})
    assert r["ok"] and r["summary"] == "hello, Asha", r
    assert cli.main(["plugins", "disable", "fee_tools"]) == 0
    assert cli.main(["plugins", "enable", "nope"]) == 1
    import shutil
    shutil.rmtree(made)


def test_doctor_names_what_is_missing_and_how_to_get_it(capsys, monkeypatch):
    from tharavu_labs import cli
    rows = cli.checks()
    by = {r["what"]: r for r in rows}
    assert by["Python 3.12 or newer"]["ok"] and by["Home folder"]["ok"]
    assert all(set(r) == {"what", "ok", "detail", "fix", "needed"} for r in rows)
    assert all(r["fix"] for r in rows if not r["ok"]), "everything missing comes with what to do about it"
    assert any(r["what"].startswith("Power BI Desktop") and not r["needed"] for r in rows), "Power BI is never a requirement"
    code = cli.main(["doctor", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["system"]["system"] == hostos.NAME and len(out["checks"]) == len(rows)
    assert code == (1 if any(not r["ok"] and r["needed"] for r in rows) else 0)


def test_doctor_and_the_first_run_say_how_to_update_llmdyno_and_llama_cpp(monkeypatch):
    """R-031: this application speaks LLMDyno's public API 1.x (LLMDyno 0.7). An older LLMDyno is refused by the
    bridge, and both checks give the command that updates it; a llama.cpp far behind is named with its own command."""
    from tharavu_labs import cli
    from da_server import llmdyno_bridge, models, onboarding
    old = "Tharavu Labs needs LLMDyno 0.7 or later (its public API 1.x); this is LLMDyno 0.6.3. Update it: uv tool upgrade llmdyno"

    def too_old():
        raise llmdyno_bridge.LLMDynoError(old)
    monkeypatch.setattr(llmdyno_bridge, "paths", too_old)
    row = next(r for r in cli.checks() if r["what"] == "LLMDyno (runs the models)")
    assert not row["ok"] and row["needed"] and "0.6.3" in row["detail"] and row["fix"].startswith("uv tool upgrade llmdyno")
    monkeypatch.setattr(models, "available", lambda: (True, ""))
    item = next(i for i in onboarding.checks()["items"] if i["id"] == "llmdyno")
    assert not item["ok"] and item["fix"] == "uv tool upgrade llmdyno"

    monkeypatch.setattr(llmdyno_bridge, "paths", lambda: {"version": "0.7.1", "api_version": "1.0", "data": "x", "harnesses": [],
                                                          "llama": {"installed": True, "dir": "x", "version": "b12800"},
                                                          "llama_status": {"version": "b12800", "latest": "b13034", "behind": 234, "outdated": True}})
    rows = {r["what"]: r for r in cli.checks()}
    assert rows["LLMDyno (runs the models)"]["ok"] and "API 1.0" in rows["LLMDyno (runs the models)"]["detail"]
    behind = rows["llama.cpp is current"]
    assert not behind["ok"] and not behind["needed"] and "234 builds behind" in behind["detail"] and behind["fix"].startswith("llmdyno update-llama-cpp")
    assert next(i for i in onboarding.checks()["items"] if i["id"] == "llmdyno")["detail"] == "version 0.7.1"


def test_an_llmdyno_before_0_9_is_named_as_the_slow_one(monkeypatch):
    """R-038: LLMDyno 0.8 brought MTP drafting and the GPU expert cache (about twice as fast), and 0.9 stopped it from
    answering with a slower layout while the model is loaded (U-19). Before 0.9 both checks say so, as advice: the
    Studio still works, so it is never a requirement. 0.9 (API 1.2) and later say nothing."""
    from tharavu_labs import cli
    from da_server import llmdyno_bridge, models, onboarding
    assert llmdyno_bridge.slow_reason("1.0").startswith("no MTP drafting")
    assert "reloads the model" in llmdyno_bridge.slow_reason("1.1")
    assert all(llmdyno_bridge.slow_reason(v) is None for v in ("1.2", "1.10", "2.0", "", None, "x"))
    monkeypatch.setattr(models, "available", lambda: (True, ""))
    what = "LLMDyno runs local models the fast way (0.9 or later)"
    for version, api, slow in (("0.7.1", "1.0", True), ("0.8.0", "1.1", True), ("0.9.0", "1.2", False)):
        monkeypatch.setattr(llmdyno_bridge, "paths", lambda v=version, a=api: {"version": v, "api_version": a, "data": "x", "harnesses": [],
                                                                               "llama": {}, "llama_status": {}})
        rows = {r["what"]: r for r in cli.checks()}
        items = {i["id"]: i for i in onboarding.checks()["items"]}
        assert rows["LLMDyno (runs the models)"]["ok"] and items["llmdyno"]["ok"]
        if slow:
            row, item = rows[what], items["llmdyno_speed"]
            assert not row["ok"] and not row["needed"] and version in row["detail"] and row["fix"].startswith("uv tool upgrade llmdyno")
            assert not item["ok"] and item["optional"] and "uv tool upgrade llmdyno" in item["fix"]
        else:
            assert what not in rows and "llmdyno_speed" not in items
    ready = onboarding.checks()["ready"]
    monkeypatch.setattr(llmdyno_bridge, "paths", lambda: {"version": "0.8.0", "api_version": "1.1", "data": "x", "harnesses": [],
                                                          "llama": {}, "llama_status": {}})
    assert onboarding.checks()["ready"] == ready, "advice only: an older LLMDyno never stops the first run"


# ---------------------------------------------------------------------------------------------- what CI on three systems found
def test_the_sandbox_runs_as_the_person_who_runs_the_studio_where_docker_mounts_folders_as_they_are(monkeypatch):
    """Docker Engine on Linux (CI, 2026-12-01): the container's root, with every capability dropped, could not write
    into the workspace or its own home ("EACCES: mkdir /sessions/…"), so every turn failed. There the containers run
    as the user who runs the Studio; with Docker Desktop and rootless Docker they already write as that user."""
    told = {"out": "Ubuntu 26.04 LTS|[\"name=apparmor\",\"name=seccomp,profile=builtin\",\"name=cgroupns\"]"}
    monkeypatch.setattr(sandbox, "sh", lambda args, timeout=120, **kw: subprocess.CompletedProcess(args, 0, told["out"], ""))
    monkeypatch.setattr(os, "getuid", lambda: 1001, raising=False)
    monkeypatch.setattr(os, "getgid", lambda: 118, raising=False)
    monkeypatch.delenv("THARAVU_SANDBOX_USER", raising=False)

    monkeypatch.setattr(sandbox, "IS_LINUX", True)
    assert sandbox.run_as() == ["--user", "1001:118"]
    told["out"] = "Docker Desktop|[\"name=seccomp,profile=unconfined\",\"name=cgroupns\"]"
    assert sandbox.run_as() == [], "Docker Desktop's file sharing already gives the files to the folder's owner"
    told["out"] = "Ubuntu 26.04 LTS|[\"name=seccomp,profile=builtin\",\"name=rootless\",\"name=cgroupns\"]"
    assert sandbox.run_as() == [], "rootless Docker: the container's root is this user"
    told["out"] = "Ubuntu 26.04 LTS|[\"name=apparmor\"]"
    monkeypatch.setattr(os, "getuid", lambda: 0, raising=False)
    assert sandbox.run_as() == [], "the Studio run by root: nothing to change"
    monkeypatch.setattr(os, "getuid", lambda: 1001, raising=False)

    monkeypatch.setattr(sandbox, "IS_LINUX", False)
    assert sandbox.run_as() == [], "Windows and macOS always have Docker Desktop or something like it in between"
    monkeypatch.setenv("THARAVU_SANDBOX_USER", "2000:2000")
    assert sandbox.run_as() == ["--user", "2000:2000"]
    monkeypatch.setattr(sandbox, "IS_LINUX", True)
    monkeypatch.setenv("THARAVU_SANDBOX_USER", "image")
    assert sandbox.run_as() == []


def test_a_docker_that_is_not_there_is_not_waited_for(monkeypatch):
    """macOS without Docker (CI, 2026-12-01): `open -ga Docker` found no such application, and the keeper then waited
    two and a half minutes for it before starting the Studio. Started at sign-in, the Studio came up that much late."""
    ran, slept = [], []

    def run(cmd, **kw):
        ran.append(cmd[0])
        if cmd[0] == "docker":
            return subprocess.CompletedProcess(cmd, 1, b"", b"Cannot connect to the Docker daemon")
        return subprocess.CompletedProcess(cmd, 1, b"", b"Unable to find application named 'Docker'")

    monkeypatch.setattr(hostos.subprocess, "run", run)
    monkeypatch.setattr(time, "sleep", lambda s: slept.append(s))
    monkeypatch.setattr(hostos, "IS_MAC", True)
    monkeypatch.setattr(hostos, "IS_LINUX", False)

    # no docker command at all: nothing is tried
    monkeypatch.setattr(hostos.shutil, "which", lambda name, path=None: None)
    assert hostos.start_docker({"PATH": "/usr/bin"}) is False and ran == ["docker"] and not slept

    # the docker command is there, the application is not: asked once, not waited for
    ran.clear()
    monkeypatch.setattr(hostos.shutil, "which", lambda name, path=None: f"/usr/bin/{name}" if name in ("docker", "open") else None)
    assert hostos.start_docker({"PATH": "/usr/bin"}) is False and "open" in ran and not slept

    # an application that does start is waited for, until Docker answers
    ran.clear()
    state = {"probes": 0}

    def starts(cmd, **kw):
        ran.append(cmd[0])
        if cmd[0] == "docker":
            state["probes"] += 1
            return subprocess.CompletedProcess(cmd, 0 if state["probes"] >= 4 else 1, b"29.0.1", b"")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(hostos.subprocess, "run", starts)
    assert hostos.start_docker({"PATH": "/usr/bin"}) is True and slept, "it waited, and Docker came up"


# ---------------------------------------------------------------------------------------------- the old name
def test_the_old_environment_names_are_still_read(monkeypatch):
    """Before 0.5 the settings were LOCALDA_*; an older installation's scheduled task and scripts still set them."""
    for k in ("THARAVU_SOMETHING", "LOCALDA_SOMETHING"):
        monkeypatch.delenv(k, raising=False)
    assert config.env("SOMETHING", "default") == "default"
    monkeypatch.setenv("LOCALDA_SOMETHING", "old")
    assert config.env("SOMETHING", "default") == "old"
    monkeypatch.setenv("THARAVU_SOMETHING", "new")
    assert config.env("SOMETHING", "default") == "new", "the new name wins when both are set"
    assert sandbox.PREFIX == "tharavu-test" and sandbox.LEGACY_PREFIX == "localda-test"


def test_only_the_old_containers_of_this_platform_are_removed(monkeypatch):
    """An installation from before 0.5 left localda-agent, -llm, -edge and localda-internal behind; the proxy holds
    the model's port. They are removed before the runtime starts, and nothing else is: a container of somebody
    else's that happens to have one of those names, but not this platform's label, stays."""
    ran = []
    labels = {"localda-test-agent": "agent", "localda-test-llm": "proxy", "localda-test-edge": ""}

    def fake(args, timeout=120, **kw):
        ran.append(args)
        if args[:2] == ["docker", "inspect"]:
            name = args[-1]
            if name in labels:
                return subprocess.CompletedProcess(args, 0, labels[name] + "\n", "")
            return subprocess.CompletedProcess(args, 1, "", "no such object")
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(sandbox, "sh", fake)
    gone = sandbox.remove_legacy()
    assert gone == ["localda-test-agent", "localda-test-llm", "localda-test-internal"]
    removed = [a[-1] for a in ran if a[:3] == ["docker", "rm", "-f"]]
    assert removed == ["localda-test-agent", "localda-test-llm"], "the unlabelled one is not ours and stays"
    assert not any("tharavu" in " ".join(a) for a in ran), "the current containers are not touched"

    monkeypatch.setattr(sandbox, "LEGACY_PREFIX", None)          # a prefix of someone's own choosing has no past
    ran.clear()
    assert sandbox.remove_legacy() == [] and ran == []
