"""Docker plumbing for the agent's sandbox.

    tharavu-internal   an --internal Docker network: no internet, no route to the host or to the databases
    tharavu-llm        LLMDyno's logging proxy -> llama-server on the host (records the transcript)
    tharavu-edge       the same proxy script, pass-through -> the agent API on the host
    tharavu-agent      the harness + Python + `da`; only the workspace and its own home are mounted

The two proxy containers sit on both the default bridge (to reach the host) and the internal network; the agent
container sits on the internal network only. This mirrors how LLMDyno runs its benchmarks.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from . import config, hostos

PREFIX = config.env("PREFIX", "tharavu")      # tests use their own prefix, so they never touch a live runtime
# Before 0.5 the same containers and network were called "localda-…" (the name while the platform was built).
# Whatever of them is still there is removed before the runtime starts: the proxy would hold the model port.
LEGACY_PREFIX = "localda" + PREFIX[len("tharavu"):] if PREFIX.startswith("tharavu") else None
ROLE = "org.tharavu.role"
NET = f"{PREFIX}-internal"
LLM_PROXY = f"{PREFIX}-llm"
EDGE = f"{PREFIX}-edge"
AGENT = f"{PREFIX}-agent"
PROXY_IMAGE = "llmdyno-sandbox:1"
PROXY_PORT = 8081
NOWIN = hostos.NOWIN
IS_LINUX = hostos.IS_LINUX
REAPER = ("import os, time\n"
          "while True:\n"
          "    try:\n"
          "        os.waitpid(-1, 0)\n"
          "    except ChildProcessError:\n"
          "        time.sleep(1)\n")


class SandboxError(RuntimeError):
    pass


def sh(args: list[str], timeout: float = 120, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=NOWIN, **kw)


def host_path(p: Path | str) -> str:
    return str(Path(p).resolve()).replace("\\", "/")


def docker_version() -> str | None:
    try:
        r = sh(["docker", "version", "--format", "{{.Server.Version}}"], timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def image_exists(image: str) -> bool:
    return sh(["docker", "image", "inspect", image], timeout=30).returncode == 0


def build_agent_image(tag: str, base: str, timeout: float = 1800) -> subprocess.CompletedProcess:
    """Build the sandbox image from a build context that holds only what the Dockerfile copies: the `da` client.
    (Never the checkout or site-packages as the context: that would send state, data and other packages to Docker.)"""
    import shutil
    import tempfile
    ctx = Path(tempfile.mkdtemp(prefix="tharavu_build_"))
    try:
        (ctx / "da_client").mkdir()
        shutil.copyfile(config.CLIENT_DIR / "da.py", ctx / "da_client" / "da.py")
        shutil.copyfile(config.DOCKERFILE, ctx / "Dockerfile")
        return sh(["docker", "build", "-f", str(ctx / "Dockerfile"), "--build-arg", f"BASE={base}", "-t", tag, str(ctx)], timeout=timeout)
    finally:
        shutil.rmtree(ctx, ignore_errors=True)


def container_state(name: str) -> str:
    """'running', 'exited', … or 'absent'."""
    r = sh(["docker", "inspect", "-f", "{{.State.Status}}", name], timeout=20)
    return r.stdout.strip() if r.returncode == 0 else "absent"


def remove(name: str) -> None:
    sh(["docker", "rm", "-f", name], timeout=60)


def ensure_network() -> None:
    if sh(["docker", "network", "inspect", NET], timeout=20).returncode != 0:
        r = sh(["docker", "network", "create", "--internal", NET])
        if r.returncode != 0 and "already exists" not in r.stderr:
            raise SandboxError(f"could not create the sandbox network: {r.stderr.strip()}")


def run_as() -> list[str]:
    """Who the containers' processes are: `--user <this user>` with Docker Engine on Linux, nothing elsewhere.

    Docker Desktop (Windows, macOS, and its own Linux edition) passes a mounted folder through a file-sharing layer
    that lets the container's user write to it and gives what it writes to the person who owns the folder. Docker
    Engine on Linux mounts the folder as it is: the container's root is the computer's root, which, with every
    capability dropped (as the sandbox runs), may not write into another user's folder ("EACCES: mkdir
    /sessions/…": every turn failed in the first CI run that reached this point, 2026-12-01), and with them would
    leave files in the workspace that their owner cannot change. So there the processes run as the person who runs
    the Studio. Rootless Docker already maps the container's root to that person. THARAVU_SANDBOX_USER overrides:
    "uid:gid", or "image" for whatever the image says."""
    given = os.environ.get("THARAVU_SANDBOX_USER", "").strip()
    if given:
        return [] if given == "image" else ["--user", given]
    uid, gid = getattr(os, "getuid", lambda: 0)(), getattr(os, "getgid", lambda: 0)()
    if not IS_LINUX or uid == 0:
        return []
    r = sh(["docker", "info", "--format", "{{.OperatingSystem}}|{{json .SecurityOptions}}"], timeout=30)
    about = r.stdout.lower() if r.returncode == 0 else ""
    if "docker desktop" in about or "rootless" in about:
        return []
    return ["--user", f"{uid}:{gid}"]


def start_proxy(name: str, upstream: str, logs_dir: Path, proxy_dir: str, transcript: bool, api_style: str = "openai-chat",
                key: str | None = None, prices: dict | None = None, ledgers: list[dict] | None = None, ledger_dir: str | None = None,
                extra_headers: dict | None = None, local: bool = True, publish: int | None = None, settings: dict | None = None) -> None:
    """Start LLMDyno's proxy script in a container reachable as `name:8081` on the internal network.

    For a cloud model the proxy is where the provider's key lives: it arrives in the container's environment through
    a file that is deleted at once, never on a command line, and it is the proxy that puts it on outgoing requests.
    `prices` (per 1M tokens) make it book each response's cost; `ledgers` ([{"name", "budget"}]) are the budgets it
    refuses to exceed; `publish` makes it reachable from this computer on 127.0.0.1, for the gateway's own side calls.
    `settings` is LLMDyno's own environment for the proxy (Profile.launch_spec: Claude's adaptive thinking and its
    effort, and whatever a later LLMDyno adds); what is set here goes over it."""
    import tempfile
    remove(name)
    logs_dir.mkdir(parents=True, exist_ok=True)
    tag = "llm" if transcript else "edge"
    env = {k: str(v) for k, v in (settings or {}).items() if k != "UPSTREAM_API_KEY" and not k.startswith("PRICE_")}
    env |= {"UPSTREAM": upstream, "API_STYLE": api_style, "PORT": str(PROXY_PORT),
           "PROXY_LOG": f"/logs/{tag}_requests.jsonl", "TRANSCRIPT": f"/logs/{tag}_transcript.jsonl",
           "COMPAT_LOCAL": "1" if transcript and local else "0", "INJECT_STREAM_USAGE": "1" if transcript else "0",
           "PROXY_IDLE_TIMEOUT": "3600", "LEDGERS": json.dumps([{"name": g["name"], "budget": g.get("budget") or 0} for g in ledgers or []]),
           "LEDGER_DIR": "/budget", "LEDGER_WRITER": PREFIX, "EXTRA_HEADERS": json.dumps(extra_headers or {})}
    for k, v in (prices or {}).items():
        if v is not None:
            env[f"PRICE_{str(k).upper()}"] = str(v)
    envf = tempfile.NamedTemporaryFile("w", suffix=".env", delete=False, encoding="utf-8")
    try:
        for k, v in env.items():
            envf.write(f"{k}={v}\n")
        if key:
            envf.write(f"UPSTREAM_API_KEY={key}\n")
        envf.close()
        args = ["docker", "run", "-d", "--name", name, "--memory", "512m", "--restart", "no", "--env-file", envf.name,
                "-v", f"{host_path(logs_dir)}:/logs", "-v", f"{host_path(proxy_dir)}:/app:ro",
                "--label", f"{ROLE}=proxy", *run_as()]
        if ledger_dir:
            Path(ledger_dir).mkdir(parents=True, exist_ok=True)
            args += ["-v", f"{host_path(ledger_dir)}:/budget"]
        if publish:
            args += ["-p", f"127.0.0.1:{int(publish)}:{PROXY_PORT}"]
        if IS_LINUX:                       # Docker Desktop (Windows, macOS) provides host.docker.internal itself
            args += ["--add-host", "host.docker.internal:host-gateway"]
        args += [PROXY_IMAGE, "python", "/app/llm_proxy.py"]
        r = sh(args)
    finally:
        Path(envf.name).unlink(missing_ok=True)        # the key only lives in the container's environment
    if r.returncode != 0:
        raise SandboxError(f"proxy {name} failed to start: {r.stderr.strip()[-400:]}")
    r = sh(["docker", "network", "connect", "--alias", name, NET, name])
    if r.returncode != 0:
        remove(name)
        raise SandboxError(f"could not attach {name} to the sandbox network: {r.stderr.strip()}")
    for _ in range(60):
        if container_state(name) != "running":
            raise SandboxError(f"proxy {name} exited: {sh(['docker', 'logs', name]).stdout[-400:]}")
        if "proxy :" in sh(["docker", "logs", name]).stdout:
            return
        time.sleep(0.25)


def docker_capacity() -> tuple[int, float]:
    """(CPUs, memory in GB) that Docker has to give: the machine's on Docker Engine, the virtual machine's on Docker
    Desktop. (0, 0.0) when it cannot be asked."""
    r = sh(["docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}"], timeout=30)
    try:
        ncpu, mem = r.stdout.split()[:2]
        return int(ncpu), int(mem) / 1024 ** 3
    except (ValueError, IndexError):
        return 0, 0.0


def limits(memory_gb: float | None = None, cpus: float | None = None) -> tuple[str, str]:
    """What the agent container may use: the settings `sandbox_memory_gb` and `sandbox_cpus` (16 and 12 unless set),
    never more than Docker has. Docker Engine refuses a container that asks for more CPUs than there are (found on
    a four-core machine: "range of CPUs is from 0.01 to 4.00"), and memory it does not have is no limit at all."""
    s = config.settings()
    want_mem = float(memory_gb or s.get("sandbox_memory_gb") or 16)
    want_cpu = float(cpus or s.get("sandbox_cpus") or 12)
    have_cpu, have_mem = docker_capacity()
    if have_cpu:
        want_cpu = min(want_cpu, have_cpu)
    if have_mem:
        want_mem = min(want_mem, max(1.0, have_mem * 0.9))
    return f"{int(want_mem * 1024)}m", f"{want_cpu:g}"


def start_agent(image: str, extra_env: dict | None = None, memory_gb: float | None = None, cpus: float | None = None,
                workspace: Path | None = None, read_only: bool = False, writable: list[Path] | None = None) -> None:
    """Start the long-lived agent container on one workspace. A turn is a `docker exec` into it; a chat in another
    workspace gets the container started again on that one (runtime._mount), so the agent only ever sees the
    workspace of the chat it is working for. `read_only`: the workspace is mounted read-only, with the folders in
    `writable` (inside it, existing) mounted writable over it."""
    remove(AGENT)
    home = config.SANDBOX_HOME
    home.mkdir(parents=True, exist_ok=True)
    config.SANDBOX_SHARE.mkdir(parents=True, exist_ok=True)
    workspace = Path(workspace or config.DEFAULT_WORKSPACE)
    env = {"DA_URL": f"http://{EDGE}:{PROXY_PORT}", "DA_TOKEN": config.agent_token(), "TZ": hostos.timezone(), **(extra_env or {})}
    memory, cpu = limits(memory_gb, cpus)
    who = run_as()
    if who:
        # A user the image has never heard of has no name and no home folder: programs that ask for either get these.
        # (A turn sets its own HOME, the chat's folder under /sessions.)
        env = {"HOME": "/tmp", "USER": "analyst", "LOGNAME": "analyst", **env}
    args = ["docker", "run", "-d", "--name", AGENT, "--network", NET, "--memory", memory,
            "--cpus", cpu, "--pids-limit", "4096", "--label", f"{ROLE}=agent",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", *who,
            "-v", f"{host_path(workspace)}:/workspace" + (":ro" if read_only else ""), "-v", f"{host_path(home)}:/sessions",
            "-v", f"{host_path(config.CLIENT_DIR)}:/opt/da:ro",
            "-v", f"{host_path(config.SANDBOX_SHARE)}:/opt/da_ext:ro", "-w", "/workspace"]
    if read_only:
        for w in writable or []:
            rel = Path(w).resolve().relative_to(workspace.resolve()).as_posix()
            args[args.index("-w"):args.index("-w")] = ["-v", f"{host_path(Path(w))}:/workspace/{rel}"]
    for k, v in env.items():
        args += ["-e", f"{k}={v}"]
    # PID 1 is a reaper that does nothing else. Stopping a turn kills every other process in the container
    # (`kill -- -1`); their orphans are re-parented to PID 1, and something has to collect them or they pile up
    # as zombies against the PID limit. PID 1 itself is exempt from signals sent inside its namespace.
    args += [image, "python3", "-c", REAPER]
    r = sh(args)
    if r.returncode != 0:
        raise SandboxError(f"the agent sandbox failed to start: {r.stderr.strip()[-400:]}")


def exec_in_agent(command: list[str], env: dict | None = None, timeout: float = 60) -> subprocess.CompletedProcess:
    args = ["docker", "exec"]
    for k, v in (env or {}).items():
        args += ["-e", f"{k}={v}"]
    return sh(args + [AGENT, *command], timeout=timeout)


def popen_in_agent(command: list[str], env: dict, stdout, stderr) -> subprocess.Popen:
    args = ["docker", "exec"]
    for k, v in env.items():
        args += ["-e", f"{k}={v}"]
    return subprocess.Popen(args + [AGENT, *command], stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL,
                            creationflags=NOWIN)


def processes() -> list[dict]:
    """What is running in the sandbox right now: [{pid, ppid, pgid, seconds, cpu, mem_mb, command}], PID 1 (the
    reaper) and the listing itself left out. Empty when the sandbox is not up."""
    try:
        r = exec_in_agent(["ps", "-eo", "pid=,ppid=,pgid=,etimes=,pcpu=,rss=,args="], timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if r.returncode != 0:
        return []
    out = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 6)
        if len(parts) < 7:
            continue
        try:
            pid, ppid, pgid, secs = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
            cpu, rss = float(parts[4]), int(parts[5])
        except ValueError:
            continue
        cmd = parts[6].strip()
        if pid == 1 or cmd.startswith("ps -eo"):
            continue
        out.append({"pid": pid, "ppid": ppid, "pgid": pgid, "seconds": secs, "cpu": cpu, "mem_mb": rss // 1024,
                    "command": cmd})
    return out


def kill_group(pgid: int, hard: bool = False) -> bool:
    """End one process group in the sandbox (a tool call and everything it started), not the whole turn."""
    if pgid <= 1:
        return False
    sig = "KILL" if hard else "TERM"
    r = exec_in_agent(["bash", "-c", f"kill -s {sig} -- -{int(pgid)} 2>/dev/null; sleep 2; kill -s KILL -- -{int(pgid)} 2>/dev/null; true"],
                      timeout=20)
    return r.returncode == 0


def stop_all() -> None:
    for name in (AGENT, LLM_PROXY, EDGE):
        remove(name)


def remove_legacy() -> list[str]:
    """Remove the containers and the network of an installation from before 0.5 (prefix "localda"), and only
    those: the three names this module gave them, each checked to be one of ours by its label. What was removed."""
    if not LEGACY_PREFIX:
        return []
    gone = []
    for role in ("agent", "llm", "edge"):
        name = f"{LEGACY_PREFIX}-{role}"
        r = sh(["docker", "inspect", "-f", '{{index .Config.Labels "org.localda.role"}}', name], timeout=20)
        if r.returncode == 0 and r.stdout.strip() in ("agent", "proxy"):
            remove(name)
            gone.append(name)
    net = f"{LEGACY_PREFIX}-internal"
    if sh(["docker", "network", "inspect", net], timeout=20).returncode == 0:
        if sh(["docker", "network", "rm", net], timeout=60).returncode == 0:
            gone.append(net)
    return gone


def status() -> dict:
    return {name: container_state(name) for name in (AGENT, LLM_PROXY, EDGE)}


def describe() -> str:
    return json.dumps(status())
