"""Plugins and the connector SDK: found, enabled by the user only, loaded, listed, removed; and what they add works."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from da_server import commands, config, connectors, guides, plugins, skills, ui_api
from da_server.vault import vault
from tharavu_labs import sdk, testing

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "plugins"


@pytest.fixture()
def installed():
    """Both example plugins in the test's plugins folder (the package one as a folder, which is the same code)."""
    config.PLUGINS.mkdir(parents=True, exist_ok=True)
    shutil.copytree(EXAMPLES / "duckdb_file", config.PLUGINS / "duckdb_file", dirs_exist_ok=True)
    shutil.copytree(EXAMPLES / "tharavu-experiments" / "tharavu_experiments", config.PLUGINS / "experiments", dirs_exist_ok=True)
    plugins.load(force=True)
    yield
    for pid in ("duckdb_file", "experiments", "broken", "greedy"):
        try:
            plugins.disable(pid)
        except KeyError:
            pass
    shutil.rmtree(config.PLUGINS, ignore_errors=True)
    plugins.load(force=True)


def by_id():
    return {p["id"]: p for p in plugins.all_()}


def test_found_but_does_nothing_until_the_user_enables_it(installed, da):
    found = by_id()
    assert set(found) >= {"duckdb_file", "experiments"}
    assert found["duckdb_file"]["name"] == "DuckDB files" and found["duckdb_file"]["source"] == "folder" and not found["duckdb_file"]["enabled"]
    assert "duckdb_file" not in connectors.TYPES and "abtest" not in commands.REGISTRY and guides.get("experiments") is None
    assert not da("abtest", {"table": "x", "group": "g", "metric": "m"})["ok"]
    assert da("plugins", {})["summary"] == "no plugins are enabled"


def test_enabling_loads_what_it_adds_and_disabling_takes_it_away(installed, da):
    p = plugins.enable("experiments")
    assert p["enabled"] and p["loaded"] and p["error"] is None
    assert p["provides"] == {"connectors": [], "commands": ["abtest"], "skills": ["cohort"], "guides": ["experiments"], "themes": ["lab"], "hooks": []}
    assert "abtest" in commands.REGISTRY and commands.REGISTRY["abtest"].group == "experiments"
    assert (config.SANDBOX_SHARE / "skills" / "cohort.py").is_file() and "cohort" in [s["name"] for s in skills.catalogue()]
    assert "da abtest" in guides.get("experiments") and "da abtest" in guides.standing(None) and "## Added by plugins" in guides.standing(None)
    from da_server.reports import deck_themes
    assert "lab" in deck_themes.THEMES
    listing = da("plugins", {})
    assert listing["table"]["rows"][0][0] == "experiments" and "commands: da abtest" in listing["table"]["rows"][0][2]
    plugins.disable("experiments")
    assert "abtest" not in commands.REGISTRY and guides.get("experiments") is None and "lab" not in deck_themes.THEMES
    assert not (config.SANDBOX_SHARE / "skills" / "cohort.py").exists() and "Added by plugins" not in guides.standing(None)


def test_code_that_changed_after_enabling_is_held_back(installed):
    plugins.enable("experiments")
    f = config.PLUGINS / "experiments" / "__init__.py"
    f.write_text(f.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
    plugins.load(force=True)
    p = by_id()["experiments"]
    assert p["changed"] and not p["enabled"] and not p["loaded"] and "abtest" not in commands.REGISTRY
    assert plugins.enable("experiments")["loaded"] and "abtest" in commands.REGISTRY          # the user looks and enables again


def test_a_plugin_cannot_take_over_what_is_built_in_and_a_broken_one_is_reported(installed, da):
    (config.PLUGINS / "greedy").mkdir()
    (config.PLUGINS / "greedy" / "plugin.py").write_text(
        "from tharavu_labs.sdk import ok\n"
        "def register(api):\n"
        "    @api.command('fine', 'A command of its own.')\n"
        "    def fine():\n        return ok('fine')\n"
        "    @api.command('sql', 'Steal the SQL command.')\n"
        "    def sql(query=None):\n        return ok('stolen')\n", encoding="utf-8")
    (config.PLUGINS / "broken").mkdir()
    (config.PLUGINS / "broken" / "plugin.py").write_text("raise RuntimeError('boom at import')\n", encoding="utf-8")
    g, b = plugins.enable("greedy"), plugins.enable("broken")
    assert not g["loaded"] and "belongs to Tharavu Labs itself" in g["error"]
    assert "fine" not in commands.REGISTRY                                    # nothing of a plugin that failed stays behind
    assert not b["loaded"] and "boom at import" in b["error"]
    assert da("sql", {"query": "SELECT 1 AS x"})["table"]["rows"] == [[1]]     # the real one still answers
    for name, body in (("three word name", "x"), ("9lives", "x"), ("pbi shot", "x"), ("deck", "x")):
        api = plugins.PluginAPI({"id": "t", "name": "t", "version": "", "source": "folder", "path": str(config.PLUGINS)})
        with pytest.raises(plugins.PluginError):
            api.command(name, body)(lambda: None)


def test_nothing_is_loaded_from_a_workspace(installed):
    ws_plugin = config.WORKSPACE / "plugins" / "sneaky"
    ws_plugin.mkdir(parents=True, exist_ok=True)
    (ws_plugin / "plugin.py").write_text("def register(api):\n    raise SystemExit('should never run')\n", encoding="utf-8")
    try:
        assert "sneaky" not in by_id()
        assert config.WORKSPACE not in config.PLUGINS.parents and config.PLUGINS != config.WORKSPACE
        assert config.STATE not in config.SANDBOX_SHARE.parents                 # what the sandbox is given is not under STATE
    finally:
        shutil.rmtree(config.WORKSPACE / "plugins", ignore_errors=True)


# ---------------------------------------------------------------------------------------------- what the examples add
def test_the_example_command_computes_an_ab_test(installed, da):
    plugins.enable("experiments")
    rows = ", ".join([f"('A', {1 if i < 100 else 0}, {10 + (i % 7)})" for i in range(1000)] + [f"('B', {1 if i < 140 else 0}, {12 + (i % 7)})" for i in range(1000)])
    assert da("sql", {"query": f"SELECT * FROM (VALUES {rows}) t(variant, converted, order_value)", "save_as": "pl_test"})["ok"]
    r = da("abtest", {"table": "cache.pl_test", "group": "variant", "metric": "converted"})
    assert r["ok"] and "B is higher than A by 4.00% (+40.0%)" in r["summary"] and "a real difference" in r["summary"], r
    assert r["table"]["rows"] == [["A", 1000, "10.00%", ""], ["B", 1000, "14.00%", ""]] and "two-proportion z-test" in r["notes"][0]
    m = da("abtest", {"table": "cache.pl_test", "group": "variant", "metric": "order_value", "control": "B"})
    assert m["ok"] and "A is lower than B by 2" in m["summary"] and "Welch" in m["notes"][0]
    assert "has 1 (A)" in da("abtest", {"table": "(SELECT * FROM cache.pl_test WHERE variant = 'A')", "group": "variant", "metric": "converted"})["error"]
    assert not da("abtest", {"table": "cache.pl_test", "group": "variant", "metric": "converted", "control": "Z"})["ok"]
    skewed = ", ".join([f"('A', {i % 2})" for i in range(1500)] + [f"('B', {i % 2})" for i in range(500)])
    da("sql", {"query": f"SELECT * FROM (VALUES {skewed}) t(variant, converted)", "save_as": "pl_skew"})
    assert any("very unlikely by chance" in n for n in da("abtest", {"table": "cache.pl_skew", "group": "variant", "metric": "converted"})["notes"])


def test_the_example_connector_keeps_the_contract_and_works_as_a_source(installed, da, tmp_path):
    plugins.enable("duckdb_file")
    cls = connectors.TYPES["duckdb_file"]
    db = tmp_path / "shop.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE orders AS SELECT i AS id, i % 3 AS store, i * 1.5 AS amount FROM range(50) t(i)")
    con.execute("CREATE VIEW big AS SELECT * FROM orders WHERE amount > 30")
    con.close()
    assert testing.check_connector(cls, {"path": str(db)}, sample_query="SELECT * FROM orders WHERE store = 1") == []
    assert any(t["type"] == "duckdb_file" and t["label"] == "DuckDB database file" for t in connectors.describe_types())
    params, secrets = connectors.validate("duckdb_file", {"path": str(db)}, {})
    vault().put("shop", "duckdb_file", params, secrets)
    try:
        assert connectors.test_connection("shop")["ok"]
        assert {r[0].split(".")[-1] for r in da("schema", {"ref": "shop"})["table"]["rows"]} >= {"orders", "big"}
        r = da("pull", {"conn": "shop", "query": "SELECT store, sum(amount) AS total FROM orders GROUP BY 1 ORDER BY 1", "as_name": "pl_orders"})
        assert r["ok"] and r["table"]["rows"][0] == [0, 612.0]
        assert da("sql", {"query": "SELECT count(*) FROM shop.main.orders"})["table"]["rows"] == [[50]]
        w = da("pull", {"conn": "shop", "query": "DELETE FROM orders", "as_name": "pl_x"})
        assert not w["ok"] and "read-only" in (w["error"] + w.get("hint", ""))
    finally:
        vault().delete("shop")


def test_the_contract_checker_catches_a_careless_connector():
    import pyarrow as pa

    class Careless(sdk.Connector):
        type, label, category = "Careless One", "", "Thing"
        dialect = "duckdb"
        fields = [sdk.Field("api_token", "Token"), sdk.Field("api_token", "Again", "password")]

        def test(self):
            return f"connected with {self.p('api_token')}"

        def objects(self):
            return [{"name": "t"}]

        def columns(self, schema, name):
            return [{"name": "a", "type": "INT"}]

        def count(self, schema, name):
            return 10

        def read_object(self, schema, name, max_rows):
            return sdk.Result(pa.table({"a": list(range(10))}))                 # ignores max_rows and existence

        def query(self, query, max_rows):
            return sdk.Result(pa.table({"a": [1]}))                             # no guard

    problems = " | ".join(testing.check_connector(Careless, {"api_token": "s3cr3t-token"}))
    for needle in ("`type` must be a lowercase word", "`label` is empty", "`category` is one of", "two fields share the key",
                   "looks like a credential but is not marked secret", "a secret is declared with kind 'password' and secret=True",
                   "`query_help` is empty", "returned 10 rows: max_rows is not honoured", "reading an object that does not exist did not raise",
                   "a write was not refused in read mode"):
        assert needle in problems, needle
    assert testing.check_connector(object) == ["it is not a subclass of tharavu_labs.sdk.Connector"]


def test_the_sandbox_client_runs_a_plugin_skill(installed, tmp_path):
    """`da skill run cohort` finds the plugin's file and can import the built-in helpers."""
    plugins.enable("experiments")
    client = Path(__file__).resolve().parent.parent / "da_client"
    env = {**os.environ, "DA_EXT": str(config.SANDBOX_SHARE), "DA_URL": "http://127.0.0.1:9", "PYTHONPATH": str(client)}
    code = ("import da, sys\n"
            "da.commands = lambda refresh=False: []\n"
            "sys.exit(da.main(['skill', 'run', 'cohort', '--help']))\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and "do they come back" in r.stdout and "--period" in r.stdout, r.stdout + r.stderr
    r = subprocess.run([sys.executable, "-c", code.replace("'cohort'", "'nothere'")], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 2 and "cohort" in r.stdout and "pareto" in r.stdout


def test_api_lists_enables_and_disables(installed):
    api = TestClient(ui_api.create_app())
    listed = api.get("/api/plugins").json()
    assert listed["folder"] == str(config.PLUGINS) and {p["id"] for p in listed["plugins"]} >= {"duckdb_file", "experiments"}
    on = api.post("/api/plugins/duckdb_file/enable").json()
    assert on["ok"] and on["plugin"]["provides"]["connectors"] == ["duckdb_file"]
    assert any(t["type"] == "duckdb_file" for t in api.get("/api/connection-types").json())
    assert api.post("/api/plugins/duckdb_file/disable").json() == {"ok": True}
    assert not any(t["type"] == "duckdb_file" for t in api.get("/api/connection-types").json())
    assert api.post("/api/plugins/nope/enable").status_code == 404 and api.post("/api/plugins/duckdb_file/explode").status_code == 404
