"""A connector plugin in one file: a DuckDB database file as a data source.

Install it by copying this folder into the plugins directory (`tharavu plugins dir` prints where that is), then
enable it in the Studio under Settings → Extensions. "DuckDB database file" then appears among the source types.

It is also the worked example of the Connector SDK (docs/plugins.md): every method a connector has, the read-only
guard, the row limit, and errors that say what to do.
"""
from pathlib import Path

import duckdb

from tharavu_labs.sdk import Connector, ConnectorError, Field, Result, fetch_cursor, quote_ident


class DuckDBFile(Connector):
    type, label, category, icon = "duckdb_file", "DuckDB database file", "Database", "database"
    dialect = "duckdb"                      # the guard parses queries in this dialect and refuses anything that writes
    query_language = "SQL"
    query_help = "DuckDB SQL. Tables are schema.table (schema `main` may be left out); LIMIT n."
    fields = [Field("path", "Database file (.duckdb)", "path", required=True, help="A DuckDB database file on this computer")]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._con = None

    def _open(self):
        if self._con is None:
            path = Path(str(self.p("path"))).expanduser()
            if not path.is_file():
                raise ConnectorError("the configured database file does not exist")
            try:
                self._con = duckdb.connect(str(path), read_only=True)      # the file cannot be changed through this handle
            except duckdb.Error as e:
                raise ConnectorError(f"the file could not be opened as a DuckDB database: {str(e).splitlines()[0]}") from None
        return self._con

    def test(self) -> str:
        n = self._open().execute("SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN ('information_schema', 'pg_catalog')").fetchone()[0]
        return f"DuckDB {duckdb.__version__}, {n} table(s) and view(s)"

    def objects(self) -> list[dict]:
        rows = self._open().execute(
            "SELECT t.table_schema, t.table_name, t.table_type, d.estimated_size FROM information_schema.tables t "
            "LEFT JOIN duckdb_tables() d ON d.schema_name = t.table_schema AND d.table_name = t.table_name "
            "WHERE t.table_schema NOT IN ('information_schema', 'pg_catalog') ORDER BY 1, 2").fetchall()
        return [{"schema": s if s != "main" else None, "name": n, "kind": "view" if "VIEW" in k else "table", "rows": r} for s, n, k, r in rows]

    def columns(self, schema, name) -> list[dict]:
        rows = self._open().execute("SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_schema = ? "
                                    "AND table_name = ? ORDER BY ordinal_position", [schema or "main", name]).fetchall()
        if not rows:
            raise ConnectorError(f"there is no table '{name}' in this database; `da schema {self.name}` lists them")
        return [{"name": c, "type": t, "nullable": n == "YES"} for c, t, n in rows]

    def _ref(self, schema, name) -> str:
        return f"{quote_ident(schema or 'main')}.{quote_ident(name)}"

    def count(self, schema, name) -> int | None:
        try:
            return int(self._open().execute(f"SELECT count(*) FROM {self._ref(schema, name)}").fetchone()[0])
        except duckdb.Error:
            return None

    def read_object(self, schema, name, max_rows: int) -> Result:
        self.columns(schema, name)                                   # a clear error for a table that is not there
        return fetch_cursor(self._open().execute(f"SELECT * FROM {self._ref(schema, name)} LIMIT {int(max_rows) + 1}"), max_rows)

    def query(self, query: str, max_rows: int) -> Result:
        self.guard(query)                                            # read-only, and nothing that reveals who is connected
        try:
            return fetch_cursor(self._open().execute(query), max_rows)
        except duckdb.Error as e:
            raise ConnectorError(str(e).splitlines()[0][:400]) from None

    def close(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None


def register(api):
    api.connector(DuckDBFile)
