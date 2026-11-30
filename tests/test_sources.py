"""Integration: every connector against a real engine, then cross-source analytics checked against ground truth.

Needs the Docker test databases (docker/testdbs) loaded by testdata/load_sources.py.
"""
from __future__ import annotations

import json

import pytest

from conftest import need

pytestmark = pytest.mark.sources

REGIONS = ["North", "South", "East", "West", "Central"]
CLEAN_MASTER = """(SELECT upper(trim(branch_code)) AS branch_code,
                           upper(left(trim(region), 1)) || lower(substr(trim(region), 2)) AS region, tier
                    FROM files.branch_master
                    QUALIFY row_number() OVER (PARTITION BY upper(trim(branch_code)) ORDER BY updated_on DESC) = 1)"""


def rows(result: dict) -> list[dict]:
    assert result["ok"], result
    t = result["table"]
    return [dict(zip(t["columns"], r)) for r in t["rows"]]


def approx(a, b, rel=1e-6, abs_=0.011):
    return abs(float(a) - float(b)) <= max(abs_, rel * abs(float(b)))


# ---------------------------------------------------------------------------------------------- each source
def test_every_connection_tests_ok(sources, da):
    assert sources, "no test sources registered"
    r = da("conn test", {"all_": True})
    assert r["ok"], r
    failed = [row for row in r["table"]["rows"] if row[1] != "ok"]
    assert not failed, failed
    assert len(r["table"]["rows"]) == len(sources)


def test_connection_listing_has_no_credentials(sources, da):
    text = json.dumps(da("conn list", {}))
    for rec in sources.values():
        for secret in rec["secrets"].values():
            assert secret not in text
        for secret in rec.get("admin", {}).values():
            assert secret not in text or secret in ("sa", "root", "postgres", "system")


def test_schema_row_counts_are_exact_where_that_is_cheap(sources, da):
    """MySQL's own estimate for the loans table is not 5,000; the listing has to say 5,000 anyway."""
    need(sources, "lending", "crm", "fin", "erp")
    want = {"lending.lending.loans": 5000, "crm.crm.customers": 5000, "crm.crm.complaints": 1500,
            "fin.fin.fee_targets": 90, "fin.fin.branch_costs": 1080, "erp.core.transactions": 300276,
            "erp.core.accounts": 7583}
    got = {}
    for conn in ("lending", "crm", "fin", "erp"):
        listing = da("schema", {"ref": conn})
        assert listing["ok"] and listing["table"]["columns"] == ["reference", "kind", "rows"], listing
        got.update({r[0].lower(): r[2] for r in listing["table"]["rows"]})
    assert {k: got.get(k) for k in want} == want


@pytest.mark.parametrize("conn,ref,expect", [
    ("erp", "erp.core.transactions", ["txn_id", "account_id", "branch_code", "txn_ts", "txn_type", "amount", "channel", "status"]),
    ("crm", "crm.crm.customers", ["customer_id", "full_name", "segment", "kyc_status"]),
    ("lending", "lending.lending.loans", ["loan_id", "customer_id", "principal", "defaulted"]),   # conn.database.table
    ("fin", "fin.FIN.FEE_TARGETS", ["REGION", "MONTH", "TARGET_FEE_INCOME"]),
    ("telemetry", "telemetry.telemetry.branch_footfall", ["branch_code", "day", "hour", "visitors", "avg_wait_min"]),
    ("digital", "digital.app_events", ["event_id", "customer_id", "ts", "event", "device_os", "session_seconds"]),
])
def test_schema_and_sample(sources, da, conn, ref, expect):
    need(sources, conn)
    listing = da("schema", {"ref": conn})
    assert listing["ok"], listing
    refs = [r[0].lower() for r in listing["table"]["rows"]]
    assert ref.lower() in refs, refs
    cols = [r["column"] for r in rows(da("schema", {"ref": ref}))]
    for c in expect:
        assert c in cols, (c, cols)
    sample = da("sample", {"ref": ref, "n": 3})
    assert sample["ok"], sample
    assert sample["table"]["shown"] == 3


def test_row_counts_match_what_was_loaded(sources, da):
    checks = [("erp", "SELECT COUNT(*) AS n FROM core.transactions", "core.transactions"),
              ("erp", "SELECT COUNT(*) AS n FROM core.accounts", "core.accounts"),
              ("crm", "SELECT COUNT(*) AS n FROM crm.customers", "crm.customers"),
              ("crm", "SELECT COUNT(*) AS n FROM crm.complaints", "crm.complaints"),
              ("lending", "SELECT COUNT(*) AS n FROM loans", "lending.loans"),
              ("fin", "SELECT COUNT(*) AS n FROM FIN.BRANCH_COSTS", "FIN.BRANCH_COSTS")]
    for conn, sql, obj in checks:
        need(sources, conn)
        r = da("pull", {"conn": conn, "query": sql, "as_name": f"cnt_{conn}_{obj.split('.')[-1].lower()}", "refresh": True})
        assert r["ok"], r
        got = list(r["table"]["rows"][0])[0]
        assert int(got) == sources[conn]["objects"][obj], (conn, obj, got)


def test_types_survive_the_sqlite_cache(sources, da):
    need(sources, "erp")
    r = da("pull", {"conn": "erp", "query": "SELECT TOP 500 * FROM core.transactions ORDER BY txn_id", "as_name": "t_types",
                    "refresh": True})
    assert r["ok"], r
    types = {x["column"]: x["type"] for x in rows(da("describe", {"table": "cache.t_types"}))}
    assert types["txn_ts"].startswith("TIMESTAMP"), types
    assert types["amount"].startswith("DECIMAL"), types
    assert types["txn_id"] in ("BIGINT", "INTEGER"), types
    agg = rows(da("sql", {"query": "SELECT SUM(amount) AS s, MIN(txn_ts) AS first_ts, COUNT(*) AS n FROM cache.t_types"}))[0]
    assert agg["n"] == 500 and agg["s"] > 0 and str(agg["first_ts"]).startswith("2025-01-0")


# ---------------------------------------------------------------------------------------------- read-only
@pytest.mark.parametrize("conn,stmt", [
    ("erp", "DELETE FROM core.accounts WHERE 1 = 0"),
    ("erp", "SELECT 1; DROP TABLE core.accounts"),
    ("crm", "UPDATE crm.customers SET segment = 'X' WHERE false"),
    ("crm", "CREATE TABLE crm.pwned (a int)"),
    ("lending", "INSERT INTO loans (loan_id) VALUES ('x')"),
    ("fin", "DELETE FROM FIN.PRODUCTS"),
    ("telemetry", "DROP TABLE telemetry.branch_footfall"),
    ("digital", '{"collection": "app_events", "pipeline": [{"$out": "stolen"}]}'),
])
def test_writes_are_refused(sources, da, conn, stmt):
    need(sources, conn)
    r = da("pull", {"conn": conn, "query": stmt, "as_name": "should_not_exist"})
    assert not r["ok"], r
    assert "read-only" in r["error"].lower() or "not allowed" in r["error"].lower() or "one " in r["error"].lower(), r


# ---------------------------------------------------------------------------------------------- pull + cache
def test_pull_caches_and_reuses(sources, da):
    need(sources, "lending")
    q = "SELECT loan_id, branch_code, defaulted, employment_type, principal FROM loans"
    first = da("pull", {"conn": "lending", "query": q, "as_name": "loans", "refresh": True})
    assert first["ok"] and "pulled from lending" in first["summary"], first
    again = da("pull", {"conn": "lending", "query": q, "as_name": "loans"})
    assert again["ok"] and "from the cache" in again["summary"], again
    listed = [r[0] for r in da("tables", {})["table"]["rows"]]
    assert "cache.loans" in listed


def test_mongodb_json_request_and_flattening(sources, da, truth):
    need(sources, "digital")
    r = da("pull", {"conn": "digital", "as_name": "upi",
                    "query": '{"collection": "app_events", "filter": {"event": "upi_payment"}, '
                             '"projection": {"_id": 0, "event_id": 1, "success": 1, "device": 1}}'})
    assert r["ok"], r
    got = rows(da("sql", {"query": "SELECT device_app_version AS v, round(avg(success::INT), 4) AS rate "
                                   "FROM cache.upi GROUP BY 1 ORDER BY 1"}))
    want = truth["upi_success_rate_by_app_version"]
    assert {g["v"]: g["rate"] for g in got} == pytest.approx(want, abs=1e-4)
    assert got[-1]["v"] == "6.0.0" and got[-1]["rate"] < min(g["rate"] for g in got[:-1]) - 0.05   # the planted regression


def test_mongodb_aggregation_pipeline(sources, da):
    need(sources, "digital")
    r = da("pull", {"conn": "digital", "as_name": "events_by_os",
                    "query": '{"collection": "app_events", "pipeline": [{"$group": {"_id": "$device.os", "n": {"$sum": 1}}}, '
                             '{"$sort": {"n": -1}}]}'})
    assert r["ok"], r
    assert sum(row[1] for row in r["table"]["rows"]) == 60000


def test_cassandra_cql_and_local_aggregation(sources, da, truth):
    need(sources, "telemetry")
    r = da("sql", {"query": f"""
        WITH per_branch AS (SELECT branch_code, SUM(visitors) AS visitors, COUNT(DISTINCT day) AS days
                            FROM telemetry.telemetry.branch_footfall GROUP BY 1)
        SELECT m.tier, round(avg(visitors / days), 1) AS per_day
        FROM per_branch p JOIN {CLEAN_MASTER} m USING (branch_code) GROUP BY 1 ORDER BY 1"""})
    got = {x["tier"]: x["per_day"] for x in rows(r)}
    assert got == pytest.approx(truth["avg_daily_footfall_by_tier_2026h1"], abs=0.11)
    assert any("copied" in n or "from the cache" in n for n in r.get("notes", [])), r


def test_excel_sheet_with_title_rows(da):
    got = rows(da("sql", {"query": 'SELECT * FROM files.product_master__products ORDER BY 1'}))
    assert [g["Product"] for g in got] == ["Current", "Fixed Deposit", "Loan", "Savings"], got
    assert {g["Product"]: g["Min Balance"] for g in got}["Current"] == 25000


def test_nested_json_file(da, truth):
    got = rows(da("sql", {"query": """SELECT count(*) AS n FROM files.customers_nested c
                                      WHERE c.kyc.status = 'Expired'"""}))
    assert got[0]["n"] > 0


def test_oracle_names_are_case_insensitive_for_the_agent(sources, da):
    need(sources, "fin")
    a = rows(da("sql", {"query": "SELECT count(*) AS n FROM fin.fin.fee_targets"}))[0]["n"]
    assert a == sources["fin"]["objects"]["FIN.FEE_TARGETS"]


def test_big_table_is_not_copied_whole(sources, da, monkeypatch):
    need(sources, "erp")
    from da_server import config
    monkeypatch.setattr(config, "settings", lambda: {**config.DEFAULT_SETTINGS, "auto_pull_max_rows": 50_000})
    r = da("sql", {"query": "SELECT count(*) FROM erp.core.transactions"})
    assert not r["ok"] and "too many to copy" in r["error"], r
    assert "da pull erp" in r["hint"], r


# ---------------------------------------------------------------------------------------------- cross-source truth
def test_fee_income_by_region_sqlserver_plus_csv(sources, da, truth):
    need(sources, "erp")
    pulled = da("pull", {"conn": "erp", "as_name": "fees_h1", "refresh": True, "query": """
        SELECT branch_code, account_id, CONVERT(varchar(7), txn_ts, 126) AS month, amount
        FROM core.transactions
        WHERE status = 'posted' AND txn_type = 'fee' AND txn_ts >= '2026-01-01' AND txn_ts < '2026-07-01'"""})
    assert pulled["ok"], pulled
    got = rows(da("sql", {"query": f"""SELECT m.region, round(sum(f.amount), 2) AS fee_income
                                       FROM cache.fees_h1 f JOIN {CLEAN_MASTER} m USING (branch_code)
                                       GROUP BY 1"""}))
    want = truth["fee_income_by_region_2026h1"]
    assert {g["region"] for g in got} == set(REGIONS)
    for g in got:
        assert approx(g["fee_income"], want[g["region"]]), (g, want[g["region"]])


def test_three_way_join_sqlserver_postgres_csv(sources, da, truth):
    """Fee income by customer segment and region: transactions (SQL Server) -> accounts (SQL Server) ->
    customers (PostgreSQL) -> branch master (messy CSV)."""
    need(sources, "erp", "crm")
    assert da("sql", {"query": "SELECT count(*) FROM cache.fees_h1"})["ok"]
    got = rows(da("sql", {"rows": 50, "query": f"""
        SELECT c.segment, m.region, round(sum(f.amount), 2) AS fee_income
        FROM cache.fees_h1 f
        JOIN erp.core.accounts a ON a.account_id = f.account_id
        JOIN crm.crm.customers c ON c.customer_id = a.customer_id
        JOIN {CLEAN_MASTER} m ON m.branch_code = f.branch_code
        GROUP BY ALL"""}))
    want = truth["fee_income_by_segment_region_2026h1"]
    assert len(got) >= 15
    for g in got:
        assert approx(g["fee_income"], want[g["segment"]][g["region"]]), g


def test_orphan_branches_are_found(sources, da, truth):
    need(sources, "erp")
    r = da("pull", {"conn": "erp", "as_name": "posted_by_branch", "refresh": True,
                    "query": "SELECT branch_code, COUNT(*) AS n, SUM(amount) AS total FROM core.transactions "
                             "WHERE status = 'posted' GROUP BY branch_code"})
    assert r["ok"], r
    got = rows(da("sql", {"query": f"""SELECT list(p.branch_code ORDER BY p.branch_code) AS codes,
                                              sum(n) AS n, round(sum(total), 2) AS total
                                       FROM cache.posted_by_branch p LEFT JOIN {CLEAN_MASTER} m USING (branch_code)
                                       WHERE m.branch_code IS NULL"""}))[0]
    assert list(got["codes"]) == truth["orphan_codes"]
    assert int(got["n"]) == truth["orphan_transactions"]["count"]
    assert approx(got["total"], truth["orphan_transactions"]["total_amount"])


def test_loan_default_rate_mysql_plus_csv(sources, da, truth):
    need(sources, "lending")
    got = rows(da("sql", {"query": f"""SELECT m.region, round(avg(l.defaulted), 4) AS rate
                                       FROM lending.loans l JOIN {CLEAN_MASTER} m USING (branch_code) GROUP BY 1"""}))
    want = truth["loan_default_rate_by_region"]
    assert {g["region"]: float(g["rate"]) for g in got} == pytest.approx(want, abs=1e-4)


def test_complaints_per_1000_customers_postgres_plus_csv(sources, da, truth):
    need(sources, "crm")
    got = rows(da("sql", {"query": f"""
        WITH cust AS (SELECT m.region, count(*) AS customers FROM crm.crm.customers c
                      JOIN {CLEAN_MASTER} m ON m.branch_code = c.home_branch GROUP BY 1),
             comp AS (SELECT m.region, count(*) AS complaints FROM crm.crm.complaints x
                      JOIN {CLEAN_MASTER} m ON m.branch_code = x.branch_code GROUP BY 1)
        SELECT region, round(complaints * 1000.0 / customers, 2) AS per_1000 FROM cust JOIN comp USING (region)"""}))
    assert {g["region"]: float(g["per_1000"]) for g in got} == pytest.approx(
        truth["complaints_per_1000_customers_by_region"], abs=0.011)
    slow = rows(da("sql", {"query": """SELECT category FROM crm.crm.complaints WHERE resolved_at IS NOT NULL
                                       GROUP BY 1 ORDER BY median(epoch(resolved_at - created_at)) DESC LIMIT 1"""}))
    assert slow[0]["category"] == truth["slowest_complaint_category"]


def test_five_source_cost_to_income(sources, da, truth):
    """Oracle costs and targets + SQL Server fees + CSV master + CSV plan in one statement."""
    need(sources, "erp", "fin")
    got = rows(da("sql", {"query": f"""
        WITH fee AS (SELECT m.region, sum(f.amount) AS fee_income FROM cache.fees_h1 f
                     JOIN {CLEAN_MASTER} m USING (branch_code) GROUP BY 1),
             cost AS (SELECT m.region, sum(c.STAFF_COST + c.RENT + c.OTHER_COST) AS cost FROM fin.FIN.BRANCH_COSTS c
                      JOIN {CLEAN_MASTER} m ON m.branch_code = c.BRANCH_CODE
                      WHERE c.MONTH BETWEEN '2026-01' AND '2026-06' GROUP BY 1),
             tgt AS (SELECT REGION AS region, sum(TARGET_FEE_INCOME) AS target FROM fin.FIN.FEE_TARGETS
                     WHERE MONTH BETWEEN '2026-01' AND '2026-06' GROUP BY 1)
        SELECT fee.region, round(cost / fee_income, 3) AS cost_to_income,
               round(fee_income / target * 100, 1) AS attainment_pct, p.headcount_plan
        FROM fee JOIN cost USING (region) JOIN tgt USING (region) JOIN files.regional_plan p USING (region)"""}))
    want_ci, want_plan = truth["cost_to_income_by_region_2026h1"], truth["fee_vs_target_vs_plan_2026h1"]
    assert len(got) == 5
    for g in got:
        assert float(g["cost_to_income"]) == pytest.approx(want_ci[g["region"]], abs=0.002), g
        assert float(g["attainment_pct"]) == pytest.approx(want_plan[g["region"]]["attainment_pct"], abs=0.11), g
        assert g["headcount_plan"] == want_plan[g["region"]]["headcount_plan"], g


def test_save_as_export_and_profile(sources, da):
    need(sources, "lending")
    r = da("sql", {"query": "SELECT employment_type, round(avg(defaulted), 4) AS rate, count(*) AS n FROM lending.loans GROUP BY 1",
                   "save_as": "default_by_employment", "out": "outputs/default_by_employment.csv"})
    assert r["ok"] and r["saved"] == ["outputs/default_by_employment.csv"], r
    from da_server import config
    text = (config.WORKSPACE / "outputs" / "default_by_employment.csv").read_text()
    assert "employment_type" in text and "Salaried" in text
    prof = da("profile", {"table": "cache.default_by_employment"})
    assert prof["ok"] and prof["table"]["total_rows"] == 3, prof
    x = da("export", {"source": "cache.default_by_employment", "to": "outputs/default.xlsx"})
    assert x["ok"] and (config.WORKSPACE / "outputs" / "default.xlsx").stat().st_size > 2000
    assert da("drop", {"name": "default_by_employment"})["ok"]
