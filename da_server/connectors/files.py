"""File sources: delimited text, JSON, Parquet and Excel.

`scan_folder` and `read_file` are shared by the `files` connector (a file or folder somewhere on the host, chosen by
the user) and by the engine (the workspace's own `data/` folder, exposed as the `files` schema).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pyarrow as pa

from .base import Connector, ConnectorError, Field, Result

TEXT_EXT = {".csv": "csv", ".tsv": "csv", ".txt": "csv", ".psv": "csv"}
JSON_EXT = {".json": "json", ".jsonl": "json", ".ndjson": "json"}
PARQUET_EXT = {".parquet": "parquet", ".pq": "parquet"}
EXCEL_EXT = {".xlsx": "excel", ".xlsm": "excel"}
DOC_EXT = {".pdf", ".docx", ".md", ".rtf", ".pptx", ".html", ".htm", ".xml", ".log", ".xls"}
ALL_TABULAR = {**TEXT_EXT, **JSON_EXT, **PARQUET_EXT, **EXCEL_EXT}


@dataclass
class FileObject:
    name: str                 # SQL-friendly object name
    path: Path
    kind: str                 # csv | json | parquet | excel
    sheet: str | None = None
    cell_range: str | None = None   # Excel: the detected data range, header row first

    def scan_sql(self) -> str:
        """A DuckDB table expression that reads this object."""
        p = self.path.as_posix().replace("'", "''")
        if self.kind == "csv":
            return f"read_csv_auto('{p}', sample_size=50000, ignore_errors=false)"
        if self.kind == "json":
            return f"read_json_auto('{p}', maximum_object_size=268435456)"
        if self.kind == "parquet":
            return f"read_parquet('{p}')"
        sheet = (self.sheet or "").replace("'", "''")
        rng = f", range='{self.cell_range}'" if self.cell_range else ""
        return f"read_xlsx('{p}', sheet='{sheet}', header=true{rng})"


def sql_name(text: str) -> str:
    n = re.sub(r"[^0-9a-zA-Z]+", "_", text).strip("_").lower()
    if not n:
        n = "file"
    if n[0].isdigit():
        n = "f_" + n
    return n[:60]


def excel_sheets(path: Path) -> list[tuple[str, str | None]]:
    """[(sheet name, data range)] for a workbook. Workbooks made for people often have a title and blank rows
    above the header, so the header row is detected: the first row, among the first 30, in which at least half of
    the used columns hold text and the row below is not empty."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    out = []
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            if ws.sheet_state != "visible":
                continue
            rows = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                rows.append(row)
                if i >= 30:
                    break
            if not rows or not any(any(c is not None for c in r) for r in rows):
                continue
            width = max((max((j + 1 for j, c in enumerate(r) if c is not None), default=0) for r in rows), default=0)
            header = None
            for i, r in enumerate(rows[:-1]):
                cells = [c for c in r[:width] if c is not None]
                texts = [c for c in cells if isinstance(c, str) and c.strip()]
                below = [c for c in rows[i + 1][:width] if c is not None]
                if len(texts) >= max(2, width // 2) and len(texts) == len(cells) and below:
                    header = i
                    break
            if header is None:
                header = next(i for i, r in enumerate(rows) if any(c is not None for c in r))
            first = next(j for j, c in enumerate(rows[header]) if c is not None)
            last_row = ws.max_row or (header + len(rows))
            rng = f"{get_column_letter(first + 1)}{header + 1}:{get_column_letter(width)}{last_row}"
            out.append((ws.title, rng))
    finally:
        wb.close()
    return out


def scan_folder(folder: Path, recursive: bool = True, paths: list[Path] | None = None) -> tuple[list[FileObject], list[Path]]:
    """Tabular objects under a file or folder, plus the documents found (PDF, Word, …) which are not tables.
    `paths`: the files to look at, when the caller has already chosen them (a user's folder, walked with limits)."""
    folder = Path(folder)
    if paths is None:
        paths = [folder] if folder.is_file() else sorted(
            p for p in (folder.rglob("*") if recursive else folder.glob("*")) if p.is_file())
    objects, docs, used = [], [], set()

    def unique(base: str) -> str:
        name, i = base, 2
        while name in used:
            name, i = f"{base}_{i}", i + 1
        used.add(name)
        return name

    for p in paths:
        if p.name.startswith(("~$", ".")):
            continue
        ext = p.suffix.lower()
        if ext in EXCEL_EXT:
            try:
                sheets = excel_sheets(p)
            except Exception:
                continue
            for sheet, rng in sheets:
                base = sql_name(p.stem) if len(sheets) == 1 else f"{sql_name(p.stem)}__{sql_name(sheet)}"
                objects.append(FileObject(unique(base), p, "excel", sheet, rng))
        elif ext in ALL_TABULAR:
            objects.append(FileObject(unique(sql_name(p.stem)), p, ALL_TABULAR[ext]))
        elif ext in DOC_EXT:
            docs.append(p)
    return objects, docs


def _reader() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    try:
        con.execute("LOAD excel")
    except duckdb.Error:
        con.execute("INSTALL excel")
        con.execute("LOAD excel")
    return con


def read_file(obj: FileObject, max_rows: int) -> Result:
    con = _reader()
    try:
        table = con.sql(f"SELECT * FROM {obj.scan_sql()} LIMIT {int(max_rows) + 1}").to_arrow_table()
    except duckdb.Error as e:
        raise ConnectorError(f"cannot read {obj.path.name}: {str(e).splitlines()[0]}") from None
    finally:
        con.close()
    return Result(table.slice(0, max_rows), table.num_rows > max_rows)


def describe_file(obj: FileObject) -> list[dict]:
    con = _reader()
    try:
        rows = con.execute(f"DESCRIBE SELECT * FROM {obj.scan_sql()}").fetchall()
    except duckdb.Error as e:
        raise ConnectorError(f"cannot read {obj.path.name}: {str(e).splitlines()[0]}") from None
    finally:
        con.close()
    return [{"name": r[0], "type": r[1]} for r in rows]


class Files(Connector):
    type, label, icon, category = "files", "Files or folder", "folder", "File"
    query_language = "name"
    query_help = ("Files are tables: read them with `da sql \"SELECT … FROM <connection>.<file_name>\"`. Excel "
                  "sheets are `<workbook>__<sheet>`.")
    fields = [
        Field("path", "File or folder", "path", required=True,
              help="A folder (all CSV, TSV, JSON, Parquet and Excel files in it) or a single file"),
        Field("recursive", "Include sub-folders", "bool", default=True),
    ]

    def _root(self) -> Path:
        p = Path(str(self.p("path"))).expanduser()
        if not p.exists():
            raise ConnectorError("the configured file or folder does not exist")
        return p

    def _objects(self) -> list[FileObject]:
        return scan_folder(self._root(), bool(self.p("recursive")))[0]

    def _find(self, name: str) -> FileObject:
        for o in self._objects():
            if o.name == name.lower():
                return o
        raise ConnectorError(f"no file named '{name}' in this connection; `da schema {self.name}` lists them")

    def test(self) -> str:
        objs, docs = scan_folder(self._root(), bool(self.p("recursive")))
        return f"{len(objs)} tabular object(s), {len(docs)} document(s)"

    def objects(self):
        return [{"schema": None, "name": o.name, "kind": o.kind if not o.sheet else f"excel sheet '{o.sheet}'",
                 "rows": None} for o in self._objects()]

    def columns(self, schema, name):
        return describe_file(self._find(name))

    def read_object(self, schema, name, max_rows):
        return read_file(self._find(name), max_rows)

    def query(self, query: str, max_rows: int) -> Result:
        return self.read_object(None, query.strip().strip('"'), max_rows)


def empty_table() -> pa.Table:
    return pa.table({})
