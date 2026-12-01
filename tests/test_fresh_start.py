"""A new installation starts: no model chosen, no sources, nothing in its home folder.

Found by scripts/smoke.py on 2026-12-01: the line the server prints when no model is chosen yet had an unescaped
quote in it, which Python read as a comparison with a name that does not exist. Every installation that existed had a
model, so nothing noticed; a new one died three seconds after starting, and the keeper started it again, for ever.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI, AGENT, MODEL = 18893, 18894, 18895


def test_a_new_installation_starts_and_serves_the_studio(tmp_path):
    env = {**os.environ, "THARAVU_HOME": str(tmp_path / "home"), "THARAVU_UI_PORT": str(UI), "THARAVU_AGENT_PORT": str(AGENT),
           "THARAVU_MODEL_PORT": str(MODEL), "THARAVU_PREFIX": "tharavu-fresh", "THARAVU_VAULT_KEY": "file", "PYTHONIOENCODING": "utf-8"}
    for k in [f"{p}_{n}" for p in ("THARAVU", "LOCALDA") for n in ("STATE", "WORKSPACE", "SANDBOX_HOME", "LLM_UPSTREAM")]:      # the test session's own folders: not here
        env.pop(k, None)
    import da_server                                  # the same code as under test, from a checkout or from an installed package
    env["PYTHONPATH"] = os.pathsep.join([str(Path(da_server.__file__).resolve().parents[1])] + [p for p in [env.get("PYTHONPATH")] if p])
    log = tmp_path / "server.log"
    with open(log, "wb") as out:
        proc = subprocess.Popen([sys.executable, "-m", "da_server.main"], env=env, cwd=str(tmp_path), stdout=out, stderr=subprocess.STDOUT)
        try:
            status, t0 = None, time.time()
            while time.time() - t0 < 90 and proc.poll() is None:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{UI}/api/status", timeout=3) as r:
                        status = json.loads(r.read())
                        break
                except OSError:
                    time.sleep(0.5)
            said = log.read_text(encoding="utf-8", errors="replace")
            assert proc.poll() is None, f"the server ended with code {proc.returncode}:\n{said[-1500:]}"
            assert status is not None, f"it did not answer within 90 seconds:\n{said[-1500:]}"
            assert status["version"] and status["runtime"] in ("stopped", "starting", "error"), status
            assert 'not chosen yet: open the Studio, Models (or: tharavu use "<model>")' in said, said[-600:]
            with urllib.request.urlopen(f"http://127.0.0.1:{UI}/api/settings", timeout=10) as r:
                assert not json.loads(r.read()).get("profile"), "a new installation has no model chosen"
            assert (tmp_path / "home" / "state").is_dir() and (tmp_path / "home" / "workspace").is_dir(), "its folders are in its own home"
        finally:
            proc.terminate()
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()
