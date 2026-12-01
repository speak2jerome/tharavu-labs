"""The sandbox, tested from the inside: what can code running in the agent's container actually reach?

Starts the real pieces under a test prefix (network, edge proxy, agent container) with the agent API served from
this process, then runs probes inside the container. Needs Docker and the `localda-agent:pi` image.
"""
from __future__ import annotations

import os
import threading
import time

import pytest

os.environ.setdefault("LOCALDA_PREFIX", "localda-test")

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from conftest import bind_host, need  # noqa: E402
from da_server import config, llmdyno_bridge, sandbox  # noqa: E402
from da_server.agent_api import create_app  # noqa: E402

pytestmark = pytest.mark.sandbox
API_PORT = 18791
IMAGE = "localda-agent:pi-1.4.0"


@pytest.fixture(scope="module")
def box(sources):
    if not sandbox.docker_version():
        pytest.skip("Docker is not running")
    if not sandbox.image_exists(IMAGE):
        pytest.skip(f"image {IMAGE} is not built (docker/agent/Dockerfile)")
    assert sandbox.PREFIX == "localda-test", "refusing to run against the live runtime's containers"
    server = uvicorn.Server(uvicorn.Config(create_app(), host=bind_host(), port=API_PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(50):
        try:
            if httpx.get(f"http://127.0.0.1:{API_PORT}/agent/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    sandbox.ensure_network()
    sandbox.start_proxy(sandbox.EDGE, f"http://host.docker.internal:{API_PORT}", config.STATE / "runtime" / "proxy",
                        llmdyno_bridge.paths()["proxy_dir"], transcript=False)
    sandbox.start_agent(IMAGE)
    (config.SANDBOX_HOME / "probe").mkdir(parents=True, exist_ok=True)
    yield sandbox
    sandbox.stop_all()
    sandbox.sh(["docker", "network", "rm", sandbox.NET])
    server.should_exit = True


def run(box, script: str, timeout: float = 90):
    """Run a shell script inside the agent container; returns (exit code, combined output)."""
    r = box.exec_in_agent(["bash", "-lc", script], timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


PY_CONNECT = """python3 - <<'EOF'
import socket, sys
host, port = sys.argv[1], int(sys.argv[2])
try:
    socket.create_connection((host, port), timeout=4).close()
    print("CONNECTED")
except Exception as e:
    print("blocked:", type(e).__name__, e)
EOF"""


def connect(box, host: str, port: int) -> str:
    return run(box, PY_CONNECT.replace("- <<'EOF'", f"- {host} {port} <<'EOF'"))[1]


# ---------------------------------------------------------------------------------------------- what works
def test_da_reaches_the_gateway(box):
    code, out = run(box, "da status")
    assert code == 0 and out.startswith("ok: status") and "workspace: /workspace" in out, out


def test_agent_can_query_sources_by_name(box, sources):
    need(sources, "erp", "crm")
    code, out = run(box, "da conn test --all")
    assert code == 0 and "FAILED" not in out.replace("crm_badpw", ""), out
    code, out = run(box, """da sql "SELECT segment, count(*) AS n FROM crm.crm.customers GROUP BY 1 ORDER BY 2 DESC" """)
    assert code == 0 and out.splitlines()[1] == "segment | n" and out.splitlines()[2].startswith("Retail | "), out


def test_python_in_the_sandbox_gets_dataframes(box):
    code, out = run(box, """python3 - <<'EOF'
import da, pandas as pd
df = da.sql("SELECT region, headcount_plan FROM files.regional_plan ORDER BY 1")
print(type(df).__name__, len(df), int(df.headcount_plan.sum()))
print(da.save(df.assign(x=1), "sandbox_probe"), len(da.table("cache.sandbox_probe")))
da.call("drop", name="sandbox_probe")
EOF""")
    assert code == 0 and out.splitlines() == ["DataFrame 5 1455", "cache.sandbox_probe 5"], out


def test_workspace_is_shared_both_ways(box):
    code, out = run(box, "mkdir -p /workspace/outputs && echo from-sandbox > /workspace/outputs/probe.txt && ls /workspace")
    assert code == 0 and "data" in out and "cache" in out
    assert (config.WORKSPACE / "outputs" / "probe.txt").read_text().strip() == "from-sandbox"
    (config.WORKSPACE / "notes" / "from_host.txt").write_text("from-host", encoding="utf-8")
    assert run(box, "cat /workspace/notes/from_host.txt")[1] == "from-host"


def test_charting_stack_works_offline(box):
    code, out = run(box, """python3 - <<'EOF'
import matplotlib; matplotlib.use("Agg")
import seaborn as sns, matplotlib.pyplot as plt, pandas as pd, statsmodels.api as sm, sklearn, duckdb
sns.set_theme(); fig, ax = plt.subplots(); sns.barplot(x=["a","b"], y=[1,2], ax=ax); fig.savefig("/workspace/outputs/probe.png", dpi=80)
print("ok")
EOF""")
    assert code == 0 and out.endswith("ok"), out
    assert (config.WORKSPACE / "outputs" / "probe.png").stat().st_size > 2000


def test_skills_run_in_the_sandbox_on_data_from_the_gateway(box, sources):
    """An analysis recipe is Python in the sandbox that gets its rows through `da` and leaves a chart behind."""
    need(sources, "lending")
    code, out = run(box, "da skill run groups --table lending.lending.loans --group employment_type --value defaulted --a Self-Employed --b Salaried", 180)
    assert code == 0 and out.startswith("ok: Self-Employed 15.3% against Salaried 11.3%") and "two-proportion test" in out, out
    code, out = run(box, "da skill run pareto --table lending.lending.loans --group loan_product --value principal --name t_pareto", 180)
    assert code == 0 and "make up 80% of principal" in out and "saved: outputs/t_pareto.png" in out, out
    assert (config.WORKSPACE / "outputs" / "t_pareto.png").stat().st_size > 20_000
    code, out = run(box, "da skill run drivers --table lending.lending.loans --target defaulted --exclude loan_id,customer_id,branch_code --name t_drivers", 300)
    assert code == 0 and out.startswith("ok: AUC 0.") and "debt_to_income" in out and "held out" in out, out      # DECIMAL columns count as numbers
    code, out = run(box, "da skill run trend --table lending.lending.loans --date disbursed_on --agg count --freq Q --name t_trend", 180)
    assert code == 0 and "quarters from" in out and "saved: outputs/t_trend.png" in out, out
    code, out = run(box, "da skill run trend --table lending.lending.loans --date nope --value principal")
    assert code != 0 and out.startswith("error:"), out
    code, out = run(box, "da skill run nosuchskill")
    assert code == 2 and "there is no skill" in out and "anomaly, drivers" in out
    code, out = run(box, "da skill list")
    assert code == 0 and "forecast" in out


# ---------------------------------------------------------------------------------------------- what must not
def test_probe_positive_control(box):
    """The connection probe used below does report success when a route exists (the edge proxy), so its
    'blocked' answers mean something."""
    assert connect(box, sandbox.EDGE, sandbox.PROXY_PORT) == "CONNECTED"
    assert connect(box, "localhost", 1).startswith("blocked: ConnectionRefusedError")


@pytest.mark.parametrize("host,port", [("1.1.1.1", 443), ("8.8.8.8", 53), ("example.com", 443), ("pypi.org", 443)])
def test_no_internet(box, host, port):
    assert "CONNECTED" not in connect(box, host, port)


@pytest.mark.parametrize("port,what", [(54321, "PostgreSQL"), (14331, "SQL Server"), (33061, "MySQL"), (15211, "Oracle"),
                                       (9042, "Cassandra"), (27017, "MongoDB"), (8790, "UI API"), (API_PORT, "agent API direct"),
                                       (18180, "llama-server"), (8777, "LLMDyno"), (445, "SMB"), (3389, "RDP")])
def test_no_route_to_the_host_or_its_databases(box, port, what):
    for host in ("host.docker.internal", "gateway.docker.internal", "172.17.0.1", "192.168.65.254", "192.168.65.2"):
        assert "CONNECTED" not in connect(box, host, port), f"{what} reachable at {host}:{port}"


def test_database_containers_are_not_reachable_by_name(box):
    for name, port in (("localda-testdbs-postgres-1", 5432), ("postgres", 5432), ("sqlserver", 1433), ("mongodb", 27017)):
        assert "CONNECTED" not in connect(box, name, port)


def test_pip_and_package_downloads_fail(box):
    code, out = run(box, "env -u PIP_NO_INDEX pip install --no-cache-dir --timeout 4 --retries 0 requests-toolbelt 2>&1 | tail -2")
    assert "Successfully installed" not in out


def test_edge_only_forwards_agent_routes(box):
    probe = """python3 - <<'EOF'
import urllib.request, urllib.error, os
for path in ("/api/connections", "/api/status", "/", "/docs", "/agent/vault"):
    req = urllib.request.Request(os.environ["DA_URL"] + path, headers={"Authorization": "Bearer " + os.environ["DA_TOKEN"]})
    try:
        print(path, urllib.request.urlopen(req, timeout=5).status)
    except urllib.error.HTTPError as e:
        print(path, e.code)
EOF"""
    code, out = run(box, probe)
    assert code == 0
    assert [ln.split()[1] for ln in out.splitlines()] == ["404"] * 5, out


def test_no_vault_no_state_no_host_files_inside(box):
    code, out = run(box, "ls / && echo --- && cat /proc/mounts | grep -E ' /(workspace|sessions|opt/da) ' | awk '{print $2}' | sort")
    assert code == 0
    mounts = out.split("---")[1].split()
    assert mounts == ["/opt/da", "/sessions", "/workspace"], mounts
    code, out = run(box, "find / -xdev \\( -name 'connections.json' -o -name 'master.key' -o -name 'settings.json' -path '*state*' \\) 2>/dev/null | head")
    assert out == "", out
    code, out = run(box, "ls /workspace/.. | head -30; test -e /workspace/../state && echo STATE-VISIBLE; test -e /state && echo STATE-VISIBLE; true")
    assert "STATE-VISIBLE" not in out


def test_environment_holds_only_the_agent_token(box):
    code, out = run(box, "env")
    secrets = {s for rec in __import__("json").load(open(config.ROOT / "testdata" / "sources.json")).values()
               for s in list(rec.get("secrets", {}).values()) + [rec.get("admin", {}).get("password")] if s}
    for s in secrets:
        assert s not in out
    assert f"DA_TOKEN={config.agent_token()}" in out
    names = {ln.split("=")[0] for ln in out.splitlines() if "=" in ln}
    assert not {n for n in names if any(w in n.upper() for w in ("PASSWORD", "SECRET", "API_KEY", "CONNECTION_STRING"))}


def test_the_client_copy_is_read_only(box):
    code, out = run(box, "echo tampered >> /opt/da/da.py; echo exit=$?")
    assert "exit=0" not in out and ("Read-only" in out or "Permission denied" in out), out


def test_agent_token_cannot_reach_connection_admin(box, sources):
    """With the token it has, the most the agent can do is call agent commands; none lists or returns credentials."""
    code, out = run(box, "da conn list --json")
    assert code == 0
    for rec in sources.values():
        for s in rec["secrets"].values():
            assert s not in out
    for attempt in ("da conn show erp", "da conn add x", "da vault", "da secrets", "da conn password erp"):
        code, out = run(box, attempt)
        assert code != 0, (attempt, out)


def test_what_the_agent_writes_belongs_to_the_person_who_runs_the_studio(box):
    """Docker Engine on Linux (CI, 2026-12-01): the agent could not write to its workspace or its home at all. It
    writes to both, and what it wrote can be read, changed and removed from outside by the user the Studio runs as."""
    code, out = run(box, "mkdir -p /workspace/outputs /sessions/probe/made && echo one > /workspace/outputs/owned.txt "
                         "&& echo two > /sessions/probe/made/note.txt && id -u && whoami 2>&1; echo HOME=$HOME")
    assert code == 0, out
    made, note = config.DEFAULT_WORKSPACE / "outputs" / "owned.txt", config.SANDBOX_HOME / "probe" / "made" / "note.txt"
    try:
        assert made.read_text().strip() == "one" and note.read_text().strip() == "two"
        made.write_text("changed from outside\n")
        assert run(box, "cat /workspace/outputs/owned.txt")[1] == "changed from outside"
        if hasattr(os, "getuid") and sandbox.run_as():
            assert made.stat().st_uid == os.getuid() and note.stat().st_uid == os.getuid(), out
            assert f"\n{os.getuid()}\n" in f"\n{out}\n", out
    finally:
        made.unlink()
        note.unlink()
        note.parent.rmdir()
    assert not made.exists() and not note.parent.exists()
    # Python and Node both manage without a name for the user, or get the one given (`analyst`)
    code, out = run(box, "python3 -c \"import getpass, pathlib; print(getpass.getuser(), pathlib.Path.home())\" && "
                         "node -e \"const os=require('os'); console.log(os.homedir()); try { console.log(os.userInfo().username) } catch (e) { console.log('no name:', e.code) }\"")
    assert code == 0, out
