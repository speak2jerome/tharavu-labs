"""What differs between Windows, macOS and Linux, in one place.

| | Windows | macOS | Linux |
|---|---|---|---|
| a child that ends with its parent | a job object | a watcher on the parent | PR_SET_PDEATHSIG |
| one instance at a time | msvcrt lock | fcntl lock | fcntl lock |
| the vault's key (vault.py) | DPAPI | the login Keychain | the Secret Service keyring, else a file only the user can read |
| start at sign-in (autostart.py) | Task Scheduler | a launchd agent | a systemd user unit |
| the sandbox reaches the host at | host.docker.internal (Docker Desktop) | the same | the Docker bridge's gateway |
| Power BI Desktop | yes | no: reports are read from their files | no: the same |
| Word, Excel, PowerPoint | COM | LibreOffice | LibreOffice |

Nothing here imports a Windows-only module at import time.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

# PDFium (pypdfium2) is not thread-safe: the library says so, and two pages drawn at the same moment end in an access
# violation that leaves it unusable for the rest of the process. Everything that opens a PDF with it holds this lock,
# from opening the document to closing it.
PDFIUM = threading.RLock()

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
NAME = "Windows" if IS_WIN else "macOS" if IS_MAC else "Linux" if IS_LINUX else sys.platform
NOWIN = subprocess.CREATE_NO_WINDOW if IS_WIN else 0


# ---------------------------------------------------------------------------------------------- processes
def _job_for(proc: subprocess.Popen):
    """Windows: put the child in a job that is closed, and with it the child, when this process ends however it ends."""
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
    except Exception:  # noqa: BLE001  (already in a job that forbids nesting, pywin32 missing)
        return None


def _pdeathsig() -> None:
    """Linux, in the child before exec: be sent SIGTERM when the parent dies."""
    import ctypes
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)       # PR_SET_PDEATHSIG
    except OSError:
        pass


def _watch_parent(proc: subprocess.Popen) -> object:
    """macOS has neither device: a small watcher process ends the child when this process is gone."""
    code = ("import os, sys, time, signal\n"
            "parent, child = int(sys.argv[1]), int(sys.argv[2])\n"
            "while True:\n"
            "    time.sleep(2)\n"
            "    try:\n"
            "        os.kill(child, 0)\n"
            "    except OSError:\n"
            "        break\n"
            "    try:\n"
            "        os.kill(parent, 0)\n"
            "    except OSError:\n"
            "        try:\n"
            "            os.kill(child, signal.SIGTERM)\n"
            "        except OSError:\n"
            "            pass\n"
            "        break\n")
    try:
        return subprocess.Popen([sys.executable, "-c", code, str(os.getpid()), str(proc.pid)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None


def popen_tied(args: list[str], **kw) -> tuple[subprocess.Popen, object]:
    """Start a child that ends when this process ends, however it ends (a crash, a kill): no orphan keeps a GPU or a
    port. Returns (process, something to keep a reference to for as long as the child should live)."""
    if IS_WIN:
        proc = subprocess.Popen(args, creationflags=kw.pop("creationflags", NOWIN), **kw)
        return proc, _job_for(proc)
    if IS_LINUX and threading.current_thread() is threading.main_thread():
        proc = subprocess.Popen(args, preexec_fn=_pdeathsig, **kw)
        return proc, True
    # Linux sends PR_SET_PDEATHSIG's signal when the *thread* that started the child ends, not the process. The
    # model server is started from a thread that ends as soon as the runtime is up, and on Linux it was killed three
    # seconds after it had loaded (CI, 2026-12-01). From any other thread, the watcher process does the same job.
    proc = subprocess.Popen(args, **kw)
    return proc, _watch_parent(proc)


def lock_file(path: Path):
    """An exclusive lock for one-instance-at-a-time. Returns the open file (keep it), or None when another holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        if IS_WIN:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def open_path(path: Path | str) -> bool:
    """Open a file or folder with the program the system uses for it."""
    try:
        if IS_WIN:
            os.startfile(str(path))                                                # noqa: S606
        else:
            subprocess.Popen(["open" if IS_MAC else "xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------------------------- this machine
def timezone() -> str:
    """The IANA name of this computer's time zone (for the sandbox, so that 'today' means the user's today)."""
    env = os.environ.get("THARAVU_TZ") or os.environ.get("TZ")
    if env and "/" in env:
        return env
    try:
        import tzlocal
        name = tzlocal.get_localzone_name()
        if name:
            return name
    except Exception:  # noqa: BLE001
        pass
    if not IS_WIN:
        try:
            link = os.path.realpath("/etc/localtime")
            if "/zoneinfo/" in link:
                return link.split("/zoneinfo/", 1)[1]
            text = Path("/etc/timezone").read_text(encoding="utf-8").strip()
            if text:
                return text
        except OSError:
            pass
    return "UTC"


def user_bin() -> list[str]:
    """Folders where tools installed for one user live (uv, pipx, llmdyno), to add to PATH for a background service."""
    home = Path.home()
    out = [home / ".local" / "bin"]
    if IS_MAC:
        # Homebrew's two places, and where Docker Desktop ("User" install) and Rancher Desktop put the docker command
        out += [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), home / ".docker" / "bin", home / ".rd" / "bin"]
    return [str(p) for p in out if p.exists()]


# ---------------------------------------------------------------------------------------------- Docker
def _sh(args: list[str], timeout: float = 20) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NOWIN)
    except (OSError, subprocess.TimeoutExpired):
        return None


_gateway: str | None = None


def bridge_gateway() -> str | None:
    """Linux: the address of this computer on Docker's default bridge (containers reach the host through it)."""
    global _gateway
    if _gateway is None:
        r = _sh(["docker", "network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}"])
        _gateway = (r.stdout.strip() if r and r.returncode == 0 else "") or ""
    return _gateway or None


def docker_desktop() -> bool:
    """Is the Docker in use Docker Desktop (it forwards host.docker.internal to this computer's loopback)?"""
    if IS_WIN or IS_MAC:
        return True
    r = _sh(["docker", "info", "--format", "{{.OperatingSystem}}"])
    return bool(r and r.returncode == 0 and "docker desktop" in r.stdout.lower())


def sandbox_host() -> str:
    """Where a service on this computer must listen for the sandbox's proxies to reach it, and nobody else.

    With Docker Desktop that is the loopback: Docker forwards host.docker.internal to it. With Docker Engine on Linux
    there is no such forwarding, so the service listens on the Docker bridge's gateway address instead: reachable
    from containers, not from the network. `THARAVU_SANDBOX_HOST` overrides it (Colima, Podman, rootless Docker)."""
    env = os.environ.get("THARAVU_SANDBOX_HOST")
    if env:
        return env
    if IS_LINUX and not docker_desktop():
        return bridge_gateway() or "127.0.0.1"
    return "127.0.0.1"


def start_docker(env: dict | None = None, wait_s: int = 150, stop=None) -> bool:
    """Start Docker when it is not running: Docker Desktop on Windows and macOS, the user's or the system's service on
    Linux. True when the daemon answers. `stop()` returning True abandons the wait."""
    import time
    probe = ["docker", "version", "--format", "{{.Server.Version}}"]

    def up() -> bool:
        try:
            return subprocess.run(probe, env=env, capture_output=True, timeout=25, creationflags=NOWIN).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    if up():
        return True
    if not shutil.which("docker", path=(env or os.environ).get("PATH")):
        return False                    # no Docker on this computer: nothing to start, and nothing to wait for
    tries: list[list[str]] = []
    if shutil.which("llmdyno", path=(env or os.environ).get("PATH")):
        tries.append(["llmdyno", "start-docker"])
    if IS_MAC:
        tries += [["open", "-ga", "Docker"], ["colima", "start"]]
    elif IS_LINUX:
        tries += [["systemctl", "--user", "start", "docker-desktop"], ["systemctl", "--user", "start", "docker"]]
    for cmd in tries:
        if not shutil.which(cmd[0], path=(env or os.environ).get("PATH")):
            continue
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, timeout=240, creationflags=NOWIN)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode != 0 and cmd[0] != "llmdyno":
            # `open`, `colima` and `systemctl` say so when there is no such application or service. Waiting for it
            # held the Studio back for two and a half minutes on a Mac without Docker (CI, 2026-12-01).
            continue
        t0 = time.time()
        while time.time() - t0 < wait_s:
            if stop and stop():
                return False
            if up():
                return True
            time.sleep(3)
    return up()


# ---------------------------------------------------------------------------------------------- what is installed
def powerbi_desktop() -> Path | None:
    """Power BI Desktop's program, when it is installed (Windows only)."""
    if not IS_WIN:
        return None
    places = []
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
        if base:
            places.append(Path(base) / "Microsoft Power BI Desktop" / "bin" / "PBIDesktop.exe")
    local = os.environ.get("LOCALAPPDATA")
    if local:                                                            # the Microsoft Store edition
        places.append(Path(local) / "Microsoft" / "WindowsApps" / "PBIDesktopStore.exe")
    hit = next((p for p in places if p.exists()), None)
    if hit:
        return hit
    try:                                                                 # installed somewhere else: the registry knows
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for key in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\PBIDesktop.exe",
                        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\PBIDesktop.exe"):
                try:
                    with winreg.OpenKey(root, key) as k:
                        p = Path(winreg.QueryValue(k, None))
                        if p.exists():
                            return p
                except OSError:
                    continue
    except ImportError:
        pass
    return None


def describe() -> dict:
    return {"system": NAME, "python": sys.version.split()[0], "timezone": timezone(), "sandbox_host": sandbox_host(),
            "docker_desktop": docker_desktop() if shutil.which("docker") else None,
            "powerbi_desktop": str(powerbi_desktop() or "") or None}
