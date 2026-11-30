"""Keeps Tharavu Labs running (ledger D-042), on Windows, macOS and Linux.

Started at sign-in by the system's own scheduler (autostart.py installs that: a scheduled task, a launchd agent, a
systemd user unit), or by `tharavu start`. It starts the server and starts it again whenever it ends: a crash, a
kill, anything. It belongs to no terminal, browser or other program, so closing those does not end the Studio.

    stop on purpose     tharavu stop     (leaves state/keeper.off; the keeper ends the server and exits)
    start again         tharavu start    (removes the file and starts the keeper)
    what it did         state/logs/keeper.log        the server's own output: state/logs/server.log

If something else already serves the Studio's port (a server run by hand in a terminal, a development preview), the
keeper waits for it to go away instead of fighting it.

    python -m da_server.keeper
"""
from __future__ import annotations

import datetime
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import config, hostos

STATE = config.STATE
PORT = config.UI_PORT
LOGS = STATE / "logs"
OFF = STATE / "keeper.off"                    # `tharavu stop` writes it; while it exists the keeper does nothing
LOCK = STATE / "keeper.lock"
LOG_MAX = 8 * 1024 * 1024


def log(text: str) -> None:
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "keeper.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")
    except OSError:
        pass


def answers(port: int = PORT) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1.5).close()
        return True
    except OSError:
        return False


def environment() -> dict:
    env = dict(os.environ)
    env.setdefault("LLMDYNO_DATA", str(config.LLMDYNO_DATA))
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PATH"] = os.pathsep.join(hostos.user_bin() + [str(Path.home() / ".local" / "bin"), env.get("PATH", "")])
    return env


def python() -> str:
    """The interpreter the server runs with: the console one beside a windowless `pythonw`."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")
    return str(exe)


def serve(env: dict) -> tuple[int | None, float]:
    """Run the server until it ends or a stop is asked for. Returns (exit code, or None when stopped on purpose; seconds it ran)."""
    LOGS.mkdir(parents=True, exist_ok=True)
    out = LOGS / "server.log"
    try:
        if out.exists() and out.stat().st_size > LOG_MAX:
            out.replace(LOGS / "server.log.1")
    except OSError:
        pass
    started = time.time()
    cwd = str(config.ROOT if config.SOURCE else config.HOME)
    with open(out, "ab") as f:
        f.write(f"\n===== started by the keeper {datetime.datetime.now():%Y-%m-%d %H:%M:%S} =====\n".encode())
        f.flush()
        # tied to the keeper: when the keeper is ended (from the scheduler, a task manager), no orphan holds the port
        proc, tie = hostos.popen_tied([python(), "-m", "da_server.main"], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f,
                                      stderr=subprocess.STDOUT)
        log(f"server started, pid {proc.pid}" + ("" if tie else " (not tied to the keeper: it would outlive it)"))
        while True:
            try:
                code = proc.wait(timeout=2)
                return code, time.time() - started
            except subprocess.TimeoutExpired:
                pass
            if OFF.exists():
                log("stop asked for (state/keeper.off): ending the server")
                proc.terminate()
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return None, time.time() - started


def main() -> int:
    STATE.mkdir(parents=True, exist_ok=True)
    if OFF.exists():
        return 0                                  # stopped on purpose: stay stopped until `tharavu start`
    lock = hostos.lock_file(LOCK)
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
        if not hostos.start_docker(env, stop=OFF.exists):
            log("Docker is not running; starting the server anyway (the Studio will say what is missing)")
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


def run() -> int:
    try:
        return main()
    except Exception as e:  # noqa: BLE001  a windowless process has no console: the log is the only place this can be seen
        log(f"keeper failed: {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(run())
