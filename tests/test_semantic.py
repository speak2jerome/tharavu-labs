"""The semantic layer: definitions that compute, two spaces, versions, and Power BI measures."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from da_server import config, pbi_files, semantic, ui_api
from da_server.commands import dispatch
from da_server.engine import engine


@pytest.fixture(autouse=True)
def clean_layer():
    """Every test starts with an empty layer and the small data set below."""
    with semantic._lock:
        semantic.db().execute("DELETE FROM definitions")
        semantic.db().execute("DELETE FROM versions")
    data = config.DEFAULT_WORKSPACE / "data"
    (data / "sem_txns.csv").write_text(
        "txn_id,branch_code,txn_type,amount,txn_date,status\n"
        "1,B1,fee,100,2026-01-10,posted\n2,B1,fee,50,2026-02-11,posted\n3,B2,fee,200,2026-01-20,posted\n"
        "4,B2,fee_waiver,-20,2026-02-02,posted\n5,B3,fee,70,2026-03-05,posted\n6,B3,interest,999,2026-03-06,posted\n"
        "7,B1,fee,30,2026-04-02,reversed\n", encoding="utf-8")
    (data / "sem_branches.csv").write_text("branch_code,region,opened\nB1,north,2019\nB2,west,2021\nB3,west,2024\n", encoding="utf-8")
    engine().refresh_files(force=True)
    yield
    for f in ("sem_txns.csv", "sem_branches.csv", "sem_dup.csv"):
        (data / f).unlink(missing_ok=True)


def base(space="user"):
    semantic.define(space, "dataset", "branches", {"source": "files.sem_branches", "key": "branch_code"}, "t")
    semantic.define(space, "dataset", "txns", {"source": "files.sem_txns", "time": "txn_date", "filter": "status = 'posted'",
                                               "joins": [{"to": "branches", "on": "{this}.branch_code = {to}.branch_code"}]}, "t")
    semantic.define(space, "dimension", "region", {"dataset": "branches", "expr": "upper(region)"}, "t")
    semantic.define(space, "metric", "fee_income", {"dataset": "txns", "expr": "SUM(amount)", "filter": "txn_type = 'fee'", "unit": "INR",
                                                    "label": "Fee income", "synonyms": ["fees", "commission"]}, "t")
    semantic.define(space, "metric", "waivers", {"dataset": "txns", "expr": "SUM(-amount)", "filter": "txn_type = 'fee_waiver'"}, "t")
    semantic.define(space, "metric", "branch_count", {"dataset": "branches", "expr": "COUNT(*)"}, "t")
    semantic.define(space, "metric", "net_fee_income", {"formula": "{fee_income} - coalesce({waivers}, 0)"}, "t")


def rows(table):
    return [tuple(r.values()) for r in table.to_pylist()]


# ---------------------------------------------------------------------------------------------- computing
def test_a_metric_computes_as_defined():
    base()
    t, plan = semantic.run_query(semantic.Scope(), ["fee_income"])
    assert rows(t) == [(420,)]                       # posted fees only: the reversed fee and the interest are out
    assert plan["by"] == "sql"


def test_by_a_dimension_of_a_joined_dataset_and_by_time():
    base()
    t, _ = semantic.run_query(semantic.Scope(), ["fee_income"], ["region"])
    assert rows(t) == [("WEST", 270), ("NORTH", 150)]
    t, _ = semantic.run_query(semantic.Scope(), ["fee_income"], [], grain="month", start="2026-01-01", end="2026-02-28")
    assert [(str(a), b) for a, b in rows(t)] == [("2026-01-01", 300), ("2026-02-01", 50)]


def test_a_formula_over_metrics_with_different_filters_and_datasets():
    base()
    t, _ = semantic.run_query(semantic.Scope(), ["net_fee_income", "fee_income", "waivers"], ["region"], order="region")
    assert rows(t) == [("NORTH", 150, 150, None), ("WEST", 250, 270, 20)]
    semantic.define("user", "metric", "fee_per_branch", {"formula": "{fee_income} / {branch_count}"}, "t")
    t, _ = semantic.run_query(semantic.Scope(), ["fee_per_branch"], ["region"], order="region")
    assert rows(t) == [("NORTH", 150.0), ("WEST", 135.0)]
    t, _ = semantic.run_query(semantic.Scope(), ["fee_income", "branch_count"])          # no dimension: one row
    assert rows(t) == [(420, 3)]


def test_where_uses_dimensions_and_raw_columns():
    base()
    t, _ = semantic.run_query(semantic.Scope(), ["fee_income"], where="region = 'WEST' AND amount >= 100")
    assert rows(t) == [(200,)]
    t, _ = semantic.run_query(semantic.Scope(), ["fee_income"], ["branch_code"], where="region = 'WEST'", order="branch_code")
    assert rows(t) == [("B2", 200), ("B3", 70)]


def test_errors_say_what_to_do():
    base()
    sc = semantic.Scope()
    with pytest.raises(semantic.SemanticError) as e:
        semantic.compile_query(sc, ["fees_income"])
    assert "fee_income" in (e.value.hint or "")
    with pytest.raises(semantic.SemanticError, match="no time column"):
        semantic.compile_query(sc, ["branch_count"], grain="month")
    semantic.define("user", "dataset", "island", {"source": "files.sem_branches"}, "t")
    semantic.define("user", "dimension", "island_region", {"dataset": "island", "expr": "region"}, "t")
    with pytest.raises(semantic.SemanticError, match="no join"):
        semantic.compile_query(semantic.Scope(), ["fee_income"], ["island_region"])


def test_a_definition_must_be_one_expression():
    base()
    for kind, name, body in (("metric", "bad1", {"dataset": "txns", "expr": "SUM(amount); DROP TABLE x"}),
                             ("metric", "bad2", {"dataset": "txns", "expr": "amount * 2"}),            # not an aggregate
                             ("metric", "bad3", {"dataset": "txns", "expr": "SUM(amount) FROM files.sem_txns"}),
                             ("dataset", "bad4", {"sql": "SELECT 1; SELECT 2"}),
                             ("dataset", "bad5", {"sql": "COPY (SELECT 1) TO 'x.csv'"}),
                             ("dataset", "bad6", {"source": "files.x; DROP"}),
                             ("calc", "bad7", {"params": ["d"], "expr": "1) AS (SELECT 1"}),
                             ("metric", "Bad Name", {"dataset": "txns", "expr": "SUM(amount)"})):
        with pytest.raises(semantic.SemanticError):
            semantic.define("model", kind, name, body, "model")


def test_a_join_that_is_not_many_to_one_is_reported():
    base()
    (config.DEFAULT_WORKSPACE / "data" / "sem_dup.csv").write_text("branch_code,manager\nB1,A\nB1,B\nB2,C\n", encoding="utf-8")
    engine().refresh_files(force=True)
    semantic.define("user", "dataset", "managers", {"source": "files.sem_dup"}, "t")
    r = semantic.define("user", "dataset", "txns", {"source": "files.sem_txns", "time": "txn_date",
                                                    "joins": [{"to": "managers", "on": "{this}.branch_code = {to}.branch_code"}]}, "t")
    problems = semantic.check(semantic.Scope(), r["definition"])
    assert any("not many-to-one" in p for p in problems)


def test_calcs_are_functions_in_sql():
    semantic.define("user", "calc", "fiscal_year", {"params": ["d"], "expr": "CASE WHEN month(d) >= 4 THEN year(d) + 1 ELSE year(d) END"}, "t")
    r = dispatch("sql", {"query": "SELECT fiscal_year(DATE '2026-03-31') AS a, fiscal_year(DATE '2026-04-01') AS b"})
    assert r["ok"] and r["table"]["rows"][0] == [2026, 2027]
    semantic.set_status("user", "fiscal_year", "deleted", "t")
    assert not dispatch("sql", {"query": "SELECT fiscal_year(DATE '2026-03-31')"})["ok"]


# ---------------------------------------------------------------------------------------------- versions
def test_every_change_is_a_version_and_can_be_put_back():
    base()
    assert semantic.define("user", "metric", "fee_income", semantic.head("user", "fee_income")["body"], "t")["changed"] is False
    body = {**semantic.head("user", "fee_income")["body"], "filter": "txn_type IN ('fee', 'fee_waiver')"}
    r = semantic.define("user", "metric", "fee_income", body, "asha", note="waivers net off")
    assert r["definition"]["version"] == 2 and not r["created"]
    assert rows(semantic.run_query(semantic.Scope(), ["fee_income"])[0]) == [(400,)]
    hist = semantic.history("user", "fee_income")
    assert [h["version"] for h in hist] == [2, 1] and hist[0]["by"] == "asha" and hist[0]["note"] == "waivers net off"
    assert any(c.startswith("filter:") for c in semantic.diff(hist[1]["body"], hist[0]["body"]))
    back = semantic.revert("user", "fee_income", 1, "asha")
    assert back["definition"]["version"] == 3
    assert rows(semantic.run_query(semantic.Scope(), ["fee_income"])[0]) == [(420,)]
    semantic.set_status("user", "waivers", "deprecated", "asha", "not used")
    assert semantic.Scope().get("waivers") is None and len(semantic.history("user", "waivers")) == 2


# ---------------------------------------------------------------------------------------------- two spaces
def test_the_users_definition_wins_and_the_model_cannot_touch_it(da):
    base("user")
    r = da("sem define", {"kind": "metric", "name": "fee_income", "dataset": "txns", "expr": "SUM(amount)"})
    assert not r["ok"] and "defined by the user" in r["error"] and "da sem suggest" in r["hint"]
    assert semantic.head("model", "fee_income") is None
    # the model's own space: define, change (naming only what changes), history, revert, retire
    r = da("sem define", {"kind": "metric", "name": "big_fees", "dataset": "txns", "expr": "SUM(amount)", "filter": "txn_type = 'fee' AND amount >= 100",
                          "label": "Fees of 100 or more", "note": "the user asked for large fees"})
    assert r["ok"] and "version 1" in r["summary"], r
    assert da("sem query", {"metrics": "big_fees"})["table"]["rows"] == [[300]]
    r = da("sem define", {"kind": "metric", "name": "big_fees", "filter": "txn_type = 'fee' AND amount >= 200", "note": "threshold raised"})
    assert r["ok"] and "version 2" in r["summary"] and any("filter" in n for n in r["notes"])
    assert semantic.head("model", "big_fees")["body"]["expr"] == "SUM(amount)"           # kept from version 1
    q = da("sem query", {"metrics": "big_fees"})
    assert q["table"]["rows"] == [[200]] and any("your own definition" in n for n in q["notes"])
    assert da("sem revert", {"name": "big_fees", "version": 1})["ok"]
    assert da("sem query", {"metrics": "big_fees"})["table"]["rows"] == [[300]]
    assert len(da("sem history", {"name": "big_fees"})["table"]["rows"]) == 3
    assert da("sem retire", {"name": "big_fees"})["ok"] and not da("sem query", {"metrics": "big_fees"})["ok"]
    assert not da("sem retire", {"name": "fee_income"})["ok"]                              # not the model's


def test_same_name_in_both_spaces_the_user_is_in_force():
    base("model")
    semantic.define("user", "metric", "fee_income", {"dataset": "txns", "expr": "SUM(amount)", "filter": "txn_type = 'fee' AND amount > 60"}, "u")
    sc = semantic.Scope()
    assert sc.get("fee_income")["space"] == "user" and "fee_income" in sc.shadowed
    assert rows(semantic.run_query(sc, ["fee_income"])[0]) == [(370,)]
    assert rows(semantic.run_query(semantic.Scope(spaces=("model",)), ["fee_income"])[0]) == [(420,)]
    assert semantic.Scope(spaces=()).defs == {}


def test_a_chat_carries_the_spaces_and_domains_it_was_given():
    from da_server.sessions import store
    base("user")
    semantic.define("model", "rule", "fy", {"text": "The financial year starts on 1 April."}, "model", domain="finance")
    semantic.define("model", "rule", "hols", {"text": "Sundays are not business days."}, "model", domain="ops")
    chats = [store().create("all"), store().create("user only", semantic={"spaces": ["user"], "domains": None}),
             store().create("finance only", semantic={"spaces": ["user", "model"], "domains": ["finance"]}),
             store().create("none", semantic={"spaces": [], "domains": None})]
    try:
        names = [set(semantic.Scope.for_session(c["id"]).defs) for c in chats]
        assert {"fy", "hols", "fee_income"} <= names[0]
        assert "fee_income" in names[1] and not {"fy", "hols"} & names[1]
        assert names[2] == {"fy"} and names[3] == set()
        assert "1 April" in semantic._semantic_section(chats[0]["id"]) and semantic._semantic_section(chats[3]["id"]) is None
        assert "(yours)" in semantic._semantic_section(chats[0]["id"])
    finally:
        for c in chats:
            store().delete(c["id"])


def test_promote_moves_a_model_definition_to_the_user():
    base("model")
    semantic.promote("fee_income")
    assert semantic.head("user", "fee_income")["status"] == "active" and semantic.head("model", "fee_income")["status"] == "deleted"
    assert "adopted" in semantic.history("user", "fee_income")[0]["note"]


def test_a_suggestion_changes_nothing_until_the_user_accepts(da):
    from da_server.approvals import approvals
    base("user")
    assert not da("sem suggest", {"kind": "metric", "name": "fee_income", "filter": "txn_type = 'fee' AND amount > 60"})["ok"]     # no reason given
    r = da("sem suggest", {"kind": "metric", "name": "fee_income", "filter": "txn_type = 'fee' AND amount > 60", "note": "small fees are refunds"})
    assert r["ok"]
    req = next(a for a in approvals().list() if a["kind"] == "semantic")
    assert "small fees are refunds" in req["detail"] and semantic.head("user", "fee_income")["version"] == 1
    approvals().decide(req["id"], "allow")
    h = semantic.head("user", "fee_income")
    assert h["version"] == 2 and h["body"]["filter"].endswith("> 60") and h["body"]["unit"] == "INR"
    r = da("sem suggest", {"kind": "metric", "name": "fee_income", "filter": "txn_type = 'fee'", "note": "undo"})
    approvals().decide(next(a for a in approvals().list() if a["kind"] == "semantic")["id"], "deny")
    assert semantic.head("user", "fee_income")["version"] == 2


def test_commands_list_find_show_check(da):
    base("user")
    assert len(da("sem list", {})["table"]["rows"]) == 7
    assert [r[1] for r in da("sem list", {"kind": "dimension"})["table"]["rows"]] == ["region"]
    assert da("sem find", {"words": "commission"})["table"]["rows"][0][1] == "fee_income"
    shown = da("sem show", {"name": "net_fee_income"})
    assert "formula:" in shown["text"] and "As SQL:" in shown["text"] and "v1" in shown["text"]
    assert "not run" in da("sem query", {"metrics": "fee_income", "by": "region", "only_sql": True})["summary"]
    assert da("sem check", {})["summary"].endswith("all work")
    semantic.define("user", "metric", "broken", {"dataset": "txns", "expr": "SUM(no_such_column)"}, "t")
    bad = da("sem check", {})
    assert bad["table"]["rows"][0][1] == "broken"
    saved = da("sem query", {"metrics": "fee_income", "by": "region", "as_name": "sem_fees_by_region"})
    assert saved["saved_table"] == "cache.sem_fees_by_region" and any("INR" in n for n in saved["notes"])
    engine().drop("sem_fees_by_region")


# ---------------------------------------------------------------------------------------------- Power BI
TMDL = """table Sales
\tlineageTag: 1

\t/// Net sales after returns
\tmeasure 'Total Sales' = SUM(Sales[Amount])
\t\tformatString: #,0
\t\tlineageTag: 2

\tmeasure 'West Sales' = CALCULATE(SUM(Sales[Amount]), Sales[Region] = "West")

\tmeasure Orders = COUNTROWS(Sales)

\tmeasure 'Avg Order' = DIVIDE([Total Sales], [Orders])
\t\tformatString: 0.0

\tmeasure 'Sales YTD' =
\t\t\tVAR x = TOTALYTD([Total Sales], 'Calendar'[Date])
\t\t\tRETURN x
\t\tformatString: #,0

\tcolumn Amount
\t\tdataType: double
\t\tsummarizeBy: sum
\t\tsourceColumn: Amount

\tcolumn Region
\t\tdataType: string

\tcolumn 'Order Date'
\t\tdataType: dateTime

\tcolumn BranchKey
\t\tdataType: int64

\tpartition Sales = m
\t\tmode: import
\t\tsource =
\t\t\t\tlet Source = 1 in Source
"""
REL = """relationship abc
\tfromColumn: Sales.BranchKey
\ttoColumn: 'Branch Master'.BranchKey
"""
BRANCH = """table 'Branch Master'
\tcolumn BranchKey
\t\tdataType: int64
\tcolumn City
\t\tdataType: string
"""


def test_tmdl_is_read_without_power_bi(tmp_path):
    model_dir = tmp_path / "Report.SemanticModel" / "definition" / "tables"
    model_dir.mkdir(parents=True)
    (model_dir / "Sales.tmdl").write_text(TMDL, encoding="utf-8")
    (model_dir / "Branch Master.tmdl").write_text(BRANCH, encoding="utf-8")
    (model_dir.parent / "relationships.tmdl").write_text(REL, encoding="utf-8")
    (tmp_path / "Report.pbip").write_text("{}", encoding="utf-8")
    m = pbi_files.read_model(tmp_path / "Report.pbip")
    assert m["name"] == "Report" and set(m["tables"]) == {"Sales", "Branch Master"}
    assert ("Amount", "double") in m["tables"]["Sales"] and ("Order Date", "dateTime") in m["tables"]["Sales"]
    by_name = {n: (dax, fmt, desc) for _, n, dax, fmt, desc in m["measures"]}
    assert by_name["Total Sales"] == ("SUM(Sales[Amount])", "#,0", "Net sales after returns")
    assert by_name["Sales YTD"][0].startswith("VAR x = TOTALYTD") and by_name["Sales YTD"][0].endswith("RETURN x")
    assert m["relationships"] == [("Sales", "BranchKey", "Branch Master", "BranchKey")]


def test_simple_dax_gets_a_sql_form():
    names = {"Total Sales": "total_sales", "Orders": "orders"}
    assert semantic.dax_to_sql("SUM(Sales[Amount])", names) == {"table": "Sales", "expr": 'SUM("Amount")'}
    assert semantic.dax_to_sql("DISTINCTCOUNT('Sales Table'[Customer Id])", names) == {"table": "Sales Table", "expr": 'COUNT(DISTINCT "Customer Id")'}
    assert semantic.dax_to_sql("COUNTROWS(Sales)", names) == {"table": "Sales", "expr": "COUNT(*)"}
    assert semantic.dax_to_sql('CALCULATE(SUM(Sales[Amount]), Sales[Region] = "West", Sales[Year] >= 2025)', names) == {
        "table": "Sales", "expr": 'SUM("Amount")', "filter": "\"Region\" = 'West' AND \"Year\" >= 2025"}
    assert semantic.dax_to_sql("DIVIDE([Total Sales], [Orders])", names) == {"formula": "{total_sales} / NULLIF({orders}, 0)"}
    assert semantic.dax_to_sql("[Total Sales] - [Orders] * 2", names) == {"formula": "{total_sales} - {orders} * 2"}
    for hard in ("TOTALYTD([Total Sales], 'Calendar'[Date])", "SUMX(Sales, Sales[Qty] * Sales[Price])", "[Unknown] + 1",
                 'CALCULATE(SUM(Sales[Amount]), Other[Region] = "West")', "CALCULATE([Total Sales], ALL(Sales))"):
        assert semantic.dax_to_sql(hard, names) is None, hard


def test_power_bi_measures_become_metrics_that_compute(tmp_path):
    model = {**pbi_files.parse_tmdl(TMDL), "name": "Report", "format": "pbip", "data": False}
    r = semantic.import_powerbi(model, "model", "model")
    assert r["domain"] == "pbi:Report" and r["metric"] == 5 and r["untranslated"] == ["Sales YTD"]
    sc = semantic.Scope()
    assert sc.get("total_sales")["body"]["dax"] == "SUM(Sales[Amount])" and sc.get("total_sales")["body"]["translated"] == "auto"
    assert sc.get("sales_ytd")["body"].get("expr") is None and sc.get("sales_region")["body"]["pbi"] == {"table": "Sales", "column": "Region"}
    assert sc.get("sales")["body"]["time"] == '"Order Date"'
    # the same model with rows behind it: point the dataset at a file and the translated measures compute
    (config.DEFAULT_WORKSPACE / "data" / "sem_txns.csv").write_text("Amount,Region,BranchKey\n100,West,1\n50,East,1\n25,West,2\n", encoding="utf-8")
    engine().refresh_files(force=True)
    semantic.define("model", "dataset", "sales", {**sc.get("sales")["body"], "source": "files.sem_txns", "time": None, "pbi": None}, "model")
    t, plan = semantic.run_query(semantic.Scope(), ["total_sales", "west_sales", "orders", "avg_order"])
    assert rows(t) == [(175, 125, 3, 175 / 3)] and any("translated" in n for n in plan["notes"])
    with pytest.raises(semantic.SemanticError, match="Power BI measure"):
        semantic.compile_query(semantic.Scope(), ["sales_ytd"])


# ---------------------------------------------------------------------------------------------- the Studio's API
def test_api_define_version_revert_query_export(tmp_path):
    api = TestClient(ui_api.create_app())
    base("user")
    r = api.put("/api/semantic/user/fee_income", json={"kind": "metric", "note": "tighter", "body": {
        **semantic.head("user", "fee_income")["body"], "filter": "txn_type = 'fee' AND amount > 60"}})
    assert r.status_code == 200 and r.json()["definition"]["version"] == 2 and r.json()["problems"] == []
    got = api.get("/api/semantic/user/fee_income").json()
    assert len(got["history"]) == 2 and got["history"][0]["changes"] and "SUM(amount)" in got["sql"]
    q = api.post("/api/semantic/query", json={"metrics": ["fee_income"], "by": ["region"]}).json()
    assert q["rows"] == [["WEST", 270], ["NORTH", 100]] and q["sql"].startswith("WITH")
    assert api.post("/api/semantic/user/fee_income/revert", json={"version": 1}).json()["definition"]["version"] == 3
    assert api.put("/api/semantic/user/x", json={"kind": "metric", "body": {"dataset": "txns", "expr": "1; DROP"}}).status_code == 400
    assert api.post("/api/semantic/query", json={"metrics": ["nope"]}).status_code == 400
    listed = api.get("/api/semantic").json()
    assert {d["name"] for d in listed["definitions"]} >= {"fee_income", "region", "txns"} and listed["spaces"] == ["user", "model"]
    exported = api.get("/api/semantic/export").json()
    assert api.delete("/api/semantic/user/fee_income").status_code == 200 and api.get("/api/semantic/user/fee_income").status_code == 404
    with semantic._lock:
        semantic.db().execute("DELETE FROM definitions")
        semantic.db().execute("DELETE FROM versions")
    back = api.post("/api/semantic/import", json={"data": exported, "space": "user"}).json()
    assert back["problems"] == [] and back["defined"] == len(exported["definitions"])
    assert api.post("/api/semantic/query", json={"metrics": ["net_fee_income"]}).json()["rows"] == [[400]]
    # a model definition is adopted
    semantic.define("model", "rule", "fy", {"text": "FY starts 1 April"}, "model")
    assert api.post("/api/semantic/model/fy/promote").json()["definition"]["space"] == "user"
