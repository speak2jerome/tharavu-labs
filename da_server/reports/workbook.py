"""Excel workbooks that calculate: data, the formulas over it, named inputs, charts — not a dump of numbers.

A spreadsheet handed to someone is a model they will change: a growth rate, a fee, a filter. So what is derived
has to be a *formula*, inputs have to be findable, and totals have to follow the rows. The analyst describes the
workbook as a JSON spec and this module writes it:

* **tables** from a data file, a table of the analytics engine, a query or rows given in the spec; with columns
  calculated by formula, a totals row, number formats, conditional formats, a filter and a frozen header;
* **cells**: labels, inputs (named, so formulas read `=total_fees*(1+growth)`), formulas, validation, comments;
* **grids**: a header and rows of formulas for a summary block, with `{r}` for "this row";
* **charts** drawn from table columns or ranges, native and editable.

Formulas may refer to tables the way Excel shows them — `Fees[fee_income]`, `[@fee_income]/[@target]`,
`Fees[[#Totals],[fee_income]]` — and are written to the file as plain ranges (`Data!$B$2:$B$5`). That form is read
identically by Excel, LibreOffice and the checker here, and it keeps working when the file is opened elsewhere.

After building, the workbook is calculated (Excel or LibreOffice when installed; a Python evaluator otherwise),
the values are stored in the file, and every formula that ends in an error is reported with its cell.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from pathlib import Path

from . import deck_themes as themes
from .deck import inside, load_rows, num, pretty

CHARTS = ("column", "bar", "line", "area", "pie", "scatter", "stacked_column", "stacked_bar")
STYLES = ("title", "heading", "label", "input", "total", "note", "good", "bad", "warn", "muted", "bold")
TOTALS = {"sum": "SUM", "average": "AVERAGE", "avg": "AVERAGE", "count": "COUNTA", "min": "MIN", "max": "MAX"}
RULES = ("<", "<=", ">", ">=", "=", "<>", "between", "databar", "colorscale", "top", "bottom")
ERRORS = ("#REF!", "#NAME?", "#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#NULL!", "#SPILL!", "#CALC!")
SHEET_KEYS = {"name", "cells", "tables", "grids", "charts", "widths", "freeze", "gridlines", "tab", "zoom", "hidden", "notes"}
CELL_KEYS = {"at", "value", "formula", "format", "name", "style", "validation", "comment", "merge", "align", "wrap"}
TABLE_KEYS = {"at", "name", "source", "sql", "columns", "rows", "formats", "add", "totals", "conditional", "freeze", "filter", "limit", "labels", "style"}
GRID_KEYS = {"at", "header", "rows", "formats", "total", "name", "style"}
CHART_KEYS = {"at", "type", "title", "categories", "series", "width", "height", "x_title", "y_title", "number_format", "legend"}
TOP_KEYS = {"title", "author", "theme", "sheets", "notes"}
_ADDR = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]{1,7})$")
_RANGE = re.compile(r"^(?:(?:'([^']+)'|([A-Za-z0-9_.]+))!)?\$?([A-Za-z]{1,3})\$?([0-9]{1,7})(?::\$?([A-Za-z]{1,3})\$?([0-9]{1,7}))?$")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,60}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUMERIC = re.compile(r"^\s*[(\-+]?\s*[\d,]+(\.\d+)?\s*\)?\s*$")


class WorkbookSpecError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _sheet_name_ok(name) -> bool:
    return isinstance(name, str) and 0 < len(name) <= 31 and not re.search(r"[\[\]:*?/\\]", name) and not name.startswith("'")


def qsheet(name: str) -> str:
    return "'" + name.replace("'", "''") + "'" if re.search(r"[^A-Za-z0-9_.]", name) or name[0].isdigit() else name


# ====================================================================== validation (shape; the build finds the rest)
def validate_spec(spec) -> list[str]:
    errs: list[str] = []
    if not isinstance(spec, dict):
        return ['the spec must be a JSON object: {"title": "…", "sheets": [ … ]}']
    extra = set(spec) - TOP_KEYS
    if extra:
        errs.append(f"unknown top-level key(s) {sorted(extra)}; allowed: {', '.join(sorted(TOP_KEYS))}")
    if "theme" in spec and themes.problems(spec["theme"]):
        errs += themes.problems(spec["theme"])
    sheets = spec.get("sheets")
    if not isinstance(sheets, list) or not sheets:
        return errs + ['"sheets" must be a non-empty list of {"name": "…", …}']
    names, table_names, cell_names = set(), set(), set()
    for i, sh in enumerate(sheets):
        where = f"sheets[{i}]"
        if not isinstance(sh, dict) or not _sheet_name_ok(sh.get("name")):
            errs.append(f'{where}: "name" is required: up to 31 characters, none of [ ] : * ? / \\')
            continue
        where = f'sheet "{sh["name"]}"'
        if sh["name"].lower() in names:
            errs.append(f"{where}: there are two sheets of this name")
        names.add(sh["name"].lower())
        extra = set(sh) - SHEET_KEYS
        if extra:
            errs.append(f"{where}: unknown key(s) {sorted(extra)}; allowed: {', '.join(sorted(SHEET_KEYS))}")
        if not any(sh.get(k) for k in ("cells", "tables", "grids", "charts")):
            errs.append(f'{where}: it has nothing in it; give it "cells", "tables", "grids" or "charts"')
        for j, c in enumerate(sh.get("cells") or []):
            w = f"{where}: cells[{j}]"
            if not isinstance(c, dict) or not _ADDR.match(str(c.get("at", ""))):
                errs.append(f'{w} needs "at": a cell such as "B3"')
                continue
            w = f"{where}: cell {c['at']}"
            extra = set(c) - CELL_KEYS
            if extra:
                errs.append(f"{w}: unknown key(s) {sorted(extra)}; allowed: {', '.join(sorted(CELL_KEYS))}")
            if "formula" in c and "value" in c:
                errs.append(f'{w}: give "value" or "formula", not both')
            if "formula" in c and not (isinstance(c["formula"], str) and c["formula"].lstrip().startswith("=")):
                errs.append(f'{w}: a formula starts with "=", e.g. "=SUM(Fees[fee_income])"')
            if "style" in c and c["style"] not in STYLES:
                errs.append(f'{w}: "style" must be one of: {", ".join(STYLES)}')
            if "name" in c:
                if not _NAME.match(str(c["name"])) or _ADDR.match(str(c["name"])):
                    errs.append(f'{w}: "name" must be a word such as growth_rate (letters, digits, _; not a cell address)')
                elif str(c["name"]).lower() in cell_names:
                    errs.append(f"{w}: the name '{c['name']}' is used twice")
                cell_names.add(str(c["name"]).lower())
            v = c.get("validation")
            if v is not None and not (isinstance(v, dict) and (isinstance(v.get("list"), list) or "min" in v or "max" in v)):
                errs.append(f'{w}: "validation" is {{"list": ["A", "B"]}} or {{"min": 0, "max": 1}}')
        for j, t in enumerate(sh.get("tables") or []):
            w = f"{where}: tables[{j}]"
            if not isinstance(t, dict):
                errs.append(f"{w} must be an object")
                continue
            if not _NAME.match(str(t.get("name", ""))) or "." in str(t.get("name", "")):
                errs.append(f'{w} needs "name": one word such as Fees (formulas refer to it: Fees[fee_income])')
            else:
                w = f"{where}: table {t['name']}"
                if t["name"].lower() in table_names:
                    errs.append(f"{w}: there are two tables of this name")
                table_names.add(t["name"].lower())
            extra = set(t) - TABLE_KEYS
            if extra:
                errs.append(f"{w}: unknown key(s) {sorted(extra)}; allowed: {', '.join(sorted(TABLE_KEYS))}")
            if "at" in t and not _ADDR.match(str(t["at"])):
                errs.append(f'{w}: "at" is the cell of its top-left corner, such as "A1"')
            given = [k for k in ("source", "sql", "rows") if t.get(k) not in (None, "")]
            if len(given) != 1:
                errs.append(f'{w}: give its data once: "source" (a file such as outputs/x.csv, or a table such as cache.fees), '
                            f'"sql" (a SELECT), or "columns" with "rows"')
            if t.get("rows") is not None and not (isinstance(t.get("columns"), list) and t["columns"] and isinstance(t["rows"], list)
                                                  and all(isinstance(r, list) and len(r) == len(t["columns"]) for r in t["rows"])):
                errs.append(f'{w}: with "rows", give "columns": […] and rows of as many cells')
            for k, a in enumerate(t.get("add") or []):
                if not isinstance(a, dict) or not a.get("name") or not str(a.get("formula", "")).lstrip().startswith("="):
                    errs.append(f'{w}: add[{k}] is a calculated column: {{"name": "Attainment", "formula": "=[@fee_income]/[@target]", "format": "0.0%"}}')
            for k, cf in enumerate(t.get("conditional") or []):
                if not isinstance(cf, dict) or not cf.get("column") or cf.get("rule") not in RULES:
                    errs.append(f'{w}: conditional[{k}] is {{"column": "…", "rule": one of {", ".join(RULES)}, "value": …, "style": "good|bad|warn"}}')
            for col, fn in (t.get("totals") or {}).items():
                if not (str(fn).lower() in TOTALS or str(fn).lstrip().startswith("=")):
                    errs.append(f'{w}: totals["{col}"] is one of {", ".join(sorted(set(TOTALS)))}, or a formula starting with "="')
        for j, g in enumerate(sh.get("grids") or []):
            w = f"{where}: grids[{j}]"
            if not isinstance(g, dict) or not _ADDR.match(str(g.get("at", ""))):
                errs.append(f'{w} needs "at": the cell of its top-left corner')
                continue
            extra = set(g) - GRID_KEYS
            if extra:
                errs.append(f"{w}: unknown key(s) {sorted(extra)}; allowed: {', '.join(sorted(GRID_KEYS))}")
            if not isinstance(g.get("rows"), list) or not g["rows"] or not all(isinstance(r, list) for r in g["rows"]):
                errs.append(f'{w}: "rows" is a list of rows, each a list of values or formulas')
            elif len({len(r) for r in g["rows"]} | ({len(g["header"])} if isinstance(g.get("header"), list) else set())) != 1:
                errs.append(f"{w}: the header and every row must have the same number of cells")
        for j, ch in enumerate(sh.get("charts") or []):
            w = f"{where}: charts[{j}]"
            if not isinstance(ch, dict) or ch.get("type") not in CHARTS:
                errs.append(f'{w} needs "type": one of {", ".join(CHARTS)}')
                continue
            extra = set(ch) - CHART_KEYS
            if extra:
                errs.append(f"{w}: unknown key(s) {sorted(extra)}; allowed: {', '.join(sorted(CHART_KEYS))}")
            if not _ADDR.match(str(ch.get("at", ""))):
                errs.append(f'{w}: "at" is the cell where its top-left corner goes')
            if not isinstance(ch.get("series"), list) or not ch["series"] or not all(isinstance(s, dict) and s.get("values") for s in ch["series"]):
                errs.append(f'{w}: "series" is a list of {{"name": "…", "values": "Fees[fee_income]"}} (a table column or a range)')
            if ch.get("type") != "scatter" and not ch.get("categories"):
                errs.append(f'{w}: "categories" is the labels: a table column such as "Fees[region]" or a range such as "A8:A12"')
    return errs


# ====================================================================== building
def _coerce(v):
    """A value from JSON or a data file as Excel should hold it: quoted numbers as numbers, ISO dates as dates."""
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, (dt.datetime, dt.date)):
        return v
    s = str(v)
    if _DATE.match(s):
        try:
            return dt.date.fromisoformat(s)
        except ValueError:
            return s
    if _NUMERIC.match(s) and any(ch.isdigit() for ch in s):
        n = num(s)
        if n is not None:
            return int(n) if float(n).is_integer() and "." not in s else n
    return s


class Builder:
    def __init__(self, spec: dict, workspace: Path, loader=None):
        from openpyxl import Workbook
        self.spec, self.ws_dir, self.loader = spec, Path(workspace), loader
        self.theme = themes.resolve(spec.get("theme") if not themes.problems(spec.get("theme")) else "light")
        c = self.theme["colors"]
        light = not themes.is_dark(c["bg"])
        self.ink = c["fg"] if light else "1F1D1A"
        self.muted = c["muted"] if light else "5F5A54"
        self.accent = c["accent"] if themes.contrast(c["accent"], "FFFFFF") >= 3 else (c["accent2"] if themes.contrast(c["accent2"], "FFFFFF") >= 3 else "334E68")
        self.on_accent = "FFFFFF" if themes.contrast("FFFFFF", self.accent) >= themes.contrast("111111", self.accent) else "111111"
        self.panel = c["panel"] if light else "F3F1EC"
        self.rule = c["line"] if light else "D9D5CC"
        self.font = self.theme["fonts"]["body"]
        self.font_h = self.theme["fonts"]["heading"]
        self.series = self.theme["series"]
        self.wb = Workbook()
        self.wb.remove(self.wb.active)
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.tables: dict[str, dict] = {}
        self.names: dict[str, str] = {}
        self.counts = {"formulas": 0, "tables": 0, "charts": 0, "cells": 0}
        self.sheet_names = {s["name"].lower(): s["name"] for s in spec["sheets"]}
        self.widths: dict[str, dict[int, float]] = {}

    # ---- styles
    def _style(self, cell, style: str | None = None, header: bool = False, fmt: str | None = None):
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        f = {"name": self.font, "size": 10.5, "color": self.ink}
        if header:
            f.update(bold=True, color=self.on_accent)
            cell.fill = PatternFill("solid", fgColor=self.accent)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        elif style == "title":
            f.update(name=self.font_h, size=16, bold=True)
        elif style == "heading":
            f.update(name=self.font_h, size=12, bold=True, color=self.accent)
            cell.border = Border(bottom=Side(style="thin", color=self.accent))
        elif style == "input":                      # the modelling convention: what the reader may change is blue on a tint
            f.update(color="1F4E9E")
            cell.fill = PatternFill("solid", fgColor="FFF7D6")
            cell.border = Border(*(Side(style="thin", color="E0C870"),) * 4)
        elif style == "total":
            f.update(bold=True)
            cell.border = Border(top=Side(style="thin", color=self.ink), bottom=Side(style="double", color=self.ink))
        elif style == "note":
            f.update(italic=True, color=self.muted, size=9.5)
        elif style == "muted":
            f.update(color=self.muted)
        elif style == "bold":
            f.update(bold=True)
        elif style in ("good", "bad", "warn"):
            f.update(bold=True, color={"good": "1E7B4A", "bad": "B93A2B", "warn": "9A6700"}[style])
        cell.font = Font(**f)
        if fmt:
            cell.number_format = fmt

    def _note_width(self, sheet: str, col: int, value, fmt: str | None = None):
        if value is None:
            return
        if isinstance(value, str) and value.startswith("="):
            n = 12
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            n = len(f"{value:,.2f}") if fmt and ("," in fmt or "." in fmt) else len(str(value)) + 1
        else:
            n = max(len(x) for x in str(value).split("\n"))
        w = self.widths.setdefault(sheet, {})
        w[col] = max(w.get(col, 0), min(60, n + 2))

    # ---- references
    def _translate(self, formula: str, where: str, table: dict | None = None, row: int | None = None, grid: dict | None = None) -> str:
        """Table references and row placeholders to plain cell ranges."""
        from openpyxl.utils import get_column_letter as L
        f = formula.strip()
        if grid is not None:
            for key, val in (("{r}", row), ("{first}", grid["first"]), ("{last}", grid["last"]), ("{header}", grid["header"])):
                f = f.replace(key, str(val))
            f = re.sub(r"\{r([+-]\d+)\}", lambda m: str(row + int(m.group(1))), f)

        def col_of(t: dict, name: str) -> int | None:
            return t["cols"].get(name.strip().lower())

        def unknown_col(t: dict, name: str) -> str:
            self.errors.append(f"{where}: table {t['name']} has no column '{name}' (it has: {', '.join(t['labels'])})")
            return "#REF!"

        def whole(m):
            t = self.tables.get(m.group(1).lower())
            if t is None:
                return m.group(0)
            part = m.group(2)
            sh = qsheet(t["sheet"]) + "!"
            mm = re.fullmatch(r"\[#Totals\],\s*\[(.+?)\]", part, re.I)
            if mm:
                c = col_of(t, mm.group(1))
                if c is None:
                    return unknown_col(t, mm.group(1))
                if not t["total_row"]:
                    self.errors.append(f'{where}: table {t["name"]} has no totals row (give it "totals")')
                    return "#REF!"
                return f"{sh}${L(c)}${t['total_row']}"
            if part.lower() in ("#all", "#data"):
                top = t["header_row"] if part.lower() == "#all" else t["first"]
                return f"{sh}${L(t['c0'])}${top}:${L(t['c1'])}${t['last']}"
            name = part.strip("[]")
            c = col_of(t, name)
            if c is None:
                return unknown_col(t, name)
            return f"{sh}${L(c)}${t['first']}:${L(c)}${t['last']}"

        f = re.sub(r"\b([A-Za-z_][A-Za-z0-9_]*)\[((?:\[#\w+\],\s*\[[^\]]+\])|#\w+|[^\[\]@]+)\]", whole, f)
        if table is not None:
            def this_row(m):
                c = col_of(table, m.group(1) or m.group(2))
                return unknown_col(table, m.group(1) or m.group(2)) if c is None else f"${L(c)}{row}"
            if row is not None:
                f = re.sub(r"\[@\[([^\]]+)\]\]|\[@([^\]]+)\]", this_row, f)

            def column(m):
                c = col_of(table, m.group(1))
                return m.group(0) if c is None else f"${L(c)}${table['first']}:${L(c)}${table['last']}"
            f = re.sub(r"(?<![A-Za-z0-9_\]])\[([^\[\]@#]+)\]", column, f)
        elif re.search(r"\[@", f):
            self.errors.append(f"{where}: [@column] means \"this row of the table\" and only works in a table's calculated column; "
                               "elsewhere write the cell, or use {r} for this row of a grid")
        for sheet_ref in re.findall(r"(?:'([^']+)'|\b([A-Za-z_][A-Za-z0-9_.]*))!\$?[A-Za-z]{1,3}\$?\d", f):
            name = sheet_ref[0] or sheet_ref[1]
            if name.lower() not in self.sheet_names:
                self.errors.append(f"{where}: the formula refers to a sheet '{name}' that is not in this workbook "
                                   f"(sheets: {', '.join(self.sheet_names.values())})")
        if f.count("(") != f.count(")"):
            self.errors.append(f"{where}: the brackets of the formula do not match: {formula[:120]}")
        return f

    def _ref(self, text: str, sheet: str, where: str):
        """A table column or a range as an openpyxl Reference: "Fees[region]", "A8:A12", "Summary!B8:B12"."""
        from openpyxl.chart import Reference
        from openpyxl.utils import column_index_from_string as idx
        t = self._translate("=" + str(text).lstrip("="), where)[1:]
        m = _RANGE.match(t.replace("$", ""))
        if not m:
            self.errors.append(f'{where}: "{text}" is neither a table column (Fees[region]) nor a range (A8:A12)')
            return None
        sname = self.sheet_names.get((m.group(1) or m.group(2) or sheet).lower())
        if sname is None:
            self.errors.append(f"{where}: there is no sheet '{m.group(1) or m.group(2)}'")
            return None
        c1, r1 = idx(m.group(3)), int(m.group(4))
        c2, r2 = (idx(m.group(5)), int(m.group(6))) if m.group(5) else (c1, r1)
        return Reference(self.wb[sname], min_col=c1, min_row=r1, max_col=c2, max_row=r2)

    # ---- content
    def _rows_of(self, t: dict, where: str) -> tuple[list[str], list[list]]:
        limit = int(t.get("limit") or 100000)
        if t.get("rows") is not None:
            return [str(c) for c in t["columns"]], [list(r) for r in t["rows"]]
        if t.get("sql"):
            if self.loader is None:
                raise ValueError("a query needs the analytics engine")
            cols, rows = self.loader(f"({t['sql'].strip().rstrip(';')})", limit)
        else:
            src = str(t["source"])
            if re.search(r"\.(csv|tsv|txt|parquet|pq|xlsx|xlsm|json)$", src, re.I):
                cols, rows = load_rows(self.ws_dir, src, limit)
            elif self.loader is not None:
                cols, rows = self.loader(src, limit)
            else:
                raise ValueError(f"'{src}' is not a data file in the workspace")
        if t.get("columns"):
            low = {c.lower(): i for i, c in enumerate(cols)}
            missing = [c for c in t["columns"] if str(c).lower() not in low]
            if missing:
                raise ValueError(f"column(s) {missing} are not in the data; it has: {', '.join(cols)}")
            ix = [low[str(c).lower()] for c in t["columns"]]
            cols, rows = [cols[i] for i in ix], [[r[i] for i in ix] for r in rows]
        return cols, rows

    def _plan_tables(self) -> None:
        """Read every table's data and fix where each will sit, before any formula is written: a formula on one
        sheet may refer to a table on a later one."""
        from openpyxl.utils import column_index_from_string as idx
        for sh in self.spec["sheets"]:
            for t in sh.get("tables") or []:
                where = f'sheet "{sh["name"]}": table {t["name"]}'
                try:
                    cols, rows = self._rows_of(t, where)
                except Exception as e:
                    self.errors.append(f"{where}: {str(e).splitlines()[0][:240]}")
                    cols, rows = ["(no data)"], []
                m = _ADDR.match(str(t.get("at", "A1")))
                c0, r0 = idx(m.group(1)), int(m.group(2))
                added = [str(a["name"]) for a in t.get("add") or []]
                keys = [str(c) for c in cols] + added
                if len({k.lower() for k in keys}) != len(keys):
                    self.errors.append(f"{where}: two columns share a name ({', '.join(keys)})")
                labels = dict(t.get("labels") or {})
                shown = [str(labels.get(k) or (pretty(k) if k in cols else k)) for k in keys]
                cols_map = {k.lower(): c0 + i for i, k in enumerate(keys)}
                cols_map.update({s.lower(): c0 + i for i, s in enumerate(shown) if s.lower() not in cols_map})
                n = len(rows)
                if n == 0:
                    self.warnings.append(f"{where}: the data has no rows")
                self.tables[t["name"].lower()] = {
                    "name": t["name"], "sheet": sh["name"], "spec": t, "keys": keys, "labels": shown, "cols": cols_map, "data_cols": len(cols),
                    "rows": rows, "c0": c0, "c1": c0 + len(keys) - 1, "header_row": r0, "first": r0 + 1, "last": r0 + max(n, 1),
                    "total_row": r0 + max(n, 1) + 1 if t.get("totals") else None}

    def _write_table(self, ws, t: dict) -> None:
        from openpyxl.formatting.rule import CellIsRule, ColorScaleRule, DataBarRule, Rule
        from openpyxl.styles import Font, PatternFill
        from openpyxl.styles.differential import DifferentialStyle
        from openpyxl.utils import get_column_letter as L
        from openpyxl.worksheet.table import Table, TableStyleInfo
        info = self.tables[t["name"].lower()]
        where = f'sheet "{ws.title}": table {t["name"]}'
        fmts = {str(k).lower(): v for k, v in (t.get("formats") or {}).items()}
        for a in t.get("add") or []:
            if a.get("format"):
                fmts[str(a["name"]).lower()] = a["format"]
        r0, c0 = info["header_row"], info["c0"]
        for i, label in enumerate(info["labels"]):
            cell = ws.cell(r0, c0 + i, label)
            self._style(cell, header=True)
            self._note_width(ws.title, c0 + i, label)
        for ri, row in enumerate(info["rows"]):
            r = info["first"] + ri
            for ci, v in enumerate(row):
                v = _coerce(v)
                key = info["keys"][ci].lower()
                fmt = fmts.get(key) or ("yyyy-mm-dd" if isinstance(v, (dt.date, dt.datetime)) else None)
                cell = ws.cell(r, c0 + ci, v)
                self._style(cell, fmt=fmt)
                self._note_width(ws.title, c0 + ci, v, fmt)
            for ai, a in enumerate(t.get("add") or []):
                col = c0 + info["data_cols"] + ai
                cell = ws.cell(r, col, self._translate(a["formula"], f"{where}, column {a['name']}", info, r))
                self._style(cell, fmt=fmts.get(str(a["name"]).lower()))
                self.counts["formulas"] += 1
        if info["total_row"]:
            tr = info["total_row"]
            first = True
            for i, key in enumerate(info["keys"]):
                col = c0 + i
                spec_fn = next((v for k, v in (t["totals"] or {}).items() if str(k).lower() in (key.lower(), info["labels"][i].lower())), None)
                if spec_fn is None:
                    cell = ws.cell(tr, col, "Total" if first else None)
                else:
                    rng = f"{L(col)}{info['first']}:{L(col)}{info['last']}"
                    formula = f"={TOTALS[str(spec_fn).lower()]}({rng})" if str(spec_fn).lower() in TOTALS else \
                        self._translate(str(spec_fn), f"{where}, total of {key}", info, tr)
                    cell = ws.cell(tr, col, formula)
                    self.counts["formulas"] += 1
                self._style(cell, "total", fmt=fmts.get(key.lower()))
                first = False
            for k in (t["totals"] or {}):
                if str(k).lower() not in info["cols"]:
                    self.errors.append(f"{where}: totals names a column '{k}' the table does not have ({', '.join(info['labels'])})")
        ref = f"{L(c0)}{r0}:{L(info['c1'])}{info['last']}"
        if info["rows"] and t.get("style") != "plain":
            tab = Table(displayName=t["name"], ref=ref)
            tab.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=True, showColumnStripes=False)
            if t.get("filter") is False:
                tab.autoFilter = None
            ws.add_table(tab)
            self.counts["tables"] += 1
        if t.get("freeze", r0 == 1 and c0 == 1) and not ws.freeze_panes:
            ws.freeze_panes = ws.cell(r0 + 1, c0)
        fills = {"good": ("E3F4EA", "1E7B4A"), "bad": ("FBE6E3", "B93A2B"), "warn": ("FFF3CC", "9A6700")}
        for cf in t.get("conditional") or []:
            col = info["cols"].get(str(cf["column"]).lower())
            if col is None:
                self.errors.append(f"{where}: conditional format on a column '{cf['column']}' the table does not have")
                continue
            rng = f"{L(col)}{info['first']}:{L(col)}{info['last']}"
            rule = cf["rule"]
            bg, fg = fills.get(cf.get("style", "bad"), fills["bad"])
            if rule == "databar":
                ws.conditional_formatting.add(rng, DataBarRule(start_type="min", end_type="max", color=self.accent))
            elif rule == "colorscale":
                ws.conditional_formatting.add(rng, ColorScaleRule(start_type="min", start_color="FBE6E3", mid_type="percentile", mid_value=50,
                                                                  mid_color="FFFFFF", end_type="max", end_color="E3F4EA"))
            elif rule in ("top", "bottom"):
                dxf = DifferentialStyle(font=Font(bold=True, color=fg), fill=PatternFill("solid", bgColor=bg))
                ws.conditional_formatting.add(rng, Rule(type="top10", rank=int(cf.get("value") or 3), bottom=rule == "bottom", dxf=dxf))
            else:
                ops = {"<": "lessThan", "<=": "lessThanOrEqual", ">": "greaterThan", ">=": "greaterThanOrEqual", "=": "equal", "<>": "notEqual",
                       "between": "between"}
                vals = cf.get("value")
                vals = list(vals) if isinstance(vals, list) else [vals]
                formulas = [str(self._translate(str(v), where)[1:] if isinstance(v, str) and v.startswith("=") else (f'"{v}"' if isinstance(v, str) else v))
                            for v in vals]
                ws.conditional_formatting.add(rng, CellIsRule(operator=ops[rule], formula=formulas, font=Font(bold=True, color=fg),
                                                              fill=PatternFill("solid", bgColor=bg)))

    def _write_cells(self, ws, cells: list[dict]) -> None:
        from openpyxl.comments import Comment
        from openpyxl.styles import Alignment
        from openpyxl.utils import column_index_from_string as idx
        from openpyxl.workbook.defined_name import DefinedName
        from openpyxl.worksheet.datavalidation import DataValidation
        for c in cells:
            at = str(c["at"]).upper().replace("$", "")
            m = _ADDR.match(at)
            col, row = idx(m.group(1)), int(m.group(2))
            where = f'sheet "{ws.title}": cell {at}'
            if "formula" in c:
                v = self._translate(c["formula"], where)
                self.counts["formulas"] += 1
            else:
                v = _coerce(c.get("value"))
                if isinstance(v, str) and v.startswith("="):
                    v = self._translate(v, where)
                    self.counts["formulas"] += 1
            cell = ws.cell(row, col, v)
            fmt = c.get("format") or ("yyyy-mm-dd" if isinstance(v, (dt.date, dt.datetime)) else None)
            self._style(cell, c.get("style"), fmt=fmt)
            if c.get("style") not in ("title", "heading", "note"):
                self._note_width(ws.title, col, v, fmt)
            if c.get("align") or c.get("wrap"):
                cell.alignment = Alignment(horizontal=c.get("align"), wrap_text=bool(c.get("wrap")), vertical="top" if c.get("wrap") else None)
            if c.get("merge"):
                try:
                    ws.merge_cells(str(c["merge"]))
                except ValueError:
                    self.errors.append(f'{where}: "merge" must be a range starting at the cell, such as "{at}:D{row}"')
            if c.get("comment"):
                cell.comment = Comment(str(c["comment"])[:600], "Tharavu Labs")
            if c.get("name"):
                ref = f"{qsheet(ws.title)}!${m.group(1)}${row}"
                self.wb.defined_names[c["name"]] = DefinedName(c["name"], attr_text=ref)
                self.names[c["name"]] = f"{ws.title}!{at}"
            v_ = c.get("validation")
            if v_:
                if isinstance(v_.get("list"), list):
                    dv = DataValidation(type="list", formula1='"' + ",".join(str(x).replace('"', "") for x in v_["list"])[:250] + '"', allow_blank=True)
                else:
                    lo, hi = v_.get("min"), v_.get("max")
                    op = "between" if lo is not None and hi is not None else ("greaterThanOrEqual" if lo is not None else "lessThanOrEqual")
                    dv = DataValidation(type="decimal", operator=op, formula1=str(lo if lo is not None else hi), formula2=str(hi) if op == "between" else None)
                dv.error, dv.showErrorMessage = "That value is not allowed here.", True
                ws.add_data_validation(dv)
                dv.add(cell)
            self.counts["cells"] += 1

    def _write_grid(self, ws, g: dict) -> None:
        from openpyxl.utils import column_index_from_string as idx
        m = _ADDR.match(str(g["at"]).upper())
        c0, r = idx(m.group(1)), int(m.group(2))
        where = f'sheet "{ws.title}": grid at {g["at"]}'
        fmts = list(g.get("formats") or [])
        header_row = r
        if g.get("header"):
            for i, h in enumerate(g["header"]):
                self._style(ws.cell(r, c0 + i, h), header=True)
                self._note_width(ws.title, c0 + i, h)
            r += 1
        ctx = {"first": r, "last": r + len(g["rows"]) - 1, "header": header_row}
        for row in g["rows"]:
            for i, v in enumerate(row):
                v = _coerce(v)
                if isinstance(v, str) and v.startswith("="):
                    v = self._translate(v, where, row=r, grid=ctx)
                    self.counts["formulas"] += 1
                fmt = fmts[i] if i < len(fmts) and fmts[i] else None
                self._style(ws.cell(r, c0 + i, v), fmt=fmt)
                self._note_width(ws.title, c0 + i, v, fmt)
            r += 1
        if g.get("total"):
            if len(g["total"]) != len(g["rows"][0]):
                self.errors.append(f'{where}: "total" must have as many cells as a row')
            for i, v in enumerate(g["total"]):
                v = _coerce(v)
                if isinstance(v, str) and v.startswith("="):
                    v = self._translate(v, where, row=r, grid=ctx)
                    self.counts["formulas"] += 1
                self._style(ws.cell(r, c0 + i, v), "total", fmt=fmts[i] if i < len(fmts) and fmts[i] else None)

    def _write_chart(self, ws, ch: dict) -> None:
        from openpyxl.chart import AreaChart, BarChart, LineChart, PieChart, ScatterChart, Series
        where = f'sheet "{ws.title}": chart "{ch.get("title") or ch["type"]}"'
        kind = ch["type"]
        if kind in ("column", "bar", "stacked_column", "stacked_bar"):
            chart = BarChart()
            chart.type = "bar" if "bar" in kind else "col"
            if "stacked" in kind:
                chart.grouping, chart.overlap = "stacked", 100
            chart.gapWidth = 60
        elif kind == "line":
            chart = LineChart()
        elif kind == "area":
            chart = AreaChart()
        elif kind == "pie":
            chart = PieChart()
        else:
            chart = ScatterChart()
            chart.style = 13
        cats = self._ref(ch["categories"], ws.title, where) if ch.get("categories") else None
        for i, se in enumerate(ch["series"]):
            vals = self._ref(se["values"], ws.title, where)
            if vals is None:
                continue
            if kind == "scatter":
                xs = self._ref(se.get("x") or ch.get("categories") or "", ws.title, where) if (se.get("x") or ch.get("categories")) else None
                if xs is None:
                    self.errors.append(f'{where}: a scatter series needs "x" (or the chart "categories") as well as "values"')
                    continue
                s = Series(vals, xs, title=str(se.get("name") or f"Series {i + 1}"))
                s.marker.symbol, s.graphicalProperties.line.noFill = "circle", True
                chart.series.append(s)
            else:
                s = Series(vals, title=str(se.get("name") or f"Series {i + 1}"))
                chart.series.append(s)
            color = self.series[i % len(self.series)]
            if kind != "pie":
                try:
                    s.graphicalProperties.solidFill = color
                    s.graphicalProperties.line.solidFill = color
                except AttributeError:
                    pass
        if cats is not None and kind != "scatter":
            chart.set_categories(cats)
        chart.title = ch.get("title")
        chart.width, chart.height = float(ch.get("width") or 16), float(ch.get("height") or 8.5)
        if kind != "pie":
            chart.x_axis.title, chart.y_axis.title = ch.get("x_title"), ch.get("y_title")
            chart.x_axis.delete = chart.y_axis.delete = False
            if ch.get("number_format"):
                chart.y_axis.number_format = ch["number_format"]
        if ch.get("legend") is False or (len(ch["series"]) == 1 and kind != "pie"):
            chart.legend = None
        ws.add_chart(chart, str(ch["at"]).upper())
        self.counts["charts"] += 1

    def _about(self) -> None:
        notes = self.spec.get("notes")
        if not notes:
            return
        ws = self.wb.create_sheet("About", 0)
        self._style(ws.cell(1, 1, self.spec.get("title") or "Workbook"), "title")
        lines = notes if isinstance(notes, list) else str(notes).split("\n")
        r = 3
        for ln in lines:
            self._style(ws.cell(r, 1, str(ln)))
            r += 1
        if self.names:
            r += 1
            self._style(ws.cell(r, 1, "Named cells"), "heading")
            self._style(ws.cell(r, 2, None), "heading")
            for name, at in self.names.items():
                r += 1
                self._style(ws.cell(r, 1, name), "bold")
                self._style(ws.cell(r, 2, at), "muted")
        ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 34, 26
        ws.sheet_view.showGridLines = False

    def build(self) -> None:
        from openpyxl.utils import get_column_letter as L
        self._plan_tables()
        sheets = {}
        for sh in self.spec["sheets"]:
            sheets[sh["name"]] = self.wb.create_sheet(sh["name"])
        for sh in self.spec["sheets"]:
            ws = sheets[sh["name"]]
            used: list[tuple[str, int, int, int, int]] = []
            for t in sh.get("tables") or []:
                info = self.tables[t["name"].lower()]
                used.append((f"table {t['name']}", info["header_row"], info["c0"], info["total_row"] or info["last"], info["c1"]))
                self._write_table(ws, t)
            for g in sh.get("grids") or []:
                from openpyxl.utils import column_index_from_string as idx
                m = _ADDR.match(str(g["at"]).upper())
                h = len(g["rows"]) + (1 if g.get("header") else 0) + (1 if g.get("total") else 0)
                used.append((f"grid at {g['at']}", int(m.group(2)), idx(m.group(1)), int(m.group(2)) + h - 1, idx(m.group(1)) + len(g["rows"][0]) - 1))
                self._write_grid(ws, g)
            for a in range(len(used)):
                for b in range(a + 1, len(used)):
                    na, r1, c1, r2, c2 = used[a]
                    nb, s1, d1, s2, d2 = used[b]
                    if r1 <= s2 and s1 <= r2 and c1 <= d2 and d1 <= c2:
                        self.errors.append(f'sheet "{sh["name"]}": {na} and {nb} overlap; move one ("at") or put it on another sheet')
            self._write_cells(ws, sh.get("cells") or [])
            for c in sh.get("cells") or []:
                from openpyxl.utils import column_index_from_string as idx
                m = _ADDR.match(str(c["at"]).upper().replace("$", ""))
                for name, r1, c1, r2, c2 in used:
                    if r1 <= int(m.group(2)) <= r2 and c1 <= idx(m.group(1)) <= c2:
                        self.errors.append(f'sheet "{sh["name"]}": cell {c["at"]} lies inside {name}; put it outside')
            for col, w in (self.widths.get(sh["name"]) or {}).items():
                ws.column_dimensions[L(col)].width = max(9, w)
            for col, w in (sh.get("widths") or {}).items():
                if re.fullmatch(r"[A-Za-z]{1,3}", str(col)) and isinstance(w, (int, float)):
                    ws.column_dimensions[str(col).upper()].width = float(w)
            if sh.get("freeze"):
                ws.freeze_panes = str(sh["freeze"]).upper()
            if sh.get("gridlines") is False:
                ws.sheet_view.showGridLines = False
            if sh.get("zoom"):
                ws.sheet_view.zoomScale = int(sh["zoom"])
            if sh.get("tab"):
                ws.sheet_properties.tabColor = self.accent if sh["tab"] == "accent" else themes.clean_hex(sh["tab"])
            if sh.get("hidden"):
                ws.sheet_state = "hidden"
            if sh.get("notes"):
                last = ws.max_row + 2
                self._style(ws.cell(last, 1, str(sh["notes"])), "note")
        for sh in self.spec["sheets"]:                      # charts last: every range they read exists by now
            for ch in sh.get("charts") or []:
                self._write_chart(sheets[sh["name"]], ch)
        self._about()
        self.wb.properties.title = str(self.spec.get("title") or "")
        self.wb.properties.creator = str(self.spec.get("author") or "Tharavu Labs")


def build_workbook(spec: dict, workspace: Path, out_path: Path, loader=None) -> dict:
    """Write the workbook a spec describes. Raises WorkbookSpecError with everything that is wrong."""
    errs = validate_spec(spec)
    if errs:
        raise WorkbookSpecError(errs)
    b = Builder(spec, Path(workspace), loader)
    b.build()
    if b.errors:
        raise WorkbookSpecError(list(dict.fromkeys(b.errors)))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    b.wb.save(str(out_path))
    return {"ok": True, "path": out_path.resolve().relative_to(Path(workspace).resolve()).as_posix(), "sheets": len(b.wb.sheetnames),
            **b.counts, "names": dict(b.names), "warnings": b.warnings}


# ====================================================================== checking a workbook (any workbook)
def _python_values(path: Path) -> dict | None:
    """Every formula cell's value by the `formulas` library, as {"Sheet!A1": value}; None when it cannot."""
    try:
        import formulas
    except ImportError:
        return None
    try:
        model = formulas.ExcelModel().loads(str(path)).finish()
        sol = model.calculate()
    except Exception:
        return None
    out = {}
    for key, rng in sol.items():
        m = re.match(r"'\[[^\]]*\]([^']+)'!([A-Z]+[0-9]+)$", str(key))
        if not m:
            continue
        try:
            v = rng.value[0, 0]
        except Exception:
            continue
        try:
            v = v.item()
        except AttributeError:
            pass
        out[f"{m.group(1).upper()}!{m.group(2)}"] = v
    return out


def check_workbook(path: Path, recalc: bool = True) -> dict:
    """Calculate a workbook and report on its formulas.
    Returns {"by", "stored": values saved into the file?, "formulas", "errors": [{cell, formula, value}], "names":
    {name: {"at", "value"}}, "sheets": [{name, rows, columns, formulas}], "notes"}."""
    from openpyxl import load_workbook

    from . import convert
    path = Path(path)
    notes: list[str] = []
    by, stored = None, False
    if recalc:
        r = convert.recalc_xlsx(path)
        if r["ok"]:
            by, stored = r["by"], True
        elif r["by"]:
            notes.append(r["error"])
    wf = load_workbook(path)                          # formulas as written
    values: dict[str, object] = {}
    if stored:
        wv = load_workbook(path, data_only=True)
        for ws in wv.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if c.value is not None:
                        values[f"{ws.title.upper()}!{c.coordinate}"] = c.value
        wv.close()
    else:
        py = _python_values(path)
        if py is not None:
            values, by = py, "a Python evaluator (the values are not stored in the file; Excel calculates them when it opens it)"
        else:
            notes.append("the formulas were not calculated here: no spreadsheet program is installed. Excel calculates them when the file is opened")
    errors, sheets, n_formulas = [], [], 0
    for ws in wf.worksheets:
        count = 0
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    count += 1
                    v = values.get(f"{ws.title.upper()}!{c.coordinate}")
                    if "#REF!" in c.value:
                        errors.append({"cell": f"{ws.title}!{c.coordinate}", "formula": c.value[:160], "value": "#REF!"})
                    elif isinstance(v, str) and v.strip() in ERRORS or (v is not None and str(v).startswith("#") and str(v).strip().upper() in ERRORS):
                        errors.append({"cell": f"{ws.title}!{c.coordinate}", "formula": c.value[:160], "value": str(v).strip()})
        n_formulas += count
        sheets.append({"name": ws.title, "rows": ws.max_row, "columns": ws.max_column, "formulas": count, "charts": len(ws._charts)})
    names = {}
    for name, dn in wf.defined_names.items():
        try:
            dests = list(dn.destinations)
        except Exception:
            continue
        if len(dests) == 1 and ":" not in dests[0][1]:
            at = dests[0][1].replace("$", "")
            names[name] = {"at": f"{dests[0][0]}!{at}", "value": values.get(f"{dests[0][0].upper()}!{at}")}
    wf.close()
    return {"by": by, "stored": stored, "formulas": n_formulas, "errors": errors, "names": names, "sheets": sheets, "notes": notes}


def read_workbook(path: Path, sheet: str | None = None, cells: str | None = None, limit: int = 60) -> dict:
    """What is in a range of a workbook: each cell's value, and its formula where it has one."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter as L
    wf, wv = load_workbook(path), load_workbook(path, data_only=True)
    try:
        names = wf.sheetnames
        if sheet and sheet.lower() not in [n.lower() for n in names]:
            raise ValueError(f"there is no sheet '{sheet}' (sheets: {', '.join(names)})")
        name = next(n for n in names if n.lower() == sheet.lower()) if sheet else names[0]
        ws, wsv = wf[name], wv[name]
        rng = cells.upper().replace("$", "") if cells else f"A1:{L(min(ws.max_column, 12))}{min(ws.max_row, limit)}"
        rows, formulas_ = [], []
        for r in ws[rng] if ":" in rng else ((ws[rng],),):
            out = []
            for c in r:
                v = wsv[c.coordinate].value
                if isinstance(c.value, str) and c.value.startswith("="):
                    formulas_.append([c.coordinate, c.value[:200], v])
                    v = v if v is not None else c.value
                out.append(v)
            rows.append(out)
        first_col = re.match(r"([A-Z]+)(\d+)", rng).group(1)
        from openpyxl.utils import column_index_from_string as idx
        header = ["row"] + [L(idx(first_col) + i) for i in range(len(rows[0]) if rows else 0)]
        first_row = int(re.match(r"[A-Z]+(\d+)", rng).group(1))
        return {"sheet": name, "sheets": names, "range": rng, "columns": header, "rows": [[first_row + i] + r for i, r in enumerate(rows)],
                "formulas": formulas_, "size": [ws.max_row, ws.max_column]}
    finally:
        wf.close()
        wv.close()


GUIDE = """\
# Excel workbooks

A workbook someone will work in, not a dump: data, formulas over it, inputs they can change, charts.
Write a JSON spec, then `da workbook build <spec.json>`. The builder writes the file, calculates it, stores the
values and reports every formula that ends in an error. `da workbook check <file.xlsx>` does the same for any
workbook (one you wrote with openpyxl, or the user's); `da workbook read <file.xlsx> --sheet S --cells A1:F20`
shows values and formulas.

{"title": "Fee income model", "theme": "ocean", "notes": ["Inputs are on Assumptions, in blue."], "sheets": [
 {"name": "Assumptions", "cells": [
   {"at": "A1", "value": "Assumptions", "style": "title"},
   {"at": "A3", "value": "Growth rate"}, {"at": "B3", "value": 0.05, "format": "0.0%", "name": "growth", "style": "input",
                                           "validation": {"min": -0.5, "max": 1}}]},
 {"name": "Data", "tables": [{"name": "Fees", "source": "cache.fees_by_region", "formats": {"fee_income": "#,##0", "target": "#,##0"},
   "add": [{"name": "Attainment", "formula": "=[@fee_income]/[@target]", "format": "0.0%"},
           {"name": "Share", "formula": "=[@fee_income]/SUM([fee_income])", "format": "0.0%"}],
   "totals": {"fee_income": "sum", "target": "sum", "Attainment": "=Fees[[#Totals],[fee_income]]/Fees[[#Totals],[target]]"},
   "conditional": [{"column": "Attainment", "rule": "<", "value": 1, "style": "bad"}, {"column": "fee_income", "rule": "databar"}]}]},
 {"name": "Summary", "gridlines": false, "cells": [
   {"at": "A1", "value": "Fee income model", "style": "title"},
   {"at": "A3", "value": "Total fee income"}, {"at": "B3", "formula": "=SUM(Fees[fee_income])", "format": "#,##0", "name": "total_fees", "style": "total"},
   {"at": "A4", "value": "Next year at the growth rate"}, {"at": "B4", "formula": "=total_fees*(1+growth)", "format": "#,##0"},
   {"at": "A5", "value": "Check: shares add to 100%"}, {"at": "B5", "formula": "=SUM(Fees[Share])", "format": "0.0%", "style": "note"}],
  "grids": [{"at": "A8", "header": ["Region", "Fee income", "Next year"], "formats": ["", "#,##0", "#,##0"],
    "rows": [["West", "=SUMIFS(Fees[fee_income],Fees[region],A{r})", "=B{r}*(1+growth)"], ["East", "=SUMIFS(Fees[fee_income],Fees[region],A{r})", "=B{r}*(1+growth)"]],
    "total": ["Total", "=SUM(B{first}:B{last})", "=SUM(C{first}:C{last})"]}],
  "charts": [{"type": "bar", "title": "Fee income by region", "at": "E3", "categories": "Fees[region]", "series": [{"name": "Fee income", "values": "Fees[fee_income]"}]}]}]}

**What goes in a sheet**
- "tables": [{"name" (one word), "at" (default A1), and its data: "source" (outputs/x.csv, or cache.x / files.x), or "sql": "SELECT …",
  or "columns" + "rows"; "columns" (which, in what order), "formats", "add" (calculated columns), "totals" (sum | average | count |
  min | max | a formula), "conditional" (rule: < <= > >= = <> between databar colorscale top bottom; style: good | bad | warn)}]
- "cells": [{"at", "value" or "formula", "format", "name", "style": title | heading | label | input | total | note | good | bad | warn |
  muted | bold, "validation": {"list": […]} or {"min", "max"}, "comment", "merge": "A1:D1"}]
- "grids": [{"at", "header", "rows" (values or formulas), "formats", "total"}]; in a grid {r} is this row, {first} and {last} its body
- "charts": [{"type": column | bar | line | area | pie | scatter | stacked_column | stacked_bar, "title", "at", "categories",
  "series": [{"name", "values"}], "x_title", "y_title", "number_format"}]; scatter series also take "x"
- "widths": {"A": 30}, "freeze": "A2", "gridlines": false, "tab": "accent"

**Rules for a workbook that can be trusted**
1. Anything derived is a formula. A number typed into a formula ("=B3*1.05") is a hidden assumption: put it in a
   named input cell and refer to the name.
2. Inputs on a sheet of their own, styled "input" and named. Data on its own sheet, untouched. Results on a summary.
3. Refer to table columns (`Fees[fee_income]`), not to typed ranges: the formula follows the data.
4. Totals are formulas, and a model carries its own checks (parts add to the total; a share column adds to 100%).
5. Number formats carry the units: "#,##0", "#,##0.00", "0.0%", "yyyy-mm-dd". Percentages are stored as fractions.
6. Read the build's report: an error value is named with its cell. Compare the named results with what your analysis
   found before you hand the workbook over.
"""
