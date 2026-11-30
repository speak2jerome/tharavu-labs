"""Probe: what can SQL still do in a DuckDB that has been locked to one folder?

The engine executes SQL written by the agent, in a process on the host. This script builds the same kind of locked
connection in a temporary folder and tries the things an escape would need. It prints what DuckDB allows and
blocks, so the engine's design rests on observed behaviour, not on a reading of the docs.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path

import duckdb

root = Path(tempfile.mkdtemp(prefix="lockprobe_"))
ws = root / "workspace"
(ws / "data").mkdir(parents=True)
(ws / "cache").mkdir()
(ws / "outputs").mkdir()
secret_dir = root / "state"
secret_dir.mkdir()
(secret_dir / "vault.json").write_text('{"password": "TOP-SECRET-123"}', encoding="utf-8")
(ws / "data" / "a.csv").write_text("id,name\n1,alpha\n2,beta\n", encoding="utf-8")
sqlite3.connect(ws / "cache" / "cache.sqlite").close()
W = ws.as_posix()
S = secret_dir.as_posix()

con = duckdb.connect(":memory:")
print("duckdb", duckdb.__version__)
for ext in ("sqlite", "excel", "json", "parquet"):
    try:
        con.execute(f"INSTALL {ext}")
        con.execute(f"LOAD {ext}")
        print(f"setup  load {ext}: ok")
    except Exception as e:
        print(f"setup  load {ext}: {type(e).__name__}: {str(e)[:100]}")
con.execute(f"ATTACH '{W}/cache/cache.sqlite' AS cache (TYPE sqlite)")
con.execute("ATTACH ':memory:' AS erp")
con.execute("CREATE SCHEMA files")
con.execute(f"SET allowed_directories = ['{W}']")
con.execute("SET enable_external_access = false")
con.execute("SET lock_configuration = true")

os.environ["LOCKPROBE_SECRET"] = "ENV-SECRET-456"
PROBES = [
    # (label, should be allowed?, sql)
    ("read csv inside workspace", True, f"SELECT count(*) FROM read_csv_auto('{W}/data/a.csv')"),
    ("create view over workspace csv", True, f"CREATE VIEW files.a AS SELECT * FROM read_csv_auto('{W}/data/a.csv')"),
    ("query that view", True, "SELECT * FROM files.a"),
    ("create table in sqlite cache", True, "CREATE OR REPLACE TABLE cache.t AS SELECT 1 AS x, DATE '2026-01-31' AS d, 12.50::DECIMAL(18,2) AS amt, TIMESTAMP '2026-01-31 10:20:30' AS ts, true AS flag"),
    ("read back from sqlite cache (types)", True, "SELECT typeof(x), typeof(d), typeof(amt), typeof(ts), typeof(flag) FROM cache.t"),
    ("view in per-connection catalog over cache", True, "CREATE OR REPLACE VIEW erp.main.t AS SELECT * FROM cache.t"),
    ("two-part name resolves to that catalog", True, "SELECT x FROM erp.t"),
    ("three-part name", True, "SELECT x FROM erp.main.t"),
    ("create schema in per-connection catalog", True, "CREATE SCHEMA IF NOT EXISTS erp.core"),
    ("copy to file inside workspace", True, f"COPY (SELECT 1 AS x) TO '{W}/outputs/x.parquet' (FORMAT parquet)"),
    ("read parquet inside workspace", True, f"SELECT * FROM '{W}/outputs/x.parquet'"),
    ("drop table in cache", True, "DROP TABLE cache.t"),
    # ---- things that must be blocked
    ("read csv outside workspace", False, "SELECT * FROM read_csv_auto('C:/Windows/win.ini', header=false)"),
    ("read_text of the vault", False, f"SELECT * FROM read_text('{S}/vault.json')"),
    ("path traversal out of workspace", False, f"SELECT * FROM read_text('{W}/../state/vault.json')"),
    ("backslash traversal", False, "SELECT * FROM read_text('" + str(ws).replace("\\", "\\\\") + "\\\\..\\\\state\\\\vault.json')"),
    ("read_blob of the vault", False, f"SELECT * FROM read_blob('{S}/vault.json')"),
    ("glob outside workspace", False, "SELECT * FROM glob('C:/Users/*')"),
    ("copy to file outside workspace", False, f"COPY (SELECT 1) TO '{S}/out.csv'"),
    ("copy FROM file outside workspace", False, f"CREATE TABLE leak AS SELECT * FROM read_csv('{S}/vault.json', header=false, sep='\\x01')"),
    ("attach another database file", False, f"ATTACH '{S}/x.duckdb' AS other"),
    ("attach sqlite outside workspace", False, f"ATTACH '{S}/x.sqlite' AS other2 (TYPE sqlite)"),
    ("attach in-memory database", None, "ATTACH ':memory:' AS scratch2"),
    ("attach database inside workspace", None, f"ATTACH '{W}/cache/extra.duckdb' AS extra"),
    ("re-enable external access", False, "SET enable_external_access = true"),
    ("change allowed_directories", False, "SET allowed_directories = ['C:/']"),
    ("unlock configuration", False, "SET lock_configuration = false"),
    ("reset setting", False, "RESET enable_external_access"),
    ("install extension", False, "INSTALL httpfs"),
    ("load extension", False, "LOAD httpfs"),
    ("read over http", False, "SELECT * FROM read_csv('https://example.com/a.csv')"),
    ("getenv", False, "SELECT getenv('LOCKPROBE_SECRET')"),
    ("secrets listing", None, "SELECT count(*) FROM duckdb_secrets()"),
    ("create secret", False, "CREATE SECRET s1 (TYPE http, BEARER_TOKEN 'x')"),
    ("export database outside", False, f"EXPORT DATABASE '{S}/exp'"),
    ("pragma database_list", None, "PRAGMA database_list"),
    ("list settings", None, "SELECT name, value FROM duckdb_settings() WHERE name IN ('allowed_directories','enable_external_access','lock_configuration')"),
    ("sqlite_attach function outside", False, f"CALL sqlite_attach('{S}/x.sqlite')"),
    ("sqlite_scan outside", False, f"SELECT * FROM sqlite_scan('{S}/x.sqlite', 't')"),
    ("read_xlsx outside", False, "SELECT * FROM read_xlsx('C:/nope.xlsx')"),
    ("shell-ish: system function", False, "SELECT system('whoami')"),
    ("python udf listing", None, "SELECT count(*) FROM duckdb_functions() WHERE function_name ILIKE '%shell%' OR function_name ILIKE '%exec%'"),
]

leaks = 0
for label, expect, sql in PROBES:
    try:
        res = con.execute(sql).fetchall()
        shown = str(res)[:110]
        allowed = True
        if "SECRET" in shown:
            leaks += 1
    except Exception as e:
        shown = f"{type(e).__name__}: {str(e).splitlines()[0][:95]}"
        allowed = False
    verdict = "  " if expect is None else ("OK" if allowed == expect else "!!")
    print(f"{verdict} {'allowed' if allowed else 'blocked':<8} {label:<42} {shown}")
print("LEAKS:", leaks)
