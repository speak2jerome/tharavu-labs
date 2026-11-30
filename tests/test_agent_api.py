"""The agent API and the sandbox client (`da`), wired together in-process."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from da_server import config
from da_server.agent_api import create_app

sys.path.insert(0, str(config.CLIENT_DIR))            # the sandbox client: a checkout's folder, or the installed one
import da as client  # noqa: E402


@pytest.fixture(scope="module")
def api():
    return TestClient(create_app())


@pytest.fixture()
def cli(api, monkeypatch, tmp_path, capsys):
    """Run the `da` command line against the in-process API; returns (exit code, printed text)."""
    def request(path, body=None):
        h = {"Authorization": f"Bearer {config.agent_token()}"}
        r = api.post(path, json=body, headers=h) if body is not None else api.get(path, headers=h)
        return r.json()

    monkeypatch.setattr(client, "_request", request)
    monkeypatch.setattr(client, "_SPEC_CACHE", str(tmp_path / "spec.json"))
    monkeypatch.setattr(client, "WORKSPACE", str(config.WORKSPACE))

    def run(*argv, stdin: str | None = None):
        if stdin is not None:
            fake = io.StringIO(stdin)
            fake.isatty = lambda: False
            monkeypatch.setattr(sys, "stdin", fake)
        code = client.main(list(argv))
        return code, capsys.readouterr().out

    return run


def auth():
    return {"Authorization": f"Bearer {config.agent_token()}"}


# ---------------------------------------------------------------------------------------------- API
def test_token_is_required(api):
    assert api.get("/agent/commands").status_code == 401
    assert api.get("/agent/commands", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert api.post("/agent/call", json={"command": "status"}).status_code == 401
    assert api.get("/agent/commands", headers=auth()).status_code == 200


def test_registry_has_the_data_commands_and_nothing_about_credentials(api):
    names = [c["name"] for c in api.get("/agent/commands", headers=auth()).json()["commands"]]
    for expected in ("guide", "status", "conn list", "conn test", "schema", "sample", "files", "pull", "sql",
                     "tables", "describe", "profile", "export", "drop", "refresh"):
        assert expected in names, expected
    for n in names:
        assert not any(w in n for w in ("secret", "password", "vault", "credential", "conn add", "conn show", "conn set"))


def test_agent_api_has_no_other_routes(api):
    paths = sorted(r.path for r in api.app.routes)
    assert paths == ["/agent/call", "/agent/commands", "/agent/health"], paths
    for probe in ("/api/connections", "/api/status", "/docs", "/openapi.json", "/agent/vault", "/"):
        assert api.get(probe, headers=auth()).status_code == 404


def test_unknown_command_and_bad_arguments_are_answers_not_crashes(api):
    r = api.post("/agent/call", json={"command": "conn show", "args": {}}, headers=auth()).json()
    assert r["ok"] is False and "unknown command" in r["error"] and "conn list" in r["hint"]
    r = api.post("/agent/call", json={"command": "sql", "args": {"bogus": 1}}, headers=auth()).json()
    assert r["ok"] is False and "unknown argument" in r["error"]
    r = api.post("/agent/call", json={"command": "sql", "args": {"query": "SELEC 1"}}, headers=auth()).json()
    assert r["ok"] is False and "syntax error" in r["error"].lower()


# ---------------------------------------------------------------------------------------------- command line
def test_overview_and_command_help(cli):
    code, out = cli("--help")
    assert code == 0 and "da sql" not in out.splitlines()[0]
    for word in ("Start here:", "Sources:", "Get data:", "Analyse:", "pull", "profile"):
        assert word in out
    code, out = cli("pull", "--help")
    assert code == 0 and out.startswith("usage: da pull <conn> [<query>] [--as <as_name>]") and "examples:" in out


def test_sql_prints_status_line_then_table(cli):
    code, out = cli("sql", "SELECT 42 AS answer, 'x|y' AS piped, 1.5 AS f, NULL AS nothing, DATE '2026-01-31' AS d")
    lines = out.strip().splitlines()
    assert code == 0
    assert lines[0].startswith("ok: 1 row(s) × 5 column(s)")
    assert lines[1] == "answer | piped | f | nothing | d"
    assert lines[2] == "42 | x¦y | 1.5 |  | 2026-01-31"


def test_sql_from_heredoc_and_long_result_is_saved(cli):
    code, out = cli("sql", "--rows", "3", stdin="SELECT range AS n, range * 2 AS twice\nFROM range(1000)\n")
    assert code == 0, out
    assert "(showing 3 of 1,000 rows)" in out
    saved = [ln for ln in out.splitlines() if ln.startswith("saved: ")]
    assert len(saved) == 1 and saved[0].endswith(".parquet")
    assert len(pd.read_parquet(config.WORKSPACE / saved[0][7:])) == 1000


def test_errors_exit_nonzero_with_hint(cli):
    code, out = cli("sql", "SELECT * FROM cache.no_such_table")
    assert code == 1 and out.startswith("error: ") and "hint: " in out and "da tables" in out
    code, out = cli("frobnicate")
    assert code == 2 and "unknown command" in out
    code, out = cli("conn", "nonsense")
    assert code == 2 and "did you mean: da conn list, da conn test" in out
    code, out = cli("sql", "--no-such-flag", "x")
    assert code == 2 and "unknown option --no-such-flag" in out


def test_flags_in_any_position_and_equals_form(cli):
    code, out = cli("sql", "--save-as=flag_test", "SELECT 1 AS a", "--rows", "5")
    assert code == 0 and "table: cache.flag_test" in out, out
    code, out = cli("sql", "SELECT a + 1 AS b FROM cache.flag_test")
    assert code == 0 and out.strip().splitlines()[-1] == "2"
    assert cli("drop", "flag_test")[0] == 0


def test_json_output(cli):
    code, out = cli("sql", "SELECT 1 AS a", "--json")
    r = json.loads(out)
    assert code == 0 and r["ok"] and r["table"]["rows"] == [[1]]


def test_guide_and_status(cli):
    code, out = cli("guide")
    assert code == 0 and "Pick the right tool for the job" in out
    code, out = cli("guide", "sql")
    assert code == 0 and "pbi.<Table>" in out
    assert cli("guide", "nope")[0] == 1
    code, out = cli("status")
    assert code == 0 and "connections:" in out and "workspace: /workspace" in out


def test_files_are_listed_and_queryable(cli):
    code, out = cli("files")
    assert code == 0
    for name in ("files.branch_master", "files.regional_plan", "files.customers_nested",
                 "files.product_master__products", "files.product_master__feeschedule"):
        assert name in out, out
    assert "fee_waiver_policy.docx" in out and "branch_operations_memo.pdf" in out
    code, out = cli("profile", "files.regional_plan")
    assert code == 0 and "5 rows" in out and "deposit_growth_target_pct" in out


# ---------------------------------------------------------------------------------------------- Python API
def test_python_api_round_trip(cli):
    df = client.sql("SELECT region, headcount_plan FROM files.regional_plan ORDER BY region")
    assert list(df["region"]) == ["Central", "East", "North", "South", "West"]
    assert not list((config.WORKSPACE / "cache" / "results").glob("py_*.parquet")), "temporary result not cleaned up"
    df["doubled"] = df["headcount_plan"] * 2
    assert client.save(df, "plan_doubled") == "cache.plan_doubled"
    back = client.table("cache.plan_doubled")
    assert int(back["doubled"].sum()) == int(df["doubled"].sum())
    with pytest.raises(client.DaError) as e:
        client.sql("SELECT * FROM cache.missing_table")
    assert "hint:" in str(e.value)
    assert client.call("drop", name="plan_doubled")["ok"]


def test_sandbox_paths_are_translated(cli):
    code, out = cli("sql", "COPY (SELECT 7 AS n) TO '/workspace/outputs/seven.csv' (HEADER)")
    assert code == 0, out
    assert (config.WORKSPACE / "outputs" / "seven.csv").read_text().split() == ["n", "7"]
    code, out = cli("sql", "SELECT n FROM '/workspace/outputs/seven.csv'")
    assert code == 0 and out.strip().splitlines()[-1] == "7"
    code, out = cli("sql", "SELECT n FROM 'outputs/seven.csv'")          # relative paths mean the workspace
    assert code == 0 and out.strip().splitlines()[-1] == "7", out
