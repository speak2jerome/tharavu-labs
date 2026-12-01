"""Start Tharavu Labs at sign-in and keep it running: install, remove or show the system's own entry for it.

| System | What is installed | Where |
|---|---|---|
| Windows | a scheduled task "Tharavu Labs" for the signed-in user (no administrator rights) | Task Scheduler |
| macOS | a launchd agent `com.tharavu.labs` | ~/Library/LaunchAgents/com.tharavu.labs.plist |
| Linux | a systemd user unit `tharavu-labs.service` | ~/.config/systemd/user/tharavu-labs.service |

Each starts the keeper (keeper.py), which starts the server and starts it again if it ends. It runs only while the
user is signed in: the Studio reads a vault that is tied to the user, and on Windows drives Power BI Desktop. (On
Linux `loginctl enable-linger <user>` lets user units run without a session; that is the user's decision.)

    tharavu autostart install | remove | status
"""
from __future__ import annotations

import getpass
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

from . import config, hostos

TASK = "Tharavu Labs"
LABEL = "com.tharavu.labs"
UNIT = "tharavu-labs.service"
OFF = config.STATE / "keeper.off"


def _python(windowless: bool = False) -> Path:
    exe = Path(sys.executable)
    if hostos.IS_WIN:
        want = exe.parent / ("pythonw.exe" if windowless else "python.exe")
        if want.exists():
            return want
    return exe


def _cwd() -> Path:
    return config.ROOT if config.SOURCE else config.HOME


def _env() -> dict:
    """What the keeper needs to find its home again when the scheduler starts it."""
    env = {}
    names = ["THARAVU_HOME", "LLMDYNO_DATA"] + [f"{p}_{n}" for n in ("STATE", "WORKSPACE", "UI_PORT", "AGENT_PORT", "MODEL_PORT")
                                              for p in ("THARAVU", "LOCALDA")]
    for k in names:
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, errors="replace", creationflags=hostos.NOWIN)


# ---------------------------------------------------------------------------------------------- Windows
def task_xml(user: str, logon_trigger: bool) -> str:
    logon = f"<LogonTrigger><Enabled>true</Enabled><UserId>{escape(user)}</UserId></LogonTrigger>" if logon_trigger else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Keeps Tharavu Labs (the local data analyst in {escape(str(_cwd()))}) running: starts it at sign-in and again if it ends. Stop it with "tharavu stop"; remove this task with "tharavu autostart remove".</Description>
  </RegistrationInfo>
  <Triggers>
    {logon}
    <TimeTrigger>
      <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author"><UserId>{escape(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>4</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(_python(windowless=True)))}</Command>
      <Arguments>-m da_server.keeper</Arguments>
      <WorkingDirectory>{escape(str(_cwd()))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _win_install() -> tuple[bool, str]:
    user = f"{os.environ.get('USERDOMAIN') or os.environ.get('COMPUTERNAME', '')}\\{getpass.getuser()}".lstrip("\\")
    said = []
    for logon in (True, False):                      # a sign-in trigger may need rights this account does not have
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as f:
            f.write(task_xml(user, logon))
        r = _run(["schtasks", "/create", "/tn", TASK, "/xml", f.name, "/f"])
        os.unlink(f.name)
        if r.returncode == 0:
            return True, f'the task "{TASK}" is installed for {user}' + ("" if logon else " (no sign-in trigger: it starts within five minutes of signing in)")
        said.append((r.stderr or r.stdout).strip())
    return False, "; ".join(said)


def _win_status() -> dict:
    r = _run(["schtasks", "/query", "/tn", TASK, "/fo", "list", "/v"])
    if r.returncode != 0:
        return {"installed": False}
    keep = ("Status", "Last Run Time", "Last Result", "Next Run Time", "Task To Run")
    lines = dict.fromkeys(ln.strip() for ln in r.stdout.splitlines() if ln.split(":")[0].strip() in keep)
    return {"installed": True, "detail": "; ".join(lines)}


# ---------------------------------------------------------------------------------------------- macOS
def _plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def launchd_plist() -> str:
    env = {**_env(), "PATH": os.pathsep.join(hostos.user_bin() + ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])}
    env_xml = "".join(f"\n      <key>{escape(k)}</key><string>{escape(v)}</string>" for k, v in env.items())
    logs = config.STATE / "logs"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>{LABEL}</string>
    <key>ProgramArguments</key>
    <array><string>{escape(str(_python()))}</string><string>-m</string><string>da_server.keeper</string></array>
    <key>WorkingDirectory</key><string>{escape(str(_cwd()))}</string>
    <key>EnvironmentVariables</key>
    <dict>{env_xml}
    </dict>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
    <key>ProcessType</key><string>Interactive</string>
    <key>StandardOutPath</key><string>{escape(str(logs / "keeper.out.log"))}</string>
    <key>StandardErrorPath</key><string>{escape(str(logs / "keeper.out.log"))}</string>
</dict>
</plist>
"""


def _mac_install() -> tuple[bool, str]:
    p = _plist_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    (config.STATE / "logs").mkdir(parents=True, exist_ok=True)
    domain = f"gui/{os.getuid()}"
    _run(["launchctl", "bootout", domain, str(p)])
    p.write_text(launchd_plist(), encoding="utf-8")
    r = _run(["launchctl", "bootstrap", domain, str(p)])
    if r.returncode != 0:
        r = _run(["launchctl", "load", "-w", str(p)])            # older systems
    return r.returncode == 0, f"the launchd agent {LABEL} is installed ({p})" if r.returncode == 0 else (r.stderr or r.stdout).strip()


# ---------------------------------------------------------------------------------------------- Linux
def _unit_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / UNIT


def systemd_unit() -> str:
    env = "".join(f'Environment="{k}={v}"\n' for k, v in _env().items())
    return f"""[Unit]
Description=Tharavu Labs, a local AI data analyst (keeps the Studio running)
After=default.target

[Service]
Type=simple
WorkingDirectory={_cwd()}
ExecStart={_python()} -m da_server.keeper
{env}Environment="PATH={os.pathsep.join(hostos.user_bin() + ["/usr/local/bin", "/usr/bin", "/bin"])}"
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
"""


def _linux_install() -> tuple[bool, str]:
    p = _unit_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(systemd_unit(), encoding="utf-8")
    _run(["systemctl", "--user", "daemon-reload"])
    r = _run(["systemctl", "--user", "enable", "--now", UNIT])
    if r.returncode != 0:
        return False, ((r.stderr or r.stdout).strip() or "systemctl --user is not available") + f" (the unit file is at {p})"
    return True, f"the systemd user unit {UNIT} is installed ({p}); it runs while you are signed in (loginctl enable-linger keeps it running after)"


# ---------------------------------------------------------------------------------------------- one interface
def installed() -> bool:
    if hostos.IS_WIN:
        return _run(["schtasks", "/query", "/tn", TASK]).returncode == 0
    if hostos.IS_MAC:
        return _plist_path().exists()
    return _unit_path().exists()


def install(start: bool = True) -> tuple[bool, str]:
    # "Stopped on purpose" is cleared first: launchd and systemd start the keeper the moment the entry is installed, and
    # a keeper that still finds the flag ends at once, successfully, so nothing would start it again.
    was_off = OFF.exists()
    OFF.unlink(missing_ok=True)
    done, text = _win_install() if hostos.IS_WIN else _mac_install() if hostos.IS_MAC else _linux_install()
    if done and start:
        trigger()
    if not done and was_off:
        OFF.parent.mkdir(parents=True, exist_ok=True)
        OFF.write_text("stopped (start at sign-in could not be installed)\n", encoding="utf-8")
    return done, text


def trigger() -> bool:
    """Have the scheduler start the keeper now."""
    if hostos.IS_WIN:
        return _run(["schtasks", "/run", "/tn", TASK]).returncode == 0
    if hostos.IS_MAC:
        return _run(["launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL}"]).returncode == 0
    return _run(["systemctl", "--user", "start", UNIT]).returncode == 0


def remove() -> tuple[bool, str]:
    OFF.parent.mkdir(parents=True, exist_ok=True)
    OFF.write_text("stopped by tharavu autostart remove\n", encoding="utf-8")       # the keeper ends the server and leaves
    time.sleep(6)
    if hostos.IS_WIN:
        _run(["schtasks", "/end", "/tn", TASK])
        r = _run(["schtasks", "/delete", "/tn", TASK, "/f"])
    elif hostos.IS_MAC:
        r = _run(["launchctl", "bootout", f"gui/{os.getuid()}", str(_plist_path())])
        _plist_path().unlink(missing_ok=True)
    else:
        r = _run(["systemctl", "--user", "disable", "--now", UNIT])
        _unit_path().unlink(missing_ok=True)
        _run(["systemctl", "--user", "daemon-reload"])
    OFF.unlink(missing_ok=True)                      # without the entry the file has no purpose
    return r.returncode == 0, (r.stdout or r.stderr).strip() or "removed"


def status() -> dict:
    """{"installed", "detail", "stopped_on_purpose", "kind"}."""
    kind = "scheduled task" if hostos.IS_WIN else "launchd agent" if hostos.IS_MAC else "systemd user unit"
    if hostos.IS_WIN:
        s = _win_status()
    elif hostos.IS_MAC:
        s = {"installed": _plist_path().exists(), "detail": str(_plist_path()) if _plist_path().exists() else ""}
    else:
        s = {"installed": _unit_path().exists()}
        if s["installed"]:
            r = _run(["systemctl", "--user", "is-active", UNIT])
            s["detail"] = f"{_unit_path()} ({(r.stdout or r.stderr).strip() or 'unknown'})"
    return {"kind": kind, "installed": bool(s.get("installed")), "detail": s.get("detail") or "", "stopped_on_purpose": OFF.exists()}
