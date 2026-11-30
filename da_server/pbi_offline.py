"""Power BI where there is no Power BI Desktop: macOS, Linux, a Windows machine without it, or `powerbi: files`.

Power BI Desktop is a Windows program, and building or rendering a report needs it. Reading one does not: a .pbix
or a .pbip project holds the model (tables, columns, relationships, measures with their DAX), a .pbix also holds
the imported rows, and both hold the pages and what each visual shows. So here the `da pbi …` commands work on the
file instead of on a window:

| Command | With Power BI Desktop | Here |
|---|---|---|
| `pbi status`, `pbi guide` | the open report | what can be read, which report files are in the workspace |
| `pbi inspect <file>` | pages and visuals, from the file | the same, plus the model |
| `pbi open <file>` | opens it in Power BI Desktop | makes it the current report, read from the file |
| `pbi model`, `pbi layout` | from the open report | from the file |
| `pbi dax "EVALUATE 'Table'"`, `pbi.<Table>` in SQL | any DAX | a table's stored rows (.pbix); other DAX is not evaluated |
| measures as numbers | `pbi dax` | `da sem import-pbi <file>`, then `da sem query` (simple DAX is turned into SQL) |
| `pbi new/table/measure/relationship/page/visual/save/refresh/shot/read/convert/attach/run`, `model call` | yes | no: says so, and what to build instead |

What to build instead of a report: the numbers as definitions in the semantic layer, and the pages as an Excel
workbook with charts and live formulas, an HTML or Word report, or slides. Nothing pretends to be Power BI.
"""
from __future__ import annotations

import json
import time
import zipfile
from pathlib import Path

from . import config, hostos

_seen: tuple[float, str | None] = (0.0, None)


def reason(fresh: bool = False) -> str | None:
    """Why Power BI Desktop cannot be used here, or None when it can."""
    global _seen
    if not fresh and time.time() - _seen[0] < 60:
        return _seen[1]
    why = None
    if str(config.settings().get("powerbi") or "auto") == "files":
        why = "Power BI Desktop is switched off in the settings (powerbi: files)"
    elif not hostos.IS_WIN:
        why = f"Power BI Desktop runs on Windows only, and this is {hostos.NAME}"
    elif hostos.powerbi_desktop() is None:
        why = "Power BI Desktop is not installed on this computer"
    else:
        try:
            import importlib.util
            if importlib.util.find_spec("pbidriver") is None:
                why = "the Power BI driver (pbidriver) is not installed: pip install tharavu-labs[powerbi]"
        except (ImportError, ValueError):
            why = "the Power BI driver (pbidriver) is not installed"
    _seen = (time.time(), why)
    return why


def active() -> bool:
    return reason() is not None


def forget() -> None:
    global _seen
    _seen = (0.0, None)


# ---------------------------------------------------------------------------------------------- the current file
def _state() -> Path:
    return config.STATE / "runtime" / "powerbi_file.json"


def current() -> dict | None:
    try:
        rec = json.loads(_state().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if Path(rec.get("file", "")).exists() else None


def _set(rec: dict | None) -> None:
    _state().parent.mkdir(parents=True, exist_ok=True)
    if rec is None:
        _state().unlink(missing_ok=True)
    else:
        _state().write_text(json.dumps(rec, indent=1), encoding="utf-8")


def report_files(limit: int = 40) -> list[Path]:
    ws = config.WORKSPACE
    found = []
    for pattern in ("*.pbix", "*.pbip"):
        for f in ws.rglob(pattern):
            if any(part.startswith(".") for part in f.relative_to(ws).parts):
                continue
            found.append(f)
            if len(found) >= limit:
                return sorted(found)
    return sorted(found)


# ---------------------------------------------------------------------------------------------- pages and visuals
def _visual(config_json: dict, hidden: bool = False) -> dict:
    sv = config_json.get("singleVisual") or config_json.get("visual") or {}
    vtype = sv.get("visualType") or ("group" if "singleVisualGroup" in config_json or "visualGroup" in config_json else "?")
    fields: dict[str, list[str]] = {}
    proj = sv.get("projections") or {}
    if isinstance(proj, dict):
        for role, items in proj.items():
            fields[role] = [str(i.get("queryRef") or "") for i in items or [] if isinstance(i, dict) and i.get("queryRef")]
    state = (sv.get("query") or {}).get("queryState") or {}                      # the newer report format
    for role, part in state.items():
        names = []
        for p in (part or {}).get("projections") or []:
            ref = p.get("queryRef") or p.get("nativeQueryRef")
            if ref:
                names.append(str(ref))
        if names:
            fields[role] = names
    title = None
    for holder in (sv.get("vcObjects") or {}, (sv.get("visualContainerObjects") or {})):
        for t in holder.get("title") or []:
            lit = (((t.get("properties") or {}).get("text") or {}).get("expr") or {}).get("Literal") or {}
            if lit.get("Value"):
                title = str(lit["Value"]).strip("'")
    return {"type": vtype, "title": title, "fields": fields, "hidden": hidden}


def _from_layout(layout: dict) -> list[dict]:
    pages = []
    for s in layout.get("sections") or []:
        visuals = []
        for vc in s.get("visualContainers") or []:
            try:
                cfg = json.loads(vc.get("config") or "{}")
            except ValueError:
                cfg = {}
            visuals.append(_visual(cfg))
        hidden = False
        try:
            hidden = json.loads(s.get("config") or "{}").get("visibility") == 1
        except ValueError:
            pass
        pages.append({"name": s.get("name"), "displayName": s.get("displayName") or s.get("name"), "hidden": hidden, "visuals": visuals})
    return pages


def inventory(f: Path) -> dict:
    """Pages and visuals of a report, read from the file: {"pages": [{"displayName", "hidden", "visuals": [{"type",
    "title", "fields": {role: [names]}}]}]} (the shape pbidriver's own inventory has)."""
    f = Path(f)
    try:
        if f.suffix.lower() in (".pbix", ".pbit"):
            with zipfile.ZipFile(f) as z:
                names = z.namelist()
                if "Report/Layout" in names:
                    raw = z.read("Report/Layout")
                    for enc in ("utf-16-le", "utf-8-sig"):
                        try:
                            return {"ok": True, "pages": _from_layout(json.loads(raw.decode(enc)))}
                        except (UnicodeDecodeError, ValueError):
                            continue
                pages = _from_definition_zip(z, names)
                if pages:
                    return {"ok": True, "pages": pages}
            return {"ok": False, "error": "the file has no report layout that can be read", "pages": []}
        root = f.parent if f.is_file() else f
        report = next((p for p in sorted(root.glob("*.Report")) if p.is_dir() and (not f.is_file() or p.name.lower() == f.stem.lower() + ".report")),
                      None) or next((p for p in sorted(root.glob("*.Report")) if p.is_dir()), None)
        if report is None:
            return {"ok": False, "error": "no report folder (*.Report) next to the project file", "pages": []}
        if (report / "report.json").is_file():
            return {"ok": True, "pages": _from_layout(json.loads((report / "report.json").read_text(encoding="utf-8-sig")))}
        pages_dir = report / "definition" / "pages"
        pages = []
        order = []
        try:
            order = json.loads((pages_dir / "pages.json").read_text(encoding="utf-8-sig")).get("pageOrder") or []
        except (OSError, ValueError):
            pass
        folders = [pages_dir / n for n in order if (pages_dir / n).is_dir()] or sorted(p for p in pages_dir.glob("*") if p.is_dir())
        for folder in folders:
            try:
                meta = json.loads((folder / "page.json").read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                meta = {}
            visuals = []
            for vf in sorted((folder / "visuals").glob("*/visual.json")):
                try:
                    v = json.loads(vf.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                visuals.append(_visual(v, bool(v.get("isHidden"))))
            pages.append({"name": folder.name, "displayName": meta.get("displayName") or folder.name,
                          "hidden": meta.get("visibility") == "HiddenInViewMode", "visuals": visuals})
        return {"ok": bool(pages), "pages": pages, **({} if pages else {"error": "the project has no pages"})}
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:160]}", "pages": []}


def _from_definition_zip(z: zipfile.ZipFile, names: list[str]) -> list[dict]:
    """The newer report format inside a .pbix: Report/definition/pages/<id>/page.json and visuals/<id>/visual.json."""
    pages: dict[str, dict] = {}
    for n in names:
        parts = n.split("/")
        if len(parts) >= 5 and parts[:3] == ["Report", "definition", "pages"]:
            pid = parts[3]
            page = pages.setdefault(pid, {"name": pid, "displayName": pid, "hidden": False, "visuals": []})
            try:
                data = json.loads(z.read(n).decode("utf-8-sig"))
            except (ValueError, UnicodeDecodeError):
                continue
            if parts[4] == "page.json":
                page["displayName"] = data.get("displayName") or pid
                page["hidden"] = data.get("visibility") == "HiddenInViewMode"
            elif parts[-1] == "visual.json":
                page["visuals"].append(_visual(data, bool(data.get("isHidden"))))
    return list(pages.values())


# ---------------------------------------------------------------------------------------------- the model
def model(f: Path | None = None) -> dict:
    """The model of the current (or the given) file in the shape powerbi._model() has."""
    from . import pbi_files
    if f is None:
        cur = current()
        if cur is None:
            raise FileNotFoundError("no Power BI report is the current one: da pbi open <file .pbix or .pbip>")
        f = Path(cur["file"])
    m = pbi_files.read_model(f)
    return {"tables": m["tables"], "measures": [(t, n, " ".join(str(dax).split())) for t, n, dax, *_ in m["measures"]],
            "relationships": [f"{a}[{b}] -> {c}[{d}]" for a, b, c, d in m["relationships"]], "data": bool(m.get("data")), "name": m.get("name")}


def table(name: str):
    """Rows of one table of the current report, from the file (a .pbix), or from the project's own data files."""
    import pyarrow.parquet as pq

    from . import pbi_files
    cur = current()
    if cur is None:
        raise FileNotFoundError("no Power BI report is the current one: da pbi open <file .pbix or .pbip>")
    f = Path(cur["file"])
    if f.suffix.lower() in (".pbix", ".pbit"):
        return pbi_files.table_rows(f, name)
    slug = "".join(ch if ch.isalnum() else "_" for ch in name).strip("_")
    for cand in (f.parent / "data" / f"{slug}.parquet", f.parent / "data" / f"{slug.lower()}.parquet"):
        if cand.is_file():                                     # a project this application built keeps its data beside it
            return pq.read_table(cand)
    raise pbi_files.PbiFileError(f"a project (.pbip) holds the model's definition, not the rows of '{name}': the rows are wherever its "
                                 "queries read them from")


# ---------------------------------------------------------------------------------------------- the commands
INSTEAD = ("what can be built here instead: the numbers as definitions (da sem define …, da sem query), and the pages as an Excel "
           "workbook with charts and live formulas (da workbook guide), a report (da document guide) or slides (da deck guide). "
           "Say plainly that it is not a Power BI report and why")
ROUTES = {
    "pbi new": "a new Power BI report cannot be created here. " + INSTEAD,
    "pbi table": "data cannot be loaded into a Power BI model here: keep the table in the cache (da sql … --as <name>) and "
                 "describe it as a dataset (da sem define dataset …)",
    "pbi measure": "a DAX measure cannot be added here: define it once as a metric instead (da sem define metric <name> --expr \"<SQL "
                   "aggregate>\" --dataset <dataset>); da sem query then uses it everywhere",
    "pbi relationship": "relationships live in the semantic layer here: da sem define dataset <name> --join \"<other>: {this}.key = {to}.key\"",
    "pbi page": "report pages cannot be built here. " + INSTEAD,
    "pbi visual": "visuals cannot be built here. " + INSTEAD,
    "pbi save": "there is nothing to save: the report is read from its file and not changed",
    "pbi refresh": "a model can only be refreshed in Power BI Desktop; the rows stored in the file are read as they are",
    "pbi shot": "a page cannot be drawn without Power BI Desktop: da pbi layout says what each page shows; da sem query gives the numbers",
    "pbi read": "the numbers behind the visuals need Power BI Desktop. Here: da sem import-pbi <file>, then da sem query for the measures "
                "the visuals use (da pbi layout lists them)",
    "pbi convert": "a project copy is made by Power BI Desktop; here the .pbix is read as it is (da pbi model, da sem import-pbi)",
    "pbi attach": "there is no Power BI window to attach to here: da pbi open <file> reads a report from its file",
    "pbi run": "pbidriver drives Power BI Desktop, which is not available here",
    "model help": "the Power BI Modeling MCP needs Power BI Desktop, which is not available here: da pbi model reads the model from the file",
    "model call": "the Power BI Modeling MCP needs Power BI Desktop, which is not available here: da pbi model reads the model from the file",
}

GUIDE = """\
# Power BI on this computer: reading reports from their files

Power BI Desktop is not available here ({why}). A report cannot be built, refreshed or drawn, and nothing here
pretends otherwise. A report the user has can still be read, and its logic reused:

| You want | Do |
|---|---|
| What a report contains | `da pbi inspect <file>`: pages, visuals, the fields they use, tables, measures |
| Work with one report | `da pbi open <file>`, then `da pbi model` (tables, measures with their DAX, relationships), `da pbi layout` (pages) |
| A table's rows | `da sql "SELECT … FROM pbi.<Table>"` or `da pbi dax "EVALUATE 'Table'"`: the rows stored in a .pbix |
| The report's measures as numbers | `da sem import-pbi <file>`: tables become datasets, columns dimensions, measures metrics (simple DAX is turned into SQL, the rest is kept as text and marked); then `da sem query "<metric>" --by <dimension>` |
| A measure whose DAX was not converted | read its DAX in `da pbi model`, write the SQL yourself against `pbi.<Table>`, and say that you did |

A .pbip project holds definitions only, not rows: its numbers come from wherever its queries read.
A .pbix that connects live to a dataset elsewhere has no model inside.

## When the user asks for a Power BI report

Say that Power BI Desktop is not available on this computer and what they get instead, then build that:

- the measures, once: `da sem define metric …` (they then mean the same in every answer);
- an interactive workbook: `da workbook guide` (tables, formulas that recalculate, charts, a summary sheet);
- a report to read: `da document guide` (Word, PDF, HTML); or slides: `da deck guide`.

A .pbip project made here would be untested guesswork, so none is written.
"""


def _lines(inv: dict) -> list[str]:
    from . import powerbi
    return powerbi._inventory_lines(inv)


def _rel(f: Path | str) -> str:
    try:
        return config.rel(Path(f))
    except Exception:  # noqa: BLE001
        return str(f)


def status() -> dict:
    from .commands import ok
    why = reason()
    cur = current()
    files = report_files()
    lines = [f"Power BI Desktop: not available ({why}). Reports are read from their files."]
    if cur:
        lines.append(f"current report: {_rel(cur['file'])} (read from the file; nothing is changed)")
    if files:
        lines.append("report files in the workspace: " + ", ".join(_rel(f) for f in files[:12]) + (f", +{len(files) - 12} more" if len(files) > 12 else ""))
    else:
        lines.append("no .pbix or .pbip files in the workspace")
    return ok("a report is read from its file" if cur else "no report is the current one", text="\n".join(lines),
              hint="da pbi guide says what works here; da pbi open <file> makes a report the current one")


def inspect(path: str) -> dict:
    from . import pbi_files
    from .commands import fail, ok
    f = config.in_workspace(path, must_exist=True)
    if f.suffix.lower() not in (".pbix", ".pbip", ".pbit"):
        return fail("give a .pbix or .pbip file")
    inv = inventory(f)
    lines = _lines(inv)
    try:
        m = pbi_files.read_model(f)
        lines += [f"table {t}: " + ", ".join(c for c, _ in cols[:24]) + (f", +{len(cols) - 24} more" if len(cols) > 24 else "")
                  for t, cols in list(m["tables"].items())[:40]]
        lines += [f"measure {t}[{n}] = {' '.join(str(dax).split())[:200]}" for t, n, dax, *_ in m["measures"][:60]]
        counts = f", {len(m['tables'])} table(s), {len(m['measures'])} measure(s)"
    except pbi_files.PbiFileError as e:
        lines.append(f"model: {e}")
        counts = ""
    if not lines:
        return fail(f"could not read the contents of {f.name}: {inv.get('error') or 'nothing found'}")
    n_vis = sum(len(p.get("visuals") or []) for p in inv.get("pages") or [])
    return ok(f"{f.name}: {len(inv.get('pages') or [])} page(s), {n_vis} visual(s){counts}", text="\n".join(lines),
              hint=f'da pbi open "{_rel(f)}" makes it the current report; da sem import-pbi "{_rel(f)}" makes its measures usable')


def open_(path: str) -> dict:
    from . import pbi_files
    from .commands import fail, ok
    f = config.in_workspace(path, must_exist=True)
    if f.suffix.lower() not in (".pbix", ".pbip", ".pbit"):
        return fail("give a .pbix or .pbip file")
    try:
        m = pbi_files.read_model(f)
    except pbi_files.PbiFileError as e:
        return fail(f"{f.name} could not be read: {e}")
    _set({"file": str(f), "kind": "file", "opened": time.time()})
    pages = len(inventory(f).get("pages") or [])
    rows = "its tables are readable as pbi.<Table> in SQL" if m.get("data") else "it holds definitions only, no rows"
    return ok(f"{f.name} is the current report, read from its file: {len(m['tables'])} table(s), {len(m['measures'])} measure(s), "
              f"{pages} page(s); {rows}",
              notes=[f"Power BI Desktop is not available here ({reason()}): the report is read, not opened or changed"],
              hint=f'da pbi model shows the model; da sem import-pbi "{_rel(f)}" turns its measures into metrics you can query')


def close() -> dict:
    from .commands import ok
    had = current()
    _set(None)
    return ok("let go of the report" if had else "no report was the current one")


def model_cmd() -> dict:
    from .commands import ok
    m = model()
    lines = [f"table {t}: " + ", ".join(f"{c} ({ty})" if ty else c for c, ty in cols) for t, cols in m["tables"].items()]
    lines += [f"measure {t}[{n}] = {dax}" for t, n, dax in m["measures"]]
    lines += [f"relationship {r}" for r in m["relationships"]]
    return ok(f"{len(m['tables'])} table(s), {len(m['measures'])} measure(s), {len(m['relationships'])} relationship(s), read from the file",
              text="\n".join(lines) or "the model is empty",
              hint=None if not m["measures"] else "the measures as numbers: da sem import-pbi <file>, then da sem query")


def layout() -> dict:
    from .commands import fail, ok
    cur = current()
    if cur is None:
        return fail("no Power BI report is the current one", "da pbi open <file .pbix or .pbip>")
    inv = inventory(Path(cur["file"]))
    lines = _lines(inv)
    if not lines:
        return fail(f"the pages could not be read: {inv.get('error') or 'none found'}")
    return ok(f"{len(lines)} page(s), read from the file", text="\n".join(lines))


def dax(query: str | None, as_name: str | None = None, rows: int | None = None) -> dict:
    """Only what needs no DAX engine: EVALUATE 'Table' (the stored rows)."""
    import re

    from .commands import fail, ok, table_result
    from .engine import NAME_RE, engine
    q = (query or "").strip().rstrip(";").strip()
    m = re.fullmatch(r"(?is)EVALUATE\s+(?:'([^']+)'|([A-Za-z_][\w ]*?))", q)
    if not m:
        return fail("DAX cannot be evaluated without Power BI Desktop (" + (reason() or "") + ")",
                    "the rows of a table: da pbi dax \"EVALUATE 'Table'\" or pbi.<Table> in da sql. A measure as a number: "
                    "da sem import-pbi <file>, then da sem query \"<metric>\" --by <dimension>")
    t = table(m.group(1) or m.group(2))
    extra = {}
    if as_name:
        if not NAME_RE.match(as_name.lower()):
            return fail(f"invalid cache table name '{as_name}'")
        engine().store_table(as_name.lower(), t, source="pbi", kind="pull", query=q)
        extra["saved_table"] = f"cache.{as_name.lower()}"
    return ok(f"{t.num_rows:,} row(s) × {t.num_columns} column(s), the rows stored in the file", table=table_result(t, rows), **extra)


READS = ("pbi status", "pbi guide", "pbi inspect", "pbi open", "pbi close", "pbi detach", "pbi model", "pbi layout", "pbi dax")


def handle(name: str, kwargs: dict | None) -> dict | None:
    """The answer to a Power BI command when Power BI Desktop cannot be used; None when it can (the command runs)."""
    why = reason()
    if why is None:
        return None
    from .commands import fail, ok
    if kwargs is None:                       # the arguments were not acceptable: only an outright "not here" answers that
        return None if name in READS else fail(f"Power BI Desktop is not available here: {why}", ROUTES.get(name) or INSTEAD)
    if name == "pbi status":
        return status()
    if name == "pbi guide":
        return ok("how to work with Power BI reports on this computer", text=GUIDE.format(why=why))
    if name == "pbi inspect":
        return inspect(kwargs.get("path") or "")
    if name == "pbi open":
        return open_(kwargs.get("path") or "")
    if name in ("pbi close", "pbi detach"):
        return close()
    if name == "pbi model":
        return model_cmd()
    if name == "pbi layout":
        return layout()
    if name == "pbi dax":
        return dax(kwargs.get("query"), kwargs.get("as_name"), kwargs.get("rows"))
    return fail(f"Power BI Desktop is not available here: {why}", ROUTES.get(name) or INSTEAD)
