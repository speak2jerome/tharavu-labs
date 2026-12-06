"""What is already known about the data, kept between chats.

Most analysis is repetitive: the same sources, the same tables, the same quirks. In the first end-to-end runs a
third of the analyst's calls went into re-learning them (ledger/PERFORMANCE.md). This module keeps that knowledge
on the host (STATE/knowledge.sqlite) and hands it back cheaply:

  objects    every table, collection and file table of every connection: kind, row count, columns and types
  profiles   per table: for each column nulls, distinct values, range, the common values, and hygiene flags
             (stray spaces, case variants, mixed date formats), plus candidate keys and a few sample rows
  notes      what a person or the analyst wrote down about a table or a column ("only 'posted' rows count")

Freshness, in order of cost:
  * a table's *fingerprint* is its row count and its columns. Listing a connection is one cheap metadata query,
    so listings are re-read when older than `schema_ttl_hours`, and a changed fingerprint marks that table's
    profile as stale;
  * a profile is kept for `profile_ttl_hours` and for as long as the fingerprint stands;
  * anything can be re-read on demand: `da schema <conn> --refresh`, `da know <table> --refresh`, or the Studio's
    Data panel.

The compact "data map" built from this is part of the analyst's standing instructions, so a chat starts knowing
where things are. The map is deliberately free of timestamps and exact counts: it only changes when the data's
shape changes, which keeps the model's prompt cache valid from turn to turn.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time

import pyarrow as pa

from . import config, guides
from .commands import Arg, command, fail, ok, rows_table
from .connectors import open_connector
from .engine import EngineError, engine
from .vault import vault

SAMPLE_ROWS = 50_000               # rows read from a source table to profile it
TOP_VALUES = 8
MAX_COLUMNS = 80
_lock = threading.RLock()
_db: sqlite3.Connection | None = None


def db() -> sqlite3.Connection:
    global _db
    with _lock:
        if _db is None:
            path = config.STATE / "knowledge.sqlite"
            path.parent.mkdir(parents=True, exist_ok=True)
            _db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
            _db.executescript("""
                CREATE TABLE IF NOT EXISTS objects (conn TEXT, schema TEXT, name TEXT, kind TEXT, rows INTEGER, approx INTEGER,
                    columns TEXT, fingerprint TEXT, fetched_at REAL, PRIMARY KEY (conn, schema, name));
                CREATE TABLE IF NOT EXISTS listings (conn TEXT PRIMARY KEY, fetched_at REAL, error TEXT);
                CREATE TABLE IF NOT EXISTS profiles (ref TEXT PRIMARY KEY, fingerprint TEXT, profiled_at REAL, rows INTEGER,
                    sampled INTEGER, profile TEXT);
                CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT, col TEXT, text TEXT, by TEXT, at REAL);
            """)
        return _db


def close() -> None:
    global _db
    with _lock:
        if _db is not None:
            _db.close()
            _db = None


def ttl_seconds(setting: str, default_hours: float) -> float:
    """A freshness limit from the settings; 0 means "never trust what is stored"."""
    v = config.settings().get(setting)
    try:
        return float(default_hours if v is None else v) * 3600
    except (TypeError, ValueError):
        return default_hours * 3600


def _ref(conn: str, schema: str | None, name: str) -> str:
    return ".".join(p for p in (conn, schema, name) if p)


# What is known about a *source* is the same in every workspace. What is known about a workspace's own tables
# (files.*, cache.*) is not: two workspaces can each have a `files.sales`. Those are stored under a key that
# carries the workspace ("files@<id>"; the main workspace keeps the plain name, so nothing stored earlier moves).
LOCAL = ("files", "cache")


def _ws() -> str:
    from . import workspaces
    wid = workspaces.current_id()
    return "" if wid == workspaces.MAIN else "@" + wid


def _conn_key(conn: str) -> str:
    return conn + _ws() if conn in LOCAL else conn


def _ref_key(ref: str) -> str:
    head, dot, rest = ref.partition(".")
    return (head + _ws() + dot + rest).lower() if head.lower() in LOCAL else ref.lower()


def _mine(key: str) -> bool:
    """Is a stored connection or reference visible from the current workspace?"""
    base, at, wid = key.split(".", 1)[0].partition("@")
    return base not in LOCAL or (("@" + wid) if at else "") == _ws()


def _shown(key: str) -> str:
    head, dot, rest = key.partition(".")
    return head.split("@", 1)[0] + dot + rest


def fingerprint(rows, columns: list[dict] | None) -> str:
    cols = "|".join(f"{c['name']}:{c.get('type', '')}" for c in columns or [])
    return hashlib.sha1(f"{rows}#{cols}".encode()).hexdigest()[:16]


# ====================================================================== objects
def remember_objects(conn: str, objs: list[dict], with_columns: dict[str, list[dict]] | None = None) -> None:
    """Store a connection's listing. Tables that disappeared are forgotten; a table whose fingerprint changed
    keeps its profile row, which then no longer matches and counts as stale."""
    now = time.time()
    plain, conn = conn, _conn_key(conn)
    with _lock:
        d = db()
        old = {(r[0] or "", r[1]): (r[2], r[3]) for r in d.execute("SELECT schema, name, columns, rows FROM objects WHERE conn = ?", (conn,))}
        seen = set()
        for o in objs:
            key = (o.get("schema") or "", o["name"])
            seen.add(key)
            cols = (with_columns or {}).get(_ref(plain, o.get("schema"), o["name"]))
            if cols is None and key in old and old[key][0]:
                cols = json.loads(old[key][0])                   # a listing without columns keeps the known ones
            d.execute("INSERT OR REPLACE INTO objects VALUES (?,?,?,?,?,?,?,?,?)",
                      (conn, key[0], o["name"], o.get("kind") or "table", o.get("rows"), 1 if o.get("approx") else 0,
                       json.dumps(cols) if cols is not None else None, fingerprint(o.get("rows"), cols), now))
        for key in set(old) - seen:
            d.execute("DELETE FROM objects WHERE conn = ? AND schema = ? AND name = ?", (conn, key[0], key[1]))
        d.execute("INSERT OR REPLACE INTO listings VALUES (?,?,NULL)", (conn, now))


def remember_columns(conn: str, schema: str | None, name: str, cols: list[dict]) -> None:
    conn = _conn_key(conn)
    with _lock:
        row = db().execute("SELECT rows FROM objects WHERE conn = ? AND schema = ? AND name = ?", (conn, schema or "", name)).fetchone()
        if row is None:
            db().execute("INSERT OR REPLACE INTO objects VALUES (?,?,?,?,?,?,?,?,?)",
                         (conn, schema or "", name, "table", None, 0, json.dumps(cols), fingerprint(None, cols), time.time()))
        else:
            db().execute("UPDATE objects SET columns = ?, fingerprint = ? WHERE conn = ? AND schema = ? AND name = ?",
                         (json.dumps(cols), fingerprint(row[0], cols), conn, schema or "", name))


def objects(conn: str | None = None) -> list[dict]:
    q = "SELECT conn, schema, name, kind, rows, approx, columns, fingerprint, fetched_at FROM objects"
    with _lock:
        cur = db().execute(q + (" WHERE conn = ?" if conn else "") + " ORDER BY conn, schema, name",
                           (_conn_key(conn),) if conn else ())
        rows = [r for r in cur if _mine(r[0])]
    return [{"conn": _shown(r[0]), "schema": r[1] or None, "name": r[2], "kind": r[3], "rows": r[4], "approx": bool(r[5]),
             "columns": json.loads(r[6]) if r[6] else None, "fingerprint": r[7], "fetched_at": r[8],
             "ref": _ref(_shown(r[0]), r[1] or None, r[2])} for r in rows]


def listing_age(conn: str) -> float | None:
    with _lock:
        r = db().execute("SELECT fetched_at FROM listings WHERE conn = ?", (_conn_key(conn),)).fetchone()
    return time.time() - r[0] if r else None


def forget(conn: str) -> None:
    """A connection was removed or changed: nothing known about it can be trusted."""
    conn = _conn_key(conn)
    with _lock:
        d = db()
        d.execute("DELETE FROM objects WHERE conn = ?", (conn,))
        d.execute("DELETE FROM listings WHERE conn = ?", (conn,))
        d.execute("DELETE FROM profiles WHERE ref LIKE ?", (conn + ".%",))


def learn(conn: str, max_tables: int = 80, time_budget_s: float = 45) -> dict:
    """Read a connection's tables and their columns from the source and store them. One listing query plus one
    small metadata query per table, within a time budget."""
    t0 = time.time()
    try:
        with open_connector(conn) as c:
            objs = c.objects()
            estimates = getattr(c, "rows_are_estimates", False)
            cols: dict[str, list[dict]] = {}
            for o in objs[:max_tables]:
                if time.time() - t0 > time_budget_s:
                    break
                o["approx"] = bool(estimates and o.get("rows") is not None)
                try:
                    if estimates and o["kind"] == "table" and (o.get("rows") or 0) <= 2_000_000 and len(objs) <= 60:
                        o["rows"], o["approx"] = c.count(o.get("schema"), o["name"]), False
                    cols[_ref(conn, o.get("schema"), o["name"])] = [{"name": x["name"], "type": str(x.get("type") or "")}
                                                                    for x in c.columns(o.get("schema"), o["name"])]
                except Exception:                                # one table we may not read must not lose the rest
                    continue
    except Exception as e:
        from .connectors import clean_error
        from . import redact
        msg = redact.scrub_identity(redact.scrub_text(clean_error(e)))
        with _lock:
            db().execute("INSERT OR REPLACE INTO listings VALUES (?,?,?)", (conn, time.time(), msg[:300]))
        return {"conn": conn, "ok": False, "error": msg}
    remember_objects(conn, objs, cols)
    return {"conn": conn, "ok": True, "objects": len(objs), "with_columns": len(cols), "seconds": round(time.time() - t0, 1)}


def learn_files() -> None:
    """File tables of the workspace: their fingerprint is the file's size and modification time."""
    eng = engine()
    objs, cols = [], {}
    for f in eng.file_objects():
        name = f["table"].split(".", 1)[1]
        path = config.WORKSPACE / f["file"]
        try:
            st = path.stat()
            stamp = f"{st.st_size}:{int(st.st_mtime)}"
        except OSError:
            stamp = "?"
        known = next((o for o in objects("files") if o["name"] == name), None)
        if known and known["columns"] and known.get("fingerprint") == fingerprint(stamp, known["columns"]):
            objs.append({"schema": None, "name": name, "kind": "file", "rows": stamp})
            cols[_ref("files", None, name)] = known["columns"]
            continue
        try:
            c = [{"name": x["name"], "type": x["type"]} for x in eng.describe(f["table"])]
        except EngineError:
            c = []
        objs.append({"schema": None, "name": name, "kind": "file", "rows": stamp})
        cols[_ref("files", None, name)] = c
    remember_objects("files", objs, cols)


def refresh_all(force: bool = False) -> list[dict]:
    """Bring listings up to date: every connection whose listing is older than the limit (or all, when forced)."""
    ttl = ttl_seconds("schema_ttl_hours", 24)
    out = []
    names = {c["name"] for c in vault().list()}
    for known in {o["conn"] for o in objects()} - names - {"files"}:
        forget(known)
    for name in sorted(names):
        age = listing_age(name)
        if force or age is None or age > ttl:
            out.append(learn(name))
    try:
        learn_files()
    except Exception as e:
        out.append({"conn": "files", "ok": False, "error": f"{type(e).__name__}: {e}"})
    return out


# ====================================================================== profiles
def _source_rows(ref: str) -> tuple[pa.Table, int | None, bool]:
    """(rows to profile, the table's true row count when known, whether the rows are only a sample)."""
    parts = ref.split(".")
    head = parts[0].lower()
    if head in ("cache", "files", "pbi", "memory") or len(parts) == 1:
        eng = engine()
        table, _ = eng.run(f"SELECT * FROM {ref} LIMIT {SAMPLE_ROWS + 1}")
        if table is None:
            raise EngineError(f"{ref} returned no rows")
        if table.num_rows > SAMPLE_ROWS:
            total, _ = eng.run(f"SELECT count(*) AS n FROM {ref}")
            return table.slice(0, SAMPLE_ROWS), int(total.column(0)[0].as_py()), True
        return table, table.num_rows, False
    conn, schema, name = head, (parts[1] if len(parts) > 2 else None), ".".join(parts[2:]) if len(parts) > 2 else parts[1]
    with open_connector(conn) as c:
        res = c.read_object(schema, name, SAMPLE_ROWS)
        total = None
        if res.truncated:
            try:
                total = c.count(schema, name)
            except Exception:
                total = None
        else:
            total = res.table.num_rows
    return res.table, total, bool(res.truncated)


KEYISH = re.compile(r"(^|_)(id|code|key|no|number|ref)$", re.I)
PROFILE_VERSION = 2          # raise it when build_profile learns to see something new: stored profiles are then made again


def build_profile(table: pa.Table) -> dict:
    """Column statistics, common values and hygiene flags for a table held in memory."""
    import duckdb
    con = duckdb.connect(":memory:")
    try:
        con.register("t", table)
        n = table.num_rows
        summ = con.sql("SELECT column_name, column_type, null_percentage, approx_unique, min, max, avg FROM (SUMMARIZE SELECT * FROM t)").fetchall()
        cols = []
        for name, typ, nullp, uniq, mn, mx, avg in summ[:MAX_COLUMNS]:
            q = '"' + str(name).replace('"', '""') + '"'
            col = {"name": name, "type": str(typ), "nulls_pct": round(float(nullp or 0), 2), "distinct": int(uniq or 0)}
            texty = str(typ).upper().startswith(("VARCHAR", "CHAR", "TEXT", "STRING"))
            if n:
                exact = con.sql(f"SELECT count(DISTINCT {q}) FROM t").fetchall()[0][0]
                col["distinct"] = int(exact)
            if texty:
                flags = []
                spaces, variants, blanks = con.sql(
                    f"SELECT count(*) FILTER (WHERE {q} <> trim({q})), count(DISTINCT {q}) - count(DISTINCT lower(trim({q}))), "
                    f"count(*) FILTER (WHERE trim({q}) = '') FROM t").fetchall()[0]
                if spaces:
                    flags.append(f"{spaces} value(s) with leading or trailing spaces")
                if variants:
                    flags.append(f"{variants} value(s) differ only by case or spaces")
                if blanks:
                    flags.append(f"{blanks} empty string(s)")
                if flags:
                    col["flags"] = flags
                # how many different things it names once trimmed and case-folded: " br001 " and "BR001" are one branch
                col["_filled"], col["_clean"] = con.sql(f"SELECT count({q}), count(DISTINCT lower(trim({q}))) FROM t").fetchall()[0]
                lens = con.sql(f"SELECT min(length({q})), max(length({q})) FROM t").fetchall()[0]
                col["length"] = [lens[0], lens[1]]
            else:
                numeric = not str(typ).upper().startswith(("DATE", "TIME", "BOOL", "INTERVAL", "BLOB", "UUID"))
                col["min"], col["max"] = (_num(mn), _num(mx)) if numeric else (_plain(mn), _plain(mx))
                if avg is not None and not str(typ).upper().startswith(("DATE", "TIME")):
                    try:
                        col["mean"] = round(float(avg), 4)
                    except (TypeError, ValueError):
                        pass
            if n and (col["distinct"] <= 30 or texty):
                top = con.sql(f"SELECT {q}::VARCHAR, count(*) AS c FROM t WHERE {q} IS NOT NULL GROUP BY 1 ORDER BY c DESC, 1 LIMIT {TOP_VALUES}").fetchall()
                if top and not (texty and col["distinct"] > 0.9 * n and n > 50):       # skip free text and ids
                    col["top"] = [[str(v)[:60], int(c)] for v, c in top]
            if n and col.get("_clean", col["distinct"]) == n and col["nulls_pct"] == 0:
                col["unique"] = True                 # a key: still one row each once cleaned (66 spellings of 57 codes are not)
            cols.append(col)
        # The same thing on more than one row (an old row kept beside the new one). Two ways to see it: every row
        # spells the value its own way, but cleaned there are fewer (it looked like a key and is not one); or the
        # table has no key at all and the first column named like one (…_code, …_id) is nearly unique. A join to
        # such a table counts the other table's rows once per copy, and nothing in the result says so (UC-21).
        keyless = not any(c.get("unique") for c in cols)
        lead = next((c["name"] for c in cols if KEYISH.search(str(c["name"]))), None)
        for c in cols:
            filled, clean = c.pop("_filled", None), c.pop("_clean", None)
            if not filled or clean is None or clean >= filled:
                continue
            if c["distinct"] >= filled or (keyless and c["name"] == lead and clean >= 0.8 * filled):
                c.setdefault("flags", []).append(f"{filled - clean} row(s) repeat a key that another row has, once trimmed and "
                                                 f"case-folded: {clean} distinct in {filled} rows")
        sample = con.sql("SELECT * FROM t LIMIT 3").fetchall()
        names = [c["name"] for c in cols]
        return {"v": PROFILE_VERSION, "rows_profiled": n, "columns": cols, "keys": [c["name"] for c in cols if c.get("unique")][:5],
                "sample": [[_plain(v) for v in row[:len(names)]] for row in sample], "more_columns": max(0, len(summ) - MAX_COLUMNS)}
    finally:
        con.close()


def _plain(v):
    if v is None or isinstance(v, (int, float, bool)):
        return v
    s = str(v)
    return s if len(s) <= 60 else s[:57] + "…"


def _num(v):
    """SUMMARIZE reports minima and maxima as text; give numbers back as numbers."""
    if v is None or isinstance(v, (int, float)):
        return v
    try:
        f = float(str(v))
    except ValueError:
        return _plain(v)
    return int(f) if f == int(f) and abs(f) < 1e15 and "." not in str(v) else round(f, 6)


def _object_fingerprint(ref: str) -> str | None:
    parts = ref.split(".")
    conn = _conn_key(parts[0].lower())
    name = parts[-1]
    schema = parts[1] if len(parts) > 2 else None
    with _lock:
        r = db().execute("SELECT fingerprint FROM objects WHERE conn = ? AND lower(name) = lower(?) AND (schema = ? OR ? IS NULL)",
                         (conn, name, schema or "", schema)).fetchone()
    return r[0] if r else None


def _profile_version(stored: str | None) -> int:
    try:
        return int(json.loads(stored or "{}").get("v") or 1)
    except (ValueError, TypeError, AttributeError):
        return 0


def profile(ref: str, refresh: bool = False) -> dict:
    """The cached profile of a table, built now if there is none, it is stale, or `refresh` is set.
    Returns {"profile", "rows", "sampled", "profiled_at", "fresh": built just now, "stale_reason"}."""
    ttl = ttl_seconds("profile_ttl_hours", 168)
    fp = _object_fingerprint(ref)
    with _lock:
        row = db().execute("SELECT fingerprint, profiled_at, rows, sampled, profile FROM profiles WHERE ref = ?", (_ref_key(ref),)).fetchone()
    reason = None
    if row is not None and not refresh:
        if time.time() - row[1] > ttl:
            reason = "it was older than the limit"
        elif _profile_version(row[4]) < PROFILE_VERSION:
            reason = "tables are measured in more detail now"
        elif fp is not None and row[0] is not None and row[0] != fp:
            reason = "the table's row count or columns changed"
        else:
            return {"profile": json.loads(row[4]), "rows": row[2], "sampled": bool(row[3]), "profiled_at": row[1], "fresh": False,
                    "stale_reason": None}
    table, total, sampled = _source_rows(ref)
    prof = build_profile(table)
    now = time.time()
    with _lock:
        db().execute("INSERT OR REPLACE INTO profiles VALUES (?,?,?,?,?,?)",
                     (_ref_key(ref), fp, now, total, 1 if sampled else 0, json.dumps(prof, default=str)))
    return {"profile": prof, "rows": total, "sampled": sampled, "profiled_at": now, "fresh": True,
            "stale_reason": reason or ("refresh was asked for" if refresh and row is not None else None)}


def profile_missing(time_budget_s: float = 240, max_tables: int = 80) -> dict:
    """Measure every known table that has no usable profile yet, within a time budget. Run in the background after
    start: the data map can then show what a category column holds, and `da find` can search values, from the
    first chat on. (Found the hard way: asked "how are we doing?", the analyst *estimated* fee income from a fee
    schedule because nothing had told it that transactions carry `txn_type = 'fee'`.)"""
    t0, done, failed = time.time(), 0, []
    for o in objects():
        if done + len(failed) >= max_tables or time.time() - t0 > time_budget_s:
            break
        ref = f"files.{o['name']}" if o["conn"] == "files" else o["ref"]
        with _lock:
            row = db().execute("SELECT fingerprint, profiled_at, profile FROM profiles WHERE ref = ?", (_ref_key(ref),)).fetchone()
        if row is not None and time.time() - row[1] <= ttl_seconds("profile_ttl_hours", 168) and row[0] in (None, o["fingerprint"]) \
                and _profile_version(row[2]) >= PROFILE_VERSION:
            continue
        try:
            profile(ref)
            done += 1
        except Exception as e:                         # one unreadable table must not stop the rest
            failed.append(f"{ref}: {type(e).__name__}")
    return {"profiled": done, "failed": failed, "seconds": round(time.time() - t0, 1)}


def category_values(ref: str, max_columns: int = 4, max_values: int = 8) -> list[tuple[str, list[str]]]:
    """The columns of a profiled table that hold a handful of categories, with their values (alphabetical, so the
    text stays the same from day to day)."""
    p = profiled(ref)
    if not p:
        return []
    out = []
    for c in p["profile"].get("columns", []):
        top = c.get("top")
        if not top or c.get("unique") or not (2 <= c["distinct"] <= 12) or "min" in c:      # ids, free text, numbers: not categories
            continue
        vals = sorted({str(v).strip() for v, _ in top if str(v).strip()}, key=str.lower)
        if len(vals) >= 2 and all(len(v) <= 28 for v in vals):
            out.append((c["name"], vals[:max_values] + (["…"] if len(vals) > max_values else [])))
        if len(out) >= max_columns:
            break
    return out


QUIRKS = (("leading or trailing spaces", "stray spaces"), ("differ only by case or spaces", "case variants"), ("empty string", "empty strings"),
          ("repeat a key", "the same key on more than one row"))


def quirks(ref: str, max_columns: int = 4) -> list[tuple[str, list[str]]]:
    """Text columns of a profiled table whose values are untidy, in a few stable words (no counts). In the data map
    they warn before a join is made: a key with stray spaces or mixed case silently drops rows."""
    p = profiled(ref)
    if not p:
        return []
    out = []
    for c in p["profile"].get("columns", []):
        words = [short for needle, short in QUIRKS if any(needle in f for f in c.get("flags", []))]
        if words:
            out.append((c["name"], words))
        if len(out) >= max_columns:
            break
    return out


def profiled(ref: str) -> dict | None:
    with _lock:
        row = db().execute("SELECT profiled_at, rows, sampled, profile FROM profiles WHERE ref = ?", (_ref_key(ref),)).fetchone()
    return {"profiled_at": row[0], "rows": row[1], "sampled": bool(row[2]), "profile": json.loads(row[3])} if row else None


# ====================================================================== notes
def add_note(ref: str, text: str, by: str = "analyst", col: str | None = None) -> int:
    with _lock:
        cur = db().execute("INSERT INTO notes (ref, col, text, by, at) VALUES (?,?,?,?,?)",
                           (_ref_key(ref), (col or "").lower() or None, " ".join(text.split())[:400], by, time.time()))
        return int(cur.lastrowid)


def notes(ref: str | None = None) -> list[dict]:
    with _lock:
        cur = db().execute("SELECT id, ref, col, text, by, at FROM notes" + (" WHERE ref = ?" if ref else "") + " ORDER BY ref, id",
                           (_ref_key(ref),) if ref else ())
        return [{"id": r[0], "ref": _shown(r[1]), "column": r[2], "text": r[3], "by": r[4], "at": r[5]} for r in cur if _mine(r[1])]


def delete_note(note_id: int) -> bool:
    with _lock:
        return db().execute("DELETE FROM notes WHERE id = ?", (int(note_id),)).rowcount > 0


# ====================================================================== the data map (standing instructions)
def _round_rows(n) -> str:
    if not isinstance(n, int):
        return ""
    if n < 1000:
        return f"{n} rows"
    if n < 1_000_000:
        return f"~{n / 1000:.0f}k rows" if n >= 10_000 else f"~{n / 1000:.1f}k rows"
    return f"~{n / 1e6:.1f}M rows"


def _files_head() -> str:
    from . import workspaces
    if workspaces.layout_of(workspaces.current()) == workspaces.FOLDER:
        return "files in this folder and .tharavu/uploads/ (query as files.<name>)"
    return "files in data/ and uploads/ (query as files.<name>)"


def data_map(max_lines: int | None = None) -> str | None:
    """A few lines per source: its tables, their size class and columns. Stable text: no ages, no exact counts."""
    max_lines = int(max_lines or config.settings().get("data_map_max_lines") or 60)
    objs = objects()
    if not objs:
        return None
    types = {c["name"]: c["type"] for c in vault().list()}
    by_conn: dict[str, list[dict]] = {}
    for o in objs:
        by_conn.setdefault(o["conn"], []).append(o)
    lines = []
    all_notes = notes()
    budget = max(1, (max_lines - 4 - min(len(all_notes), 12)) // max(1, len(by_conn)))
    for conn in sorted(by_conn, key=lambda c: (c == "files", c)):
        items = by_conn[conn]
        head = _files_head() if conn == "files" else f"{conn} ({types.get(conn, '?')})"
        lines.append(f"- **{head}**")
        for o in items[:budget]:
            cols = [c["name"] for c in o["columns"] or []]
            shown = ", ".join(cols[:12]) + (f", +{len(cols) - 12} more" if len(cols) > 12 else "")
            size = "" if conn == "files" else _round_rows(o["rows"])
            ref = f"files.{o['name']}" if conn == "files" else o["ref"]
            lines.append(f"  - `{ref}`" + (f" {size}" if size else "") + (f": {shown}" if shown else ""))
            cats = category_values(ref)
            if cats:                                     # what the category columns hold: where a measure is recorded
                lines.append("    values: " + "; ".join(f"{name} = {' | '.join(vals)}" for name, vals in cats))
            dirty = quirks(ref)
            if dirty:                                    # untidy keys: said here, before a join quietly loses or doubles rows
                repeats = any("the same key" in x for _, w in dirty for x in w)
                lines.append("    untidy: " + "; ".join(f"{name} ({', '.join(w)})" for name, w in dirty)
                             + ": compare with clean_key(col)" + (", keep one row per key before anything joins to it (or the other table's rows are counted twice)" if repeats else "")
                             + ", and check a join with `da keys`")
        if len(items) > budget:
            lines.append(f"  - … {len(items) - budget} more: da schema {conn}")
    out = ["## The data map (known from earlier; trust it instead of re-exploring)", "",
           "`da know <table>` gives a table's columns with their values, ranges and quirks in one call. `da find <word>` "
           "searches table names, column names and known values: use it to find where a measure is recorded before "
           "you derive or estimate it. Row counts here are rounded: count when you need an exact figure.", ""] + lines
    if all_notes:
        out += ["", "Notes on the data (from the user and from earlier work):"]
        out += [f"- `{n['ref']}{'.' + n['column'] if n['column'] else ''}`: {n['text']}" for n in all_notes[:12]]
        if len(all_notes) > 12:
            out.append(f"- … {len(all_notes) - 12} more: da know <table>")
    return "\n".join(out)


@guides.section(20)
def _data_map_section(sid: str | None) -> str | None:
    return data_map()


# ====================================================================== commands
def _age(t: float) -> str:
    s = max(0, time.time() - t)
    return f"{int(s // 60)} min ago" if s < 5400 else (f"{s / 3600:.0f} h ago" if s < 172800 else f"{s / 86400:.0f} days ago")


def _fmt(x) -> str:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:.4g}"


def _sort_key(v):
    try:
        return (0, float(v), "")
    except (TypeError, ValueError):
        return (1, 0.0, str(v))


def _render_profile(ref: str, p: dict) -> tuple[list[list], list[str]]:
    rows = []
    for c in p["profile"]["columns"]:
        n = p["profile"]["rows_profiled"] or 1
        if "min" in c:                               # numbers and dates: the range first, the values when they are few
            vals = f"{c.get('min')} … {c.get('max')}" + (f" (mean {_fmt(c['mean'])})" if "mean" in c else "")
            if "top" in c and c["distinct"] <= 12:
                vals += "; values: " + ", ".join(str(v) for v, _ in sorted(c["top"], key=lambda x: _sort_key(x[0]))[:12])
        elif "top" in c and c["distinct"] <= 40:     # a category: its values with their shares
            vals = ", ".join(f"{v} ({cnt / n:.0%})" if cnt / n >= 0.01 else str(v) for v, cnt in c["top"][:6])
            if c["distinct"] > len(c["top"][:6]):
                vals += f", … {c['distinct']} values"
        elif "top" in c:                             # many different values (codes, names): a few examples are enough
            vals = "e.g. " + ", ".join(str(v) for v, _ in c["top"][:3])
        else:
            vals = f"text, {c.get('length', ['?', '?'])[0]}–{c.get('length', ['?', '?'])[1]} characters"
        note = "; ".join((["unique"] if c.get("unique") else []) + c.get("flags", []))
        rows.append([c["name"], c["type"], f"{c['nulls_pct']:g}%" if c["nulls_pct"] else "", c["distinct"], vals[:110], note[:110]])
    info = []
    if p["profile"].get("keys"):
        info.append("unique, never null (possible keys): " + ", ".join(p["profile"]["keys"]))
    return rows, info


@command("know", "Everything already known about a table in one call: columns, types, nulls, distinct values, ranges, "
                 "common values, data-quality flags, sample rows and notes. Kept between chats; built on first use.",
         [Arg("table", "a table: erp.core.transactions, files.branch_master, cache.fees; or a connection name for its tables", required=False),
          Arg("--refresh", "read it from the source again", "bool", False, False),
          Arg("--note", "write down something worth knowing next time (a rule, a caveat, a join key)", required=False),
          Arg("--column", "the column the note is about", required=False)],
         group="Sources", examples=["da know erp.core.transactions", "da know files.branch_master --refresh",
                                    'da know erp.core.transactions --column status --note "only \'posted\' rows count"'])
def cmd_know(table: str | None = None, refresh: bool = False, note: str | None = None, column: str | None = None) -> dict:
    if not table:
        age = min((listing_age(c["name"]) or 1e12 for c in vault().list()), default=None)
        text = data_map(200)
        if text is None:
            results = refresh_all(force=True)
            text = data_map(200)
            if text is None:
                return ok("nothing is known yet: no connections and no files", hint="the user adds connections in the Studio; files go in data/")
            return ok(f"learned {sum(r.get('objects', 0) for r in results)} tables", text=text)
        return ok("what is known about the data" + (f" (sources last read {_age(time.time() - age)})" if age and age < 1e11 else ""),
                  text=text, hint="da know <table> for one table; da schema <conn> --refresh to re-read a source")
    ref = table.strip().strip("`\"")
    parts = ref.split(".")
    if len(parts) == 1 and vault().exists(parts[0].lower()):
        conn = parts[0].lower()
        if refresh or listing_age(conn) is None:
            r = learn(conn)
            if not r["ok"]:
                return fail(f"{conn} could not be read: {r['error']}", "a source that is down is unavailable: tell the user")
        rows = [[o["ref"], o["kind"], ("~" if o["approx"] else "") + str(o["rows"]) if o["rows"] is not None else "?",
                 ", ".join(c["name"] for c in (o["columns"] or [])[:10]) + (" …" if len(o["columns"] or []) > 10 else "")]
                for o in objects(conn)]
        return ok(f"{conn}: {len(rows)} table(s) known", table=rows_table(["table", "kind", "rows", "columns"], rows),
                  hint="da know <table> for one table's values and quirks")
    if note:
        nid = add_note(ref, note, by="analyst", col=column)
        return ok(f"noted for next time (#{nid})", hint="it now appears in the data map of every chat")
    try:
        p = profile(ref, refresh=refresh)
    except EngineError as e:
        return fail(str(e), getattr(e, "hint", None))
    rows, info = _render_profile(ref, p)
    total = p["rows"]
    head = f"{ref}: " + (f"{total:,} rows" if isinstance(total, int) else "row count unknown") + f", {len(rows)} columns"
    notes_ = [("profiled just now" if p["fresh"] else f"profiled {_age(p['profiled_at'])}") +
              (f" from the first {p['profile']['rows_profiled']:,} rows" if p["sampled"] else "") +
              ("" if p["fresh"] else "; --refresh reads the source again")] + info
    if p.get("stale_reason"):
        notes_.append(f"re-profiled because {p['stale_reason']}")
    for n in notes(ref):
        notes_.append(f"known: {(n['column'] + ': ') if n['column'] else ''}{n['text']} ({n['by']})")
    for i, r in enumerate((p["profile"].get("sample") or [])[:2], 1):       # after the table: what a row looks like
        notes_.append(f"sample row {i}: " + " | ".join("" if v is None else str(v) for v in r[:16]))
    return ok(head, table=rows_table(["column", "type", "nulls", "distinct", "values", "notes"], rows), notes=notes_)


@command("find", "Search what is known about the data for a word: table names, column names, common values, notes.",
         [Arg("word", "what to look for, e.g. branch, fee, customer_id")], group="Sources", examples=["da find branch", "da find kyc"])
def cmd_find(word: str) -> dict:
    w = word.strip().lower()
    if len(w) < 2:
        return fail("give a word of at least two letters")
    if not objects():
        refresh_all()
    elif not objects("files"):
        # Sources listed first (a `da schema`, a `da know`) do not make the files in data/ known: look at them too.
        try:
            learn_files()
        except Exception:  # noqa: BLE001 — a file that cannot be read must not stop a search of everything else
            pass
    hits = []
    for o in objects():
        ref = f"files.{o['name']}" if o["conn"] == "files" else o["ref"]
        if w in o["name"].lower():
            hits.append([ref, "table name", ""])
        for c in o["columns"] or []:
            if w in c["name"].lower():
                hits.append([ref, "column", f"{c['name']} ({c['type']})"])
    with _lock:
        profs = db().execute("SELECT ref, profile FROM profiles").fetchall()
    for ref, prof in profs:
        if not _mine(ref):
            continue
        for c in json.loads(prof).get("columns", []):
            for v, _ in c.get("top", []):
                if w in str(v).lower():
                    hits.append([_shown(ref), "value", f"{c['name']} = {v}"])
    for n in notes():
        if w in n["text"].lower():
            hits.append([n["ref"], "note", n["text"][:90]])
    if not hits:
        return ok(f"nothing known matches '{word}'", hint="da schema <conn> --refresh re-reads a source; values are known only for tables that have been profiled (da know <table>)")
    return ok(f"{len(hits)} match(es) for '{word}'", table=rows_table(["table", "where", "what"], hits[:60]))
