"""Power BI files read as files: no Power BI Desktop, no Windows.

A report's semantic model — tables, columns, measures with their DAX, relationships — is in the file:

* a **project** (`.pbip`): text. `<Name>.SemanticModel/definition/*.tmdl` (TMDL) or `model.bim` (TMSL, JSON).
* a **`.pbix`** / **`.pbit`**: a ZIP whose `DataModel` part is a compressed tabular database. The `pbixray` library
  decodes it, including the rows of each table.

Reading runs nothing: no Power Query (M) is executed, no source is contacted. So this needs none of the approvals
that opening a report in Power BI Desktop does (D-025), and it works on macOS and Linux, where Desktop does not
exist. What it cannot do is *evaluate* DAX: a measure is returned as its formula. The data it would aggregate is
available as rows (`.pbix`), so a measure can be recomputed in SQL.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pyarrow as pa


class PbiFileError(ValueError):
    pass


def _unquote(name: str) -> str:
    name = name.strip()
    if len(name) >= 2 and name[0] == "'" and name[-1] == "'":
        return name[1:-1].replace("''", "'")
    return name


_NAME = r"('(?:[^']|'')*'|[^\s=.]+)"
_OBJECT = re.compile(rf"^(measure|column|table|partition|hierarchy|relationship|calculationGroup)\s+{_NAME}\s*(=\s*(.*))?$")
_REL_END = re.compile(rf"^\s*(fromColumn|toColumn)\s*:\s*{_NAME}\.{_NAME}\s*$")


def _indent(line: str) -> int:
    n = 0
    for ch in line:
        if ch == "\t":
            n += 1
        elif ch == " ":
            n += 0.25                      # four spaces count as one level
        else:
            break
    return int(n)


def parse_tmdl(text: str) -> dict:
    """One .tmdl file: {"tables": {name: [(column, type)]}, "measures": [(table, name, dax, format, description)],
    "relationships": [(from_table, from_column, to_table, to_column)]}."""
    tables: dict[str, list] = {}
    measures: list[tuple] = []
    rels: list[tuple] = []
    lines = text.replace("\r\n", "\n").split("\n")
    table = None
    doc: list[str] = []
    i = 0
    rel: dict = {}
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        level = _indent(raw)
        i += 1
        if not line:
            continue
        if line.startswith("///"):
            doc.append(line[3:].strip())
            continue
        m = _OBJECT.match(line)
        if m and m.group(1) == "table" and level == 0:
            table = _unquote(m.group(2))
            tables.setdefault(table, [])
            doc = []
            continue
        if m and m.group(1) == "relationship" and level == 0:
            rel = {}
            while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) >= 1):
                e = _REL_END.match(lines[i])
                if e:
                    rel[e.group(1)] = (_unquote(e.group(2)), _unquote(e.group(3)))
                i += 1
            if "fromColumn" in rel and "toColumn" in rel:
                rels.append((*rel["fromColumn"], *rel["toColumn"]))
            doc = []
            continue
        if m and table is not None and m.group(1) in ("measure", "column") and level == 1:
            name = _unquote(m.group(2))
            expr = [(m.group(4) or "").strip()] if m.group(3) else []
            props: dict[str, str] = {}
            fenced = expr == ["```"]
            if fenced:
                expr = []
            while i < len(lines):
                nxt = lines[i]
                if not nxt.strip():
                    if fenced or (expr and i + 1 < len(lines) and _indent(lines[i + 1]) >= 3):
                        expr.append("")
                    i += 1
                    continue
                lv = _indent(nxt)
                if fenced:
                    if nxt.strip() == "```":
                        fenced = False
                    else:
                        expr.append(nxt.strip())
                    i += 1
                    continue
                if lv >= 3 and m.group(3) is not None and not props:
                    expr.append(nxt.strip())                 # a formula continued on deeper-indented lines
                    i += 1
                    continue
                if lv == 2:
                    k, sep, v = nxt.strip().partition(":")
                    if sep and re.fullmatch(r"[A-Za-z]+", k.strip()):
                        props[k.strip()] = v.strip()
                    i += 1
                    continue
                if lv >= 3:
                    i += 1
                    continue
                break
            dax = "\n".join(x for x in expr).strip()
            if m.group(1) == "measure":
                measures.append((table, name, dax, props.get("formatString", "").strip('"'), " ".join(doc)))
            else:
                tables[table].append((name, props.get("dataType", "")))
            doc = []
            continue
        if level <= 1:
            doc = []
    return {"tables": tables, "measures": measures, "relationships": rels}


def _from_tmsl(data: dict) -> dict:
    model = data.get("model") or data
    tables: dict[str, list] = {}
    measures: list[tuple] = []
    for t in model.get("tables") or []:
        tables[t["name"]] = [(c["name"], c.get("dataType", "")) for c in t.get("columns") or [] if c.get("type") != "rowNumber"]
        for m in t.get("measures") or []:
            expr = m.get("expression")
            measures.append((t["name"], m["name"], "\n".join(expr) if isinstance(expr, list) else str(expr or ""),
                             m.get("formatString", ""), m.get("description", "") or ""))
    rels = [(r.get("fromTable"), r.get("fromColumn"), r.get("toTable"), r.get("toColumn")) for r in model.get("relationships") or []]
    return {"tables": tables, "measures": measures, "relationships": rels}


def _project_model_dir(path: Path) -> Path:
    """The semantic-model folder of a project, given the .pbip file, the project folder or the model folder."""
    path = Path(path)
    root = path.parent if path.is_file() else path
    if root.name.lower().endswith(".semanticmodel"):
        return root
    found = sorted(p for p in root.glob("*.SemanticModel") if p.is_dir())
    if path.is_file():
        same = [p for p in found if p.name.lower() == (path.stem + ".semanticmodel").lower()]
        found = same or found
    if not found:
        raise PbiFileError("no semantic model folder (*.SemanticModel) next to this project file")
    return found[0]


def read_project(path: Path) -> dict:
    folder = _project_model_dir(path)
    out = {"tables": {}, "measures": [], "relationships": []}
    tmdl = sorted((folder / "definition").rglob("*.tmdl")) if (folder / "definition").is_dir() else []
    if tmdl:
        for f in tmdl:
            part = parse_tmdl(f.read_text(encoding="utf-8-sig", errors="replace"))
            for t, cols in part["tables"].items():
                out["tables"].setdefault(t, []).extend(cols)
            out["measures"] += part["measures"]
            out["relationships"] += part["relationships"]
    elif (folder / "model.bim").is_file():
        out = _from_tmsl(json.loads((folder / "model.bim").read_text(encoding="utf-8-sig")))
    else:
        raise PbiFileError("the project has no model definition (neither definition/*.tmdl nor model.bim)")
    return {**out, "name": folder.name.rsplit(".", 1)[0], "format": "pbip", "data": False}


def _ray(path: Path):
    try:
        from pbixray import PBIXRay
    except ImportError:
        raise PbiFileError("reading a .pbix without Power BI Desktop needs the 'pbixray' package "
                           "(pip install tharavu-labs[powerbi-files])") from None
    try:
        return PBIXRay(str(path))
    except Exception as e:
        raise PbiFileError(f"the file could not be read ({type(e).__name__}: {str(e)[:160]}). A report that connects "
                           "live to a dataset elsewhere has no model inside") from None


def read_pbix(path: Path) -> dict:
    ray = _ray(path)
    tables: dict[str, list] = {}
    try:
        schema = ray.schema
        for _, row in schema.iterrows():
            tables.setdefault(str(row["TableName"]), []).append((str(row["ColumnName"]), str(row.get("PandasDataType", ""))))
    except Exception:
        for t in list(ray.tables):
            tables.setdefault(str(t), [])
    measures = []
    try:
        dm = ray.dax_measures
        for _, row in dm.iterrows():
            measures.append((str(row.get("TableName", "")), str(row.get("Name", "")), str(row.get("Expression", "") or ""),
                             str(row.get("FormatString", "") or "") if "FormatString" in dm.columns else "",
                             str(row.get("Description", "") or "") if "Description" in dm.columns else ""))
    except Exception:
        pass
    rels = []
    try:
        for _, row in ray.relationships.iterrows():
            if row.get("FromTableName") and row.get("ToTableName"):
                rels.append((str(row["FromTableName"]), str(row["FromColumnName"]), str(row["ToTableName"]), str(row["ToColumnName"])))
    except Exception:
        pass
    hidden = {t for t in tables if t.startswith(("DateTableTemplate_", "LocalDateTable_"))}
    return {"tables": {t: c for t, c in tables.items() if t not in hidden}, "measures": measures,
            "relationships": [r for r in rels if r[0] not in hidden and r[2] not in hidden],
            "name": Path(path).stem, "format": "pbix", "data": True}


def read_model(path: Path) -> dict:
    """The semantic model in a Power BI file: {"name", "format", "data": rows available?, "tables": {name: [(column,
    type)]}, "measures": [(table, name, dax, format, description)], "relationships": [(from_table, from_column,
    to_table, to_column)]}."""
    path = Path(path)
    ext = path.suffix.lower()
    if path.is_dir() or ext == ".pbip":
        return read_project(path)
    if ext in (".pbix", ".pbit"):
        return read_pbix(path)
    if ext == ".tmdl":
        return {**parse_tmdl(path.read_text(encoding="utf-8-sig", errors="replace")), "name": path.stem, "format": "tmdl", "data": False}
    if ext == ".bim":
        return {**_from_tmsl(json.loads(path.read_text(encoding="utf-8-sig"))), "name": path.stem, "format": "bim", "data": False}
    raise PbiFileError("give a .pbix file, a .pbip project, or a model file (.tmdl, .bim)")


def table_rows(path: Path, table: str) -> pa.Table:
    """The rows of one table stored in a .pbix (imported data). Not available for projects (they hold no data)."""
    path = Path(path)
    if path.suffix.lower() not in (".pbix", ".pbit"):
        raise PbiFileError("only a .pbix holds the data itself; a project (.pbip) holds the model's definition")
    ray = _ray(path)
    names = {str(t).lower(): str(t) for t in ray.tables}
    if table.lower() not in names:
        raise PbiFileError(f"there is no table '{table}' in {path.name} (tables: {', '.join(sorted(names.values())[:20])})")
    try:
        df = ray.get_table(names[table.lower()])
    except Exception as e:
        raise PbiFileError(f"the rows of '{table}' could not be read ({type(e).__name__}): the table may be a "
                           "DirectQuery table, whose rows are not stored in the file") from None
    return pa.Table.from_pandas(df, preserve_index=False)
