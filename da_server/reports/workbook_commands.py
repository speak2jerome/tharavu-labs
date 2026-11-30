"""`da workbook …`: Excel workbooks with formulas, built from a spec, calculated and checked."""
from __future__ import annotations

import json

from .. import config, guides
from ..commands import Arg, command, fail, ok, rows_table
from . import workbook

guides.register("workbook", workbook.GUIDE)


def _loader(ref: str, limit: int):
    from ..engine import engine, jsonable
    table, _ = engine().run(f"SELECT * FROM {ref} LIMIT {int(limit)}")
    cols = table.column_names
    return cols, ([[jsonable(v) for v in r] for r in zip(*[c.to_pylist() for c in table.columns])] if cols else [])


def _problems(errors: list[str]) -> dict:
    more = f" (and {len(errors) - 14} more)" if len(errors) > 14 else ""
    return {"ok": False, "error": f"the workbook spec has {len(errors)} problem(s){more}", "text": "\n".join(f"- {e}" for e in errors[:14]),
            "hint": "fix these in the spec file and run the command again; da workbook guide shows the format"}


def _report(chk: dict) -> tuple[list[str], dict | None, str | None]:
    """A check as notes, a table of error cells, and a hint."""
    notes = list(chk["notes"])
    if chk["by"]:
        notes.insert(0, f"calculated by {chk['by']}" + ("; the values are stored in the file" if chk["stored"] else ""))
    named = [f"{n} = {v['value']:,.6g}" if isinstance(v["value"], (int, float)) and not isinstance(v["value"], bool) else f"{n} = {v['value']}"
             for n, v in chk["names"].items() if v["value"] is not None]
    if named:
        notes.append("named cells — " + "; ".join(named[:14]))
    table = rows_table(["cell", "error", "formula"], [[e["cell"], e["value"], e["formula"]] for e in chk["errors"][:30]]) if chk["errors"] else None
    hint = ("fix the formulas that end in an error (a #REF! is a reference to something that is not there, #NAME? a misspelt function or "
            "name, #DIV/0! a division by an empty or zero cell: wrap it in IFERROR or fix the input)") if chk["errors"] else None
    return notes, table, hint


@command("workbook guide", "How to describe an Excel workbook that calculates: tables, calculated columns, named inputs, "
                           "formulas, grids, charts; and the rules for a workbook that can be trusted.", group="Deliver")
def cmd_guide() -> dict:
    return ok("guide: workbook", text=workbook.GUIDE)


@command("workbook build", "Build an Excel workbook from a JSON spec: data as tables, formulas over them, named inputs, charts. "
                           "It is then calculated and checked: formulas that end in an error are listed with their cells.",
         [Arg("spec", "workspace path to the spec, e.g. outputs/fee_model.json"),
          Arg("--out", "target .xlsx (default: next to the spec, same name)", required=False)],
         group="Deliver", examples=["da workbook build outputs/fee_model.json"])
def cmd_build(spec: str, out: str | None = None) -> dict:
    f = config.in_workspace(spec, must_exist=True)
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return fail(f"{spec} is not valid JSON: {e}", "fix the JSON (quotes, commas, brackets) and run the command again")
    target = config.in_workspace(out) if out else f.with_suffix(".xlsx")
    if target.suffix.lower() != ".xlsx":
        return fail("--out must be an .xlsx file")
    try:
        res = workbook.build_workbook(data, config.WORKSPACE, target, _loader)
    except workbook.WorkbookSpecError as e:
        return _problems(e.errors)
    except PermissionError:
        return fail(f"{config.rel(target)} could not be written: it is probably open in Excel", "close it there, or build to another file with --out")
    chk = workbook.check_workbook(target)
    notes, table, hint = _report(chk)
    notes = [f"warning: {w}" for w in res["warnings"]] + notes
    what = (f"{res['sheets']} sheet(s), {res['tables']} table(s), {res['formulas']} formula(s), {res['charts']} chart(s)"
            + (f", {len(chk['errors'])} formula(s) end in an error" if chk["errors"] else ", no formula ends in an error" if chk["by"] else ""))
    return ok(f"workbook built: {what}", saved=[res["path"]], notes=notes, table=table,
              hint=hint or f"compare the named results with your analysis; da workbook read {res['path']} --sheet <name> shows any range")


@command("workbook check", "Check an Excel workbook: a spec (is it well formed?) or an .xlsx (calculate it, list the formulas that "
                           "end in an error, show the named results). Works on any workbook, however it was made.",
         [Arg("path", "workspace path to a spec (.json) or a workbook (.xlsx)")], group="Deliver",
         examples=["da workbook check outputs/fee_model.xlsx"])
def cmd_check(path: str) -> dict:
    f = config.in_workspace(path, must_exist=True)
    if f.suffix.lower() == ".json":
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as e:
            return fail(f"{path} is not valid JSON: {e}")
        errors = workbook.validate_spec(data)
        return _problems(errors) if errors else ok(f"the spec is well formed: {len(data['sheets'])} sheet(s)", hint=f"da workbook build {path}")
    if f.suffix.lower() not in (".xlsx", ".xlsm"):
        return fail("give a spec (.json) or a workbook (.xlsx)")
    try:
        chk = workbook.check_workbook(f)
    except PermissionError:
        return fail(f"{path} is open in Excel: close it there first")
    except Exception as e:
        return fail(f"{path} could not be read as a workbook ({type(e).__name__}: {str(e)[:160]})")
    notes, table, hint = _report(chk)
    notes.append("sheets — " + "; ".join(f"{s['name']} ({s['rows']}×{s['columns']}, {s['formulas']} formulas" + (f", {s['charts']} charts" if s["charts"] else "") + ")"
                                         for s in chk["sheets"]))
    summary = f"{chk['formulas']} formula(s)" + (f", {len(chk['errors'])} end in an error" if chk["errors"] else (", none ends in an error" if chk["by"] else ", not calculated"))
    return ok(summary, notes=notes, table=table, hint=hint)


@command("workbook read", "Look into an Excel workbook: the values of a range, and the formula behind each calculated cell.",
         [Arg("path", "workspace path to an .xlsx"), Arg("--sheet", "which sheet (default: the first)", required=False),
          Arg("--cells", "a range such as A1:F20 (default: the top of the sheet)", required=False)],
         group="Deliver", examples=["da workbook read outputs/fee_model.xlsx --sheet Summary --cells A1:C12"])
def cmd_read(path: str, sheet: str | None = None, cells: str | None = None) -> dict:
    f = config.in_workspace(path, must_exist=True)
    if f.suffix.lower() not in (".xlsx", ".xlsm"):
        return fail("give a workbook (.xlsx)", "a CSV or Parquet file is a table: da sql \"SELECT * FROM '<path>'\"")
    try:
        r = workbook.read_workbook(f, sheet, cells)
    except ValueError as e:
        return fail(str(e))
    except Exception as e:
        return fail(f"{path} could not be read ({type(e).__name__}: {str(e)[:160]})")
    notes = [f"{a}: {fm}" + (f"  → {v}" if v is not None else "  (not calculated yet: da workbook check)") for a, fm, v in r["formulas"][:40]]
    return ok(f"{r['sheet']}!{r['range']} ({r['size'][0]} rows × {r['size'][1]} columns in the sheet; sheets: {', '.join(r['sheets'])})",
              table=rows_table(r["columns"], r["rows"]), notes=notes)
