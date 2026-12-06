"""The analytics engine: a SQLite cache queried through a locked-down DuckDB.

Layout inside DuckDB
--------------------
``store``            the SQLite cache file (``workspace/cache/cache.sqlite``), attached read-write
``cache.<name>``     a typed view over ``store.<name>``. DuckDB writes dates, timestamps and decimals into SQLite as
                     text; the view casts them back to the types recorded in the catalog, so nothing is lost.
``files.<name>``     live views over the files in ``workspace/data`` (CSV, JSON, Parquet, Excel sheets)
``<connection>.…``   one in-memory catalog per source connection, holding views over the tables pulled from it,
                     so ``erp.core.transactions`` in a query means "that table from the erp connection"

Safety
------
The engine runs SQL written by the agent, in this process, on the host. It is therefore locked before the first
query: file access only inside the workspace, no extension loading, no network, configuration frozen
(``scripts/probe_duckdb_lockdown.py`` shows what that blocks). It never holds a credential: sources are read by
their connectors, and only the resulting rows arrive here.
"""
from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import json
import math
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import sqlglot
from sqlglot import exp

from . import config
from .connectors import ConnectorError, clean_error, open_connector
from .connectors.files import FileObject, scan_folder
from .vault import vault

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_SANDBOX_PATH = re.compile(r"(')/workspace/")
_RELATIVE_PATH = re.compile(r"'(?:\./)?((?:data|uploads|cache|outputs|documents|pbi|notes)/[^'\n]*\.(?:csv|tsv|txt|json|jsonl|ndjson|"
                            r"parquet|pq|xlsx|sqlite|db))'", re.I)
CATALOG_COLS = ("name", "source", "kind", "query", "src_schema", "src_object", "rows", "columns", "created_at",
                "ttl_s", "bytes", "truncated")


class EngineError(Exception):
    """A failure the agent can act on; `hint` says what to try next."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


def q(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def lit(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


AUTO_PREFIX = "src_"       # cache tables that are automatic copies of source tables; users cannot take such names
FILE_DIRS = ("data", "uploads")   # folders of the workspace whose tabular files are the `files` schema
MAX_OPEN = 4               # engines kept open at once, one per workspace in use


def cache_name(*parts: str | None) -> str:
    """The cache table that holds an automatic copy of <connection>.<schema>.<table>."""
    clean = [re.sub(r"[^0-9a-z]+", "_", p.lower()).strip("_") or "x" for p in parts if p]
    n = AUTO_PREFIX + "__".join(clean)
    if len(n) > 60:
        n = n[:51] + "_" + hashlib.sha1("\x00".join(p for p in parts if p).encode()).hexdigest()[:8]
    return n


def jsonable(v: Any) -> Any:
    """A cell value as something JSON can carry and a person can read."""
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, decimal.Decimal):
        return float(v) if v == v else None
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat(sep=" ") if isinstance(v, dt.datetime) else v.isoformat()
    if isinstance(v, dt.timedelta):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        return "0x" + b[:16].hex() + ("…" if len(b) > 16 else "")
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    return str(v)


def _storage(col: str, typ: str) -> tuple[str, str]:
    """(expression that stores the column in SQLite, the DuckDB type the typed view restores)."""
    t = typ.upper()
    c = q(col)
    if t.startswith(("STRUCT", "MAP", "UNION")) or t.endswith("]"):
        return f"CAST(to_json({c}) AS VARCHAR)", "VARCHAR"
    if t.startswith("ENUM") or t in ("UUID", "INTERVAL", "JSON", "BIT", '"NULL"', "NULL"):
        return f"CAST({c} AS VARCHAR)", "VARCHAR"
    if t in ("HUGEINT", "UHUGEINT", "UBIGINT"):
        return f"CAST({c} AS VARCHAR)", t
    if t in ("TIMESTAMP_NS", "TIMESTAMP_MS", "TIMESTAMP_S"):
        return f"CAST({c} AS TIMESTAMP)", "TIMESTAMP"
    if t.startswith("TIME WITH") or t == "TIMETZ":
        return f"CAST({c} AS VARCHAR)", "VARCHAR"
    return c, typ


MACROS = [
    # initcap / title / proper: 'NORTH east' -> 'North East'
    "CREATE OR REPLACE MACRO initcap(s) AS list_aggregate(list_transform(string_split(lower(trim(s)), ' '), "
    "lambda x: upper(x[1]) || x[2:]), 'string_agg', ' ')",
    "CREATE OR REPLACE MACRO title(s) AS initcap(s)",
    "CREATE OR REPLACE MACRO proper(s) AS initcap(s)",
    # clean_key: the usual fix for codes typed by hand: ' br001 ' -> 'BR001'
    "CREATE OR REPLACE MACRO clean_key(s) AS upper(trim(s::VARCHAR))",
    # pct(part, whole): a percentage that does not fail on a zero denominator
    "CREATE OR REPLACE MACRO pct(a, b) AS round(100.0 * a / nullif(b, 0), 2)",
    "CREATE OR REPLACE MACRO safe_div(a, b) AS a / nullif(b, 0)",
]


class Engine:
    def __init__(self, workspace: Path | None = None):
        from . import workspaces
        self.ws = Path(workspace or config.WORKSPACE).resolve()
        self.last_used = time.time()
        self.cache_dir = workspaces.sub("cache", self.ws)
        (self.cache_dir / "results").mkdir(parents=True, exist_ok=True)
        # where the `files` schema comes from: data/ and uploads/, or in a user's folder the folder itself (less what
        # the analyst made) and .tharavu/uploads/
        self.file_dirs = [workspaces.sub(d, self.ws) for d in FILE_DIRS]
        self.folder = workspaces.layout_of(self.ws) == workspaces.FOLDER
        for d in self.file_dirs:
            d.mkdir(parents=True, exist_ok=True)
        self.store_path = self.cache_dir / "cache.sqlite"
        self._lock = threading.RLock()
        self._files_sig: tuple | None = None
        self._files: dict[str, FileObject] = {}
        self._docs: list[Path] = []
        self.con = self._build()
        with self._lock:
            self._rebuild_cache_views()
        self.refresh_files()

    # ------------------------------------------------------------------ construction
    def _build(self) -> duckdb.DuckDBPyConnection:
        if not self.store_path.exists():
            sqlite3.connect(self.store_path).close()
        con = duckdb.connect(":memory:")
        for ext in ("sqlite", "excel"):
            try:
                con.execute(f"LOAD {ext}")
            except duckdb.Error:
                con.execute(f"INSTALL {ext}")
                con.execute(f"LOAD {ext}")
        tmp = config.STATE / "runtime" / "duckdb_tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        con.execute(f"SET temp_directory = {lit(tmp.as_posix())}")
        con.execute("SET memory_limit = '12GB'")
        con.execute(f"ATTACH {lit(self.store_path.as_posix())} AS store (TYPE sqlite)")
        con.execute("CREATE SCHEMA IF NOT EXISTS cache")
        con.execute("CREATE SCHEMA IF NOT EXISTS files")
        con.execute("""CREATE TABLE IF NOT EXISTS store._catalog (name VARCHAR, source VARCHAR, kind VARCHAR,
                       query VARCHAR, src_schema VARCHAR, src_object VARCHAR, rows BIGINT, columns VARCHAR,
                       created_at DOUBLE, ttl_s DOUBLE, bytes BIGINT, truncated BIGINT)""")
        # Small helpers analysts reach for, which DuckDB does not have under these names. The first end-to-end run
        # lost a round trip to "Scalar Function with name title does not exist" (ledger/PERFORMANCE.md, F5).
        for macro in MACROS:
            con.execute(macro)
        con.execute(f"SET file_search_path = {lit(self.ws.as_posix())}")     # relative paths mean the workspace
        # the lock: from here on SQL can only touch files inside the workspace, and the settings cannot be changed
        con.execute(f"SET allowed_directories = [{lit(self.ws.as_posix())}]")
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        return con

    def close(self) -> None:
        with self._lock:
            try:
                self.con.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ catalog
    def catalog(self) -> list[dict]:
        with self._lock:
            cur = self.con.cursor()
            rows = cur.execute(f"SELECT {', '.join(CATALOG_COLS)} FROM store._catalog ORDER BY created_at DESC").fetchall()
        out = []
        now = time.time()
        for r in rows:
            rec = dict(zip(CATALOG_COLS, r))
            rec["columns"] = json.loads(rec["columns"] or "[]")
            rec["truncated"] = bool(rec["truncated"])
            rec["expires_at"] = (rec["created_at"] + rec["ttl_s"]) if rec["ttl_s"] else None
            rec["stale"] = bool(rec["expires_at"] and rec["expires_at"] < now)
            rec["age_s"] = now - rec["created_at"]
            out.append(rec)
        return out

    def catalog_entry(self, name: str) -> dict | None:
        return next((c for c in self.catalog() if c["name"] == name), None)

    def _typed_view(self, cur, name: str, columns: list[dict]) -> None:
        sel = ", ".join(
            f"{q(c['name'])}" if c["type"].upper() in ("VARCHAR", "BIGINT", "DOUBLE", "BLOB") else
            f"CAST({q(c['name'])} AS {c['type']}) AS {q(c['name'])}" for c in columns) or "*"
        cur.execute(f"CREATE OR REPLACE VIEW cache.{q(name)} AS SELECT {sel} FROM store.{q(name)}")

    def _rebuild_cache_views(self) -> None:
        cur = self.con.cursor()
        present = {r[0] for r in cur.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'store'").fetchall()}
        for rec in self.catalog():
            if rec["name"] not in present:
                cur.execute("DELETE FROM store._catalog WHERE name = ?", [rec["name"]])
                continue
            try:
                self._typed_view(cur, rec["name"], rec["columns"])
                if rec["kind"] == "auto" and rec["source"]:
                    self._source_view(cur, rec["source"], rec["src_schema"], rec["src_object"], rec["name"])
            except duckdb.Error:
                continue

    def store_table(self, name: str, table: pa.Table, *, source: str | None, kind: str, query: str | None = None,
                    src_schema: str | None = None, src_object: str | None = None, ttl_s: float | None = None,
                    truncated: bool = False) -> dict:
        """Write an Arrow table into the cache under `name`, replacing what was there."""
        if not NAME_RE.match(name):
            raise EngineError(f"invalid table name '{name}'",
                              "use lowercase letters, digits and underscores, starting with a letter")
        if name.startswith("_"):
            raise EngineError("names starting with an underscore are reserved")
        if name.startswith(AUTO_PREFIX) and kind != "auto":
            raise EngineError(f"names starting with '{AUTO_PREFIX}' are reserved for automatic copies of source tables",
                              "pick another name")
        if table.num_columns == 0:
            raise EngineError("the result has no columns; nothing to store")
        with self._lock:
            cur = self.con.cursor()
            cur.register("_incoming", table)
            try:
                desc = cur.execute("DESCRIBE SELECT * FROM _incoming").fetchall()
                exprs, cols = [], []
                for col, typ, *_ in desc:
                    expr, view_type = _storage(col, typ)
                    exprs.append(f"{expr} AS {q(col)}")
                    cols.append({"name": col, "type": view_type})
                cur.execute(f"DROP VIEW IF EXISTS cache.{q(name)}")
                cur.execute(f"DROP TABLE IF EXISTS store.{q(name)}")
                cur.execute(f"CREATE TABLE store.{q(name)} AS SELECT {', '.join(exprs)} FROM _incoming")
            finally:
                cur.unregister("_incoming")
            now = time.time()
            cur.execute("DELETE FROM store._catalog WHERE name = ?", [name])
            cur.execute("INSERT INTO store._catalog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [name, source, kind, query, src_schema, src_object, table.num_rows, json.dumps(cols), now,
                         ttl_s, int(table.nbytes), int(truncated)])
            self._typed_view(cur, name, cols)
        return {"name": name, "rows": table.num_rows, "columns": cols, "created_at": now}

    def drop(self, name: str) -> bool:
        with self._lock:
            cur = self.con.cursor()
            rec = self.catalog_entry(name)
            if rec is None:
                return False
            cur.execute(f"DROP VIEW IF EXISTS cache.{q(name)}")
            cur.execute(f"DROP TABLE IF EXISTS store.{q(name)}")
            cur.execute("DELETE FROM store._catalog WHERE name = ?", [name])
            if rec["kind"] == "auto" and rec["source"]:
                try:
                    cur.execute(f"DROP VIEW IF EXISTS {q(rec['source'])}.{q(rec['src_schema'] or 'main')}.{q(rec['src_object'])}")
                except duckdb.Error:
                    pass
            return True

    # ------------------------------------------------------------------ workspace files
    def refresh_files(self, force: bool = False) -> None:
        """Keep the `files` schema in step with the workspace's data/ and uploads/. Cheap when nothing changed.
        A name used in both folders keeps its plain name for data/; the upload gets `_2`."""
        lists = self._file_lists()
        try:
            sig = tuple(sorted((p.as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for ps in lists for p in ps))
        except OSError:
            sig = ()
        if sig == self._files_sig and not force:
            return
        objects, docs, used = [], [], set()
        for d, ps in zip(self.file_dirs, lists):
            objs, dd = scan_folder(d, recursive=True, paths=ps)
            for o in objs:
                base, i = o.name, 2
                while o.name in used:
                    o.name, i = f"{base}_{i}", i + 1
                used.add(o.name)
            objects += objs
            docs += dd
        with self._lock:
            cur = self.con.cursor()
            new = {o.name: o for o in objects}
            for name in set(self._files) - set(new):
                cur.execute(f"DROP VIEW IF EXISTS files.{q(name)}")
            for name, o in new.items():
                try:
                    cur.execute(f"CREATE OR REPLACE VIEW files.{q(name)} AS SELECT * FROM {o.scan_sql()}")
                except duckdb.Error:
                    continue             # an unreadable file must not take the whole schema down
            self._files, self._docs, self._files_sig = new, docs, sig

    FOLDER_LIMIT = 5000           # files looked at in a user's folder: a big folder must not stall every query

    def _file_lists(self) -> list[list[Path]]:
        """The files of each place the `files` schema comes from."""
        from . import workspaces
        out = []
        for d in self.file_dirs:
            if self.folder and d == self.ws:
                made = {"outputs", "documents", "pbi"}                   # what the analyst made is not input data
                ps = [p for p in workspaces.walk(d, limit=self.FOLDER_LIMIT, skip=made) if ".index" not in p.parts]
            else:
                ps = [p for p in d.rglob("*") if p.is_file() and ".index" not in p.parts] if d.is_dir() else []
            out.append(sorted(ps))
        return out

    def file_objects(self) -> list[dict]:
        self.refresh_files()
        out = []
        for name, o in sorted(self._files.items()):
            out.append({"table": f"files.{name}", "file": config.rel(o.path, self.ws) if self._inside(o.path) else o.path.name,
                        "kind": o.kind, "sheet": o.sheet})
        return out

    def documents(self) -> list[str]:
        self.refresh_files()
        return [config.rel(p, self.ws) for p in self._docs if self._inside(p)]

    def _inside(self, p: Path) -> bool:
        try:
            p.resolve().relative_to(self.ws)
            return True
        except ValueError:
            return False

    # ------------------------------------------------------------------ source tables referenced in SQL
    def _ensure_catalog(self, cur, conn: str) -> None:
        if not cur.execute("SELECT 1 FROM duckdb_databases() WHERE database_name = ?", [conn]).fetchone():
            cur.execute(f"ATTACH ':memory:' AS {q(conn)}")

    def _source_view(self, cur, conn: str, schema: str | None, obj: str, cached: str) -> None:
        self._ensure_catalog(cur, conn)
        sch = (schema or "main").lower()
        if sch != "main":
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {q(conn)}.{q(sch)}")
        # fully qualified: inside another catalog, a bare `cache.x` would be looked up in that catalog
        cur.execute(f"CREATE OR REPLACE VIEW {q(conn)}.{q(sch)}.{q(obj.lower())} AS "
                    f"SELECT * FROM memory.cache.{q(cached)}")

    def remote_refs(self, sql: str) -> list[tuple[str, str | None, str]]:
        """(connection, schema, table) for every table reference in `sql` whose first part names a connection."""
        from .connectors import TYPES
        names = {c["name"] for c in vault().list()}
        if "powerbi" in TYPES:
            names.add("pbi")                                  # the open Power BI model
        if not names:
            return []
        try:
            trees = sqlglot.parse(sql, read="duckdb")
        except Exception:
            return []
        refs: list[tuple[str, str | None, str]] = []
        for tree in trees:
            if tree is None:
                continue
            for t in tree.find_all(exp.Table):
                parts = [p for p in (t.catalog, t.db, t.name) if p]
                if len(parts) >= 2 and parts[0].lower() in names:
                    ref = (parts[0].lower(), parts[1] if len(parts) == 3 else None, parts[-1])
                    if ref not in refs:
                        refs.append(ref)
        return refs

    def ensure_remote(self, conn: str, schema: str | None, obj: str, refresh: bool = False) -> dict:
        """Make `conn.schema.obj` queryable: pull the whole table into the cache if it is small enough."""
        s = config.settings()
        name = cache_name(conn, schema, obj)
        rec = self.catalog_entry(name)
        if rec and rec["kind"] == "auto" and rec["source"] == conn and not rec["stale"] and not refresh:
            with self._lock:
                self._source_view(self.con.cursor(), conn, schema, obj, name)
            return {"table": name, "rows": rec["rows"], "pulled": False, "age_s": rec["age_s"]}
        limit = int(s["auto_pull_max_rows"])
        with open_connector(conn) as c:
            known = None
            try:
                known = c.count(schema, obj)
            except Exception:
                known = None
            if known is not None and known > limit:
                raise EngineError(
                    f"{conn}.{schema + '.' if schema else ''}{obj} has {known:,} rows: too many to copy whole",
                    f'pull the part you need with a query the source runs, e.g. da pull {conn} "SELECT … WHERE …" '
                    f"--as <name>, then query cache.<name>")
            res = c.read_object(schema, obj, limit)
        if res.truncated:
            raise EngineError(
                f"{conn}.{schema + '.' if schema else ''}{obj} has more than {limit:,} rows: too many to copy whole",
                f'pull the part you need: da pull {conn} "<query with a filter or aggregation>" --as <name>')
        ttl = float(s["default_cache_ttl_hours"]) * 3600
        info = self.store_table(name, res.table, source=conn, kind="auto", src_schema=schema, src_object=obj,
                                query=None, ttl_s=ttl)
        with self._lock:
            self._source_view(self.con.cursor(), conn, schema, obj, name)
        return {"table": name, "rows": info["rows"], "pulled": True, "age_s": 0.0}

    # ------------------------------------------------------------------ running SQL
    def run(self, sql: str, timeout_s: float | None = None) -> tuple[pa.Table | None, list[str]]:
        """Execute agent SQL. Returns (result table or None for statements without a result, notes)."""
        self.refresh_files()
        notes: list[str] = []
        # the agent sees the workspace as /workspace (and writes relative names such as 'outputs/x.csv'); on the
        # host it lives elsewhere. Only the prefix is rewritten: the lock still decides what may be opened.
        sql = _SANDBOX_PATH.sub(lambda m: m.group(1) + self.ws.as_posix() + "/", sql)
        sql = _RELATIVE_PATH.sub(lambda m: "'" + self.ws.as_posix() + "/" + m.group(1) + "'", sql)
        for conn, schema, obj in self.remote_refs(sql):
            try:
                info = self.ensure_remote(conn, schema, obj)
            except (ConnectorError, PermissionError) as e:
                raise EngineError(f"cannot read {conn}.{schema + '.' if schema else ''}{obj}: {e}") from None
            except EngineError:
                raise
            except Exception as e:
                raise EngineError(f"cannot read {conn}.{schema + '.' if schema else ''}{obj}: {clean_error(e)}",
                                  f"check the name with: da schema {conn}") from None
            label = f"{conn}.{schema + '.' if schema else ''}{obj}"
            notes.append(f"{label}: copied {info['rows']:,} rows into the cache" if info["pulled"] else cache_note(label, conn, info))
        timeout_s = float(timeout_s or config.settings()["query_timeout_s"])
        cur = self.con.cursor()
        timer = threading.Timer(timeout_s, cur.interrupt)
        timer.start()
        try:
            rel = cur.sql(sql)                       # runs every statement; a relation for the last one if it returns rows
            if rel is None:
                return None, notes
            return rel.to_arrow_table(), notes
        except duckdb.InterruptException:
            raise EngineError(f"the query was stopped after {timeout_s:.0f} s",
                              "filter earlier, aggregate at the source with da pull, or query fewer columns") from None
        except duckdb.Error as e:
            raise EngineError(_first_line(e), self._hint(str(e))) from None
        finally:
            timer.cancel()
            cur.close()

    def _hint(self, message: str) -> str | None:
        m = message.lower()
        if "does not exist" in m and ("table" in m or "catalog" in m or "schema" in m):
            return ("see what exists with: da tables. Source tables are <connection>.<schema>.<table> (da schema "
                    "<connection>), files are files.<name>, pulled data is cache.<name>")
        if "permission error" in m or "file system operations are disabled" in m:
            return ("SQL can only read and write files inside the workspace: '/workspace/outputs/x.csv' "
                    "or 'outputs/x.csv'")
        if "referenced column" in m or "binder error" in m:
            return "check the column names with: da describe <table>"
        if "conversion error" in m or "could not convert" in m:
            return "a value does not fit the type; use TRY_CAST(col AS type) or clean the column first"
        return None

    def describe(self, table: str) -> list[dict]:
        for conn, schema, obj in self.remote_refs(f"SELECT * FROM {table}"):
            self.ensure_remote(conn, schema, obj)
        self.refresh_files()
        cur = self.con.cursor()
        try:
            rows = cur.execute(f"DESCRIBE SELECT * FROM {table}").fetchall()
        except duckdb.Error as e:
            raise EngineError(_first_line(e), self._hint(str(e))) from None
        return [{"name": r[0], "type": r[1]} for r in rows]

    def scratch_tables(self) -> list[dict]:
        cur = self.con.cursor()
        rows = cur.execute(
            "SELECT schema_name, table_name, estimated_size FROM duckdb_tables() WHERE database_name = 'memory' "
            "UNION ALL SELECT schema_name, view_name, NULL FROM duckdb_views() WHERE database_name = 'memory' "
            "AND NOT internal AND schema_name NOT IN ('cache', 'files')").fetchall()
        return [{"table": f"{r[0]}.{r[1]}" if r[0] != "main" else r[1], "rows": r[2]} for r in rows]

    # ------------------------------------------------------------------ results to files
    def write_result(self, table: pa.Table, rel_path: str | None = None) -> str:
        """Save a result inside the workspace; the format follows the extension (parquet, csv, json, xlsx)."""
        import pyarrow.parquet as pq
        if rel_path is None:
            digest = hashlib.sha1(f"{time.time_ns()}".encode()).hexdigest()[:10]
            path = self.cache_dir / "results" / f"r_{digest}.parquet"
            self._prune_results()
        else:
            path = config.in_workspace(rel_path, base=self.ws)
            path.parent.mkdir(parents=True, exist_ok=True)
        ext = path.suffix.lower()
        if ext in (".parquet", ".pq", ""):
            if ext == "":
                path = path.with_suffix(".parquet")
            pq.write_table(table, path)
        elif ext == ".csv":
            # pandas, not pyarrow: pyarrow's CSV writer puts every string in quotes; this quotes only when needed
            _csv_safe(table).to_pandas().to_csv(path, index=False, lineterminator="\n")
        elif ext in (".json", ".jsonl"):
            rows = [{k: jsonable(v) for k, v in r.items()} for r in table.to_pylist()]
            if ext == ".jsonl":
                path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
            else:
                path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        elif ext == ".xlsx":
            if table.num_rows > 1_000_000:
                raise EngineError("too many rows for an Excel sheet (limit 1,048,576)", "export to .parquet or .csv")
            table.to_pandas().to_excel(path, index=False)
        else:
            raise EngineError(f"unsupported export format '{ext}'", "use .parquet, .csv, .json, .jsonl or .xlsx")
        return config.rel(path, self.ws)

    def _prune_results(self, keep: int = 60) -> None:
        folder = self.cache_dir / "results"
        files = sorted(folder.glob("r_*.parquet"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[keep:]:
            try:
                p.unlink()
            except OSError:
                pass


def _csv_safe(table: pa.Table) -> pa.Table:
    """pyarrow's CSV writer cannot write decimals or nested values; convert those columns to text-friendly types."""
    cols = []
    for col in table.columns:
        t = col.type
        if pa.types.is_decimal(t):
            col = col.cast(pa.float64())
        elif pa.types.is_nested(t) or pa.types.is_binary(t) or pa.types.is_large_binary(t):
            col = pa.array([None if v is None else json.dumps(jsonable(v)) for v in col.to_pylist()], type=pa.string())
        cols.append(col)
    return pa.Table.from_arrays(cols, names=table.column_names)


def _first_line(e: Exception) -> str:
    lines = [ln for ln in str(e).splitlines() if ln.strip()]
    msg = lines[0] if lines else type(e).__name__
    extra = next((ln.strip() for ln in lines[1:] if ln.strip().lower().startswith(("did you mean", "candidate"))), "")
    return (msg + (" " + extra if extra else ""))[:600]


STALE_CHECK_S = 3600           # a cached copy older than this: ask whether its source still answers
_alive: dict[str, tuple[float, bool | None]] = {}


def source_alive(conn: str, wait_s: float = 4.0, every_s: float = 45.0) -> bool | None:
    """Does a connection answer right now? True, False, or None when that could not be told within `wait_s`.
    Asked at most once per `every_s` per connection: short, because a source can go down between two questions of
    the same chat (in UC-10 a five-minute memory still said "up" after the database had been stopped)."""
    now = time.time()
    seen = _alive.get(conn)
    if seen and now - seen[0] < every_s:
        return seen[1]
    box: dict = {}

    def probe() -> None:
        try:
            with open_connector(conn) as c:
                r = c.test()
            box["alive"] = bool(r.get("ok", True)) if isinstance(r, dict) else True
        except Exception:
            box["alive"] = False

    t = threading.Thread(target=probe, daemon=True, name=f"alive-{conn}")
    t.start()
    t.join(wait_s)
    _alive[conn] = (now, box.get("alive"))
    return box.get("alive")


def cache_note(label: str, conn: str, info: dict) -> str:
    """What a result says when it came from a cached copy of a source table. An old copy of a source that no longer
    answers must not pass for fresh data: in UC-10 the analyst reported default rates from a copy 9.5 hours old while
    the database was down, and did not know it."""
    base = f"{label}: from the cache ({_age(info['age_s'])} old"
    if info["age_s"] >= STALE_CHECK_S and source_alive(conn) is False:
        return (base + f"). The source `{conn}` is NOT reachable right now, so this copy cannot be refreshed: tell the user "
                       "the source is down and that these figures are from this copy")
    return base + f"; da refresh {info['table']} to re-read)"


def _age(seconds: float) -> str:
    if seconds < 90:
        return f"{int(seconds)} s"
    if seconds < 5400:
        return f"{int(seconds / 60)} min"
    if seconds < 172800:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} days"


def preview(table: pa.Table, rows: int) -> dict:
    head = table.slice(0, rows)
    data = [[jsonable(v) for v in r] for r in zip(*[c.to_pylist() for c in head.columns])] if head.num_columns else []
    return {"columns": table.column_names, "types": [str(f.type) for f in table.schema], "rows": data,
            "total_rows": table.num_rows, "shown": len(data)}


_engines: dict[str, Engine] = {}
_engine_lock = threading.Lock()


def engine() -> Engine:
    """The engine of the current workspace (config.WORKSPACE). One per workspace, a few kept open."""
    ws = Path(config.WORKSPACE).resolve()
    key = str(ws)
    with _engine_lock:
        e = _engines.get(key)
        if e is None:
            e = _engines[key] = Engine(ws)
            for old in sorted(_engines, key=lambda k: _engines[k].last_used)[:-MAX_OPEN]:
                if old != key:
                    _engines.pop(old).close()
        e.last_used = time.time()
        return e


def close_engine(workspace: Path) -> None:
    """Let go of a workspace's cache file (before the workspace is deleted)."""
    with _engine_lock:
        e = _engines.pop(str(Path(workspace).resolve()), None)
    if e is not None:
        e.close()
