"""Test setup: an isolated state folder and workspace, created before `da_server` is imported.

Integration tests use the Docker test databases (docker/testdbs) loaded by testdata/load_sources.py. They are
registered in a throwaway vault under the names below; a test is skipped when its database is not reachable.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="localda_test_"))
os.environ["THARAVU_HOME"] = str(TMP)                   # workspaces, plugins and everything else under the test folder
os.environ["LOCALDA_STATE"] = str(TMP / "state")
os.environ["LOCALDA_WORKSPACE"] = str(TMP / "workspace")
os.environ["LOCALDA_SANDBOX_HOME"] = str(TMP / "sandbox_home")
os.environ["LOCALDA_PREFIX"] = "localda-test"          # containers and network of the tests, never the live ones
os.environ["LOCALDA_AGENT_PORT"] = "18791"
os.environ["LOCALDA_UI_PORT"] = "18790"
os.environ["LOCALDA_MODEL_PORT"] = "18792"
sys.path.insert(0, str(Path(__file__).resolve().parent))
(TMP / "workspace" / "data").mkdir(parents=True)
for f in (ROOT / "workspace" / "data").glob("*"):
    if f.is_file():
        shutil.copy(f, TMP / "workspace" / "data" / f.name)
if not (TMP / "workspace" / "data" / "branch_master.csv").exists() and (ROOT / "testdata" / "load_sources.py").exists():
    # A fresh checkout (CI, a contributor's first run): workspace/ is not in the repository. The demo files are written
    # by the same seeded generator that made the ones the expected values were computed from, so they are the same files.
    sys.path.insert(0, str(ROOT / "testdata"))
    import load_sources  # noqa: E402
    import meridian  # noqa: E402

    load_sources.WORKSPACE_DATA = TMP / "workspace" / "data"
    load_sources.write_files(meridian.generate())

from da_server import config  # noqa: E402

config.ensure_dirs()
config.save_settings({"powerbi_modeling_eula_accepted": True,         # the user accepted it for this project (Q-1)
                      "embedding": "hash",                            # no model download in the tests (test_library has its own)
                      "office": "none"})                              # no Word, Excel or LibreOffice started, except by tests marked `office`

def bind_host() -> str:
    """Where a test's stand-in server listens so that the sandbox can reach it: the loopback with Docker Desktop (it
    forwards host.docker.internal there); every interface with Docker Engine on Linux, where a container reaches this
    computer through the bridge and this process reaches it through the loopback."""
    from da_server import hostos
    return "127.0.0.1" if hostos.sandbox_host() == "127.0.0.1" else "0.0.0.0"


CONNECTION_NAMES = {"sqlserver": "erp", "postgres": "crm", "mysql": "lending", "oracle": "fin",
                    "cassandra": "telemetry", "mongodb": "digital"}


@pytest.fixture(scope="session")
def truth() -> dict:
    path = ROOT / "testdata" / "truth.json"
    if not path.exists():
        pytest.skip("testdata/truth.json is missing: run testdata/load_sources.py")
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def sources() -> dict:
    """Registers the test databases in the vault; returns {connection name: source record}."""
    from da_server.connectors import test_connection, validate
    from da_server.vault import vault

    path = ROOT / "testdata" / "sources.json"
    if not path.exists():
        pytest.skip("testdata/sources.json is missing: run testdata/load_sources.py")
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for kind, name in CONNECTION_NAMES.items():
        rec = raw.get(kind)
        if not rec:
            continue
        params, secrets = validate(rec["type"], rec["params"], rec["secrets"])
        if vault().exists(name):
            vault().delete(name)
        vault().put(name, rec["type"], params, secrets)
        rec["reachable"] = test_connection(name)["ok"]
        out[name] = rec
    return out


def need(sources: dict, *names: str) -> None:
    for n in names:
        if n not in sources or not sources[n].get("reachable"):
            pytest.skip(f"test database '{n}' is not reachable")


@pytest.fixture(scope="session")
def da():
    """Run an agent command the way the agent API does."""
    from da_server.commands import dispatch
    return dispatch
