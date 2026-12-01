"""Relational connectors: MySQL, PostgreSQL, SQL Server, Oracle, SQLite files."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .base import Connector, ConnectorError, Field, Result, fetch_cursor, quote_ident, rows_to_arrow, driver

TIMEOUT_FIELD = Field("timeout_s", "Query timeout (seconds)", "number", default=300)


class SqlConnector(Connector):
    quote = '"'
    default_schema: str | None = None

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._conn = None

    # -- to implement
    def _connect(self):
        raise NotImplementedError

    def _version(self, cur) -> str:
        raise NotImplementedError

    def _start_read_only(self, cur) -> None:
        """Open a read-only transaction when the database has one."""

    # -- shared
    def conn(self):
        if self._conn is None:
            self._conn = self._connect()
        return self._conn

    def cursor(self):
        cur = self.conn().cursor()
        if self.mode == "read":
            try:
                self._start_read_only(cur)
            except Exception:
                pass
        return cur

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def test(self) -> str:
        cur = self.conn().cursor()
        return str(self._version(cur)).strip().splitlines()[0][:160]

    def qualified(self, schema: str | None, name: str) -> str:
        schema = schema or self.default_schema
        parts = [quote_ident(schema, self.quote)] if schema else []
        return ".".join(parts + [quote_ident(name, self.quote)])

    def query(self, query: str, max_rows: int) -> Result:
        self.guard(query)
        cur = self.cursor()
        cur.execute(query.strip().rstrip(";"))
        if cur.description is None:
            n = getattr(cur, "rowcount", -1)
            if self.mode == "write":
                self.conn().commit()
            return Result(rows_to_arrow(["rows_affected"], [[n]]))
        return fetch_cursor(cur, max_rows)

    def read_object(self, schema: str | None, name: str, max_rows: int) -> Result:
        cur = self.cursor()
        cur.execute(f"SELECT * FROM {self.qualified(schema, name)}")
        return fetch_cursor(cur, max_rows)

    def count(self, schema: str | None, name: str) -> int | None:
        cur = self.cursor()
        cur.execute(f"SELECT COUNT(*) FROM {self.qualified(schema, name)}")
        return int(cur.fetchone()[0])

    def _rows(self, sql: str, params: tuple = ()) -> list:
        cur = self.conn().cursor()
        cur.execute(sql, params) if params else cur.execute(sql)
        return cur.fetchall()


# ------------------------------------------------------------------------------------------ MySQL / MariaDB
class MySQL(SqlConnector):
    type, label, icon, dialect, quote = "mysql", "MySQL / MariaDB", "mysql", "mysql", "`"
    rows_are_estimates = True         # information_schema.tables.table_rows is a guess for InnoDB
    query_help = "MySQL SQL. Tables are `table` or `database.table`."
    fields = [
        Field("host", "Host", required=True, default="localhost"),
        Field("port", "Port", "number", required=True, default=3306),
        Field("database", "Database", required=True),
        Field("user", "User", required=True),
        Field("password", "Password", "password", secret=True),
        Field("ssl", "Require TLS", "bool", default=False),
        TIMEOUT_FIELD,
    ]

    @property
    def default_schema(self):
        return self.p("database")

    def _connect(self):
        pymysql = driver("pymysql", "MySQL")
        from pymysql.cursors import SSCursor
        return pymysql.connect(host=self.p("host"), port=int(self.p("port")), user=self.p("user"),
                               password=self.s("password") or "", database=self.p("database"), charset="utf8mb4",
                               connect_timeout=10, read_timeout=int(self.p("timeout_s")), cursorclass=SSCursor,
                               ssl={"ssl": {}} if self.p("ssl") else None)

    def _version(self, cur):
        cur.execute("SELECT VERSION()")
        return "MySQL " + str(cur.fetchone()[0])

    def _start_read_only(self, cur):
        cur.execute("START TRANSACTION READ ONLY")

    def objects(self):
        rows = self._rows(
            "SELECT table_schema, table_name, table_type, table_rows FROM information_schema.tables "
            "WHERE table_schema NOT IN ('mysql','information_schema','performance_schema','sys') "
            "ORDER BY table_schema, table_name")
        return [{"schema": r[0], "name": r[1], "kind": "view" if "VIEW" in str(r[2]).upper() else "table",
                 "rows": int(r[3]) if r[3] is not None else None} for r in rows]

    def columns(self, schema, name):
        rows = self._rows(
            "SELECT column_name, column_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (schema or self.default_schema, name))
        return [{"name": r[0], "type": r[1], "nullable": r[2] == "YES"} for r in rows]


# ------------------------------------------------------------------------------------------ PostgreSQL
class Postgres(SqlConnector):
    type, label, icon, dialect = "postgres", "PostgreSQL", "postgres", "postgres"
    rows_are_estimates = True         # pg_class.reltuples dates from the last ANALYZE
    query_help = "PostgreSQL SQL. Tables are `schema.table`; the default schema is `public` unless configured."
    fields = [
        Field("host", "Host", required=True, default="localhost"),
        Field("port", "Port", "number", required=True, default=5432),
        Field("database", "Database", required=True),
        Field("user", "User", required=True),
        Field("password", "Password", "password", secret=True),
        Field("schema", "Default schema", default="public"),
        Field("sslmode", "SSL mode", "select", options=["prefer", "require", "verify-full", "disable"], default="prefer"),
        TIMEOUT_FIELD,
    ]

    @property
    def default_schema(self):
        return self.p("schema")

    def _connect(self):
        psycopg = driver("psycopg", "PostgreSQL")
        opts = f"-c statement_timeout={int(self.p('timeout_s')) * 1000}"
        if self.mode == "read":
            opts += " -c default_transaction_read_only=on"
        return psycopg.connect(host=self.p("host"), port=int(self.p("port")), dbname=self.p("database"),
                               user=self.p("user"), password=self.s("password") or "", sslmode=self.p("sslmode"),
                               connect_timeout=10, options=opts, application_name="Tharavu Labs")

    def _version(self, cur):
        cur.execute("SHOW server_version")
        return "PostgreSQL " + str(cur.fetchone()[0])

    def objects(self):
        rows = self._rows(
            "SELECT n.nspname, c.relname, c.relkind, CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r','v','m','p','f') AND n.nspname NOT IN ('pg_catalog','information_schema') "
            "AND n.nspname NOT LIKE 'pg_toast%' AND has_table_privilege(c.oid, 'SELECT') ORDER BY 1, 2")
        kind = {"r": "table", "p": "table", "v": "view", "m": "view", "f": "table"}
        return [{"schema": r[0], "name": r[1], "kind": kind.get(r[2], "table"),
                 "rows": int(r[3]) if r[3] is not None and r[2] in ("r", "p", "m") else None} for r in rows]

    def columns(self, schema, name):
        rows = self._rows(
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod), NOT a.attnotnull "
            "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum",
            (schema or self.default_schema, name))
        return [{"name": r[0], "type": r[1], "nullable": bool(r[2])} for r in rows]


# ------------------------------------------------------------------------------------------ SQL Server
class SqlServer(SqlConnector):
    type, label, icon, dialect, quote = "sqlserver", "SQL Server", "sqlserver", "tsql", "["
    default_schema = "dbo"
    query_help = "T-SQL (use TOP, not LIMIT). Tables are `schema.table`; the default schema is `dbo`."
    fields = [
        Field("host", "Host", required=True, default="localhost"),
        Field("port", "Port", "number", required=True, default=1433),
        Field("database", "Database", required=True),
        Field("user", "User (SQL login)", required=True),
        Field("password", "Password", "password", secret=True),
        TIMEOUT_FIELD,
    ]

    def _connect(self):
        pymssql = driver("pymssql", "SQL Server", "mssql")
        return pymssql.connect(server=self.p("host"), port=str(self.p("port")), user=self.p("user"),
                               password=self.s("password") or "", database=self.p("database"), login_timeout=10,
                               timeout=int(self.p("timeout_s")), appname="Tharavu Labs", charset="UTF-8")

    def _version(self, cur):
        cur.execute("SELECT @@VERSION")
        return str(cur.fetchone()[0])

    def objects(self):
        rows = self._rows(
            "SELECT s.name, o.name, o.type, (SELECT SUM(p.rows) FROM sys.partitions p "
            "WHERE p.object_id = o.object_id AND p.index_id IN (0, 1)) "
            "FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id "
            "WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0 ORDER BY s.name, o.name")
        return [{"schema": r[0], "name": r[1], "kind": "table" if str(r[2]).strip() == "U" else "view",
                 "rows": int(r[3]) if r[3] is not None else None} for r in rows]

    def columns(self, schema, name):
        rows = self._rows(
            "SELECT c.name, t.name + CASE WHEN t.name IN ('varchar','nvarchar','char','nchar') THEN "
            "'(' + CASE WHEN c.max_length = -1 THEN 'max' ELSE CAST(CASE WHEN t.name LIKE 'n%' THEN c.max_length / 2 "
            "ELSE c.max_length END AS varchar(10)) END + ')' WHEN t.name IN ('decimal','numeric') THEN "
            "'(' + CAST(c.precision AS varchar(10)) + ',' + CAST(c.scale AS varchar(10)) + ')' ELSE '' END, c.is_nullable "
            "FROM sys.columns c JOIN sys.types t ON t.user_type_id = c.user_type_id "
            "JOIN sys.objects o ON o.object_id = c.object_id JOIN sys.schemas s ON s.schema_id = o.schema_id "
            "WHERE s.name = %s AND o.name = %s ORDER BY c.column_id", (schema or self.default_schema, name))
        return [{"name": r[0], "type": r[1], "nullable": bool(r[2])} for r in rows]


# ------------------------------------------------------------------------------------------ Oracle
class Oracle(SqlConnector):
    type, label, icon, dialect = "oracle", "Oracle Database", "oracle", "oracle"
    rows_are_estimates = True         # all_tables.num_rows dates from the last statistics run
    query_help = ("Oracle SQL (use FETCH FIRST n ROWS ONLY, not LIMIT; no trailing semicolon). Tables are "
                  "`SCHEMA.TABLE`; unquoted names are upper case.")
    fields = [
        Field("host", "Host", required=True, default="localhost"),
        Field("port", "Port", "number", required=True, default=1521),
        Field("service_name", "Service name", required=True, help="For example FREEPDB1 or ORCLPDB1"),
        Field("user", "User", required=True),
        Field("password", "Password", "password", secret=True),
        Field("schema", "Default schema", help="Defaults to the user's own schema"),
        TIMEOUT_FIELD,
    ]

    @property
    def default_schema(self):
        return str(self.p("schema") or self.p("user") or "").upper() or None

    def _connect(self):
        oracledb = driver("oracledb", "Oracle")
        oracledb.defaults.fetch_lobs = False
        conn = oracledb.connect(user=self.p("user"), password=self.s("password") or "",
                                dsn=f"{self.p('host')}:{int(self.p('port'))}/{self.p('service_name')}",
                                tcp_connect_timeout=10)
        conn.call_timeout = int(self.p("timeout_s")) * 1000
        return conn

    def _version(self, cur):
        return "Oracle Database " + str(self.conn().version)

    def _start_read_only(self, cur):
        cur.execute("SET TRANSACTION READ ONLY")

    def objects(self):
        rows = self._rows(
            "SELECT owner, table_name, 'table', num_rows FROM all_tables "
            "WHERE owner IN (SELECT username FROM all_users WHERE oracle_maintained = 'N') "
            "UNION ALL SELECT owner, view_name, 'view', NULL FROM all_views "
            "WHERE owner IN (SELECT username FROM all_users WHERE oracle_maintained = 'N') ORDER BY 1, 2")
        return [{"schema": r[0], "name": r[1], "kind": r[2], "rows": int(r[3]) if r[3] is not None else None}
                for r in rows]

    def resolve_case(self, schema: str | None, name: str) -> tuple[str | None, str]:
        """Oracle folds unquoted names to upper case. Accept `fin.fee_targets` for FIN.FEE_TARGETS while still
        honouring a name that really is stored in mixed case."""
        owner = schema or self.default_schema
        cur = self.conn().cursor()
        for o, t in ((owner, name), ((owner or "").upper(), name.upper())):
            cur.execute("SELECT COUNT(*) FROM all_objects WHERE owner = :o AND object_name = :t "
                        "AND object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW')", {"o": o, "t": t})
            if cur.fetchone()[0]:
                return o, t
        return (owner or "").upper() or None, name.upper()

    def columns(self, schema, name):
        owner, table = self.resolve_case(schema, name)
        cur = self.conn().cursor()
        cur.execute(
            "SELECT column_name, data_type || CASE WHEN data_type = 'NUMBER' AND data_precision IS NOT NULL THEN "
            "'(' || data_precision || ',' || NVL(data_scale, 0) || ')' WHEN data_type LIKE '%CHAR%' THEN "
            "'(' || char_length || ')' ELSE '' END, nullable FROM all_tab_columns "
            "WHERE owner = :o AND table_name = :t ORDER BY column_id", {"o": owner, "t": table})
        return [{"name": r[0], "type": r[1], "nullable": r[2] == "Y"} for r in cur.fetchall()]

    def read_object(self, schema, name, max_rows):
        return super().read_object(*self.resolve_case(schema, name), max_rows)

    def count(self, schema, name):
        return super().count(*self.resolve_case(schema, name))


# ------------------------------------------------------------------------------------------ SQLite file
class SQLiteFile(SqlConnector):
    type, label, icon, dialect, category = "sqlite", "SQLite file", "sqlite", "sqlite", "File"
    query_help = "SQLite SQL. Tables are referenced by name."
    fields = [Field("path", "Database file", "path", required=True, help="Full path to a .sqlite / .db file")]

    def _connect(self):
        path = Path(str(self.p("path"))).expanduser()
        if not path.is_file():
            raise ConnectorError("the SQLite file does not exist")
        uri = path.resolve().as_uri() + ("?mode=ro" if self.mode == "read" else "")
        return sqlite3.connect(uri, uri=True, timeout=15)

    def _version(self, cur):
        cur.execute("SELECT sqlite_version()")
        return "SQLite " + cur.fetchone()[0]

    def objects(self):
        rows = self._rows("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') "
                          "AND name NOT LIKE 'sqlite_%' ORDER BY name")
        return [{"schema": None, "name": r[0], "kind": r[1], "rows": None} for r in rows]

    def columns(self, schema, name):
        rows = self._rows(f"PRAGMA table_info({quote_ident(name)})")
        return [{"name": r[1], "type": r[2] or "", "nullable": not r[3]} for r in rows]
