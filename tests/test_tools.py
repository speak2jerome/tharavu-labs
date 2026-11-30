"""The tools added from what the first real runs showed: join diagnostics, table comparison, SQL helpers, the skill
catalogue. (The skills themselves run in the sandbox: tests/test_sandbox.py.)"""
from __future__ import annotations

import pytest

from conftest import need


def rows(result):
    assert result["ok"], result
    t = result["table"]
    return [dict(zip(t["columns"], r)) for r in t["rows"]]


def test_sql_helpers_exist(da):
    r = rows(da("sql", {"query": "SELECT initcap('  NORTH east ') AS a, title('central') AS b, proper('wEST') AS c, clean_key(' br001 ') AS k, "
                                 "pct(1, 3) AS p, pct(1, 0) AS z, safe_div(10, 4) AS d"}))[0]
    assert r == {"a": "North East", "b": "Central", "c": "West", "k": "BR001", "p": 33.33, "z": None, "d": 2.5}
    clean = rows(da("sql", {"query": "SELECT count(DISTINCT clean_key(branch_code)) AS n, count(DISTINCT initcap(region)) AS r FROM files.branch_master"}))[0]
    assert clean == {"n": 57, "r": 5}                                # the messy branch file, tidied with two helpers


def test_keys_reads_a_join_before_it_is_made(da):
    assert da("sql", {"query": "SELECT * FROM (VALUES ('BR001', 10), ('BR001', 20), ('BR002', 5), ('BR077', 1), (NULL, 3)) t(branch_code, amount)",
                      "save_as": "tk_fact"})["ok"]
    assert da("sql", {"query": "SELECT * FROM (VALUES ('BR001', 'North'), (' br002 ', 'South'), ('BR003', 'East'), ('BR003', 'East2')) t(code, region)",
                      "save_as": "tk_dim"})["ok"]
    r = da("keys", {"left": "cache.tk_fact", "right": "cache.tk_dim", "left_key": "branch_code", "right_key": "code"})
    assert r["ok"] and "check the notes" in r["summary"], r
    t = {row[0]: row[1:] for row in r["table"]["rows"]}
    assert t["rows"] == [5, 4] and t["distinct keys"] == [3, 3] and t["rows with an empty key"] == [1, 0]
    assert t["keys that appear more than once"] == [1, 1] and t["keys not found on the other side"] == [2, 2]
    notes = " | ".join(r["notes"])
    assert "keeps 2 of 5 left rows (40.0%)" in notes
    assert "with clean_key() on both sides 2 keys match instead of 1" in notes
    assert "left only (rows): BR002 (1), BR077 (1)" in notes and "BR003 (2)" in notes

    assert da("sql", {"query": "SELECT * FROM (VALUES ('BR001', 'North'), ('BR001', 'Dup')) t(code, region)", "save_as": "tk_dup"})["ok"]
    multi = da("keys", {"left": "cache.tk_fact", "right": "cache.tk_dup", "left_key": "branch_code", "right_key": "code"})
    assert any("MULTIPLIES rows (4 from 2)" in n for n in multi["notes"])

    same = da("keys", {"left": "cache.tk_dim", "right": "SELECT DISTINCT code FROM cache.tk_dim", "on": "code"})
    assert same["ok"] and "clean one-to-one or many-to-one join" in same["summary"]
    assert not da("keys", {"left": "cache.tk_fact", "right": "cache.tk_dim"})["ok"]
    assert not da("keys", {"left": "cache.tk_fact", "right": "cache.tk_dim", "on": "nope"})["ok"]
    for t_ in ("tk_fact", "tk_dim", "tk_dup"):
        da("drop", {"name": t_})


def test_compare_finds_what_changed(da):
    assert da("sql", {"query": "SELECT * FROM (VALUES ('North', 100.00, 'ok'), ('South', 200.00, 'ok'), ('East', 300.00, 'ok')) t(region, fee, flag)",
                      "save_as": "tc_old"})["ok"]
    assert da("sql", {"query": "SELECT * FROM (VALUES ('North', 100.004, 'ok', 1), ('South', 250.00, 'late', 2), ('West', 50.00, 'ok', 3)) t(region, fee, flag, extra)",
                      "save_as": "tc_new"})["ok"]
    r = da("compare", {"old": "cache.tc_old", "new": "cache.tc_new", "key": "region"})
    assert r["ok"] and r["summary"] == "2 column(s) differ", r
    by = {row[0]: row for row in r["table"]["rows"]}
    assert by["fee"][1] == 2 and by["flag"][1] == 1 and "South" in by["fee"][2] and "→" in by["flag"][2]
    notes = " | ".join(r["notes"])
    assert "1 key(s) only in the first, 1 only in the second" in notes and "only in the second: extra" in notes
    tol = da("compare", {"old": "cache.tc_old", "new": "cache.tc_new", "key": "region", "tolerance": 0.01})
    assert {row[0]: row[1] for row in tol["table"]["rows"]} == {"fee": 1, "flag": 1}          # the rounding difference is ignored
    same = da("compare", {"old": "cache.tc_old", "new": "SELECT * FROM cache.tc_old", "key": "region"})
    assert same["summary"] == "the two tables are identical on their shared columns"
    dup = da("compare", {"old": "cache.tc_old", "new": "SELECT * FROM cache.tc_old UNION ALL SELECT * FROM cache.tc_old", "key": "region"})
    assert not dup["ok"] and "not unique" in dup["error"]
    for t_ in ("tc_old", "tc_new"):
        da("drop", {"name": t_})


@pytest.mark.sources
def test_keys_on_the_real_messy_reference_file(sources, da):
    need(sources, "erp")
    r = da("keys", {"left": "erp.core.accounts", "right": "files.branch_master", "on": "branch_code"})
    assert r["ok"], r
    notes = " | ".join(r["notes"])
    assert "case and spaces matter here" in notes and "left only" in notes
    assert "right only (rows): ' BR002 ' (1)" in notes               # the padded codes are quoted, so the spaces can be seen


def test_an_old_cached_copy_of_a_source_that_is_down_says_so(monkeypatch):
    """UC-10 with the real model: the database was stopped, the analyst answered from a copy 9.5 hours old and did not
    know either fact was worth mentioning. The result's note now carries it."""
    import time
    from contextlib import contextmanager

    from da_server import engine

    calls = []

    @contextmanager
    def down(conn):
        calls.append(conn)
        raise ConnectionRefusedError("no route")
        yield                                                     # pragma: no cover

    class Up:
        def test(self):
            return "MySQL 8.4"

    @contextmanager
    def up(conn):
        calls.append(conn)
        yield Up()

    info = {"age_s": 9.5 * 3600, "table": "src_lending__lending__loans", "rows": 5000, "pulled": False}
    engine._alive.clear()
    monkeypatch.setattr(engine, "open_connector", down)
    note = engine.cache_note("lending.lending.loans", "lending", info)
    assert "from the cache (9.5 h old)" in note and "NOT reachable right now" in note and "tell the user" in note
    engine.cache_note("lending.lending.loans", "lending", info)
    assert calls == ["lending"]                                    # asked once, remembered for a short while (45 s)

    engine._alive.clear()
    monkeypatch.setattr(engine, "open_connector", up)
    assert engine.cache_note("lending.lending.loans", "lending", info) == \
        "lending.lending.loans: from the cache (9.5 h old; da refresh src_lending__lending__loans to re-read)"

    engine._alive.clear()
    calls.clear()
    monkeypatch.setattr(engine, "open_connector", down)
    fresh = engine.cache_note("lending.lending.loans", "lending", {**info, "age_s": 600})
    assert "NOT reachable" not in fresh and calls == []            # a recent copy is not second-guessed

    @contextmanager
    def slow(conn):
        time.sleep(1.5)
        yield Up()

    engine._alive.clear()
    monkeypatch.setattr(engine, "open_connector", slow)
    assert engine.source_alive("lending", wait_s=0.2) is None      # could not tell in time: no claim either way
    assert "NOT reachable" not in engine.cache_note("lending.lending.loans", "lending", info)
    engine._alive.clear()


def test_the_skill_catalogue(da):
    r = da("skill list", {})
    names = [row[0] for row in r["table"]["rows"]]
    assert names == ["anomaly", "drivers", "forecast", "groups", "pareto", "segment", "trend"]
    assert all(len(row[1]) > 30 for row in r["table"]["rows"])
    run = da("skill run", {"args": "trend --table cache.x"})
    assert not run["ok"] and "inside the sandbox" in run["error"]
    assert "skills: anomaly" in da("skill run", {"args": "nonsense"})["hint"]
