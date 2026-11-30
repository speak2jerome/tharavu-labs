"""Tools chosen from what the first real runs showed (ledger/PERFORMANCE.md).

Gateway commands for the checks an engineer or analyst repeats by hand around every join and every load:

  da keys      will this join work? match rates, duplicates, orphans, keys that differ only by case or spaces
  da compare   what changed between two tables: rows added, removed, changed, column by column

and the catalogue of *skills*: analysis recipes that run as Python in the sandbox (`da skill run <name> …`), each
doing one job properly (a hold-out, a baseline, a test, a chart) and printing a short, quotable result. They exist
because hand-written statistics were where the model spent most of its thinking and made most of its mistakes.
"""
from __future__ import annotations

import re

from . import config
from .commands import Arg, command, fail, ok, rows_table
from .engine import EngineError, engine

SKILLS_DIR = config.ROOT / "da_client" / "skills"


def _one(sql: str):
    table, _ = engine().run(sql)
    return table.to_pylist()[0] if table is not None and table.num_rows else {}


def _ident(col: str) -> str:
    col = col.strip().strip('"`[]')
    if not re.fullmatch(r"[\w .$-]+", col):
        raise ValueError(f"not a column name: {col}")
    return '"' + col.replace('"', '""') + '"'


def _source(ref: str) -> str:
    r = ref.strip()
    return f"({r})" if r.lower().startswith(("select", "with")) else r


@command("keys", "Check a join before relying on it: how many keys match between two tables, duplicates on each side, "
                 "keys found on one side only, and keys that would match if case and spaces were ignored.",
         [Arg("left", "the left table (or a SELECT in quotes)"), Arg("right", "the right table"),
          Arg("--on", "the key column when it has the same name on both sides", required=False, dest="on"),
          Arg("--left-key", "key column on the left", required=False), Arg("--right-key", "key column on the right", required=False)],
         group="Analyse", examples=["da keys cache.txns files.branch_master --on branch_code",
                                    "da keys erp.core.accounts crm.crm.customers --left-key customer_id --right-key customer_id"])
def cmd_keys(left: str, right: str, on: str | None = None, left_key: str | None = None, right_key: str | None = None) -> dict:
    lk, rk = left_key or on, right_key or on
    if not lk or not rk:
        return fail("say which column is the key: --on <column>, or --left-key and --right-key")
    try:
        lcol, rcol, lsrc, rsrc = _ident(lk), _ident(rk), _source(left), _source(right)
        s = _one(f"""
            WITH l AS (SELECT {lcol}::VARCHAR AS k FROM {lsrc}), r AS (SELECT {rcol}::VARCHAR AS k FROM {rsrc}),
                 ld AS (SELECT k, count(*) AS n FROM l WHERE k IS NOT NULL GROUP BY k),
                 rd AS (SELECT k, count(*) AS n FROM r WHERE k IS NOT NULL GROUP BY k),
                 lc AS (SELECT clean_key(k) AS k, count(*) AS n FROM l WHERE k IS NOT NULL GROUP BY 1),
                 rc AS (SELECT clean_key(k) AS k, count(*) AS n FROM r WHERE k IS NOT NULL GROUP BY 1)
            SELECT (SELECT count(*) FROM l) AS l_rows, (SELECT count(*) FROM r) AS r_rows,
                   (SELECT count(*) FROM l WHERE k IS NULL) AS l_null, (SELECT count(*) FROM r WHERE k IS NULL) AS r_null,
                   (SELECT count(*) FROM ld) AS l_keys, (SELECT count(*) FROM rd) AS r_keys,
                   (SELECT count(*) FROM ld WHERE n > 1) AS l_dup, (SELECT count(*) FROM rd WHERE n > 1) AS r_dup,
                   (SELECT count(*) FROM ld JOIN rd USING (k)) AS both_keys,
                   (SELECT coalesce(sum(ld.n), 0) FROM ld JOIN rd USING (k)) AS l_rows_matched,
                   (SELECT coalesce(sum(ld.n * rd.n), 0) FROM ld JOIN rd USING (k)) AS join_rows,
                   (SELECT count(*) FROM lc JOIN rc USING (k)) AS both_clean,
                   (SELECT count(*) FROM lc) AS l_clean, (SELECT count(*) FROM rc) AS r_clean""")
        only_l, _ = engine().run(f"SELECT k, n FROM (SELECT {lcol}::VARCHAR AS k, count(*) AS n FROM {lsrc} GROUP BY 1) WHERE k IS NOT NULL "
                                 f"AND k NOT IN (SELECT {rcol}::VARCHAR FROM {rsrc} WHERE {rcol} IS NOT NULL) ORDER BY n DESC, k LIMIT 8")
        only_r, _ = engine().run(f"SELECT k, n FROM (SELECT {rcol}::VARCHAR AS k, count(*) AS n FROM {rsrc} GROUP BY 1) WHERE k IS NOT NULL "
                                 f"AND k NOT IN (SELECT {lcol}::VARCHAR FROM {lsrc} WHERE {lcol} IS NOT NULL) ORDER BY n DESC, k LIMIT 8")
    except (EngineError, ValueError) as e:
        return fail(str(e), getattr(e, "hint", None) or "da know <table> shows the columns")
    rows = [["rows", s["l_rows"], s["r_rows"]], ["distinct keys", s["l_keys"], s["r_keys"]], ["rows with an empty key", s["l_null"], s["r_null"]],
            ["keys that appear more than once", s["l_dup"], s["r_dup"]],
            ["keys found on the other side", s["both_keys"], s["both_keys"]],
            ["keys not found on the other side", s["l_keys"] - s["both_keys"], s["r_keys"] - s["both_keys"]]]
    notes = []
    share = s["l_rows_matched"] / s["l_rows"] if s["l_rows"] else 0
    notes.append(f"an inner join keeps {s['l_rows_matched']:,} of {s['l_rows']:,} left rows ({share:.1%}) and returns {s['join_rows']:,} rows")
    if s["join_rows"] > s["l_rows_matched"]:
        notes.append(f"the join MULTIPLIES rows ({s['join_rows']:,} from {s['l_rows_matched']:,}): the right side has duplicate keys. "
                     "De-duplicate it first (QUALIFY row_number() OVER (PARTITION BY key ORDER BY …) = 1)")
    gained = s["both_clean"] - s["both_keys"]
    if gained > 0 or s["l_clean"] < s["l_keys"] or s["r_clean"] < s["r_keys"]:
        notes.append(f"case and spaces matter here: with clean_key() on both sides {s['both_clean']} keys match instead of {s['both_keys']}"
                     + (f"; the left has {s['l_keys'] - s['l_clean']} and the right {s['r_keys'] - s['r_clean']} keys that differ only by case or spaces"
                        if s["l_clean"] < s["l_keys"] or s["r_clean"] < s["r_keys"] else ""))
    show = lambda k: f"'{k}'" if k != k.strip() else k                    # noqa: E731  stray spaces are the finding: make them visible
    if only_l is not None and only_l.num_rows:
        notes.append("left only (rows): " + ", ".join(f"{show(r['k'])} ({r['n']})" for r in only_l.to_pylist()))
    if only_r is not None and only_r.num_rows:
        notes.append("right only (rows): " + ", ".join(f"{show(r['k'])} ({r['n']})" for r in only_r.to_pylist()))
    verdict = "clean one-to-one or many-to-one join" if s["join_rows"] == s["l_rows_matched"] and share > 0.999 and gained <= 0 else "check the notes before joining"
    return ok(f"{lk} ↔ {rk}: {verdict}", table=rows_table(["", "left", "right"], rows), notes=notes)


@command("compare", "What differs between two tables with the same key: rows only in one, rows whose values changed, and "
                    "which columns changed how often. For reconciling a load, or yesterday against today.",
         [Arg("old", "the first table (or a SELECT in quotes)"), Arg("new", "the second table"),
          Arg("--key", "the key column(s), comma-separated"),
          Arg("--tolerance", "numbers this close count as equal (default 0)", "float", False, 0.0, "tolerance")],
         group="Analyse", examples=["da compare cache.fees_yesterday cache.fees_today --key region",
                                    "da compare cache.loaded erp.core.accounts --key account_id --tolerance 0.005"])
def cmd_compare(old: str, new: str, key: str, tolerance: float = 0.0) -> dict:
    try:
        keys = [_ident(k) for k in key.split(",") if k.strip()]
        if not keys:
            return fail("give the key column(s): --key <column>")
        a, b = _source(old), _source(new)
        eng = engine()
        cols_a = [c["name"] for c in eng.describe(old)] if not old.strip().lower().startswith(("select", "with")) else None
        cols_b = [c["name"] for c in eng.describe(new)] if not new.strip().lower().startswith(("select", "with")) else None
        if cols_a is None or cols_b is None:
            ta, _ = eng.run(f"SELECT * FROM {a} LIMIT 0")
            tb, _ = eng.run(f"SELECT * FROM {b} LIMIT 0")
            cols_a, cols_b = cols_a or ta.column_names, cols_b or tb.column_names
        plain_keys = [k.strip('"') for k in keys]
        shared = [c for c in cols_a if c in cols_b and c not in plain_keys]
        on = " AND ".join(f"a.{k} IS NOT DISTINCT FROM b.{k}" for k in keys)
        kexpr = ", ".join(keys)
        counts = _one(f"""SELECT (SELECT count(*) FROM {a}) AS a_rows, (SELECT count(*) FROM {b}) AS b_rows,
                                 (SELECT count(*) FROM (SELECT {kexpr} FROM {a} GROUP BY ALL HAVING count(*) > 1)) AS a_dup,
                                 (SELECT count(*) FROM (SELECT {kexpr} FROM {b} GROUP BY ALL HAVING count(*) > 1)) AS b_dup,
                                 (SELECT count(*) FROM {a} a WHERE NOT EXISTS (SELECT 1 FROM {b} b WHERE {on})) AS only_a,
                                 (SELECT count(*) FROM {b} b WHERE NOT EXISTS (SELECT 1 FROM {a} a WHERE {on})) AS only_b""")
        if counts["a_dup"] or counts["b_dup"]:
            return fail(f"{key} is not unique: {counts['a_dup']} duplicate key(s) in the first table, {counts['b_dup']} in the second",
                        "compare needs a key that identifies a row; da keys shows duplicates")
        diffs = []
        tol = float(tolerance or 0)
        for c in shared[:60]:
            q = _ident(c)
            differs = (f"(TRY_CAST(a.{q} AS DOUBLE) IS NOT NULL AND TRY_CAST(b.{q} AS DOUBLE) IS NOT NULL AND "
                       f"abs(TRY_CAST(a.{q} AS DOUBLE) - TRY_CAST(b.{q} AS DOUBLE)) > {tol}) OR "
                       f"((TRY_CAST(a.{q} AS DOUBLE) IS NULL OR TRY_CAST(b.{q} AS DOUBLE) IS NULL) AND a.{q}::VARCHAR IS DISTINCT FROM b.{q}::VARCHAR)")
            n = _one(f"SELECT count(*) AS n FROM {a} a JOIN {b} b ON {on} WHERE {differs}")["n"]
            if n:
                ex, _ = eng.run(f"SELECT {', '.join('a.' + k for k in keys)}, a.{q}::VARCHAR AS old, b.{q}::VARCHAR AS new "
                                f"FROM {a} a JOIN {b} b ON {on} WHERE {differs} LIMIT 2")
                sample = "; ".join(f"{' / '.join(str(r[k.strip(chr(34))]) for k in keys)}: {r['old']} → {r['new']}" for r in ex.to_pylist())
                diffs.append([c, n, sample[:120]])
        changed_rows = 0
        if diffs:
            cond = " OR ".join(f"a.{_ident(d[0])}::VARCHAR IS DISTINCT FROM b.{_ident(d[0])}::VARCHAR" for d in diffs)
            changed_rows = _one(f"SELECT count(*) AS n FROM {a} a JOIN {b} b ON {on} WHERE {cond}")["n"]
    except (EngineError, ValueError) as e:
        return fail(str(e), getattr(e, "hint", None))
    notes = [f"{counts['a_rows']:,} rows in the first, {counts['b_rows']:,} in the second",
             f"{counts['only_a']:,} key(s) only in the first, {counts['only_b']:,} only in the second, about {changed_rows:,} row(s) with a changed value"]
    only_cols = [c for c in cols_a if c not in cols_b], [c for c in cols_b if c not in cols_a]
    if only_cols[0] or only_cols[1]:
        notes.append(f"columns only in the first: {', '.join(only_cols[0]) or 'none'}; only in the second: {', '.join(only_cols[1]) or 'none'}")
    same = not diffs and not counts["only_a"] and not counts["only_b"]
    return ok("the two tables are identical on their shared columns" if same else f"{len(diffs)} column(s) differ",
              table=rows_table(["column", "rows that differ", "examples (key: old → new)"], diffs) if diffs else None, notes=notes)


# ====================================================================== the skill catalogue
def catalogue() -> list[dict]:
    """Skills are Python files in da_client/skills/ whose docstring starts with 'name: one line'; the lines after
    'usage:' are shown as its help."""
    out = []
    extra = config.SANDBOX_SHARE / "skills"                       # what plugins added (plugins.py)
    for f in sorted(SKILLS_DIR.glob("*.py")) + (sorted(extra.glob("*.py")) if extra.is_dir() else []):
        if f.name.startswith("_"):
            continue
        text = f.read_text(encoding="utf-8")
        m = re.search(r'"""(.*?)"""', text, re.S)
        doc = (m.group(1) if m else "").strip()
        first = doc.splitlines()[0] if doc else ""
        usage = doc.split("usage:", 1)[1].strip() if "usage:" in doc else ""
        out.append({"name": f.stem, "summary": first.split(":", 1)[-1].strip(), "usage": usage})
    return out


@command("skill list", "Analysis recipes that run in the sandbox: trends, anomalies, drivers of an outcome, segments, "
                       "group comparisons, forecasts, contribution. Each prints a short result and saves a chart.",
         group="Skills")
def cmd_skill_list() -> dict:
    cat = catalogue()
    return ok(f"{len(cat)} skill(s)", table=rows_table(["skill", "what it does"], [[c["name"], c["summary"]] for c in cat]),
              hint="da skill run <skill> --help shows its options; every skill takes --table <table> or --sql \"<SELECT>\"")


@command("skill run", "Run an analysis recipe (see da skill list).", [Arg("args", "the skill and its options", rest=True)], group="Skills",
         examples=["da skill run trend --table cache.monthly_fees --date month --value fee_income",
                   "da skill run drivers --table lending.lending.loans --target defaulted"])
def cmd_skill_run(args: str) -> dict:
    name = (args or "").split()[0] if (args or "").split() else ""
    known = [c["name"] for c in catalogue()]
    if name not in known:
        return fail(f"there is no skill '{name}'", "skills: " + ", ".join(known))
    return fail("skills run inside the sandbox, not at the gateway", f"in the shell: da skill run {name} …")
