"""Does an installed Tharavu Labs work on this computer? Run by CI on Windows, macOS and Linux after installing the
wheel, and by hand anywhere:

    python scripts/smoke.py                 start it, use the Studio's pages and API, stop it
    python scripts/smoke.py --autostart     also: start at sign-in, the way this system does it (a scheduled task, a
                                            launchd agent, a systemd user unit), and wait for the Studio to come up from it
    python scripts/smoke.py --keyring       also: a vault whose key is kept by this system (DPAPI, the Keychain, the
                                            Secret Service) and read back

It uses the `tharavu` command that is on the PATH and a home folder of its own (THARAVU_HOME, a temporary folder unless
set), so it never touches an installation that is in use. Exit code 0: every step passed. Each step prints one line.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

PORT = int(os.environ.get("THARAVU_UI_PORT") or os.environ.get("LOCALDA_UI_PORT") or "8790")
BASE = f"http://127.0.0.1:{PORT}"
results: list[tuple[str, bool, str]] = []


def step(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"{'ok  ' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)
    return ok


def tharavu(*args: str, timeout: float = 180) -> subprocess.CompletedProcess:
    exe = shutil.which("tharavu")
    cmd = [exe, *args] if exe else [sys.executable, "-m", "tharavu_labs.cli", *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def get(path: str, timeout: float = 15) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, OSError):
        return 0, b""


def port_open() -> bool:
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
        return True
    except OSError:
        return False


def wait_for(check, seconds: float) -> bool:
    t0 = time.time()
    while time.time() - t0 < seconds:
        if check():
            return True
        time.sleep(1)
    return False


def studio_answers(label: str) -> None:
    up = wait_for(lambda: get("/api/status")[0] == 200, 120)
    step(f"{label}: the Studio answers on {BASE}", up)
    if not up:
        return
    code, body = get("/")
    step("the Studio's page is served", code == 200 and b"Tharavu Labs" in body and b"<div id=\"root\">" in body, f"HTTP {code}, {len(body)} bytes")
    code, body = get("/favicon.png")
    step("... with its pictures", code == 200 and body[:4] == b"\x89PNG", f"HTTP {code}")
    code, body = get("/api/status")
    st = json.loads(body or b"{}")
    step("the status says which version and what state the runtime is in", code == 200 and bool(st.get("version")) and "runtime" in st,
         f"version {st.get('version')}, runtime {st.get('runtime')}")
    for path in ("/api/settings", "/api/workspaces", "/api/sessions", "/api/plugins", "/api/semantic", "/api/kb"):
        code, _ = get(path)
        step(f"GET {path}", code == 200, f"HTTP {code}")


def why_not() -> None:
    """The system was asked to start it and nothing answers: print what it says about the job, and the keeper's own logs."""
    print("      --- why it did not come up", flush=True)
    if platform.system() == "Darwin":
        cmds = [["launchctl", "print", f"gui/{os.getuid()}/com.tharavu.labs"], ["launchctl", "list", "com.tharavu.labs"]]
    elif platform.system() == "Windows":
        cmds = [["schtasks", "/query", "/tn", "Tharavu Labs", "/fo", "list", "/v"]]
    else:
        cmds = [["systemctl", "--user", "status", "tharavu-labs.service", "--no-pager"], ["journalctl", "--user", "-u", "tharavu-labs.service", "-n", "30", "--no-pager"]]
    for cmd in cmds:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            keep = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()][:45]
            print("      $ " + " ".join(cmd) + f"  (exit {r.returncode})\n" + "\n".join("        " + ln[:200] for ln in keep), flush=True)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"      $ {' '.join(cmd)}: {e}", flush=True)
    r = tharavu("where")
    for folder in {os.environ.get("THARAVU_HOME", ""), os.path.join(os.path.expanduser("~"), "TharavuLabs")}:
        logs = os.path.join(folder, "state", "logs")
        if not folder or not os.path.isdir(logs):
            print(f"      (no logs in {logs})", flush=True)
            continue
        for name in sorted(os.listdir(logs)):
            try:
                with open(os.path.join(logs, name), encoding="utf-8", errors="replace") as f:
                    tail = f.read().splitlines()[-25:]
            except OSError:
                continue
            print(f"      --- {os.path.join(logs, name)}\n" + "\n".join("        " + ln[:200] for ln in tail), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--autostart", action="store_true")
    ap.add_argument("--keyring", action="store_true")
    a = ap.parse_args()
    home = os.environ.get("THARAVU_HOME") or tempfile.mkdtemp(prefix="tharavu_smoke_")
    os.environ["THARAVU_HOME"] = home
    print(f"{platform.system()} {platform.release()} · {platform.machine()} · Python {platform.python_version()} · home {home}", flush=True)

    r = tharavu("version")
    step("tharavu version", r.returncode == 0 and r.stdout.strip() != "", r.stdout.strip()[:60])
    r = tharavu("where")
    step("tharavu where names the home folder", r.returncode == 0 and os.path.basename(home.rstrip("/\\")) in r.stdout, "")
    r = tharavu("doctor")
    print("\n".join("      " + ln for ln in (r.stdout or r.stderr).strip().splitlines()[:28]), flush=True)
    step("tharavu doctor says what this computer has and lacks", r.returncode in (0, 1) and "Docker" in r.stdout, f"exit {r.returncode}")

    if port_open():
        step(f"port {PORT} is free before the test", False, "something is already listening: not touching it")
        return 1
    r = tharavu("start", "--no-open", timeout=240)
    step("tharavu start", r.returncode == 0, (r.stdout or r.stderr).strip().splitlines()[-1][:100] if (r.stdout or r.stderr).strip() else "")
    studio_answers("started by hand")
    r = tharavu("status", "--json")
    try:
        st = json.loads(r.stdout)
    except ValueError:
        st = {}
    step("tharavu status", bool(st.get("running")), f"autostart: {json.dumps(st.get('autostart'))[:120]}")
    r = tharavu("stop")
    step("tharavu stop", r.returncode == 0 and wait_for(lambda: not port_open(), 60), "the port is closed")

    if a.autostart:
        r = tharavu("autostart", "install", timeout=120)
        ok = step("start at sign-in: installed the way this system does it", r.returncode == 0, (r.stdout or r.stderr).strip().replace("\n", " · ")[:200])
        if ok:
            studio_answers("started by the system")
            if not results[-1][1] or not any(n.startswith("started by the system") and good for n, good, _ in results):
                why_not()
            r = tharavu("autostart", "status")
            step("tharavu autostart status", r.returncode == 0, (r.stdout or r.stderr).strip().replace("\n", " · ")[:200])
        tharavu("stop")
        r = tharavu("autostart", "remove", timeout=120)
        step("start at sign-in: removed again", r.returncode == 0 and wait_for(lambda: not port_open(), 60), (r.stdout or r.stderr).strip().replace("\n", " · ")[:160])

    if a.keyring:
        os.environ.pop("THARAVU_VAULT_KEY", None)                 # CI sets "file" for the tests; here the system's keeper is the point
        code = ("import sys, pathlib; from da_server.vault import Vault; d = pathlib.Path(sys.argv[1]); v = Vault(d); "
                "v.put('shop', 'postgres', {'host': 'h', 'port': 5432, 'database': 'd', 'user': 'u'}, {'password': 's3cret-pw-smoke'}); "
                "p = v.protection(); back = Vault(d).resolve('shop')['secrets']['password']; "
                "leak = any(b's3cret-pw-smoke' in f.read_bytes() for f in d.rglob('*') if f.is_file()); "
                "print(p['wrap'], back == 's3cret-pw-smoke', leak)")
        py = sys.executable
        r = subprocess.run([py, "-c", code, os.path.join(home, "smoke_vault")], capture_output=True, text=True, timeout=120,
                           env={k: v for k, v in os.environ.items() if k != "THARAVU_VAULT_KEY"})
        out = (r.stdout.strip() or r.stderr.strip().splitlines()[-1] if (r.stdout.strip() or r.stderr.strip()) else "").split()
        # Linux has a keyring only where a desktop session (or CI, on purpose) provides one; THARAVU_SMOKE_EXPECT says
        # which keeper this run must find, so that a silent fall-back to the key file does not pass for the keyring.
        want = os.environ.get("THARAVU_SMOKE_EXPECT") or {"Windows": "dpapi", "Darwin": "keyring"}.get(platform.system())
        step("a vault's key is kept by this system and the secret reads back", r.returncode == 0 and len(out) == 3 and out[1] == "True" and out[2] == "False"
             and (want is None or out[0] == want), " ".join(out)[:200] + (f" (expected {want})" if want else ""))

    bad = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(bad)} of {len(results)} steps passed" + (": FAILED " + "; ".join(bad) if bad else ""), flush=True)
    if not os.environ.get("THARAVU_SMOKE_KEEP"):
        shutil.rmtree(home, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
