"""What is known about the data between chats: profiles with hygiene flags, staleness, the data map, the commands."""
from __future__ import annotations

import json
import time

import pyarrow as pa
import pytest

from conftest import need
from da_server import config, guides, knowledge


@pytest.fixture(autouse=True)
def clean_notes():
    yield
    for n in knowledge.notes():
        knowledge.delete_note(n["id"])


def test_profile_finds_the_quirks_an_analyst_would_otherwise_query_for():
    t = pa.table({
        "branch_code": ["BR001", " br002 ", "BR002", "Br003  ", "BR004", "BR005"],
        "region": ["North", "NORTH", "South", "south", "East", ""],
        "staff": [10, 20, 20, None, 40, 50],
        "opened": pa.array([f"2020-01-0{i}" for i in range(1, 7)]).cast(pa.date32()),
        "id": [1, 2, 3, 4, 5, 6],
    })
    p = knowledge.build_profile(t)
    cols = {c["name"]: c for c in p["columns"]}
    assert p["rows_profiled"] == 6 and "id" in p["keys"] and "staff" not in p["keys"]
    code = cols["branch_code"]
    assert code["distinct"] == 6 and any("leading or trailing spaces" in f and f.startswith("2 ") for f in code["flags"])
    assert any("differ only by case or spaces" in f for f in code["flags"])
    region = cols["region"]
    assert any(f.startswith("2 value(s) differ only by case") for f in region["flags"]) and any("1 empty string" in f for f in region["flags"])
    assert ["North", 1] in region["top"] or ["NORTH", 1] in region["top"]
    assert cols["staff"]["nulls_pct"] == pytest.approx(16.67, abs=0.01) and cols["staff"]["min"] == 10 and cols["staff"]["max"] == 50
    assert cols["staff"]["top"][0] == ["20", 2]                       # few distinct values: the values themselves are shown
    assert cols["id"].get("unique") is True and "unique" not in cols["staff"]
    assert len(p["sample"]) == 3


def test_fingerprints_and_listings():
    cols = [{"name": "a", "type": "int"}, {"name": "b", "type": "text"}]
    assert knowledge.fingerprint(10, cols) == knowledge.fingerprint(10, list(cols))
    assert knowledge.fingerprint(10, cols) != knowledge.fingerprint(11, cols)
    assert knowledge.fingerprint(10, cols) != knowledge.fingerprint(10, cols[:1])
    knowledge.remember_objects("kt", [{"schema": "s", "name": "t1", "kind": "table", "rows": 10},
                                       {"schema": "s", "name": "t2", "kind": "view", "rows": None}], {"kt.s.t1": cols})
    objs = {o["ref"]: o for o in knowledge.objects("kt")}
    assert set(objs) == {"kt.s.t1", "kt.s.t2"} and objs["kt.s.t1"]["columns"] == cols and knowledge.listing_age("kt") < 5
    knowledge.remember_objects("kt", [{"schema": "s", "name": "t1", "kind": "table", "rows": 12}])     # columns are kept; t2 is gone
    objs = {o["ref"]: o for o in knowledge.objects("kt")}
    assert set(objs) == {"kt.s.t1"} and objs["kt.s.t1"]["columns"] == cols and objs["kt.s.t1"]["rows"] == 12
    knowledge.forget("kt")
    assert knowledge.objects("kt") == [] and knowledge.listing_age("kt") is None


def test_a_file_is_profiled_once_and_again_only_when_it_changes(da):
    f = config.WORKSPACE / "data" / "kt_sales.csv"
    f.write_text("region,amount\nNorth,10\nSouth,20\n", encoding="utf-8")
    try:
        knowledge.learn_files()
        first = knowledge.profile("files.kt_sales")
        assert first["fresh"] and first["rows"] == 2
        again = knowledge.profile("files.kt_sales")
        assert not again["fresh"] and again["profiled_at"] == first["profiled_at"]
        time.sleep(1.1)
        f.write_text("region,amount\nNorth,10\nSouth,20\nEast,30\n", encoding="utf-8")
        knowledge.learn_files()                                          # the file's size and time are its fingerprint
        third = knowledge.profile("files.kt_sales")
        assert third["fresh"] and third["rows"] == 3 and "changed" in third["stale_reason"]
        forced = knowledge.profile("files.kt_sales", refresh=True)
        assert forced["fresh"] and forced["stale_reason"] == "refresh was asked for"
        keep = config.settings()["profile_ttl_hours"]
        config.save_settings({"profile_ttl_hours": 0})
        try:
            assert "older than the limit" in knowledge.profile("files.kt_sales")["stale_reason"]
        finally:
            config.save_settings({"profile_ttl_hours": keep})
        r = da("know", {"table": "files.kt_sales"})
        assert r["ok"] and r["summary"].startswith("files.kt_sales: 3 rows, 2 columns"), r
        by = {row[0]: row for row in r["table"]["rows"]}
        assert "North" in by["region"][4] and by["amount"][4].startswith("10 … 30")
        assert any(n.startswith("sample row 1: ") for n in r["notes"])
    finally:
        f.unlink()
        knowledge.learn_files()


def test_notes_and_the_data_map(da):
    knowledge.remember_objects("kt", [{"schema": "core", "name": "transactions", "kind": "table", "rows": 300276}],
                               {"kt.core.transactions": [{"name": f"c{i}", "type": "int"} for i in range(15)]})
    try:
        r = da("know", {"table": "kt.core.transactions", "column": "status", "note": "only   'posted' rows\ncount"})
        assert r["ok"] and "noted" in r["summary"]
        text = knowledge.data_map()
        assert "`kt.core.transactions` ~300k rows: c0, c1" in text and "+3 more" in text
        assert "`kt.core.transactions.status`: only 'posted' rows count" in text
        assert "300276" not in text and "ago" not in text                # no exact counts, no ages: the text is stable
        assert knowledge.data_map() == text
        assert text in guides.standing(None)                             # and the analyst starts every chat with it
        assert knowledge.data_map(max_lines=8).count("\n") < text.count("\n") + 1
        hits = da("find", {"word": "posted"})
        assert hits["ok"] and any(row[1] == "note" for row in hits["table"]["rows"])
        assert "nothing known matches" in da("find", {"word": "zzzqqq"})["summary"]
    finally:
        knowledge.forget("kt")


def test_the_data_map_says_what_category_columns_hold(da):
    """Found in an end-to-end run: asked how the bank was doing, the analyst estimated fee income from a fee
    schedule, because nothing told it that transactions carry a type 'fee'. Values were only known for tables
    somebody had already asked about. Now every known table is measured in the background, and the map shows
    what its category columns hold."""
    knowledge.learn_files()
    with knowledge._lock:
        knowledge.db().execute("DELETE FROM profiles WHERE ref = 'files.branch_master'")
    assert "files.branch_master" not in [h[0] for h in (da("find", {"word": "semi-urban"}).get("table") or {"rows": []})["rows"]]
    r = knowledge.profile_missing(time_budget_s=120)
    assert r["profiled"] >= 1 and not r["failed"], r
    assert knowledge.profile_missing()["profiled"] == 0                  # nothing is measured twice
    cats = dict(knowledge.category_values("files.branch_master"))
    assert cats["tier"] == ["Metro", "Rural", "Semi-Urban", "Urban"]     # alphabetical: the text does not move from day to day
    assert "branch_code" not in cats and "staff_count" not in cats and "branch_name" not in cats    # ids, numbers, names: not categories
    text = knowledge.data_map()
    line = next(ln for ln in text.splitlines() if ln.strip().startswith("values:") and "tier = " in ln)
    assert "tier = Metro | Rural | Semi-Urban | Urban" in line
    assert text.index("`files.branch_master`") < text.index(line)
    assert "find where a measure is recorded before" in text
    # untidy keys are named in the map too: the second run of UC-11 joined on the raw branch code and lost 47% of the rows
    dirty = dict(knowledge.quirks("files.branch_master"))
    # … and UC-21 cleaned the key, joined, and counted nine branches twice: the master lists them on two rows each
    assert dirty["branch_code"] == ["stray spaces", "case variants", "the same key on more than one row"] and "tier" not in dirty
    untidy = next(ln for ln in text.splitlines() if ln.strip().startswith("untidy:") and "branch_code" in ln)
    assert "branch_code (stray spaces, case variants, the same key on more than one row)" in untidy
    assert "clean_key(col)" in untidy and "keep one row per key before anything joins to it" in untidy and "da keys" in untidy
    assert "branch_code" not in (knowledge.profiled("files.branch_master")["profile"].get("keys") or []), "66 spellings of 57 codes are not a key"
    assert not any(ch.isdigit() for ch in untidy.replace("clean_key", ""))          # no counts: the text stays the same
    hit = da("find", {"word": "semi-urban"})                             # and a value can be searched for
    assert any(row[0] == "files.branch_master" and row[1] == "value" and "tier" in row[2] for row in hit["table"]["rows"]), hit
    assert knowledge.profile_missing(time_budget_s=0)["profiled"] == 0   # a spent budget stops it, it does not fail


@pytest.mark.sources
def test_sources_are_learned_once_and_then_answered_from_what_is_known(sources, da):
    need(sources, "erp", "crm", "lending")
    for conn in ("erp", "crm", "lending"):
        knowledge.forget(conn)
    r = knowledge.learn("erp")
    assert r["ok"] and r["objects"] >= 2 and r["with_columns"] >= 2, r
    objs = {o["ref"]: o for o in knowledge.objects("erp")}
    assert objs["erp.core.transactions"]["rows"] == 300276 and not objs["erp.core.transactions"]["approx"]
    assert [c["name"] for c in objs["erp.core.transactions"]["columns"]][:3] == ["txn_id", "account_id", "branch_code"]

    live = da("schema", {"ref": "lending"})                              # first listing: read from the source, and kept
    assert live["ok"] and not any("from what is known" in n for n in live.get("notes", []))
    known = da("schema", {"ref": "lending"})
    assert known["ok"] and any("from what is known" in n for n in known["notes"]), known
    assert {r[0]: r[2] for r in known["table"]["rows"]}["lending.lending.loans"] == 5000
    cols = da("schema", {"ref": "erp.core.accounts"})
    assert any("from what is known" in n for n in cols["notes"]) and ["balance", "decimal(18,2)"] in cols["table"]["rows"]
    fresh = da("schema", {"ref": "lending", "refresh": True})
    assert fresh["ok"] and not any("from what is known" in n for n in fresh.get("notes", []))

    k = da("know", {"table": "erp.core.transactions"})
    assert k["ok"] and k["summary"] == "erp.core.transactions: 300,276 rows, 8 columns", k
    by = {row[0]: row for row in k["table"]["rows"]}
    assert "posted" in by["status"][4] and "fee" in by["txn_type"][4] and by["txn_id"][5].startswith("unique")
    assert any("from the first 50,000 rows" in n for n in k["notes"])
    t0 = time.time()
    again = da("know", {"table": "erp.core.transactions"})
    assert again["ok"] and time.time() - t0 < 1.0 and any("--refresh reads the source again" in n for n in again["notes"])

    assert da("know", {"table": "lending"})["ok"]                        # a connection name: its tables
    found = da("find", {"word": "branch"})
    refs = {row[0] for row in found["table"]["rows"]}
    assert {"erp.core.transactions", "erp.core.accounts"} <= refs and "files.branch_master" in refs, found["table"]["rows"]
    assert any(row[1] == "value" for row in da("find", {"word": "posted"})["table"]["rows"])

    text = knowledge.data_map()
    assert "- **erp (sqlserver)**" in text and "`erp.core.transactions` ~300k rows: txn_id" in text
    assert "`files.branch_master`" in text


@pytest.mark.sources
def test_a_source_that_is_down_is_reported_without_its_address(sources):
    from da_server.connectors import validate
    from da_server.vault import vault
    p, s = validate("postgres", {"host": "127.0.0.1", "port": 1, "database": "nowhere", "user": "nobody"}, {"password": "pw-12345-x"})
    vault().put("kt_down", "postgres", p, s)
    try:
        r = knowledge.learn("kt_down")
        assert not r["ok"] and "127.0.0.1" not in r["error"] and "nobody" not in r["error"] and "pw-12345-x" not in r["error"]
        assert knowledge.objects("kt_down") == []
    finally:
        vault().delete("kt_down")
        knowledge.forget("kt_down")


def test_a_key_that_repeats_once_cleaned_is_flagged_before_a_join_counts_rows_twice():
    """Found by UC-21: the branch master lists nine branches twice (an old row beside the new one), each time spelled
    differently. Measured as written the code was "unique, a possible key"; the map warned about stray spaces and
    case, the analyst cleaned those, joined, and every figure for those branches doubled."""
    codes = [f"BR{i:03d}" for i in range(1, 11)]
    master = pa.table({"branch_code": codes + [" br001 ", "Br003"],
                       "region": ["West", "East", "North", "South", "West"] * 2 + ["West", "NORTH"],
                       "updated_on": ["2026-01-01"] * 10 + ["2024-01-01", "2023-01-01"]})
    prof = knowledge.build_profile(master)
    code = next(c for c in prof["columns"] if c["name"] == "branch_code")
    assert any("2 row(s) repeat a key" in f and "10 distinct in 12 rows" in f for f in code["flags"]), code
    assert not code.get("unique") and "branch_code" not in prof["keys"], "twelve spellings of ten codes are not a key"
    assert not any("repeat a key" in f for c in prof["columns"] if c["name"] != "branch_code" for f in c.get("flags", [])), "a category is not a key"
    assert not any(k.startswith("_") for c in prof["columns"] for k in c) and prof["v"] == knowledge.PROFILE_VERSION
    words = [short for needle, short in knowledge.QUIRKS if any(needle in f for f in code["flags"])]
    assert "the same key on more than one row" in words
    # a table of facts: its own id is the key, and the branch it belongs to repeats by nature. Nothing to say.
    facts = pa.table({"txn_id": [f"T{i}" for i in range(200)], "branch_code": ["BR001", "BR002"] * 100, "customer_id": [f"C{i % 190}" for i in range(200)]})
    pf = knowledge.build_profile(facts)
    assert pf["keys"] == ["txn_id"] and not any("repeat a key" in f for c in pf["columns"] for f in c.get("flags", []))
    # the same code written the same way twice (no key at all in the table): the column named like a key says so
    twice = pa.table({"branch_code": codes + ["BR001"], "city": ["Pune", "Agra"] * 5 + ["Pune"]})
    assert any("1 row(s) repeat a key" in f for f in knowledge.build_profile(twice)["columns"][0]["flags"])
    # a clean master: a key, and nothing to say
    clean = knowledge.build_profile(pa.table({"branch_code": codes, "city": ["Pune", "Agra"] * 5}))
    assert clean["keys"] == ["branch_code"] and "flags" not in clean["columns"][0]


def test_a_profile_made_before_the_profiler_learned_something_is_made_again(da):
    knowledge.learn_files()
    r = knowledge.profile("files.branch_master")
    assert r["profile"]["v"] == knowledge.PROFILE_VERSION
    old = dict(r["profile"])
    old.pop("v")
    with knowledge._lock:
        knowledge.db().execute("UPDATE profiles SET profile = ? WHERE ref = ?", (json.dumps(old), knowledge._ref_key("files.branch_master")))
    again = knowledge.profile("files.branch_master")
    assert again["fresh"] and again["stale_reason"] == "tables are measured in more detail now" and again["profile"]["v"] == knowledge.PROFILE_VERSION
    assert not knowledge.profile("files.branch_master")["fresh"]
