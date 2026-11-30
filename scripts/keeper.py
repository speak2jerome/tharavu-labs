"""Keeps Tharavu Labs running (ledger D-042).

Started at sign-in by the scheduled task "Tharavu Labs" (scripts/autostart.py installs it), with pythonw.exe, so
there is no window. It starts the server (run.py) and starts it again whenever it ends: a crash, a kill, anything.
It belongs to no terminal, browser or other program, so closing those does not end the Studio.

    stop on purpose     stop.cmd    (leaves state\\keeper.off; this script ends the server and exits)
    start again         start.cmd   (removes the file and starts the task)
    what it did         state\\logs\\keeper.log      the server's own output: state\\logs\\server.log

If something else already serves the Studio's port (start.cmd run by hand in a window, a development preview),
the keeper waits for it to go away instead of fighting it.
"""
from __future__ import annotations

import datetime
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("LOCALDA_STATE") or ROOT / "state")
PORT = int(os.environ.get("LOCALDA_UI_PORT") or 8790)
LOGS = STATE / "logs"
OFF = STATE / "keeper.off"                    # stop.cmd writes it; while it exists the keeper does nothing
LOCK = STATE / "keeper.lock"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOG_MAX = 8 * 1024 * 1024


def log(text: str) -> None:
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "keeper.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")
    except OSError:
        pass


def only_one():
    """One keeper at a time: a second one (the task firing again, start.cmd) finds the lock held and leaves."""
    STATE.mkdir(parents=True, exist_ok=True)
    f = open(LOCK, "a+")
    try:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except ImportError:                      # not Windows: no lock, the scheduler is trusted to start one
        return f
    except OSError:
        f.close()
        return None
    return f


def answers() -> bool:
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1.5).close()
        return True
    except OSError:
        return False


def environment() -> dict:
    env = dict(os.environ)
    env.setdefault("LLMDYNO_DATA", r"C:\LocalDA\llmdyno")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PATH"] = str(Path.home() / ".local" / "bin") + os.pathsep + env.get("PATH", "")
    return env


def run_quiet(cmd: list[str], env: dict, timeout: float) -> bool:
    try:
        return subprocess.run(cmd, env=env, capture_output=True, timeout=timeout, creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def docker_up(env: dict) -> bool:
    """The sandbox needs Docker. Start Docker Desktop when it is not running, as start.cmd does."""
    probe = ["docker", "version", "--format", "{{.Server.Version}}"]
    if run_quiet(probe, env, 25):
        return True
    log("Docker is not running: starting Docker Desktop")
    run_quiet(["llmdyno", "start-docker"], env, 240)
    for _ in range(50):
        if OFF.exists():
            return False
        if run_quiet(probe, env, 25):
            log("Docker is up")
            return True
        time.sleep(3)
    log("Docker did not come up; starting the server anyway (the Studio will say what is missing)")
    return False


def die_with_me(proc: subprocess.Popen):
    """The server ends when the keeper ends (ended from Task Scheduler or Task Manager): no orphan holding the port.
    The same device the server uses for the model server (runtime._die_with_me)."""
    try:
        import win32api
        import win32con
        import win32job
        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid)
        win32job.AssignProcessToJobObject(job, handle)
        win32api.CloseHandle(handle)
        return job
    except Exception:  # noqa: BLE001
        return None


def serve(env: dict) -> tuple[int | None, float]:
    """Run the server until it ends or stop.cmd asks. Returns (exit code or None when stopped on purpose, seconds it ran)."""
    LOGS.mkdir(parents=True, exist_ok=True)
    out = LOGS / "server.log"
    try:
        if out.exists() and out.stat().st_size > LOG_MAX:
            out.replace(LOGS / "server.log.1")
    except OSError:
        pass
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    started = time.time()
    with open(out, "ab") as f:
        f.write(f"\n===== started by the keeper {datetime.datetime.now():%Y-%m-%d %H:%M:%S} =====\n".encode())
        f.flush()
        proc = subprocess.Popen([str(python if python.exists() else sys.executable), str(ROOT / "run.py")], cwd=str(ROOT), env=env,
                                stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        job = die_with_me(proc)
        log(f"server started, pid {proc.pid}" + ("" if job else " (not in a job: it would outlive the keeper)"))
        while True:
            try:
                code = proc.wait(timeout=2)
                return code, time.time() - started
            except subprocess.TimeoutExpired:
                pass
            if OFF.exists():
                log("stop asked for (state\\keeper.off): ending the server")
                proc.terminate()
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return None, time.time() - started


def main() -> int:
    if OFF.exists():
        return 0                                  # stopped on purpose: stay stopped until start.cmd
    lock = only_one()
    if lock is None:
        return 0                                  # a keeper is already at work
    log(f"keeper started, pid {os.getpid()}")
    env = environment()
    quick = 0                                     # servers in a row that ended within a minute
    waiting = False
    while not OFF.exists():
        if answers():                             # someone else serves the Studio: leave it alone
            if not waiting:
                log(f"port {PORT} is already served by something else: waiting for it to end")
                waiting = True
            time.sleep(15)
            continue
        waiting = False
        docker_up(env)
        if OFF.exists():
            break
        code, ran = serve(env)
        if code is None:
            break
        quick = quick + 1 if ran < 60 else 0
        pause = min(120, 3 * 2 ** min(quick, 6)) if quick else 3
        log(f"server ended with code {code} after {ran:.0f} s; starting it again in {pause} s")
        for _ in range(pause):
            if OFF.exists():
                break
            time.sleep(1)
    log("keeper ended (stopped on purpose)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001  pythonw has no console: the log is the only place this can be seen
        log(f"keeper failed: {type(e).__name__}: {e}")
        sys.exit(1)
