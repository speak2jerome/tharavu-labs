"""Excel workbooks that calculate: built from a spec, formulas resolved, calculated, checked."""
from __future__ import annotations

import copy
import json

import pytest
from openpyxl import load_workbook

from da_server import config
from da_server.reports import convert, workbook


@pytest.fixture(scope="module")
def ws():
    out = config.WORKSPACE / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    (out / "wb_regions.csv").write_text("region,fee_income,target,as_of\nWest,768609,712000,2026-06-30\nEast,362187,398000,2026-06-30\n"
                                        "North,322167,351000,2026-06-30\n", encoding="utf-8")
    return config.WORKSPACE


def spec() -> dict:
    return {"title": "Fee income model", "theme": "ocean", "notes": ["Inputs are on Assumptions, in blue."], "sheets": [
        {"name": "Assumptions", "cells": [
            {"at": "A1", "value": "Assumptions", "style": "title"},
            {"at": "A3", "value": "Growth rate"},
            {"at": "B3", "value": 0.05, "format": "0.0%", "name": "growth", "style": "input", "validation": {"min": -0.5, "max": 1}, "comment": "Board plan"},
            {"at": "A4", "value": "Scenario"}, {"at": "B4", "value": "Base", "validation": {"list": ["Base", "High", "Low"]}}]},
        {"name": "Data", "tables": [{"name": "Fees", "source": "outputs/wb_regions.csv", "formats": {"fee_income": "#,##0", "target": "#,##0"},
                                     "add": [{"name": "Attainment", "formula": "=[@fee_income]/[@target]", "format": "0.0%"},
                                             {"name": "Share", "formula": "=[@fee_income]/SUM([fee_income])", "format": "0.0%"}],
                                     "totals": {"fee_income": "sum", "target": "sum", "Attainment": "=Fees[[#Totals],[fee_income]]/Fees[[#Totals],[target]]"},
                                     "conditional": [{"column": "Attainment", "rule": "<", "value": 1, "style": "bad"},
                                                     {"column": "fee_income", "rule": "databar"}, {"column": "Share", "rule": "top", "value": 1, "style": "good"}]}]},
        {"name": "Summary", "gridlines": False, "tab": "accent", "widths": {"A": 34}, "cells": [
            {"at": "A1", "value": "Fee income model", "style": "title"},
            {"at": "A3", "value": "Total fee income"},
            {"at": "B3", "formula": "=SUM(Fees[fee_income])", "format": "#,##0", "name": "total_fees", "style": "total"},
            {"at": "A4", "value": "Next year at the growth rate"}, {"at": "B4", "formula": "=total_fees*(1+growth)", "format": "#,##0", "name": "next_year"},
            {"at": "A5", "value": "Check: shares add to 100%"}, {"at": "B5", "formula": "=SUM(Fees[Share])", "format": "0.0%", "name": "share_check"}],
         "grids": [{"at": "A8", "header": ["Region", "Fee income", "Next year"], "formats": ["", "#,##0", "#,##0"],
                    "rows": [["West", "=SUMIFS(Fees[fee_income],Fees[region],A{r})", "=B{r}*(1+growth)"],
                             ["East", "=SUMIFS(Fees[fee_income],Fees[region],A{r})", "=B{r}*(1+growth)"]],
                    "total": ["Total", "=SUM(B{first}:B{last})", "=SUM(C{first}:C{last})"]}],
         "charts": [{"type": "bar", "title": "Fee income by region", "at": "E3", "categories": "Fees[region]",
                     "series": [{"name": "Fee income", "values": "Fees[fee_income]"}, {"name": "Target", "values": "Fees[target]"}]},
                    {"type": "pie", "title": "Share", "at": "E22", "categories": "A9:A10", "series": [{"values": "B9:B10"}]}]}]}


def test_the_spec_in_the_guide_is_well_formed():
    text = workbook.GUIDE
    example = json.loads(text[text.index('{"title": "Fee income model"'):text.index("**What goes in a sheet**")].strip())
    assert workbook.validate_spec(example) == [] and workbook.validate_spec(spec()) == []


def test_formulas_are_written_as_plain_ranges_and_everything_is_in_place(ws):
    res = workbook.build_workbook(spec(), ws, ws / "outputs" / "wb_model.xlsx")
    assert res["sheets"] == 4 and res["tables"] == 1 and res["charts"] == 2 and res["formulas"] == 18 and res["warnings"] == []
    assert res["names"] == {"growth": "Assumptions!B3", "total_fees": "Summary!B3", "next_year": "Summary!B4", "share_check": "Summary!B5"}
    wb = load_workbook(ws / "outputs" / "wb_model.xlsx")
    assert wb.sheetnames == ["About", "Assumptions", "Data", "Summary"]
    d, s, a = wb["Data"], wb["Summary"], wb["Assumptions"]
    assert [c.value for c in d[1]] == ["Region", "Fee income", "Target", "As of", "Attainment", "Share"]
    assert d["B2"].value == 768609 and d["B2"].number_format == "#,##0" and str(d["D2"].value)[:10] == "2026-06-30"
    assert d["E2"].value == "=$B2/$C2" and d["F3"].value == "=$B3/SUM($B$2:$B$4)" and d["E2"].number_format == "0.0%"
    assert [c.value for c in d[5]] == ["Total", "=SUM(B2:B4)", "=SUM(C2:C4)", None, "=Data!$B$5/Data!$C$5", None]
    assert d.tables["Fees"].ref == "A1:F4" and d.freeze_panes == "A2" and len(d.conditional_formatting) == 3
    assert s["B3"].value == "=SUM(Data!$B$2:$B$4)" and s["B4"].value == "=total_fees*(1+growth)"
    assert s["B9"].value == "=SUMIFS(Data!$B$2:$B$4,Data!$A$2:$A$4,A9)" and s["C10"].value == "=B10*(1+growth)"
    assert [c.value for c in s[11]][:3] == ["Total", "=SUM(B9:B10)", "=SUM(C9:C10)"]
    assert wb.defined_names["growth"].attr_text == "Assumptions!$B$3" and len(s._charts) == 2
    assert s.sheet_view.showGridLines is False and s.column_dimensions["A"].width == 34
    assert a["B3"].comment.text == "Board plan" and len(a.data_validations.dataValidation) == 2 and a["B3"].font.color.rgb.endswith("1F4E9E")
    assert wb["About"]["A3"].value == "Inputs are on Assumptions, in blue." and wb["About"]["A6"].value == "growth"


def test_the_python_evaluator_agrees_with_the_data(ws):
    workbook.build_workbook(spec(), ws, ws / "outputs" / "wb_calc.xlsx")
    chk = workbook.check_workbook(ws / "outputs" / "wb_calc.xlsx")              # office is "none" in the tests: the Python evaluator runs
    assert chk["formulas"] == 18 and chk["errors"] == [] and not chk["stored"] and "Python" in chk["by"]
    total = 768609 + 362187 + 322167
    assert chk["names"]["total_fees"]["value"] == total and abs(chk["names"]["next_year"]["value"] - total * 1.05) < 1e-6
    assert abs(chk["names"]["share_check"]["value"] - 1.0) < 1e-9 and chk["names"]["growth"]["at"] == "Assumptions!B3"
    assert [s["name"] for s in chk["sheets"]] == ["About", "Assumptions", "Data", "Summary"] and chk["sheets"][3]["charts"] == 2


@pytest.mark.parametrize("mutate,needle", [
    (lambda s: s.update(sheets=[]), '"sheets" must be a non-empty list'),
    (lambda s: s.update(colour=1), "unknown top-level key(s) ['colour']"),
    (lambda s: s.update(theme="neon"), '"theme" must be one of'),
    (lambda s: s["sheets"][0].update(name="Bad/Name"), '"name" is required: up to 31 characters'),
    (lambda s: s["sheets"][1].update(name="assumptions"), "there are two sheets of this name"),
    (lambda s: s["sheets"].append({"name": "Empty"}), "it has nothing in it"),
    (lambda s: s["sheets"][0]["cells"][0].update(at="1A"), 'needs "at": a cell such as "B3"'),
    (lambda s: s["sheets"][0]["cells"][2].update(formula="=1"), 'give "value" or "formula", not both'),
    (lambda s: s["sheets"][2]["cells"][2].update(formula="SUM(A1)"), 'a formula starts with "="'),
    (lambda s: s["sheets"][0]["cells"][2].update(style="shiny"), '"style" must be one of: title, heading'),
    (lambda s: s["sheets"][0]["cells"][2].update(name="B3"), '"name" must be a word such as growth_rate'),
    (lambda s: s["sheets"][2]["cells"][2].update(name="growth"), "the name 'growth' is used twice"),
    (lambda s: s["sheets"][1]["tables"][0].update(name="My Table"), 'needs "name": one word such as Fees'),
    (lambda s: s["sheets"][1]["tables"][0].update(sql="SELECT 1"), "give its data once"),
    (lambda s: s["sheets"][1]["tables"][0]["add"][0].update(formula="[@a]"), "add[0] is a calculated column"),
    (lambda s: s["sheets"][1]["tables"][0]["totals"].update(target="median"), 'totals["target"] is one of'),
    (lambda s: s["sheets"][1]["tables"][0]["conditional"][0].update(rule="~"), "conditional[0] is"),
    (lambda s: s["sheets"][2]["grids"][0]["rows"][0].pop(), "the header and every row must have the same number of cells"),
    (lambda s: s["sheets"][2]["charts"][0].update(type="radar"), 'needs "type": one of column, bar'),
    (lambda s: s["sheets"][2]["charts"][0].pop("categories"), '"categories" is the labels'),
])
def test_a_malformed_spec_is_explained(mutate, needle):
    s = copy.deepcopy(spec())
    mutate(s)
    errors = workbook.validate_spec(s)
    assert any(needle in e for e in errors), errors


@pytest.mark.parametrize("mutate,needle", [
    (lambda s: s["sheets"][1]["tables"][0].update(source="outputs/nope.csv"), "table Fees: data file not found"),
    (lambda s: s["sheets"][1]["tables"][0].update(columns=["region", "revenue"]), "column(s) ['revenue'] are not in the data"),
    (lambda s: s["sheets"][2]["cells"][2].update(formula="=SUM(Fees[revenue])"), "cell B3: table Fees has no column 'revenue' (it has: Region, Fee income"),
    (lambda s: s["sheets"][1]["tables"][0]["add"][0].update(formula="=[@fee_income]/[@budget]"), "column Attainment: table Fees has no column 'budget'"),
    (lambda s: s["sheets"][2]["cells"][2].update(formula="=SUM(Budget!B2:B9)"), "refers to a sheet 'Budget' that is not in this workbook"),
    (lambda s: s["sheets"][2]["cells"][2].update(formula="=SUM(Fees[fee_income]"), "the brackets of the formula do not match"),
    (lambda s: s["sheets"][2]["cells"][2].update(formula="=[@fee_income]*2"), "only works in a table's calculated column"),
    (lambda s: s["sheets"][2]["grids"][0].update(at="A3"), "cell A3 lies inside grid at A3"),
    (lambda s: s["sheets"][1]["tables"][0]["totals"].update(revenue="sum"), "totals names a column 'revenue'"),
    (lambda s: s["sheets"][2]["charts"][0].update(categories="the regions"), 'is neither a table column (Fees[region]) nor a range'),
    (lambda s: s["sheets"][1].update(grids=[{"at": "B3", "rows": [[1, 2]]}]), "table Fees and grid at B3 overlap"),
    (lambda s: s["sheets"][1]["tables"][0]["totals"].clear() or s["sheets"][2]["cells"][2].update(formula="=Fees[[#Totals],[target]]"), "has no totals row"),
])
def test_what_only_the_build_can_see_is_explained_too(ws, mutate, needle):
    s = copy.deepcopy(spec())
    mutate(s)
    assert workbook.validate_spec(s) == []
    with pytest.raises(workbook.WorkbookSpecError) as e:
        workbook.build_workbook(s, ws, ws / "outputs" / "wb_never.xlsx")
    assert any(needle in x for x in e.value.errors), e.value.errors
    assert not (ws / "outputs" / "wb_never.xlsx").exists()


def test_tables_from_the_engine_inline_rows_and_values_as_they_should_be(ws, da):
    assert da("sql", {"query": "SELECT * FROM (VALUES ('West', 10.5), ('East', 4.0)) t(region, amount)", "save_as": "wb_fees"})["ok"]
    s = {"title": "t", "sheets": [
        {"name": "A", "tables": [{"name": "FromCache", "source": "cache.wb_fees", "totals": {"amount": "average"}}]},
        {"name": "B", "tables": [{"name": "FromSql", "sql": "SELECT region, amount * 2 AS double FROM cache.wb_fees ORDER BY 1"}]},
        {"name": "C", "tables": [{"name": "Inline", "at": "B2", "columns": ["when", "n", "text", "flag"],
                                  "rows": [["2026-01-31", "1,234", "007", True], ["2026-02-28", "(5)", "x", False]], "labels": {"n": "Count"}}],
         "cells": [{"at": "H1", "formula": "=SUM(Inline[Count])"}, {"at": "H2", "value": "=SUM(FromCache[amount])"}]}]}
    (ws / "outputs" / "wb_spec.json").write_text(json.dumps(s), encoding="utf-8")
    r = da("workbook build", {"spec": "outputs/wb_spec.json"})
    assert r["ok"] and r["saved"] == ["outputs/wb_spec.xlsx"] and "3 table(s), 3 formula(s)" in r["summary"], r
    wb = load_workbook(ws / "outputs" / "wb_spec.xlsx")
    assert wb["A"]["B2"].value == 10.5 and wb["A"]["B4"].value == "=AVERAGE(B2:B3)" and wb["B"]["B2"].value == 8.0
    c = wb["C"]
    assert [x.value for x in c[2]][1:5] == ["When", "Count", "Text", "Flag"] and c["C3"].value == 1234 and c["C4"].value == -5
    assert c["D3"].value == "007" or c["D3"].value == 7                         # a code that looks like a number: see the note below
    assert str(c["B3"].value)[:10] == "2026-01-31" and c["E3"].value is True
    assert c["H1"].value == "=SUM(C!$C$3:$C$4)" and c["H2"].value == "=SUM(A!$B$2:$B$3)" and c.freeze_panes is None
    chk = da("workbook check", {"path": "outputs/wb_spec.xlsx"})
    assert chk["ok"] and "3 formula(s), none ends in an error" in chk["summary"] and any("sheets — A" in n for n in chk["notes"])
    read = da("workbook read", {"path": "outputs/wb_spec.xlsx", "sheet": "C", "cells": "B2:E4"})
    assert read["ok"] and read["table"]["columns"] == ["row", "B", "C", "D", "E"] and read["table"]["rows"][1][2] == 1234
    assert any(n.startswith("H1: =SUM(") for n in da("workbook read", {"path": "outputs/wb_spec.xlsx", "sheet": "C", "cells": "H1:H2"})["notes"])
    assert not da("workbook read", {"path": "outputs/wb_spec.xlsx", "sheet": "Nope"})["ok"]


def test_errors_in_formulas_are_found_with_their_cells(ws, da):
    s = {"title": "t", "sheets": [{"name": "S", "cells": [
        {"at": "A1", "value": 10}, {"at": "A2", "value": 0}, {"at": "B1", "formula": "=A1/A2"}, {"at": "B2", "formula": "=A1*2", "name": "double"},
        {"at": "B3", "formula": "=NOSUCHFUNCTION(A1)"}]}]}
    (ws / "outputs" / "wb_err.json").write_text(json.dumps(s), encoding="utf-8")
    r = da("workbook build", {"spec": "outputs/wb_err.json"})
    assert r["ok"] and "end in an error" in r["summary"], r
    cells = {row[0]: row[1] for row in r["table"]["rows"]}
    assert cells.get("S!B1") == "#DIV/0!" and "S!B3" in cells and "S!B2" not in cells
    assert any("double = 20" in n for n in r["notes"]) and "#DIV/0!" in r["hint"]


def test_commands_refuse_what_they_should(ws, da):
    (ws / "outputs" / "wb_bad.json").write_text('{"title": "x", "sheets": [', encoding="utf-8")
    assert "not valid JSON" in da("workbook build", {"spec": "outputs/wb_bad.json"})["error"]
    (ws / "outputs" / "wb_empty.json").write_text('{"sheets": []}', encoding="utf-8")
    assert "1 problem" in da("workbook build", {"spec": "outputs/wb_empty.json"})["error"]
    assert "1 problem" in da("workbook check", {"path": "outputs/wb_empty.json"})["error"]
    assert not da("workbook build", {"spec": "../state/settings.json"})["ok"]
    assert not da("workbook check", {"path": "outputs/wb_regions.csv"})["ok"]
    (ws / "outputs" / "wb_ok.json").write_text(json.dumps(spec()), encoding="utf-8")
    assert not da("workbook build", {"spec": "outputs/wb_ok.json", "out": "../escape.xlsx"})["ok"]
    assert "well formed" in da("workbook check", {"path": "outputs/wb_ok.json"})["summary"]
    guide = da("workbook guide", {})["text"]
    assert "Anything derived is a formula" in guide and da("guide", {"topic": "workbook"})["text"] == guide


@pytest.mark.office
def test_excel_calculates_and_stores_the_values(ws):
    config.save_settings({"office": "auto"})
    try:
        if not (convert.available()["excel"] or convert.available()["libreoffice"]):
            pytest.skip("needs Excel or LibreOffice")
        s = spec()
        s["sheets"][2]["cells"].append({"at": "A6", "formula": "=1/0"})
        workbook.build_workbook(s, ws, ws / "outputs" / "wb_excel.xlsx")
        chk = workbook.check_workbook(ws / "outputs" / "wb_excel.xlsx")
        assert chk["stored"] and chk["by"] in ("Excel", "LibreOffice")
        assert [e["cell"] for e in chk["errors"]] == ["Summary!A6"] and chk["errors"][0]["value"] == "#DIV/0!"
        assert chk["names"]["total_fees"]["value"] == 768609 + 362187 + 322167
        wb = load_workbook(ws / "outputs" / "wb_excel.xlsx", data_only=True)     # a program that only reads values sees them
        assert abs(wb["Data"]["E2"].value - 768609 / 712000) < 1e-9 and wb["Summary"]["B9"].value == 768609
    finally:
        config.save_settings({"office": "none"})
