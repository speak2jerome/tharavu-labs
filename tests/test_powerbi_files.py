"""Power BI where there is no Power BI Desktop (R-011.3): macOS, Linux, a Windows machine without it.

The `da pbi …` commands then read the report's file, or say what cannot be done and what to build instead. Nothing
here starts Power BI Desktop: the tests switch it off the way a user can (`powerbi: files`), which takes the same
path as a computer that does not have it.
"""
from __future__ import annotations

import json
import zipfile

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from da_server import commands, config, guides, hostos, pbi_offline, semantic
from da_server.engine import engine

SALES = """table Sales
\tmeasure 'Total Sales' = SUM(Sales[Amount])
\t\tformatString: #,0

\tmeasure 'West Sales' = CALCULATE(SUM(Sales[Amount]), Sales[Region] = "West")

\tmeasure Orders = COUNTROWS(Sales)

\tmeasure 'Sales YTD' = TOTALYTD([Total Sales], 'Calendar'[Date])

\tcolumn Amount
\t\tdataType: double

\tcolumn Region
\t\tdataType: string

\tcolumn BranchKey
\t\tdataType: int64
"""
BRANCH = """table Branch
\tcolumn BranchKey
\t\tdataType: int64
\tcolumn City
\t\tdataType: string
"""
REL = """relationship r1
\tfromColumn: Sales.BranchKey
\ttoColumn: Branch.BranchKey
"""


def visual(vtype: str, title: str | None, **roles) -> dict:
    cfg = {"name": "v", "singleVisual": {"visualType": vtype,
                                         "projections": {role: [{"queryRef": ref} for ref in refs] for role, refs in roles.items()}}}
    if title:
        cfg["singleVisual"]["vcObjects"] = {"title": [{"properties": {"text": {"expr": {"Literal": {"Value": f"'{title}'"}}}}}]}
    return {"config": json.dumps(cfg)}


LAYOUT = {"sections": [
    {"name": "p1", "displayName": "Overview", "visualContainers": [
        visual("card", None, Values=["Sales.Total Sales"]),
        visual("clusteredColumnChart", "Sales by region", Category=["Sales.Region"], Y=["Sales.Total Sales"]),
        visual("slicer", None, Values=["Branch.City"])]},
    {"name": "p2", "displayName": "Detail", "config": json.dumps({"visibility": 1}), "visualContainers": [
        visual("tableEx", None, Values=["Sales.Region", "Sales.Orders"])]}]}


def da(name: str, args: dict | None = None) -> dict:
    return commands.dispatch(name, args or {})


@pytest.fixture()
def project():
    """A project as this application builds them: the model as TMDL, the pages, and the data beside it as Parquet."""
    root = config.DEFAULT_WORKSPACE / "pbi" / "Shop"
    tables = root / "Shop.SemanticModel" / "definition" / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    (tables / "Sales.tmdl").write_text(SALES, encoding="utf-8")
    (tables / "Branch.tmdl").write_text(BRANCH, encoding="utf-8")
    (tables.parent / "relationships.tmdl").write_text(REL, encoding="utf-8")
    (root / "Shop.Report").mkdir(exist_ok=True)
    (root / "Shop.Report" / "report.json").write_text(json.dumps(LAYOUT), encoding="utf-8")
    (root / "Shop.pbip").write_text("{}", encoding="utf-8")
    (root / "data").mkdir(exist_ok=True)
    pq.write_table(pa.table({"Amount": [100.0, 50.0, 25.0], "Region": ["West", "East", "West"], "BranchKey": [1, 1, 2]}), root / "data" / "Sales.parquet")
    pq.write_table(pa.table({"BranchKey": [1, 2], "City": ["Pune", "Kochi"]}), root / "data" / "Branch.parquet")
    return "pbi/Shop/Shop.pbip"


@pytest.fixture()
def files_mode():
    commands.load_optional()
    config.save_settings({"powerbi": "files"})
    pbi_offline.forget()
    yield
    pbi_offline._set(None)
    config.save_settings({"powerbi": "auto"})
    pbi_offline.forget()
    with semantic._lock:
        semantic.db().execute("DELETE FROM definitions")
        semantic.db().execute("DELETE FROM versions")
        semantic.db().commit()


def test_why_power_bi_desktop_is_not_there(monkeypatch):
    config.save_settings({"powerbi": "auto"})
    monkeypatch.setattr(hostos, "IS_WIN", False)
    monkeypatch.setattr(hostos, "NAME", "macOS")
    assert pbi_offline.reason(fresh=True) == "Power BI Desktop runs on Windows only, and this is macOS"
    monkeypatch.setattr(hostos, "IS_WIN", True)
    monkeypatch.setattr(hostos, "powerbi_desktop", lambda: None)
    assert pbi_offline.reason(fresh=True) == "Power BI Desktop is not installed on this computer"
    config.save_settings({"powerbi": "files"})
    assert "switched off in the settings" in pbi_offline.reason(fresh=True)
    config.save_settings({"powerbi": "auto"})
    pbi_offline.forget()


def test_a_report_is_read_from_its_file(files_mode, project):
    s = da("pbi status")
    assert s["ok"] and "not available" in s["text"] and "pbi/Shop/Shop.pbip" in s["text"]

    r = da("pbi inspect", {"path": project})
    assert r["ok"] and r["summary"].startswith("Shop.pbip: 2 page(s), 4 visual(s), 2 table(s), 4 measure(s)"), r
    assert 'page "Overview": ' in r["text"] and "1 clusteredColumnChart" in r["text"] and "Sales.Total Sales" in r["text"]
    assert "titles: Sales by region" in r["text"] and 'page "Detail" (hidden)' in r["text"]
    assert "measure Sales[West Sales] = CALCULATE(SUM(Sales[Amount]), Sales[Region] = \"West\")" in r["text"]

    assert not da("pbi model")["ok"], "nothing is the current report yet"
    o = da("pbi open", {"path": project})
    assert o["ok"] and "read from its file: 2 table(s), 4 measure(s), 2 page(s)" in o["summary"] and "not available here" in o["notes"][0]
    m = da("pbi model")
    assert m["ok"] and "table Sales: Amount (double), Region (string), BranchKey (int64)" in m["text"]
    assert "relationship Sales[BranchKey] -> Branch[BranchKey]" in m["text"] and "measure Sales[Orders] = COUNTROWS(Sales)" in m["text"]
    assert da("pbi layout")["text"].count("page ") == 2
    assert "current report" in da("pbi status")["text"]
    assert "Shop.pbip is the current report, read from its file" in da("status")["text"] or "read from its file" in json.dumps(da("status"))


def test_the_rows_of_a_report_are_usable_in_sql(files_mode, project):
    da("pbi open", {"path": project})
    r = da("sql", {"query": "SELECT b.City, sum(s.Amount) AS amount FROM pbi.Sales s JOIN pbi.Branch b USING (BranchKey) GROUP BY 1 ORDER BY 1"})
    assert r["ok"], r
    assert r["table"]["rows"] == [["Kochi", 25.0], ["Pune", 150.0]]
    d = da("pbi dax", {"query": "EVALUATE 'Sales'", "as_name": "shop_sales"})
    assert d["ok"] and d["table"]["total_rows"] == 3 and d["saved_table"] == "cache.shop_sales"
    engine().drop("shop_sales")
    no = da("pbi dax", {"query": 'EVALUATE SUMMARIZECOLUMNS(Sales[Region], "x", [Total Sales])'})
    assert not no["ok"] and "cannot be evaluated without Power BI Desktop" in no["error"] and "da sem import-pbi" in no["hint"]
    assert not da("pull", {"conn": "pbi", "query": "EVALUATE Sales"})["ok"]


def test_the_reports_measures_become_metrics_that_compute(files_mode, project):
    da("pbi open", {"path": project})
    r = da("sem import-pbi", {"path": project})
    assert r["ok"], r
    q = da("sem query", {"metrics": "total_sales, west_sales, orders", "by": "sales_region"})
    assert q["ok"], q
    assert sorted(q["table"]["rows"]) == [["East", 50.0, None, 1], ["West", 125.0, 125.0, 2]]
    ytd = da("sem query", {"metrics": "sales_ytd"})
    assert not ytd["ok"] and "Power BI measure" in ytd["error"], "DAX that was not converted is never guessed at"


def test_what_needs_power_bi_desktop_says_so_and_what_to_do_instead(files_mode, project):
    for name, args, expect in [("pbi new", {"name": "Fees"}, "da workbook guide"), ("pbi visual", {"type": "card"}, "da workbook guide"),
                               ("pbi measure", {"name": "X", "expression": "1"}, "da sem define metric"),
                               ("pbi table", {"name": "T", "source": "SELECT 1"}, "da sem define dataset"),
                               ("pbi shot", {}, "da pbi layout"), ("pbi read", {}, "da sem import-pbi"), ("pbi attach", {}, "da pbi open"),
                               ("pbi save", {}, "not changed"), ("model call", {"tool": "x"}, "da pbi model")]:
        r = da(name, args)
        assert not r["ok"] and r["error"].startswith("Power BI Desktop is not available here"), (name, r)
        assert expect in r["hint"], (name, r["hint"])
    assert da("pbi close")["ok"]


def test_the_guides_do_not_send_the_analyst_to_commands_that_cannot_work(files_mode):
    start = guides.get("start")
    assert "da pbi attach" not in start and "da guide powerbi" not in start and "da pbi shot" not in guides.get("charts")
    assert "Power BI Desktop is not on this computer" in start and "an Excel workbook: `da workbook guide`" in start
    assert "Read Power BI reports from their files" in start
    assert start.count("Pick the right tool for the job") == 1 and len(start) < 9000, len(start)
    g = da("pbi guide")
    assert g["ok"] and "reading reports from their files" in g["text"] and "da sem import-pbi" in g["text"]
    assert guides.get("powerbi") == g["text"]
    assert "a workbook if the user wants something to filter" in guides.get("workflow")
    assert "stored rows" in guides.get("sql")
    # with Power BI Desktop the pages are as they were
    config.save_settings({"powerbi": "auto"})
    pbi_offline.forget()
    if pbi_offline.reason() is None:
        assert "da pbi attach" in guides.get("start") and "build a Power BI page" in guides.get("charts")


def test_pages_of_the_newer_report_format_and_of_a_pbix(tmp_path):
    root = tmp_path / "New"
    page = root / "New.Report" / "definition" / "pages" / "abc"
    (page / "visuals" / "v1").mkdir(parents=True)
    (page.parent / "pages.json").write_text(json.dumps({"pageOrder": ["abc"]}), encoding="utf-8")
    (page / "page.json").write_text(json.dumps({"displayName": "Summary"}), encoding="utf-8")
    (page / "visuals" / "v1" / "visual.json").write_text(json.dumps({"visual": {"visualType": "lineChart", "query": {"queryState": {
        "Category": {"projections": [{"queryRef": "Calendar.Month"}]}, "Y": {"projections": [{"queryRef": "Sales.Total Sales"}]}}}}}), encoding="utf-8")
    (root / "New.pbip").write_text("{}", encoding="utf-8")
    inv = pbi_offline.inventory(root / "New.pbip")
    assert inv["ok"] and inv["pages"][0]["displayName"] == "Summary"
    assert inv["pages"][0]["visuals"][0] == {"type": "lineChart", "title": None, "hidden": False,
                                             "fields": {"Category": ["Calendar.Month"], "Y": ["Sales.Total Sales"]}}

    pbix = tmp_path / "Old.pbix"
    with zipfile.ZipFile(pbix, "w") as z:
        z.writestr("Report/Layout", json.dumps(LAYOUT).encode("utf-16-le"))
        z.writestr("Version", "1.28")
    inv = pbi_offline.inventory(pbix)
    assert inv["ok"] and [p["displayName"] for p in inv["pages"]] == ["Overview", "Detail"] and inv["pages"][1]["hidden"]
    assert inv["pages"][0]["visuals"][1]["title"] == "Sales by region"
    assert pbi_offline.inventory(tmp_path / "missing.pbix")["ok"] is False
