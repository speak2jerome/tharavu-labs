"""The semantic layer: how this business defines its numbers, kept where the analyst *calls* them.

Without it, "net fee income" is whatever formula the model thinks of today. With it, the definition is written
once, versioned, and `da sem query net_fee_income --by region` computes exactly that, every time.

What can be defined
-------------------
* **dataset**    where rows live and how they relate: a table (`cache.txns`, `erp.dbo.accounts`, `files.x`,
                 `pbi.Sales`), a SELECT, or a query pulled from a source; its time column, its key, the datasets it
                 joins to (many-to-one), a filter that always applies.
* **dimension**  something to group or filter by: a column or an expression of one dataset.
* **metric**     a number: an aggregate over one dataset (with an optional row filter), or a formula over other
                 metrics (`{fee_income} / {active_accounts}`). A Power BI measure is a metric that carries its DAX.
* **calc**       a reusable calculation with parameters, usable in any SQL here (`fiscal_year(txn_date)`).
* **rule**       business logic in words (and optionally the SQL that applies it): what counts, what is excluded,
                 when a period starts.

Two spaces
----------
`user` is the analyst's: only the user changes it, in the Studio. `model` is the AI's own: it adds what it works
out or is told in a chat (`da sem define …`), and maintains it. Where both define a name, the user's is the
one in force. The AI cannot change a user definition; it can *suggest* a change, which the user accepts or
declines (an approval card). The user can promote a model definition into their own space.

Versions
--------
Every change is a new version with who, when and why. Nothing is overwritten: `history`, `revert` (which is
itself a new version) and the full text of each version are kept in `state/semantic.sqlite`.

A chat chooses how much of the layer it carries (sessions: `semantic` = which spaces, which domains).
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path

import sqlglot
from sqlglot import exp

from . import config, context, guides
from .commands import Arg, command, fail, ok, rows_table, table_result
from .engine import EngineError, engine, lit, q

SPACES = ("user", "model")
KINDS = ("metric", "dimension", "dataset", "calc", "rule")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,60}$")
GRAINS = ("day", "week", "month", "quarter", "year")
FORMATS = ("number", "currency", "percent", "ratio", "count")
COMMON = {"label", "description", "synonyms", "tags", "owner", "origin", "notes"}
FIELDS = {
    "metric": COMMON | {"dataset", "expr", "filter", "formula", "format", "unit", "decimals", "dax", "pbi", "translated"},
    "dimension": COMMON | {"dataset", "expr", "type", "pbi"},
    "dataset": COMMON | {"source", "sql", "pull", "time", "key", "joins", "filter", "pbi"},
    "calc": COMMON | {"params", "expr", "returns"},
    "rule": COMMON | {"text", "sql", "applies_to"},
}
_lock = threading.RLock()
_db: sqlite3.Connection | None = None


class SemanticError(ValueError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


def db() -> sqlite3.Connection:
    global _db
    with _lock:
        if _db is None:
            path = config.STATE / "semantic.sqlite"
            path.parent.mkdir(parents=True, exist_ok=True)
            _db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
            _db.executescript("""
                CREATE TABLE IF NOT EXISTS definitions (space TEXT, name TEXT, kind TEXT, domain TEXT, version INTEGER,
                    status TEXT, body TEXT, updated_at REAL, updated_by TEXT, PRIMARY KEY (space, name));
                CREATE TABLE IF NOT EXISTS versions (space TEXT, name TEXT, version INTEGER, kind TEXT, domain TEXT,
                    status TEXT, body TEXT, at REAL, by TEXT, note TEXT, session TEXT, PRIMARY KEY (space, name, version));
            """)
        return _db


def close() -> None:
    global _db
    with _lock:
        if _db is not None:
            _db.close()
            _db = None


# ====================================================================== definitions and their versions
_HEAD = "space, name, kind, domain, version, status, body, updated_at, updated_by"


def _head(r) -> dict:
    d = dict(zip(_HEAD.split(", "), r))
    d["body"] = json.loads(d["body"] or "{}")
    return d


def head(space: str, name: str) -> dict | None:
    with _lock:
        r = db().execute(f"SELECT {_HEAD} FROM definitions WHERE space = ? AND name = ?", (space, name)).fetchone()
    return _head(r) if r else None


def heads(spaces=SPACES, include_inactive: bool = True) -> list[dict]:
    with _lock:
        rows = db().execute(f"SELECT {_HEAD} FROM definitions ORDER BY kind, name, space").fetchall()
    return [d for d in map(_head, rows) if d["space"] in spaces and (include_inactive or d["status"] == "active")]


def domains() -> list[dict]:
    """[{domain, user: n, model: n}] for the new-chat dialog."""
    out: dict[str, dict] = {}
    for d in heads(include_inactive=False):
        rec = out.setdefault(d["domain"] or "", {"domain": d["domain"] or "", "user": 0, "model": 0})
        rec[d["space"]] += 1
    return sorted(out.values(), key=lambda r: r["domain"].lower())


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")[:56]
    if not s:
        s = "x"
    return s if s[0].isalpha() else "n_" + s


def _one_expression(sql: str, what: str) -> None:
    """Refuse anything that is not a single SQL expression (no statements smuggled into a definition)."""
    if ";" in sql:
        raise SemanticError(f"{what} must be one expression: no semicolons")
    try:
        trees = sqlglot.parse("SELECT " + sql, read="duckdb")
    except Exception as e:
        raise SemanticError(f"{what} is not valid SQL: {str(e).splitlines()[0][:200]}") from None
    # an expression alone: the SELECT wrapped around it has its one item and nothing else (no FROM, WHERE, …)
    if (len(trees) != 1 or not isinstance(trees[0], exp.Select) or len(trees[0].expressions) != 1
            or any(v for k, v in trees[0].args.items() if k != "expressions" and v)):
        raise SemanticError(f"{what} must be one expression, e.g. SUM(amount) or upper(trim(code))")


def _one_select(sql: str, what: str) -> None:
    try:
        trees = [t for t in sqlglot.parse(sql.strip().rstrip(";"), read="duckdb") if t is not None]
    except Exception as e:
        raise SemanticError(f"{what} is not valid SQL: {str(e).splitlines()[0][:200]}") from None
    if len(trees) != 1 or not isinstance(trees[0], (exp.Select, exp.Union, exp.Subquery)):
        raise SemanticError(f"{what} must be a single SELECT")


_SOURCE_RE = re.compile(r'^[A-Za-z_][\w$]*(\.("[^"]+"|[A-Za-z_][\w$ ]*)){0,2}$')
_REF = re.compile(r"\{([a-z][a-z0-9_]*)\}")


def clean(kind: str, name: str, body: dict) -> dict:
    """Check a definition's shape and return its body tidied. Raises SemanticError saying what to fix."""
    if kind not in KINDS:
        raise SemanticError(f"unknown kind '{kind}'", "kinds: " + ", ".join(KINDS))
    if not NAME_RE.match(name or ""):
        raise SemanticError(f"'{name}' is not a valid name", "lowercase letters, digits and underscores, starting with a "
                                                              "letter: net_fee_income. The readable name goes in --label")
    unknown = set(body) - FIELDS[kind]
    if unknown:
        raise SemanticError(f"a {kind} has no field(s): {', '.join(sorted(unknown))}", f"fields: {', '.join(sorted(FIELDS[kind]))}")
    b = {k: v for k, v in body.items() if v not in (None, "", [], {})}
    for k in ("label", "description", "text", "unit", "owner", "origin", "notes", "time", "key", "returns"):
        if k in b:
            b[k] = " ".join(str(b[k]).split())[:1200 if k in ("description", "text", "notes") else 120]
    for k in ("synonyms", "tags", "applies_to", "params"):
        if k in b:
            v = b[k] if isinstance(b[k], list) else re.split(r"\s*[,;]\s*", str(b[k]))
            b[k] = [str(x).strip() for x in v if str(x).strip()][:24]
    if kind == "metric":
        if b.get("formula"):
            if b.get("expr") or b.get("dataset"):
                raise SemanticError("a metric is either an aggregate over a dataset (--dataset, --expr) or a formula over "
                                    "other metrics (--formula), not both")
            refs = _REF.findall(b["formula"])
            if not refs:
                raise SemanticError("a formula names other metrics in braces", 'e.g. --formula "{fee_income} / {active_accounts}"')
            if name in refs:
                raise SemanticError("a metric cannot be part of its own formula")
            _one_expression(_REF.sub("1", b["formula"]), "the formula")
        elif b.get("expr"):
            if not b.get("dataset"):
                raise SemanticError("a metric needs the dataset its expression is computed over (--dataset)")
            _one_expression(b["expr"], "the expression")
            if not any(isinstance(n, exp.AggFunc) for n in sqlglot.parse_one("SELECT " + b["expr"], read="duckdb").walk()):
                raise SemanticError("a metric's expression must aggregate: SUM(…), COUNT(…), AVG(…), COUNT(DISTINCT …)",
                                    "a per-row calculation is a dimension or a calc")
        elif not b.get("dax"):
            raise SemanticError("a metric needs --dataset with --expr, or --formula")
        if b.get("filter"):
            _one_expression(b["filter"], "the filter")
        if b.get("format") and b["format"] not in FORMATS:
            raise SemanticError(f"format must be one of: {', '.join(FORMATS)}")
    elif kind == "dimension":
        if not b.get("dataset") or not b.get("expr"):
            raise SemanticError("a dimension needs --dataset and --expr (a column or an expression of that dataset)")
        _one_expression(b["expr"], "the expression")
    elif kind == "dataset":
        given = [k for k in ("source", "sql", "pull") if b.get(k)]
        if len(given) != 1:
            raise SemanticError("a dataset needs exactly one of: --source <table>, --sql \"<SELECT>\", or --pull-from <connection> with --sql")
        if b.get("source") and not _SOURCE_RE.match(b["source"]):
            raise SemanticError(f"'{b['source']}' is not a table name", "cache.<name>, files.<name>, <connection>.<schema>.<table> or pbi.<Table>")
        if b.get("sql"):
            _one_select(b["sql"], "the dataset's SQL")
        if b.get("pull"):
            p = b["pull"]
            if not isinstance(p, dict) or not p.get("conn") or not p.get("query"):
                raise SemanticError("a pulled dataset needs a connection and a query in the source's own language")
            b["pull"] = {"conn": str(p["conn"]).lower(), "query": str(p["query"]).strip()}
        joins = []
        for j in b.get("joins") or []:
            if not isinstance(j, dict) or not j.get("to") or not j.get("on"):
                raise SemanticError('a join is {"to": "<dataset>", "on": "{this}.<column> = {to}.<column>"}')
            if "{this}" not in j["on"] or "{to}" not in j["on"]:
                raise SemanticError("a join condition names both sides", 'e.g. "{this}.branch_code = {to}.branch_code"')
            _one_expression(j["on"].replace("{this}", "a").replace("{to}", "b"), "the join condition")
            joins.append({"to": str(j["to"]), "on": " ".join(str(j["on"]).split())})
        if joins:
            b["joins"] = joins
        for k in ("time", "filter"):
            if b.get(k):
                _one_expression(b[k], f"the dataset's {k}")
    elif kind == "calc":
        if not b.get("expr"):
            raise SemanticError("a calc needs --expr (and --params for its arguments)")
        for p in b.get("params") or []:
            if not re.fullmatch(r"[a-z_][a-z0-9_]*", p):
                raise SemanticError(f"'{p}' is not a parameter name", "lowercase letters, digits, underscores")
        _one_expression(b["expr"], "the expression")
    elif kind == "rule":
        if not (b.get("text") or b.get("description")):
            raise SemanticError("a rule needs its text (--text): the rule in one or two sentences")
        if not b.get("text"):
            b["text"] = b.pop("description")
    return b


def define(space: str, kind: str, name: str, body: dict, by: str, note: str = "", session: str | None = None,
           domain: str | None = None, status: str = "active") -> dict:
    """Create a definition or a new version of it. Returns {"definition": head, "created": bool, "changed": bool}."""
    if space not in SPACES:
        raise SemanticError(f"unknown space '{space}'")
    body = clean(kind, name, body)
    now = time.time()
    with _lock:
        cur = head(space, name)
        if cur and cur["kind"] != kind and cur["status"] != "deleted":
            raise SemanticError(f"'{name}' already exists as a {cur['kind']}", "pick another name, or retire the old one first")
        dom = (domain if domain is not None else (cur["domain"] if cur else "")) or ""
        if cur and cur["body"] == body and cur["status"] == status and (cur["domain"] or "") == dom:
            return {"definition": cur, "created": False, "changed": False}
        version = (_last_version(space, name) or 0) + 1
        payload = json.dumps(body, ensure_ascii=False, sort_keys=True)
        db().execute("INSERT OR REPLACE INTO definitions VALUES (?,?,?,?,?,?,?,?,?)", (space, name, kind, dom, version, status, payload, now, by))
        db().execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (space, name, version, kind, dom, status, payload, now, by, " ".join((note or "").split())[:400], session))
    return {"definition": head(space, name), "created": cur is None or cur["status"] == "deleted", "changed": True}


def _last_version(space: str, name: str) -> int | None:
    r = db().execute("SELECT max(version) FROM versions WHERE space = ? AND name = ?", (space, name)).fetchone()
    return r[0] if r else None


def history(space: str, name: str) -> list[dict]:
    with _lock:
        rows = db().execute("SELECT version, kind, domain, status, body, at, by, note, session FROM versions WHERE space = ? AND name = ? "
                            "ORDER BY version DESC", (space, name)).fetchall()
    return [{"version": r[0], "kind": r[1], "domain": r[2], "status": r[3], "body": json.loads(r[4] or "{}"), "at": r[5], "by": r[6],
             "note": r[7], "session": r[8]} for r in rows]


def set_status(space: str, name: str, status: str, by: str, note: str = "", session: str | None = None) -> dict:
    """`deprecated` keeps a definition readable but out of force; `deleted` takes it away (its versions stay)."""
    cur = head(space, name)
    if cur is None or cur["status"] == "deleted":
        raise KeyError(name)
    with _lock:
        version = (_last_version(space, name) or 0) + 1
        now = time.time()
        payload = json.dumps(cur["body"], ensure_ascii=False, sort_keys=True)
        db().execute("UPDATE definitions SET status = ?, version = ?, updated_at = ?, updated_by = ? WHERE space = ? AND name = ?",
                     (status, version, now, by, space, name))
        db().execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (space, name, version, cur["kind"], cur["domain"], status, payload, now, by, " ".join((note or "").split())[:400], session))
    return head(space, name)


def revert(space: str, name: str, version: int, by: str, session: str | None = None) -> dict:
    """Put an earlier version back in force, as a new version."""
    old = next((h for h in history(space, name) if h["version"] == int(version)), None)
    if old is None:
        raise KeyError(f"{name} v{version}")
    return define(space, old["kind"], name, old["body"], by, note=f"back to version {version}", session=session,
                  domain=old["domain"], status="active")


def promote(name: str, by: str = "user", keep: bool = False) -> dict:
    """The user adopts a definition the model made: it becomes the user's (and leaves the model's space)."""
    cur = head("model", name)
    if cur is None or cur["status"] == "deleted":
        raise KeyError(name)
    r = define("user", cur["kind"], name, cur["body"], by, note=f"adopted from the model's version {cur['version']}", domain=cur["domain"])
    if not keep:
        set_status("model", name, "deleted", by, note="adopted by the user")
    return r


def diff(old: dict, new: dict) -> list[str]:
    out = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k), new.get(k)
        if a != b:
            def s(v):
                return "(none)" if v is None else (json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v)[:160]
            out.append(f"{k}: {s(a)} → {s(b)}")
    return out


def public(d: dict) -> dict:
    b = d["body"]
    return {"space": d["space"], "name": d["name"], "kind": d["kind"], "domain": d["domain"] or "", "version": d["version"],
            "status": d["status"], "label": b.get("label") or d["name"].replace("_", " "),
            "description": b.get("description") or b.get("text") or "", "body": b, "updated_at": d["updated_at"],
            "updated_by": d["updated_by"]}


# ====================================================================== what is in force
class Scope:
    """The definitions in force: the spaces and domains a chat carries, the user's name winning over the model's."""

    def __init__(self, spaces=SPACES, domains: list[str] | None = None):
        self.spaces = tuple(s for s in SPACES if s in spaces)
        self.domains = None if domains is None else set(domains)
        self.defs: dict[str, dict] = {}
        self.shadowed: list[str] = []
        for d in sorted(heads(self.spaces, include_inactive=False), key=lambda d: SPACES.index(d["space"])):
            if self.domains is not None and (d["domain"] or "") not in self.domains:
                continue
            if d["name"] in self.defs:
                self.shadowed.append(d["name"])
                continue
            self.defs[d["name"]] = d

    @classmethod
    def for_session(cls, sid: str | None) -> "Scope":
        sem = None
        if sid:
            try:
                from .sessions import store
                sem = store().get(sid).get("semantic")
            except KeyError:
                sem = None
        if not sem:
            return cls()
        return cls(sem.get("spaces") if sem.get("spaces") is not None else SPACES, sem.get("domains"))

    def get(self, name: str, kind: str | None = None) -> dict | None:
        d = self.defs.get((name or "").strip().lower())
        return d if d and (kind is None or d["kind"] == kind) else None

    def kind(self, kind: str) -> list[dict]:
        return [d for d in self.defs.values() if d["kind"] == kind]

    def near(self, name: str, kind: str | None = None) -> list[str]:
        words = set(re.split(r"[_\W]+", name.lower())) - {""}
        scored = []
        for d in self.defs.values():
            if kind and d["kind"] != kind:
                continue
            hay = set(re.split(r"[_\W]+", (d["name"] + " " + " ".join(d["body"].get("synonyms") or []) + " " + (d["body"].get("label") or "")).lower()))
            n = len(words & hay)
            if n or name.lower() in d["name"]:
                scored.append((-n, d["name"]))
        return [n for _, n in sorted(scored)[:6]]


def scope() -> Scope:
    return Scope.for_session(context.session())


def find(sc: Scope, words: str) -> list[tuple[int, dict]]:
    """Definitions matching the words, best first: names and synonyms count most, then labels, then text."""
    terms = [w for w in re.split(r"[\s,]+", (words or "").lower()) if len(w) > 1]
    out = []
    for d in sc.defs.values():
        b = d["body"]
        name = d["name"].replace("_", " ")
        syn = " ".join(b.get("synonyms") or []).lower()
        label = (b.get("label") or "").lower()
        text = " ".join(str(b.get(k) or "") for k in ("description", "text", "expr", "formula", "dax", "source")).lower()
        score = sum(6 * (t in name) + 5 * (t in syn) + 4 * (t in label) + (t in text) for t in terms)
        if score:
            out.append((score, d))
    return sorted(out, key=lambda x: (-x[0], x[1]["name"]))


# ====================================================================== calcs as macros
def ensure_macros(eng=None, sc: Scope | None = None) -> list[str]:
    """Make the calcs in force callable in this workspace's SQL engine. Returns problems (a calc that would not
    compile is skipped, never fatal)."""
    eng = eng or engine()
    sc = sc or scope()
    calcs = sc.kind("calc")
    sig = tuple(sorted((d["name"], d["version"], d["space"]) for d in calcs))
    if getattr(eng, "_sem_sig", None) == sig:
        return []
    problems = []
    with eng._lock:
        cur = eng.con.cursor()
        for name in getattr(eng, "_sem_macros", set()) - {d["name"] for d in calcs}:
            try:
                cur.execute(f"DROP MACRO IF EXISTS {q(name)}")
            except Exception:
                pass
        made = set()
        for d in calcs:
            b = d["body"]
            try:
                cur.execute(f"CREATE OR REPLACE MACRO {q(d['name'])}({', '.join(b.get('params') or [])}) AS ({b['expr']})")
                made.add(d["name"])
            except Exception as e:
                problems.append(f"calc {d['name']}: {str(e).splitlines()[0][:160]}")
        eng._sem_macros, eng._sem_sig = made, sig
    return problems


# ====================================================================== from definitions to SQL
def _source_sql(sc: Scope, ds: dict, notes: list[str]) -> str:
    """A table expression for a dataset. A pulled dataset, or one backed by a Power BI file, is brought into the
    cache first when it is not there or has gone stale."""
    b = ds["body"]
    if b.get("sql"):
        return f"({b['sql'].strip().rstrip(';')})"
    if b.get("pull"):
        from .commands import dispatch
        name = ("sem_" + ds["name"])[:60]
        rec = engine().catalog_entry(name)
        if rec is None or rec["stale"]:
            r = dispatch("pull", {"conn": b["pull"]["conn"], "query": b["pull"]["query"], "as_name": name, "refresh": rec is not None})
            if not r.get("ok"):
                raise SemanticError(f"dataset {ds['name']} could not be pulled from {b['pull']['conn']}: {r.get('error')}", r.get("hint"))
            notes.append(f"dataset {ds['name']}: pulled from {b['pull']['conn']} into cache.{name}")
        return f"cache.{q(name)}"
    pbi = b.get("pbi") or {}
    if pbi.get("file") and pbi.get("table"):
        live = _pbi_live()
        if not (live and pbi["table"] in live["tables"]):
            return f"cache.{q(_pbi_file_table(pbi['file'], pbi['table'], notes))}"
    return b["source"]


def _pbi_file_table(file: str, table: str, notes: list[str]) -> str:
    """Rows of a table stored in a .pbix, copied into the cache (again when the file has changed)."""
    from . import pbi_files
    f = config.in_workspace(file, must_exist=True)
    name = ("pbif_" + slug(Path(file).stem)[:24] + "__" + slug(table))[:60]
    eng = engine()
    rec = eng.catalog_entry(name)
    stamp = f"{f.stat().st_size}:{int(f.stat().st_mtime)}"
    if rec is None or rec.get("query") != stamp:
        try:
            rows = pbi_files.table_rows(f, table)
        except pbi_files.PbiFileError as e:
            raise SemanticError(f"the rows of Power BI table '{table}' are not available: {e}") from None
        eng.store_table(name, rows, source="pbi", kind="pull", query=stamp)
        notes.append(f"Power BI table {table}: read from {file} into cache.{name} ({rows.num_rows:,} rows)")
    return name


_live: tuple[float, dict | None] = (0.0, None)


def _pbi_live() -> dict | None:
    """The open Power BI model ({tables, measures}) when there is one, asked at most every 20 s."""
    global _live
    if time.time() - _live[0] < 20:
        return _live[1]
    model = None
    try:
        from . import powerbi
        if powerbi.current() is not None:
            m = powerbi._model()
            model = {"tables": set(m["tables"]), "measures": {n for _, n, _ in m["measures"]}, "columns": m["tables"]}
    except Exception:
        model = None
    _live = (time.time(), model)
    return model


def _join_path(sc: Scope, start: str, goal: str) -> list[tuple[str, dict]] | None:
    """Joins to follow from dataset `start` to dataset `goal`: [(from dataset, join)], breadth first."""
    if start == goal:
        return []
    seen, queue = {start}, [(start, [])]
    while queue:
        at, path = queue.pop(0)
        ds = sc.get(at, "dataset")
        for j in (ds["body"].get("joins") or []) if ds else []:
            if j["to"] in seen:
                continue
            step = path + [(at, j)]
            if j["to"] == goal:
                return step
            seen.add(j["to"])
            queue.append((j["to"], step))
    return None


def _rewrite_where(where: str, dim_names: set[str]) -> tuple[str, set[str]]:
    """Unqualified names in a filter that are dimensions become those dimensions' columns. Returns (SQL, the
    dimensions it used)."""
    try:
        tree = sqlglot.parse_one("SELECT 1 WHERE " + where, read="duckdb")
    except Exception as e:
        raise SemanticError(f"--where is not valid SQL: {str(e).splitlines()[0][:200]}") from None
    used: set[str] = set()
    for col in tree.find_all(exp.Column):
        if not col.table and col.name.lower() in dim_names:
            used.add(col.name.lower())
            col.replace(exp.column("__d_" + col.name.lower(), quoted=True))
    cond = tree.args["where"].this
    return cond.sql(dialect="duckdb"), used


def compile_query(sc: Scope, metrics: list[str], by: list[str] | None = None, where: str | None = None, grain: str | None = None,
                  start: str | None = None, end: str | None = None, order: str | None = None, limit: int | None = None) -> dict:
    """Metrics by dimensions as one DuckDB query. Returns {"sql", "metrics", "dims", "notes"}."""
    notes: list[str] = []
    metrics = [m.strip().lower() for m in metrics if m and m.strip()]
    if not metrics:
        raise SemanticError("name at least one metric", "da sem list --kind metric")
    if grain and grain not in GRAINS:
        raise SemanticError(f"--grain must be one of: {', '.join(GRAINS)}")
    for label, v in (("--from", start), ("--to", end)):
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise SemanticError(f"{label} takes a date as YYYY-MM-DD")

    base: dict[str, dict] = {}
    want: list[dict] = []

    def need(name: str, depth: int = 0) -> dict:
        d = sc.get(name, "metric")
        if d is None:
            other = sc.get(name)
            near = sc.near(name, "metric")
            raise SemanticError(f"there is no metric '{name}'" + (f" ('{name}' is a {other['kind']})" if other else ""),
                                ("did you mean: " + ", ".join(near)) if near else "da sem list --kind metric shows the metrics")
        b = d["body"]
        if b.get("formula"):
            if depth > 6:
                raise SemanticError(f"the formula of '{name}' goes round in a circle")
            for ref in _REF.findall(b["formula"]):
                need(ref, depth + 1)
        elif b.get("expr") and b.get("dataset"):
            base[name] = d
        else:
            raise SemanticError(f"'{name}' is a Power BI measure with no SQL form: {b.get('dax', '')[:240]}",
                                "with the report open in Power BI Desktop it is computed there (da sem query without --where, "
                                "--grain, --from, --to); otherwise recompute it with da sql over the model's tables")
        return d

    for m in metrics:
        want.append(need(m))

    # ---- dimensions: a defined dimension, <dataset>.<column>, or a column of each metric's own dataset
    dims: list[dict] = []
    for item in by or []:
        item = item.strip()
        if not item:
            continue
        d = sc.get(item, "dimension")
        if d:
            dims.append({"alias": d["name"], "dataset": d["body"]["dataset"], "expr": d["body"]["expr"]})
        elif "." in item and sc.get(item.split(".", 1)[0], "dataset"):
            dsn, col = item.split(".", 1)
            dims.append({"alias": slug(col), "dataset": dsn.lower(), "expr": q(col.strip('"'))})
        else:
            dims.append({"alias": slug(item), "dataset": None, "expr": q(item.strip('"'))})
    if len({d["alias"] for d in dims}) != len(dims):
        raise SemanticError("two of the dimensions would have the same name in the result")
    clash = {d["alias"] for d in dims} & set(metrics)
    if clash:
        raise SemanticError(f"a dimension and a metric share the name '{sorted(clash)[0]}'")
    where_sql, where_dims = (None, set())
    if where:
        where_sql, where_dims = _rewrite_where(where, {d["name"] for d in sc.kind("dimension")})
    extra = [{"alias": n, "dataset": sc.get(n, "dimension")["body"]["dataset"], "expr": sc.get(n, "dimension")["body"]["expr"]}
             for n in sorted(where_dims) if n not in {d["alias"] for d in dims}]
    timed = bool(grain or start or end)
    grain_alias = grain if grain else None
    if grain_alias and grain_alias in {d["alias"] for d in dims}:
        raise SemanticError(f"a dimension is already called '{grain_alias}': drop it or drop --grain")

    # ---- one CTE of rows per dataset, one of aggregates per (dataset, metric filter)
    ctes: list[str] = []
    ds_cte: dict[str, str] = {}
    groups: dict[tuple[str, str], list[dict]] = {}
    for name, d in base.items():
        groups.setdefault((d["body"]["dataset"], d["body"].get("filter") or ""), []).append(d)

    def rows_cte(dsn: str) -> str:
        if dsn in ds_cte:
            return ds_cte[dsn]
        ds = sc.get(dsn, "dataset")
        if ds is None:
            raise SemanticError(f"dataset '{dsn}' is not defined (a metric or dimension refers to it)", "da sem list --kind dataset")
        b = ds["body"]
        own = [f"{x['expr']} AS {q('__d_' + x['alias'])}" for x in dims + extra if x["dataset"] in (None, dsn)]
        conds = [f"({b['filter']})"] if b.get("filter") else []
        if timed:
            if not b.get("time"):
                raise SemanticError(f"dataset '{dsn}' has no time column, so --grain, --from and --to cannot be applied to it",
                                    f"the user (or you, for your own datasets) sets it: da sem define dataset {dsn} … --time <column>")
            if grain:
                own.append(f"CAST(date_trunc('{grain}', CAST({b['time']} AS TIMESTAMP)) AS DATE) AS {q('__d_' + grain_alias)}")
            if start:
                conds.append(f"CAST({b['time']} AS TIMESTAMP) >= TIMESTAMP {lit(start + ' 00:00:00')}")
            if end:
                conds.append(f"CAST({b['time']} AS TIMESTAMP) < TIMESTAMP {lit(end + ' 00:00:00')} + INTERVAL 1 DAY")
        inner = (f"(SELECT *{''.join(', ' + o for o in own)} FROM {_source_sql(sc, ds, notes)}"
                 + (" WHERE " + " AND ".join(conds) if conds else "") + ") AS d")
        alias = {dsn: "d"}
        joins, carried = [], []
        for x in dims + extra:
            if x["dataset"] in (None, dsn):
                continue
            path = _join_path(sc, dsn, x["dataset"])
            if path is None:
                raise SemanticError(f"'{x['alias']}' belongs to dataset '{x['dataset']}', which dataset '{dsn}' has no join to",
                                    f"add the join to the dataset: … --join \"{x['dataset']}: {{this}}.<key> = {{to}}.<key>\"")
            for at, j in path:
                if j["to"] in alias:
                    continue
                to = sc.get(j["to"], "dataset")
                if to is None:
                    raise SemanticError(f"dataset '{at}' joins to '{j['to']}', which is not defined")
                alias[j["to"]] = f"j{len(alias)}"
                wanted = [f"{y['expr']} AS {q('__d_' + y['alias'])}" for y in dims + extra if y["dataset"] == j["to"]]
                tb = to["body"]
                sub = (f"(SELECT *{''.join(', ' + w for w in wanted)} FROM {_source_sql(sc, to, notes)}"
                       + (f" WHERE ({tb['filter']})" if tb.get("filter") else "") + f") AS {alias[j['to']]}")
                on = j["on"].replace("{this}", alias[at]).replace("{to}", alias[j["to"]])
                joins.append(f"LEFT JOIN {sub} ON ({on})")
            carried.append(f"{alias[x['dataset']]}.{q('__d_' + x['alias'])} AS {q('__d_' + x['alias'])}")
        cte = f"ds_{len(ds_cte)}"
        ctes.append(f"{q(cte)} AS (SELECT d.*{''.join(', ' + c for c in carried)} FROM {inner} {' '.join(joins)})")
        ds_cte[dsn] = cte
        return cte

    out_dims = [d["alias"] for d in dims] + ([grain_alias] if grain_alias else [])
    m_ctes: list[str] = []
    for i, ((dsn, flt), items) in enumerate(groups.items()):
        src = rows_cte(dsn)
        sel = [f"{q('__d_' + a)} AS {q(a)}" for a in out_dims] + [f"{d['body']['expr']} AS {q(d['name'])}" for d in items]
        conds = ([f"({flt})"] if flt else []) + ([f"({where_sql})"] if where_sql else [])
        ctes.append(f"{q('m_' + str(i))} AS (SELECT {', '.join(sel)} FROM {q(src)}"
                    + (" WHERE " + " AND ".join(conds) if conds else "") + (" GROUP BY ALL" if out_dims else "") + ")")
        m_ctes.append("m_" + str(i))

    def formula_sql(d: dict, depth: int = 0) -> str:
        b = d["body"]
        if not b.get("formula"):
            return q(d["name"])
        return "(" + _REF.sub(lambda m: formula_sql(sc.get(m.group(1), "metric"), depth + 1), b["formula"]) + ")"

    final = [q(a) for a in out_dims] + [f"{formula_sql(d)} AS {q(d['name'])}" if d["body"].get("formula") else q(d["name"]) for d in want]
    frm = q(m_ctes[0])
    for c in m_ctes[1:]:
        frm += f" FULL JOIN {q(c)} USING ({', '.join(q(a) for a in out_dims)})" if out_dims else f" CROSS JOIN {q(c)}"
    if order:
        _one_expression(re.sub(r"\s+(asc|desc)\s*$", "", order.strip(), flags=re.I), "--order")
        order_sql = order.strip()
    elif grain_alias:
        order_sql = ", ".join(q(a) for a in [grain_alias] + [d["alias"] for d in dims])
    elif out_dims:
        order_sql = f"{q(want[0]['name'])} DESC NULLS LAST"
    else:
        order_sql = ""
    sql = ("WITH " + ",\n".join(ctes) + f"\nSELECT {', '.join(final)}\nFROM {frm}"
           + (f"\nORDER BY {order_sql}" if order_sql else "") + (f"\nLIMIT {int(limit)}" if limit else ""))
    for d in want:
        b = d["body"]
        if d["space"] == "model":
            notes.append(f"{d['name']} is your own definition (v{d['version']}), not reviewed by the user: say so when you report it")
        if b.get("translated"):
            notes.append(f"{d['name']} was translated from a Power BI measure automatically: check one figure against the report")
    return {"sql": sql, "metrics": [d["name"] for d in want], "dims": out_dims, "notes": notes}


def _dax_plan(sc: Scope, metrics: list[str], by: list[str]) -> str | None:
    """A DAX query for metrics that are measures of the open Power BI model, grouped by its columns; None when
    that is not possible (no report open, a metric that is not a measure there, a dimension that is not a column)."""
    live = _pbi_live()
    if not live:
        return None
    cols, vals = [], []
    for m in metrics:
        d = sc.get(m, "metric")
        pbi = (d["body"].get("pbi") or {}) if d else {}
        if not pbi.get("measure") or pbi["measure"] not in live["measures"]:
            return None
        vals.append(f'"{d["name"]}", [{pbi["measure"]}]')
    for item in by or []:
        d = sc.get(item, "dimension")
        pbi = (d["body"].get("pbi") or {}) if d else {}
        m = re.fullmatch(r"\s*'?([^'\[\]]+)'?\[([^\]]+)\]\s*", item)
        table, col = (pbi.get("table"), pbi.get("column")) if pbi else ((m.group(1), m.group(2)) if m else (None, None))
        if not table or table not in live["tables"]:
            return None
        cols.append(f"'{table}'[{col}]")
    return "EVALUATE SUMMARIZECOLUMNS(" + ", ".join(cols + vals) + ")" if cols else "EVALUATE ROW(" + ", ".join(vals) + ")"


def run_query(sc: Scope, metrics: list[str], by: list[str] | None = None, where: str | None = None, grain: str | None = None,
              start: str | None = None, end: str | None = None, order: str | None = None, limit: int | None = None,
              only_sql: bool = False):
    """(Arrow table or None, {"sql" | "dax", "notes", "by": "sql" | "powerbi"})."""
    if not (where or grain or start or end):
        dax = _dax_plan(sc, [m.strip().lower() for m in metrics], by or [])
        if dax:
            info = {"dax": dax, "by": "powerbi", "notes": ["computed by Power BI from its own measures (the report is open)"], "metrics": metrics}
            if only_sql:
                return None, info
            from . import powerbi
            table = powerbi._dax_rows(dax)
            return (table.slice(0, int(limit)) if limit else table), info
    plan = compile_query(sc, metrics, by, where, grain, start, end, order, limit)
    plan["by"] = "sql"
    if only_sql:
        return None, plan
    eng = engine()
    plan["notes"] += ensure_macros(eng, sc)
    table, more = eng.run(plan["sql"])
    plan["notes"] += more
    return table, plan


def check(sc: Scope, d: dict) -> list[str]:
    """Does a definition work against the data as it is now? Returns problems in plain words (empty = it does)."""
    b, problems = d["body"], []
    notes: list[str] = []
    eng = engine()
    try:
        ensure_macros(eng, sc)
        if d["kind"] == "dataset":
            cols = {c["name"].lower() for c in eng.describe(_source_sql(sc, d, notes))}
            for k in ("time", "key"):
                if b.get(k) and re.fullmatch(r"\w+", b[k]) and b[k].lower() not in cols:
                    problems.append(f"{k} column '{b[k]}' is not in the dataset (columns: {', '.join(sorted(cols)[:14])})")
            for j in b.get("joins") or []:
                to = sc.get(j["to"], "dataset")
                if to is None:
                    problems.append(f"it joins to '{j['to']}', which is not defined")
                    continue
                on = j["on"].replace("{this}", "a").replace("{to}", "b")
                eng.describe(f"(SELECT 1 AS x FROM {_source_sql(sc, d, notes)} AS a LEFT JOIN {_source_sql(sc, to, notes)} AS b ON ({on}))")
                keys = [c.name for c in sqlglot.parse_one("SELECT " + on, read="duckdb").find_all(exp.Column) if c.table == "b"]
                if keys:
                    t, _ = eng.run(f"SELECT count(*) FROM (SELECT 1 FROM {_source_sql(sc, to, notes)} GROUP BY {', '.join(q(k) for k in keys)} "
                                   f"HAVING count(*) > 1)", timeout_s=45)
                    dup = int(t.column(0)[0].as_py())
                    if dup:
                        problems.append(f"the join to '{j['to']}' is not many-to-one: {dup:,} value(s) of ({', '.join(keys)}) appear "
                                        f"more than once there, so sums over this dataset would be counted more than once")
        elif d["kind"] == "dimension":
            ds = sc.get(b["dataset"], "dataset")
            if ds is None:
                problems.append(f"its dataset '{b['dataset']}' is not defined")
            else:
                eng.describe(f"(SELECT {b['expr']} AS x FROM {_source_sql(sc, ds, notes)})")
        elif d["kind"] == "metric" and (b.get("expr") or b.get("formula")):
            eng.describe("(" + compile_query(sc, [d["name"]])["sql"] + ")")
        elif d["kind"] == "calc":
            args = ", ".join("NULL" for _ in b.get("params") or [])
            eng.describe(f"(SELECT {q(d['name'])}({args}) AS x)")
    except (SemanticError, EngineError) as e:
        problems.append(str(e))
    except Exception as e:
        problems.append(f"{type(e).__name__}: {str(e).splitlines()[0][:200]}")
    return problems


# ====================================================================== Power BI as a semantic layer
_AGG = {"SUM": "SUM({c})", "AVERAGE": "AVG({c})", "MIN": "MIN({c})", "MAX": "MAX({c})", "COUNT": "COUNT({c})",
        "COUNTA": "COUNT({c})", "DISTINCTCOUNT": "COUNT(DISTINCT {c})", "MEDIAN": "MEDIAN({c})"}
_COLREF = r"'?([^'\[\]()]+?)'?\[([^\]]+)\]"
_DAX_AGG = re.compile(rf"^\s*({'|'.join(_AGG)})\s*\(\s*{_COLREF}\s*\)\s*$", re.I)
_DAX_ROWS = re.compile(r"^\s*COUNTROWS\s*\(\s*'?([^'()]+?)'?\s*\)\s*$", re.I)
_DAX_FILTER = re.compile(rf"^\s*{_COLREF}\s*(=|<>|>=|<=|>|<)\s*(\"[^\"]*\"|-?\d+(?:\.\d+)?|TRUE\(\)|FALSE\(\))\s*$", re.I)
_DAX_MEASURE = re.compile(r"\[([^\]]+)\]")


def _split_args(text: str) -> list[str]:
    out, depth, cur, quote = [], 0, "", False
    for ch in text:
        if ch == '"':
            quote = not quote
        if not quote:
            depth += ch == "("
            depth -= ch == ")"
            if ch == "," and depth == 0:
                out.append(cur.strip())
                cur = ""
                continue
        cur += ch
    return out + [cur.strip()]


def dax_to_sql(dax: str, measure_names: dict[str, str]) -> dict | None:
    """The SQL form of a simple DAX measure: {"table", "expr", "filter"?} or {"formula"}; None when the measure is
    not one of the plain shapes this understands (an aggregate of a column, a row count, CALCULATE of either with
    column = constant filters, DIVIDE or arithmetic over other measures). `measure_names`: DAX name -> metric name."""
    s = " ".join((dax or "").split())
    m = _DAX_AGG.match(s)
    if m:
        return {"table": m.group(2).strip(), "expr": _AGG[m.group(1).upper()].format(c=q(m.group(3)))}
    m = _DAX_ROWS.match(s)
    if m:
        return {"table": m.group(1).strip(), "expr": "COUNT(*)"}
    m = re.match(r"^\s*CALCULATE\s*\((.*)\)\s*$", s, re.I)
    if m:
        args = _split_args(m.group(1))
        inner = dax_to_sql(args[0], measure_names)
        if not inner or "expr" not in inner or inner.get("filter"):
            return None
        conds = []
        for a in args[1:]:
            f = _DAX_FILTER.match(a)
            if not f or f.group(1).strip().lower() != inner["table"].lower():
                return None
            v = f.group(4)
            v = lit(v[1:-1]) if v.startswith('"') else {"TRUE()": "TRUE", "FALSE()": "FALSE"}.get(v.upper(), v)
            conds.append(f"{q(f.group(2))} {f.group(3)} {v}")
        return {**inner, "filter": " AND ".join(conds)} if conds else inner
    m = re.match(r"^\s*DIVIDE\s*\((.*)\)\s*$", s, re.I)
    if m:
        args = _split_args(m.group(1))
        refs = [_DAX_MEASURE.fullmatch(a.strip()) for a in args[:2]]
        if len(args) in (2, 3) and all(refs) and all(r.group(1) in measure_names for r in refs):
            return {"formula": f"{{{measure_names[refs[0].group(1)]}}} / NULLIF({{{measure_names[refs[1].group(1)]}}}, 0)"}
        return None
    if re.fullmatch(r"[\[\]\w\s+\-*/().%]+", s) and "[" in s and not re.search(r"\w\s*\[", s):
        names = _DAX_MEASURE.findall(s)
        if names and all(n in measure_names for n in names) and not re.search(r"[A-Za-z_]", _DAX_MEASURE.sub("", s)):
            return {"formula": _DAX_MEASURE.sub(lambda r: "{" + measure_names[r.group(1)] + "}", s)}
    return None


def import_powerbi(model: dict, space: str, by: str, domain: str | None = None, file: str | None = None,
                   session: str | None = None) -> dict:
    """Bring a Power BI model's tables, columns, relationships and measures into the layer.
    `model`: as pbi_files.read_model returns (or the open model in the same shape). `file`: the workspace path of
    the .pbix the rows can be read from when Power BI Desktop is not there."""
    dom = domain if domain is not None else f"pbi:{model.get('name') or 'report'}"
    made = {"dataset": 0, "dimension": 0, "metric": 0}
    skipped: list[str] = []
    untranslated: list[str] = []
    ds_name = {t: slug(t) for t in model["tables"]}
    joins: dict[str, list] = {}
    for ft, fc, tt, tc in model.get("relationships") or []:
        if ft in ds_name and tt in ds_name:
            joins.setdefault(ft, []).append({"to": ds_name[tt], "on": f"{{this}}.{q(fc)} = {{to}}.{q(tc)}"})

    def put(kind: str, name: str, body: dict) -> str | None:
        other = head(space, name)
        if other and other["status"] != "deleted" and (other["kind"] != kind or (other["domain"] or "") != dom):
            name = (name + "_pbi")[:60]
        try:
            r = define(space, kind, name, body, by, note=f"imported from Power BI: {model.get('name')}", session=session, domain=dom)
        except SemanticError as e:
            skipped.append(f"{kind} {name}: {e}")
            return None
        made[kind] += r["changed"]
        return name

    for t, cols in model["tables"].items():
        time_col = next((c for c, ty in cols if "date" in str(ty).lower()), None)
        body = {"label": t, "source": "pbi." + q(t) if not re.fullmatch(r"\w+", t) else f"pbi.{t}", "origin": dom,
                "pbi": {"table": t, **({"file": file} if file and model.get("data") else {})},
                "joins": joins.get(t), "time": q(time_col) if time_col else None,
                "description": f"Power BI table {t}" + (f" ({len(cols)} columns)" if cols else "")}
        name = put("dataset", ds_name[t], body)
        if name:
            ds_name[t] = name
        for c, ty in cols:
            typ = "time" if "date" in str(ty).lower() else ("number" if any(x in str(ty).lower() for x in ("int", "double", "decimal", "float")) else "category")
            if typ == "number" and not re.search(r"(year|month|quarter|week|day|code|id|key)$", c, re.I):
                continue                                         # a plain number is something to aggregate, not to group by
            put("dimension", slug(f"{t}_{c}"), {"label": f"{t} · {c}", "dataset": ds_name[t], "expr": q(c), "type": typ, "origin": dom,
                                                "pbi": {"table": t, "column": c}})
    names = {n: slug(n) for _, n, *_ in model.get("measures") or []}
    for t, n, dax, *rest in model.get("measures") or []:
        fmt, desc = (rest + ["", ""])[:2]
        body = {"label": n, "dax": dax, "pbi": {"table": t, "measure": n}, "origin": dom, "description": desc or None,
                "format": "percent" if "%" in (fmt or "") else None}
        sqlform = dax_to_sql(dax, names)
        if sqlform and "formula" in sqlform:
            body.update(formula=sqlform["formula"], translated="auto")
        elif sqlform and sqlform.get("table") in ds_name:
            body.update(dataset=ds_name[sqlform["table"]], expr=sqlform["expr"], filter=sqlform.get("filter"), translated="auto")
        else:
            untranslated.append(n)
        put("metric", names[n], body)
    return {"domain": dom, **made, "skipped": skipped, "untranslated": untranslated}


# ====================================================================== export and import
def export(spaces=SPACES) -> dict:
    return {"tharavu_semantic": 1, "exported_at": time.time(),
            "definitions": [{"space": d["space"], "kind": d["kind"], "name": d["name"], "domain": d["domain"] or "", **d["body"]}
                            for d in heads(spaces, include_inactive=False)]}


def import_(data: dict, space: str, by: str, note: str = "imported from a file") -> dict:
    """Definitions from an exported file (or a hand-written one) into one space. Each becomes a new version."""
    items = data.get("definitions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise SemanticError('the file must hold {"definitions": [ … ]}')
    done, problems = 0, []
    order = {k: i for i, k in enumerate(("dataset", "calc", "dimension", "metric", "rule"))}
    for it in sorted((i for i in items if isinstance(i, dict)), key=lambda i: order.get(i.get("kind"), 9)):
        body = {k: v for k, v in it.items() if k not in ("space", "kind", "name", "domain", "version", "status")}
        try:
            done += define(space, str(it.get("kind")), str(it.get("name") or "").lower(), body, by, note=note, domain=it.get("domain"))["changed"]
        except SemanticError as e:
            problems.append(f"{it.get('kind')} {it.get('name')}: {e}")
    return {"defined": done, "problems": problems}


# ====================================================================== standing instructions
def _one_line(d: dict) -> str:
    b = d["body"]
    mine = "" if d["space"] == "user" else " (yours)"
    if d["kind"] == "metric":
        unit = f", {b['unit']}" if b.get("unit") else ""
        return f"`{d['name']}`{mine}: {b.get('label') or d['name'].replace('_', ' ')}{unit}" + (f" — {b['description'][:110]}" if b.get("description") else "")
    if d["kind"] == "calc":
        return f"`{d['name']}({', '.join(b.get('params') or [])})`{mine}" + (f": {b['description'][:100]}" if b.get("description") else "")
    if d["kind"] == "rule":
        return f"{b.get('text', '')[:260]}{mine}"
    return f"`{d['name']}`{mine}"


@guides.section(22)
def _semantic_section(sid: str | None) -> str | None:
    sc = Scope.for_session(sid)
    if not sc.defs:
        return None
    cap = int(config.settings().get("semantic_map_max") or 60)
    metrics, dims, sets, calcs, rules = (sc.kind(k) for k in ("metric", "dimension", "dataset", "calc", "rule"))
    lines = ["## The semantic layer: this business's own definitions", "",
             "These are how the user's organisation defines its numbers and terms. When a question names one, do not "
             "work out a formula of your own: `da sem query <metric> --by <dimension>` computes it exactly as defined, "
             "and `da sem show <name>` gives the definition. `(yours)` marks a definition you saved in an earlier chat, "
             "which the user has not reviewed: use it, and say that it is yours. When the user tells you how something "
             "is defined or calculated, save it: `da sem define …` (`da guide semantic`).", ""]
    used = 0
    if metrics:
        show = sorted(metrics, key=lambda d: (d["space"] != "user", d["name"]))[:max(8, cap - 20)]
        lines.append("Metrics:")
        lines += [f"- {_one_line(d)}" for d in show]
        used += len(show)
        if len(metrics) > len(show):
            lines.append(f"- … {len(metrics) - len(show)} more: `da sem list --kind metric`, or `da sem find <word>`")
    if dims:
        by_ds: dict[str, list[str]] = {}
        for d in dims:
            by_ds.setdefault(d["body"]["dataset"], []).append(d["name"])
        lines.append("Dimensions (group or filter by): " + "; ".join(
            f"{ds}: {', '.join(sorted(n)[:10])}" + (f", +{len(n) - 10}" if len(n) > 10 else "") for ds, n in sorted(by_ds.items())[:10]))
    if sets:
        lines.append("Datasets: " + ", ".join(f"`{d['name']}`" for d in sorted(sets, key=lambda d: d["name"])[:20])
                     + (f", +{len(sets) - 20}" if len(sets) > 20 else "") + " (`da sem show <dataset>` for its table, time column and joins)")
    if calcs:
        lines.append("Calculations you can call in any `da sql`: " + "; ".join(_one_line(d) for d in sorted(calcs, key=lambda d: d["name"])[:12]))
    if rules:
        lines.append("Rules in force:")
        lines += [f"- {_one_line(d)}" for d in sorted(rules, key=lambda d: (d["space"] != "user", d["name"]))[:max(6, cap - used - 10)]]
    return "\n".join(lines)


# ====================================================================== commands
def _describe(d: dict, sc: Scope) -> str:
    b = d["body"]
    lines = [f"{d['kind']} {d['name']}  ·  {'the user’s' if d['space'] == 'user' else 'yours (model space)'}  ·  version {d['version']}"
             + (f"  ·  domain {d['domain']}" if d["domain"] else "")]
    order = ["label", "description", "text", "dataset", "expr", "filter", "formula", "source", "sql", "pull", "time", "key", "joins",
             "params", "returns", "format", "unit", "decimals", "type", "synonyms", "tags", "applies_to", "dax", "pbi", "translated",
             "owner", "origin", "notes"]
    for k in order:
        if k in b:
            v = b[k]
            if k == "joins":
                v = "; ".join(f"{j['to']} on {j['on']}" for j in v)
            elif isinstance(v, (list, dict)):
                v = ", ".join(map(str, v)) if isinstance(v, list) else json.dumps(v, ensure_ascii=False)
            lines.append(f"  {k}: {v}")
    if d["name"] in sc.shadowed:
        lines.append("  note: you also have a definition of this name in your own space; the user's is the one in force")
    return "\n".join(lines)


@command("sem list", "The semantic layer in force for this chat: metrics, dimensions, datasets, calculations and rules.",
         [Arg("--kind", "only: " + ", ".join(KINDS), required=False), Arg("--domain", "only this domain", required=False),
          Arg("--space", "only: user or model (yours)", required=False)],
         group="Semantic layer", examples=["da sem list", "da sem list --kind metric"])
def cmd_sem_list(kind: str | None = None, domain: str | None = None, space: str | None = None) -> dict:
    sc = scope()
    if kind and kind not in KINDS:
        return fail(f"unknown kind '{kind}'", "kinds: " + ", ".join(KINDS))
    rows = [[d["kind"], d["name"], "user" if d["space"] == "user" else "yours", d["domain"] or "",
             (d["body"].get("label") or d["body"].get("text") or d["body"].get("description") or "")[:90]]
            for d in sorted(sc.defs.values(), key=lambda d: (KINDS.index(d["kind"]), d["name"]))
            if (not kind or d["kind"] == kind) and (not domain or (d["domain"] or "") == domain) and (not space or d["space"] == space)]
    if not rows:
        return ok("nothing is defined" + (" that matches" if kind or domain or space else " yet"),
                  hint="the user defines the business's metrics in the Studio (Semantic layer); you can save what you are told "
                       "with da sem define (da guide semantic)")
    return ok(f"{len(rows)} definition(s)", table=rows_table(["kind", "name", "whose", "domain", "what"], rows),
              hint="da sem show <name> · da sem query <metric> --by <dimension>")


@command("sem find", "Search the semantic layer for a business term: names, synonyms, labels, descriptions.",
         [Arg("words", "the term, e.g. churn, fee income, active customer")], group="Semantic layer", examples=['da sem find "fee income"'])
def cmd_sem_find(words: str) -> dict:
    sc = scope()
    hits = find(sc, words)[:15]
    if not hits:
        return ok(f"nothing in the semantic layer matches '{words}'",
                  hint="it is not defined: ask the user how they define it, or state the definition you use and offer to save it (da sem define)")
    return ok(f"{len(hits)} match(es)", table=rows_table(["kind", "name", "whose", "what"], [
        [d["kind"], d["name"], "user" if d["space"] == "user" else "yours",
         (d["body"].get("label") or "") + (" — " + (d["body"].get("description") or d["body"].get("text") or "")[:100] if (d["body"].get("description") or d["body"].get("text")) else "")]
        for _, d in hits]), hint="da sem show <name>")


@command("sem show", "One definition in full: what it is, how it is computed (with the SQL for a metric), its versions.",
         [Arg("name", "the definition's name"), Arg("--version", "an earlier version", "int", False),
          Arg("--space", "user or model, when both define the name", required=False)],
         group="Semantic layer", examples=["da sem show net_fee_income", "da sem show net_fee_income --version 2"])
def cmd_sem_show(name: str, version: int | None = None, space: str | None = None) -> dict:
    sc = scope()
    name = name.strip().lower()
    d = head(space, name) if space in SPACES else sc.get(name)
    if d is None or d["status"] == "deleted" or (space is None and d is None):
        near = sc.near(name)
        return fail(f"'{name}' is not defined", ("did you mean: " + ", ".join(near)) if near else "da sem list shows what is defined")
    hist = history(d["space"], name)
    if version is not None:
        old = next((h for h in hist if h["version"] == int(version)), None)
        if old is None:
            return fail(f"'{name}' has no version {version}", f"versions: {', '.join(str(h['version']) for h in hist)}")
        d = {**d, "version": old["version"], "body": old["body"], "status": old["status"]}
    text = _describe(d, sc)
    notes = []
    if d["kind"] == "metric" and version is None and (d["body"].get("expr") or d["body"].get("formula")):
        try:
            text += "\n\nAs SQL:\n" + compile_query(sc, [name])["sql"]
        except SemanticError as e:
            notes.append(f"it does not compile right now: {e}")
    text += "\n\nVersions:\n" + "\n".join(
        f"  v{h['version']} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(h['at']))} · by {h['by']}"
        + (f" · {h['status']}" if h["status"] != "active" else "") + (f" · {h['note']}" if h["note"] else "") for h in hist[:8])
    return ok(f"{d['kind']} {name}", text=text, notes=notes)


@command("sem query", "Compute metrics exactly as they are defined, optionally by dimensions, a time grain, a period and a "
                      "filter. This is how a defined business number is obtained: not with your own formula.",
         [Arg("metrics", "one or more metric names, separated by commas"),
          Arg("--by", "dimensions to break down by, separated by commas (a dimension's name, or a column of the metric's dataset)", required=False),
          Arg("--where", "a filter in SQL over the dataset's columns and the dimensions", required=False),
          Arg("--grain", "also by time: " + ", ".join(GRAINS), required=False),
          Arg("--from", "first day of the period, YYYY-MM-DD", required=False, dest="start"),
          Arg("--to", "last day of the period, YYYY-MM-DD", required=False, dest="end"),
          Arg("--order", 'e.g. "net_fee_income desc"', required=False), Arg("--limit", "rows", "int", False),
          Arg("--as", "keep the result as cache.<name>", required=False, dest="as_name"),
          Arg("--sql", "show the query without running it", "bool", False, False, dest="only_sql")],
         group="Semantic layer",
         examples=["da sem query net_fee_income --by region --grain month --from 2026-01-01 --to 2026-06-30",
                   'da sem query net_fee_income,active_customers --by segment --where "region = \'West\'"'])
def cmd_sem_query(metrics: str, by: str | None = None, where: str | None = None, grain: str | None = None, start: str | None = None,
                  end: str | None = None, order: str | None = None, limit: int | None = None, as_name: str | None = None,
                  only_sql: bool = False) -> dict:
    sc = scope()
    names = [m for m in re.split(r"[,\s]+", metrics or "") if m]
    dims = [d.strip() for d in (by or "").split(",") if d.strip()]
    try:
        table, plan = run_query(sc, names, dims, where, grain, start, end, order, limit, only_sql=only_sql)
    except SemanticError as e:
        return fail(str(e), e.hint)
    code = plan.get("dax") or plan["sql"]
    if only_sql:
        return ok("the query (not run)", text=code, notes=plan["notes"])
    extra = {}
    if as_name:
        engine().store_table(as_name.lower(), table, source=None, kind="derived", query=code)
        extra["saved_table"] = f"cache.{as_name.lower()}"
    units = [f"{n}: {u}" for n in plan.get("metrics", []) for u in [(sc.get(n, "metric") or {"body": {}})["body"].get("unit")] if u]
    notes = plan["notes"] + ([("units — " + "; ".join(units))] if units else [])
    return ok(f"{table.num_rows:,} row(s): {', '.join(plan.get('metrics', names))}" + (f" by {', '.join(plan.get('dims') or dims)}" if (plan.get("dims") or dims) else ""),
              table=table_result(table, 40), notes=notes, hint="da sem query … --sql shows the query that ran", **extra)


def _body_from_flags(kind: str, f: dict) -> dict:
    body = {k: f.get(k) for k in ("label", "description", "dataset", "expr", "filter", "formula", "format", "unit", "time", "key", "text",
                                  "returns", "type") if f.get(k)}
    if f.get("synonyms"):
        body["synonyms"] = f["synonyms"]
    if f.get("params"):
        body["params"] = f["params"]
    if kind == "dataset":
        if f.get("pull_from"):
            body["pull"] = {"conn": f["pull_from"], "query": f.get("sql") or ""}
        elif f.get("sql"):
            body["sql"] = f["sql"]
        if f.get("source"):
            body["source"] = f["source"]
        joins = []
        for part in re.split(r"\s*;\s*", f.get("join") or ""):
            if part.strip():
                to, sep, on = part.partition(":")
                if not sep:
                    raise SemanticError("--join is \"<dataset>: {this}.<column> = {to}.<column>\" (several separated by ;)")
                joins.append({"to": to.strip().lower(), "on": on.strip()})
        if joins:
            body["joins"] = joins
    elif f.get("sql") and kind == "rule":
        body["sql"] = f["sql"]
    return {k: v for k, v in body.items() if k in FIELDS[kind]}


_DEFINE_ARGS = [
    Arg("kind", "what it is: " + ", ".join(KINDS)), Arg("name", "its name: lowercase_with_underscores"),
    Arg("--label", "the readable name", required=False), Arg("--desc", "what it means, in a sentence", required=False, dest="description"),
    Arg("--dataset", "metric, dimension: the dataset it is computed over", required=False),
    Arg("--expr", "metric: an aggregate, e.g. SUM(amount) · dimension: a column or expression · calc: the calculation", required=False),
    Arg("--filter", "metric, dataset: rows that count, e.g. txn_type = 'fee'", required=False),
    Arg("--formula", "metric: a formula over other metrics, e.g. {fee_income} / {active_accounts}", required=False),
    Arg("--source", "dataset: a table (cache.x, files.x, conn.schema.table, pbi.Table)", required=False),
    Arg("--sql", "dataset: a SELECT instead of a table (with --pull-from: in the source's language) · rule: SQL that applies it", required=False),
    Arg("--pull-from", "dataset: a connection whose query (--sql) is pulled into the cache", required=False),
    Arg("--time", "dataset: its date or timestamp column", required=False), Arg("--key", "dataset: its key column", required=False),
    Arg("--join", 'dataset: "<dataset>: {this}.<col> = {to}.<col>" (many rows here to one there; several with ;)', required=False),
    Arg("--params", "calc: its parameters, e.g. d or amount,rate", required=False),
    Arg("--text", "rule: the rule in one or two sentences", required=False),
    Arg("--format", "metric: " + ", ".join(FORMATS), required=False), Arg("--unit", "metric: e.g. INR, %, customers", required=False),
    Arg("--synonyms", "other words people use for it, comma-separated", required=False),
    Arg("--domain", "a group to file it under, e.g. finance", required=False),
    Arg("--note", "why this change (kept with the version)", required=False),
]


def _define_from(kind: str, name: str, flags: dict, space: str, by: str) -> dict:
    kind, name = (kind or "").strip().lower(), (name or "").strip().lower()
    sc = scope()
    try:
        body = _body_from_flags(kind, flags) if kind in KINDS else {}
        old = head(space, name)
        if old and old["status"] != "deleted" and old["kind"] == kind:
            body = {**old["body"], **body}                      # a change names only what changes
            if kind == "metric" and flags.get("formula"):
                body.pop("expr", None), body.pop("dataset", None), body.pop("filter", None)
            elif kind == "metric" and flags.get("expr"):
                body.pop("formula", None)
            if kind == "dataset":
                given = [k for k in ("source", "sql", "pull") if _body_from_flags(kind, flags).get(k)]
                for k in ("source", "sql", "pull"):
                    if given and k not in given:
                        body.pop(k, None)
        r = define(space, kind, name, body, by, note=flags.get("note") or "", session=context.session(), domain=flags.get("domain"))
    except SemanticError as e:
        return fail(str(e), e.hint)
    d = r["definition"]
    sc = scope()
    problems = check(sc, d) if sc.get(name) and sc.get(name)["space"] == space else []
    what = "no change: it already says exactly this" if not r["changed"] else (f"defined {kind} {name} (version {d['version']})" if r["created"]
                                                                                else f"{kind} {name} is now at version {d['version']}")
    notes = [f"warning: {p}" for p in problems]
    if old and r["changed"] and not r["created"]:
        notes += ["changed — " + c for c in diff(old["body"], d["body"])[:6]]
    hint = None
    if kind == "metric" and not problems:
        hint = f"try it: da sem query {name}"
    elif problems:
        hint = "it is saved, but it does not work as it stands: fix it with another da sem define, or da sem revert"
    return ok(what, notes=notes, hint=hint)


@command("sem define", "Save a definition in your own space of the semantic layer, or change one of yours (a new version). Use "
                       "it when the user tells you how something is defined or calculated, or when you have worked a "
                       "definition out and it will be needed again. A change names only what changes.",
         _DEFINE_ARGS, group="Semantic layer",
         examples=['da sem define dataset txns --source cache.txns --time txn_date --join "branches: {this}.branch_code = {to}.branch_code"',
                   "da sem define metric net_fee_income --dataset txns --expr \"SUM(amount)\" --filter \"txn_type = 'fee'\" --unit INR --label \"Net fee income\"",
                   'da sem define metric fee_per_customer --formula "{net_fee_income} / {active_customers}"',
                   'da sem define calc fiscal_year --params d --expr "CASE WHEN month(d) >= 4 THEN year(d) + 1 ELSE year(d) END"',
                   'da sem define rule fy_start --text "The financial year starts on 1 April."'])
def cmd_sem_define(kind: str, name: str, **flags) -> dict:
    name_l = (name or "").strip().lower()
    theirs = head("user", name_l)
    if theirs and theirs["status"] == "active" and "user" in scope().spaces:
        return fail(f"'{name_l}' is defined by the user: you cannot change it",
                    "if you think it should change, propose it: da sem suggest " + f"{kind} {name_l} … --note \"<why>\" (the user decides). "
                    "Or save a variant under another name")
    return _define_from(kind, name, flags, "model", "model")


@command("sem suggest", "Propose a change to one of the user's definitions (or a new definition for the user's space). The "
                        "user sees it as a request and accepts or declines; nothing changes until they do.",
         _DEFINE_ARGS, group="Semantic layer",
         examples=["da sem suggest metric net_fee_income --filter \"txn_type = 'fee' AND status = 'posted'\" --note \"unposted fees are reversed later\""])
def cmd_sem_suggest(kind: str, name: str, **flags) -> dict:
    from .approvals import approvals
    kind, name = (kind or "").strip().lower(), (name or "").strip().lower()
    try:
        body = _body_from_flags(kind, flags) if kind in KINDS else {}
        old = head("user", name)
        if old and old["status"] == "active" and old["kind"] == kind:
            body = {**old["body"], **body}
        body = clean(kind, name, body)
    except SemanticError as e:
        return fail(str(e), e.hint)
    if not (flags.get("note") or "").strip():
        return fail("say why, so the user can decide: --note \"<the reason>\"")
    changes = diff(old["body"], body) if old and old["status"] == "active" else [f"{k}: {v}" for k, v in body.items()]
    if not changes:
        return ok("no change: the user's definition already says exactly this")
    approvals().request("semantic", ("Change" if old else "Add") + f" the definition of “{body.get('label') or name}” in your semantic layer",
                        f"The analyst proposes {'a change to' if old else 'a new'} {kind} `{name}`.\n\nWhy: {flags['note']}\n\n"
                        + "\n".join(f"- {c}" for c in changes[:14]) + "\n\nAccepting makes this the definition in force (a new "
                        "version; the earlier one is kept and can be put back under Semantic layer).",
                        key=None, payload={"kind": kind, "name": name, "body": body, "domain": flags.get("domain"), "note": flags["note"]})
    return ok("proposed to the user", hint="the user decides in the Studio. Until then the definition in force is unchanged: "
                                           "tell them what you proposed and why, and carry on with the definition as it is")


try:
    from .approvals import on_decided

    @on_decided("semantic")
    def _suggestion_decided(req: dict) -> None:
        p = req.get("payload") or {}
        if req.get("state") == "allowed" and p.get("name"):
            define("user", p["kind"], p["name"], p["body"], "user", note=f"accepted the analyst's proposal: {p.get('note', '')}"[:400],
                   session=req.get("session"), domain=p.get("domain"))
except Exception as _e:                                           # approvals are optional for this module
    print(f"[semantic] suggestions are off: {type(_e).__name__}: {_e}", flush=True)


@command("sem history", "The versions of a definition: when, by whom, why, and what changed.",
         [Arg("name", "the definition's name"), Arg("--space", "user or model", required=False)], group="Semantic layer")
def cmd_sem_history(name: str, space: str | None = None) -> dict:
    name = name.strip().lower()
    d = head(space, name) if space in SPACES else scope().get(name) or head("model", name) or head("user", name)
    if d is None:
        return fail(f"'{name}' is not defined")
    hist = history(d["space"], name)
    rows = []
    for i, h in enumerate(hist):
        prev = hist[i + 1]["body"] if i + 1 < len(hist) else {}
        rows.append([f"v{h['version']}", time.strftime("%Y-%m-%d %H:%M", time.localtime(h["at"])), h["by"], h["status"], h["note"] or "",
                     "; ".join(diff(prev, h["body"])[:4])[:200]])
    return ok(f"{len(hist)} version(s) of {name} ({'the user’s' if d['space'] == 'user' else 'yours'})",
              table=rows_table(["version", "when", "by", "status", "why", "what changed"], rows))


@command("sem revert", "Put an earlier version of one of your own definitions back in force (as a new version).",
         [Arg("name", "the definition's name"), Arg("version", "the version to go back to", "int")], group="Semantic layer")
def cmd_sem_revert(name: str, version: int) -> dict:
    name = name.strip().lower()
    if head("model", name) is None:
        return fail(f"you have no definition '{name}'", "only your own definitions can be reverted by you; the user reverts theirs in the Studio")
    try:
        r = revert("model", name, version, "model", session=context.session())
    except KeyError:
        return fail(f"'{name}' has no version {version}", "da sem history " + name)
    return ok(f"{name} is back to what version {version} said (now version {r['definition']['version']})")


@command("sem retire", "Take one of your own definitions out of force (it stays in the history).",
         [Arg("name", "the definition's name"), Arg("--note", "why", required=False)], group="Semantic layer")
def cmd_sem_retire(name: str, note: str | None = None) -> dict:
    name = name.strip().lower()
    try:
        set_status("model", name, "deprecated", "model", note or "", context.session())
    except KeyError:
        return fail(f"you have no definition '{name}'", "the user's definitions are changed by the user (or da sem suggest)")
    return ok(f"{name} is retired", hint=f"da sem revert {name} <version> brings it back")


@command("sem check", "Do the definitions work against the data as it is now? One by name, or all in force.",
         [Arg("name", "one definition (default: all)", required=False)], group="Semantic layer")
def cmd_sem_check(name: str | None = None) -> dict:
    sc = scope()
    items = [sc.get(name.strip().lower())] if name else list(sc.defs.values())
    if name and items[0] is None:
        return fail(f"'{name}' is not defined")
    rows = []
    for d in items:
        if d["kind"] == "rule":
            continue
        for p in check(sc, d):
            rows.append([d["kind"], d["name"], "user" if d["space"] == "user" else "yours", p[:240]])
    n = sum(1 for d in items if d["kind"] != "rule")
    if not rows:
        return ok(f"{n} definition(s) checked: all work")
    return ok(f"{len({r[1] for r in rows})} of {n} definition(s) have a problem", table=rows_table(["kind", "name", "whose", "problem"], rows),
              hint="fix your own with da sem define; tell the user about theirs")


@command("sem import-pbi", "Use a Power BI report as a semantic layer: import its tables, columns, relationships and measures "
                           "(with their DAX) into your space. From the report open in Power BI Desktop, or from a .pbix or "
                           ".pbip file in the workspace, which needs no Power BI at all.",
         [Arg("path", "a .pbix or .pbip in the workspace (default: the report that is open)", required=False),
          Arg("--domain", "the domain to file the definitions under (default: pbi:<report name>)", required=False)],
         group="Semantic layer", examples=['da sem import-pbi "uploads/Sales.pbix"', "da sem import-pbi"])
def cmd_sem_import_pbi(path: str | None = None, domain: str | None = None) -> dict:
    from . import pbi_files
    file = None
    if path:
        f = config.in_workspace(path, must_exist=True)
        try:
            model = pbi_files.read_model(f)
        except pbi_files.PbiFileError as e:
            return fail(str(e))
        file = config.rel(f) if f.suffix.lower() in (".pbix", ".pbit") else None
    else:
        try:
            from . import powerbi
            powerbi.need_open()
            m = powerbi._model()
            cur = powerbi.current() or {}
        except Exception as e:
            return fail(f"no Power BI report is open here ({str(e)[:120]})",
                        'give a file instead: da sem import-pbi "<path to .pbix or .pbip>" (it is read as a file; Power BI is not needed)')
        model = {"name": cur.get("name") or "report", "format": "open", "data": False, "tables": m["tables"],
                 "measures": [(t, n, dax, "", "") for t, n, dax in m["measures"]],
                 "relationships": [tuple(re.split(r"\[|\] -> |\]", r)[i] for i in (0, 1, 2, 3)) for r in m["relationships"]]}
    r = import_powerbi(model, "model", "model", domain=domain, file=file, session=context.session())
    global _live
    _live = (0.0, None)
    notes = [f"skipped — {s}" for s in r["skipped"][:8]]
    if r["untranslated"]:
        notes.append(f"{len(r['untranslated'])} measure(s) are kept as DAX only (no simple SQL form): {', '.join(r['untranslated'][:10])}"
                     + ". With the report open in Power BI Desktop, da sem query computes them there")
    return ok(f"imported into domain {r['domain']}: {r['dataset']} dataset(s), {r['dimension']} dimension(s), {r['metric']} metric(s)",
              notes=notes, hint=f"da sem list --domain \"{r['domain']}\" · da sem query <metric> --by <dimension>")


guides.register("semantic", """\
# The semantic layer

The business's own definitions, kept so that a number means the same thing every time. Two spaces: the
**user's** (authoritative; only the user changes it) and **yours** (what you saved; marked `(yours)`).

## Using it

    da sem find "fee income"                 is the term defined?
    da sem show net_fee_income               the definition, the SQL it becomes, its versions
    da sem query net_fee_income --by region --grain month --from 2026-01-01 --to 2026-06-30
    da sem query net_fee_income,active_customers --by segment --where "region = 'West'" --as fees_by_segment
    da sem query net_fee_income --sql        show the query without running it

- A question that names a defined metric is answered with `da sem query`, not with a formula of your own.
- `--by` takes dimension names; a column of the metric's dataset works too. `--where` is SQL over the
  dataset's columns and the dimensions. `--grain` is day, week, month, quarter or year.
- Calculations (`calc`) are functions in any `da sql`: `SELECT fiscal_year(txn_date) …`.
- The result's `note:` lines say when a definition is yours and unreviewed, or translated from Power BI.
  Repeat that beside the figure.
- Not defined? Say which definition you used, and offer to save it.

## Saving what you learn (your space)

When the user tells you how something is defined ("active means a transaction in the last 90 days"), or you
work out a definition that will be needed again, save it. Build from the bottom up:

    da sem define dataset txns --source cache.txns --time txn_date --join "branches: {this}.branch_code = {to}.branch_code"
    da sem define dataset branches --source files.branch_master --key branch_code
    da sem define dimension region --dataset branches --expr "initcap(region)"
    da sem define metric fee_income --dataset txns --expr "SUM(amount)" --filter "txn_type = 'fee'" --unit INR --label "Fee income"
    da sem define metric fee_per_branch --formula "{fee_income} / {branch_count}"
    da sem define calc fiscal_year --params d --expr "CASE WHEN month(d) >= 4 THEN year(d) + 1 ELSE year(d) END"
    da sem define rule fee_waivers --text "Waived fees (txn_type = 'fee_waiver') are excluded from fee income."

- A dataset over a big source table: `--pull-from <connection> --sql "<query in the source's language>"`.
- A join is many rows here to one row there. `da sem define` warns when the other side is not unique.
- Changing a definition of yours is another `da sem define` naming only what changes; add `--note "<why>"`.
  `da sem history <name>` shows the versions, `da sem revert <name> <n>` goes back, `da sem retire <name>`
  takes it out of force.
- You cannot change the user's definitions. If one looks wrong, `da sem suggest <kind> <name> … --note
  "<why>"` puts the change in front of the user, who decides.
- `da sem check` tests the definitions against the data as it is now.

## Power BI as the semantic layer

A Power BI report already holds definitions: its measures. `da sem import-pbi` brings in the tables, columns,
relationships and measures of the open report, or of a `.pbix` / `.pbip` file (read as a file: Power BI is not
needed, so this works on any system).

- Simple measures (a SUM, COUNT, AVERAGE or DISTINCTCOUNT of a column, COUNTROWS, CALCULATE with `column =
  value` filters, DIVIDE or arithmetic of measures) also get a SQL form, so `da sem query` computes them from
  the model's rows anywhere. They are marked as translated: check one figure against the report.
- Other measures are kept with their DAX. With the report open in Power BI Desktop, `da sem query <measure>
  --by <column>` is computed by Power BI itself. Without it, read the DAX (`da sem show`) and recompute in SQL.
""")
