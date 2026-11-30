"""Install, remove or show the scheduled task that keeps Tharavu Labs running (ledger D-042).

    .venv\\Scripts\\python.exe scripts\\autostart.py            install (or update) and start it
    .venv\\Scripts\\python.exe scripts\\autostart.py --status   what Windows knows about it
    .venv\\Scripts\\python.exe scripts\\autostart.py --remove   stop it and take the task out

The task "Tharavu Labs" belongs to the signed-in user, needs no administrator rights and runs only while that
user is signed in (the Studio drives Power BI Desktop and reads a vault that is tied to the user). It starts
scripts\\keeper.py at sign-in and again every five minutes; a keeper that is already running makes the new one
leave at once, so the repeat only matters when the keeper itself has been ended.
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

ROOT = Path(__file__).resolve().parent.parent
TASK = "Tharavu Labs"
OFF = Path(os.environ.get("LOCALDA_STATE") or ROOT / "state") / "keeper.off"


def task_xml(user: str, logon_trigger: bool) -> str:
    pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    logon = f"<LogonTrigger><Enabled>true</Enabled><UserId>{escape(user)}</UserId></LogonTrigger>" if logon_trigger else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Keeps Tharavu Labs (the local data analyst in {escape(str(ROOT))}) running: starts it at sign-in and again if it ends. Stop it with stop.cmd; remove this task with scripts\\autostart.py --remove.</Description>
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
      <Command>{escape(str(pythonw))}</Command>
      <Arguments>"{escape(str(ROOT / "scripts" / "keeper.py"))}"</Arguments>
      <WorkingDirectory>{escape(str(ROOT))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, errors="replace")


def install() -> int:
    user = f"{os.environ.get('USERDOMAIN') or os.environ.get('COMPUTERNAME', '')}\\{getpass.getuser()}".lstrip("\\")
    for logon in (True, False):                      # a sign-in trigger may need rights this account does not have
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as f:
            f.write(task_xml(user, logon))
        r = schtasks("/create", "/tn", TASK, "/xml", f.name, "/f")
        os.unlink(f.name)
        if r.returncode == 0:
            break
        print(("with a sign-in trigger: " if logon else "without it: ") + (r.stderr or r.stdout).strip())
    else:
        return 1
    print(f'Task "{TASK}" installed for {user}' + ("" if logon else " (no sign-in trigger: it starts within five minutes of signing in)"))
    OFF.unlink(missing_ok=True)
    r = schtasks("/run", "/tn", TASK)
    print((r.stdout or r.stderr).strip())
    return r.returncode


def remove() -> int:
    OFF.parent.mkdir(parents=True, exist_ok=True)
    OFF.write_text("stopped by scripts/autostart.py --remove\n", encoding="utf-8")      # the keeper ends the server and leaves
    time.sleep(6)
    schtasks("/end", "/tn", TASK)
    r = schtasks("/delete", "/tn", TASK, "/f")
    print((r.stdout or r.stderr).strip())
    OFF.unlink(missing_ok=True)                      # without the task the file has no purpose; start.cmd works as before
    return r.returncode


def status() -> int:
    r = schtasks("/query", "/tn", TASK, "/fo", "list", "/v")
    keep = ("TaskName", "Status", "Last Run Time", "Last Result", "Next Run Time", "Task To Run", "Run As User", "Scheduled Task State")
    lines = [ln for ln in r.stdout.splitlines() if ln.split(":")[0].strip() in keep]      # listed once per trigger: say it once
    print("\n".join(dict.fromkeys(lines)) or (r.stderr or "not installed").strip())
    print("stopped on purpose (state\\keeper.off exists)" if OFF.exists() else "not stopped on purpose")
    return r.returncode


if __name__ == "__main__":
    sys.exit(remove() if "--remove" in sys.argv else status() if "--status" in sys.argv else install())
