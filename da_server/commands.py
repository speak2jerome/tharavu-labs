"""The agent-facing command set (`da …` in the sandbox).

Each command is a function registered with its argument spec. The agent API exposes the registry (the sandbox
client builds its command line from it, so adding a command here needs no change in the sandbox image) and
dispatches calls. Every result has the same shape:

    {"ok": true, "summary": "...", "table": {...}?, "text": "..."?, "saved": [...], "notes": [...], "hint": "..."?}
    {"ok": false, "error": "...", "hint": "..."?}

No command returns a credential. Results are scrubbed once more at the API boundary (redact.py).
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import pyarrow as pa

from . import config, context, guides, redact
from .connectors import ConnectorError, TYPES, clean_error, open_connector, test_connection
from .engine import EngineError, NAME_RE, _age, engine, preview
from .sqlguard import ReadOnlyViolation
from .vault import vault


@dataclass
class Arg:
    name: str                         # positional name, or flag such as "--as"
    help: str = ""
    kind: str = "str"                 # str | int | float | bool | json
    required: bool = True
    default: Any = None
    dest: str | None = None
    rest: bool = False                # positional that swallows the remaining words

    @property
    def key(self) -> str:
        return self.dest or self.name.lstrip("-").replace("-", "_")

    def public(self) -> dict:
        return {"name": self.name, "help": self.help, "kind": self.kind, "required": self.required,
                "default": self.default, "key": self.key, "rest": self.rest}


@dataclass
class Command:
    name: str
    func: Callable[..., dict]
    summary: str
    args: list[Arg] = field(default_factory=list)
    group: str = "Data"
    examples: list[str] = field(default_factory=list)
    stdin: str | None = None          # key of the argument that may be given on stdin instead (long SQL)

    def public(self) -> dict:
        return {"name": self.name, "summary": self.summary, "group": self.group, "stdin": self.stdin,
                "args": [a.public() for a in self.args], "examples": self.examples}


REGISTRY: dict[str, Command] = {}
EXACT_COUNT_ROWS = 2_000_000          # `da schema` counts tables up to this size exactly …
EXACT_COUNT_OBJECTS = 60              # … when the listing is not longer than this …
EXACT_COUNT_SECONDS = 8               # … and stops counting after this long
SMALL_RESULT_ROWS = 40                # `da pull` prints a result of up to this many rows in full


def command(name: str, summary: str, args: list[Arg] | None = None, group: str = "Data",
            examples: list[str] | None = None, stdin: str | None = None):
    def deco(fn):
        REGISTRY[name] = Command(name, fn, summary, args or [], group, examples or [], stdin)
        return fn
    return deco


def ok(summary: str, **extra) -> dict:
    out = {"ok": True, "summary": summary}
    out.update({k: v for k, v in extra.items() if v not in (None, [], {})})
    return out


def fail(error: str, hint: str | None = None) -> dict:
    return {"ok": False, "error": error, **({"hint": hint} if hint else {})}


def table_result(table: pa.Table, rows: int | None = None) -> dict:
    return preview(table, int(rows or config.settings()["preview_rows"]))


def rows_table(columns: list[str], rows: list[list]) -> dict:
    return {"columns": columns, "rows": rows, "total_rows": len(rows), "shown": len(rows)}


RESULT_FILTERS: list = []             # callables (command name, result dict): may add notes or hints in place
# A group's stand-in: callable (command name, arguments) -> a result, or None to let the command run. Power BI uses
# it where there is no Power BI Desktop: the same commands then read the report's file, or say what to do instead.
GUARDS: dict[str, Callable[[str, dict], dict | None]] = {}
_optional_loaded = False
# Command groups that register themselves on import. Each is optional: a missing piece must not take the rest down.
OPTIONAL_MODULES = ["da_server.plans", "da_server.knowledge", "da_server.memory", "da_server.library", "da_server.semantic",
                    "da_server.web", "da_server.look", "da_server.decisions", "da_server.schedules", "da_server.skills",
                    "da_server.powerbi", "da_server.reports.commands", "da_server.reports.document_commands",
                    "da_server.reports.workbook_commands", "da_server.plugins", "da_server.keeping", "da_server.onboarding"]


def load_optional() -> None:
    """Power BI and deck commands register themselves on import. A missing optional piece (no Power BI, no
    PowerPoint library) must not take the data commands down with it."""
    global _optional_loaded
    if _optional_loaded:
        return
    _optional_loaded = True
    for mod in OPTIONAL_MODULES:
        try:
            __import__(mod)
        except Exception as e:
            print(f"[commands] optional module {mod} not loaded: {type(e).__name__}: {e}", flush=True)


def dispatch(name: str, args: dict, agent: bool = False) -> dict:
    """Run a command and never raise: every failure becomes {"ok": false, …} the agent can read.

    `agent=True` marks a call that came from the sandbox: only those carry the watchdog's messages back to the
    analyst (the `attention` field, printed last so it is the freshest thing the model reads)."""
    result = _dispatch(name, args)
    if agent:
        w = context.watch()
        if w is not None:
            nudges = w.take_nudges()
            if nudges:
                result["attention"] = nudges
    return result


def _dispatch(name: str, args: dict) -> dict:
    load_optional()
    cmd = REGISTRY.get(name)
    if cmd is None:
        close = [n for n in REGISTRY if n.split()[0] == name.split()[0]] or sorted(REGISTRY)
        return fail(f"unknown command '{name}'", "commands: " + ", ".join(close))
    t0 = time.time()
    try:
        guard = GUARDS.get(cmd.group)
        try:
            kwargs = _bind(cmd, args or {})
        except ValueError:
            # a command that cannot work here at all says that first, not which argument it is missing
            result = guard(name, None) if guard else None
            if result is None:
                raise
        else:
            result = guard(name, kwargs) if guard else None
            if result is None:
                result = cmd.func(**kwargs)
    except (EngineError,) as e:
        result = fail(str(e), e.hint)
    except ReadOnlyViolation as e:
        result = fail(str(e), "this source is read-only for the agent; analyse with SELECT and write results to the "
                              "cache (--as / --save-as) or to files in the workspace")
    except (ConnectorError, PermissionError, FileNotFoundError, ValueError) as e:
        result = fail(str(e), getattr(e, "hint", None))
    except Exception as e:  # driver errors and anything unforeseen: report, do not crash the gateway
        result = fail(str(e), e.hint) if hasattr(e, "hint") else fail(clean_error(e))
    for fn in RESULT_FILTERS:                        # e.g. Power BI adds "a dialog is in the way" to its commands
        try:
            fn(name, result)
        except Exception as e:
            print(f"[commands] result filter failed: {type(e).__name__}: {e}", flush=True)
    result = redact.scrub(result)                    # last line of defence: no stored secret leaves in any field
    if not result.get("ok"):                         # messages (not data) also lose host and login names
        for key in ("error", "hint"):
            if isinstance(result.get(key), str):
                result[key] = redact.scrub_identity(result[key])
    result["elapsed_ms"] = int((time.time() - t0) * 1000)
    _audit(name, args, result)
    return result


def _bind(cmd: Command, given: dict) -> dict:
    out, known = {}, {a.key for a in cmd.args}
    unknown = set(given) - known
    if unknown:
        raise ValueError(f"unknown argument(s) for '{cmd.name}': {', '.join(sorted(unknown))}")
    for a in cmd.args:
        v = given.get(a.key)
        if v is None or v == "":
            if a.required and a.default is None:
                raise ValueError(f"'{cmd.name}' needs {a.name}: {a.help}")
            v = a.default
        elif a.kind == "int":
            v = int(v)
        elif a.kind == "float":
            v = float(v)
        elif a.kind == "bool":
            v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
        elif a.kind == "json" and isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError as e:
                raise ValueError(f"{a.name} must be valid JSON: {e}") from None
        out[a.key] = v
    return out


def _audit(name: str, args: dict, result: dict) -> None:
    try:
        rec = {"t": time.time(), "command": name, "ok": result.get("ok"), "ms": result.get("elapsed_ms"),
               "args": {k: (v if not isinstance(v, str) or len(v) <= 400 else v[:400] + "…") for k, v in (args or {}).items()},
               "summary": result.get("summary") or result.get("error")}
        path = config.STATE / "logs" / "agent_calls.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def _split_ref(ref: str) -> tuple[str, str | None, str | None]:
    """'conn', 'conn.table' or 'conn.schema.table' -> (conn, schema, table)."""
    parts = [p.strip().strip('"`[]') for p in ref.split(".") if p.strip()]
    if not parts:
        raise ValueError("give a connection name")
    if len(parts) == 1:
        return parts[0].lower(), None, None
    if len(parts) == 2:
        return parts[0].lower(), None, parts[1]
    return parts[0].lower(), parts[1], ".".join(parts[2:])


def _ref_label(conn: str, schema: str | None, name: str) -> str:
    return ".".join(p for p in (conn, schema, name) if p)


# ====================================================================== orientation
@command("guide", "How to work here: which tool for which job. Topics: " + ", ".join(guides.TOPICS),
         [Arg("topic", "one of: " + ", ".join(guides.TOPICS), required=False, default="start")], group="Start here",
         examples=["da guide", "da guide sql", "da guide powerbi"])
def cmd_guide(topic: str = "start") -> dict:
    text = guides.get(topic)
    if text is None:
        return fail(f"no guide topic '{topic}'", "topics: " + ", ".join(guides.TOPICS))
    return ok(f"guide: {topic}", text=text)


def _layout_line() -> str:
    from . import workspaces
    if workspaces.layout_of(workspaces.current()) == workspaces.FOLDER:
        return ("a folder of the user's: its files are the data · .tharavu/uploads/ attached files · .tharavu/cache/ pulled data · "
                "outputs/ deliverables · documents/ long documents · pbi/ Power BI projects · .tharavu/notes/ scratch")
    return ("data/ inputs · uploads/ attached files · cache/ pulled data · outputs/ deliverables · "
            "documents/ long documents in the making · pbi/ Power BI projects · notes/ scratch")


@command("status", "What is available right now: connections, cached tables, files, Power BI.", group="Start here")
def cmd_status() -> dict:
    eng = engine()
    conns = vault().list()
    cat = eng.catalog()
    lines = [f"connections: {len(conns)}" + (" (" + ", ".join(f"{c['name']}:{c['type']}" for c in conns) + ")" if conns else
                                             " (none yet: the user adds them in the Studio's Connections tab)"),
             f"cached tables: {len(cat)}" + (" (" + ", ".join(c["name"] for c in cat[:12]) + ("…" if len(cat) > 12 else "") + ")" if cat else ""),
             f"data files: {len(eng.file_objects())} tabular, {len(eng.documents())} documents (da files)",
             "workspace: /workspace  (" + _layout_line() + ")"]
    try:
        from . import library, semantic, workspaces
        w = workspaces.get(workspaces.current_id())
        lines.insert(0, f"workspace: {w['name']}")
        sc = semantic.scope()
        if sc.defs:
            lines.append(f"semantic layer: {len(sc.kind('metric'))} metric(s), {len(sc.kind('dimension'))} dimension(s), "
                         f"{len(sc.kind('dataset'))} dataset(s), {len(sc.kind('rule'))} rule(s) (da sem list)")
        docs = sum(c["documents"] for c in library.for_session(context.session()))
        if docs:
            lines.append(f"documents to search: {docs} (da kb list)")
    except Exception:
        pass
    try:
        from .powerbi import status_line
        lines.append(status_line())
    except Exception:
        pass
    return ok("status", text="\n".join(lines))


# ====================================================================== sources
@command("conn list", "List the data-source connections (names, types, modes). Never shows credentials.", group="Sources")
def cmd_conn_list() -> dict:
    conns = vault().list()
    if not conns:
        return ok("0 connections", hint="connections are added by the user in the Studio (Connections tab); "
                                        "files in /workspace/data need no connection: see `da files`")
    rows = []
    for c in conns:
        lt = c.get("last_test") or {}
        tested = "never" if not lt else ("ok " + _age(time.time() - lt["at"]) + " ago" if lt.get("ok") else "FAILED")
        rows.append([c["name"], TYPES[c["type"]].label if c["type"] in TYPES else c["type"], c["mode"],
                     TYPES[c["type"]].query_language if c["type"] in TYPES else "", tested])
    return ok(f"{len(rows)} connection(s)", table=rows_table(["name", "type", "mode", "query language", "last test"], rows),
              hint="da schema <name> lists what a connection holds")


@command("conn test", "Test one connection, or all of them with --all.",
         [Arg("name", "connection name", required=False), Arg("--all", "test every connection", "bool", False, False, "all_")],
         group="Sources", examples=["da conn test erp", "da conn test --all"])
def cmd_conn_test(name: str | None = None, all_: bool = False) -> dict:
    names = [c["name"] for c in vault().list()] if all_ or not name else [name.lower()]
    if not names:
        return ok("0 connections to test")
    rows, bad = [], 0
    for n in names:
        if not vault().exists(n):
            return fail(f"no connection named '{n}'", "da conn list shows the names")
        r = test_connection(n)
        bad += 0 if r["ok"] else 1
        # the driver's message, minus host and login names (the user sees the full one in the Studio)
        rows.append([n, "ok" if r["ok"] else "FAILED", r["latency_ms"], redact.scrub_identity(r["detail"] or r["error"] or "")])
    return ok(f"{len(rows) - bad} of {len(rows)} connection(s) ok",
              table=rows_table(["name", "result", "ms", "detail"], rows),
              hint=None if not bad else "a failed source is unavailable to you; tell the user which one and why")


@command("schema", "What a connection holds: its tables, or the columns of one table. Answered from what is already "
                   "known when that is recent; --refresh reads the source again.",
         [Arg("ref", "connection, or connection.schema.table"),
          Arg("--like", "only objects whose name matches this pattern (wildcards * and ?)", required=False),
          Arg("--refresh", "read the source again instead of using what is known", "bool", False, False)],
         group="Sources", examples=["da schema erp", "da schema erp.core.transactions", "da schema crm --like '*cust*'", "da schema erp --refresh"])
def cmd_schema(ref: str, like: str | None = None, refresh: bool = False) -> dict:
    from . import knowledge
    conn, schema, name = _split_ref(ref)
    ttl = knowledge.ttl_seconds("schema_ttl_hours", 24)
    age = knowledge.listing_age(conn)
    known = knowledge.objects(conn) if (not refresh and age is not None and age < ttl) else []
    if known:                                        # answered without touching the source
        cls = TYPES.get(next((c["type"] for c in vault().list() if c["name"] == conn), ""), None)
        fresh_note = f"from what is known ({_age(age)} old); add --refresh to read the source again"
        if name:
            hit = next((o for o in known if o["name"].lower() == name.lower() and (schema is None or (o["schema"] or "").lower() == schema.lower())), None)
            if hit and hit["columns"]:
                return ok(f"{hit['ref']}: {len(hit['columns'])} columns",
                          table=rows_table(["column", "type"], [[x["name"], x["type"]] for x in hit["columns"]]),
                          notes=[fresh_note], hint=f"values, ranges and quirks: da know {hit['ref']}")
        else:
            objs = [o for o in known if not like or fnmatch.fnmatch(o["name"].lower(), like.lower())]
            rows = [[o["ref"], o["kind"], "?" if o["rows"] is None else (f"~{o['rows']}" if o["approx"] else o["rows"])] for o in objs]
            notes = ([f"pull queries for this source use {cls.query_language}. {cls.query_help}"] if cls and cls.query_help else []) + [fresh_note]
            return ok(f"{conn}: {len(rows)} object(s)", table=rows_table(["reference", "kind", "rows"], rows), notes=notes,
                      hint="da know <reference> shows a table's columns with their values and quirks")
    with open_connector(conn) as c:
        if name:
            cols = c.columns(schema, name)
            if not cols:
                return fail(f"{ref} was not found or has no columns", f"da schema {conn} lists the objects")
            knowledge.remember_columns(conn, schema, name, [{"name": x["name"], "type": str(x["type"])} for x in cols])
            return ok(f"{_ref_label(conn, schema, name)}: {len(cols)} columns",
                      table=rows_table(["column", "type"], [[x["name"], x["type"]] for x in cols]),
                      hint=f"in SQL: SELECT … FROM {_ref_label(conn, schema, name)}   |   values and quirks: da know "
                           f"{_ref_label(conn, schema, name)}")
        objs = c.objects()
        all_objs = objs
        qlang, qhelp = c.query_language, c.query_help
        if like:
            objs = [o for o in objs if fnmatch.fnmatch(o["name"].lower(), like.lower())]
        # Row counts from a source's statistics can be off (MySQL reported 4,978 for a table of 5,000, and the
        # analyst repeated it). Where an exact count is cheap, count; otherwise mark the figure as an estimate.
        if getattr(c, "rows_are_estimates", False):
            t0 = time.time()
            for o in objs:
                o["approx"] = o["rows"] is not None
                if (o["kind"] != "table" or len(objs) > EXACT_COUNT_OBJECTS or time.time() - t0 > EXACT_COUNT_SECONDS
                        or (o["rows"] or 0) > EXACT_COUNT_ROWS):
                    continue
                try:
                    o["rows"], o["approx"] = c.count(o.get("schema"), o["name"]), False
                except Exception:                    # no permission, a timeout: keep the estimate
                    pass

    def shown(o: dict):
        if o["rows"] is None:
            return "?"
        return f"~{o['rows']}" if o.get("approx") else o["rows"]
    if not like:
        knowledge.remember_objects(conn, all_objs)   # kept for next time, and for the data map
    rows = [[_ref_label(conn, o.get("schema"), o["name"]), o["kind"], shown(o)] for o in objs]
    notes = [f"pull queries for this source use {qlang}. {qhelp}"] if qhelp else []
    if any(o.get("approx") or o["rows"] is None for o in objs):
        notes.append('"~" is the source\'s own estimate and "?" is unknown; for an exact figure: '
                     'da sql "SELECT count(*) FROM <reference>"')
    return ok(f"{conn}: {len(rows)} object(s)", table=rows_table(["reference", "kind", "rows"], rows), notes=notes,
              hint=f"da schema <reference> shows columns; da sample <reference> shows rows")


@command("sample", "A few rows of a source table, read straight from the source.",
         [Arg("ref", "connection.schema.table"), Arg("-n", "number of rows", "int", False, 10, "n")],
         group="Sources", examples=["da sample erp.core.transactions", "da sample mongo.app_events -n 5"])
def cmd_sample(ref: str, n: int = 10) -> dict:
    conn, schema, name = _split_ref(ref)
    if not name:
        return fail("give connection.schema.table", f"da schema {conn} lists the tables")
    n = max(1, min(int(n), 200))
    with open_connector(conn) as c:
        res = c.read_object(schema, name, n)
    return ok(f"{_ref_label(conn, schema, name)}: first {res.table.num_rows} row(s), {res.table.num_columns} columns",
              table=table_result(res.table, n))


@command("files", "The files in /workspace/data: tables you can query as files.<name>, and documents to read in Python.",
         group="Sources")
def cmd_files() -> dict:
    eng = engine()
    objs, docs = eng.file_objects(), eng.documents()
    rows = [[o["table"], o["file"], o["kind"] + (f" sheet '{o['sheet']}'" if o["sheet"] else "")] for o in objs]
    notes = []
    if docs:
        notes.append("documents: " + ", ".join(docs[:40]) + (f", +{len(docs) - 40} more" if len(docs) > 40 else "")
                     + ". Attached ones that are long are indexed: da kb list / da kb search. Others: read them in Python "
                       "(pypdf, python-docx, plain open())")
    return ok(f"{len(objs)} table(s) from files, {len(docs)} document(s)",
              table=rows_table(["table", "file", "format"], rows) if rows else None, notes=notes,
              hint="query with: da sql \"SELECT * FROM files.<name> LIMIT 5\". New files appear automatically.")


# ====================================================================== get data
@command("pull", "Run a query at the source (in the source's own language) and keep the result in the local cache.",
         [Arg("conn", "connection name"),
          Arg("query", "the query in the source's language (SQL, CQL, a MongoDB JSON request, an API path)", required=False),
          Arg("--as", "name of the cache table to create (then query it as cache.<name>)", required=False, dest="as_name"),
          Arg("--ttl", "hours before the cached copy counts as stale", "float", False, dest="ttl"),
          Arg("--refresh", "re-run even if a fresh cached copy exists", "bool", False, False),
          Arg("--max-rows", "row limit for this pull", "int", False, dest="max_rows")],
         group="Get data", stdin="query",
         examples=['da pull erp "SELECT branch_code, txn_type, amount, txn_ts FROM core.transactions WHERE txn_ts >= \'2026-01-01\' AND status = \'posted\'" --as txns_2026',
                   'da pull mongo \'{"collection": "app_events", "filter": {"event": "upi_payment"}}\' --as upi_events'])
def cmd_pull(conn: str, query: str | None = None, as_name: str | None = None, ttl: float | None = None,
             refresh: bool = False, max_rows: int | None = None) -> dict:
    conn = conn.lower()
    if not query or not query.strip():
        return fail("give the query to run at the source", "da pull <conn> \"<query>\" --as <name>; long queries can "
                                                           "come on stdin: da pull <conn> --as <name> <<'Q' … Q")
    s = config.settings()
    name = (as_name or f"{conn}_{hashlib.sha1(query.encode()).hexdigest()[:6]}").lower()
    if not NAME_RE.match(name):
        return fail(f"invalid cache table name '{name}'", "lowercase letters, digits and underscores, starting with a letter")
    eng = engine()
    rec = eng.catalog_entry(name)
    if rec and not refresh and rec["source"] == conn and (rec["query"] or "").strip() == query.strip() and not rec["stale"]:
        return ok(f"cache.{name}: {rec['rows']:,} rows × {len(rec['columns'])} columns (from the cache, "
                  f"{_age(rec['age_s'])} old)", saved_table=f"cache.{name}",
                  hint=f"add --refresh to read the source again; query with: da sql \"SELECT … FROM cache.{name}\"")
    limit = int(max_rows or s["pull_max_rows"])
    with open_connector(conn) as c:
        res = c.query(query, limit)
    ttl_s = float(ttl if ttl is not None else s["default_cache_ttl_hours"]) * 3600
    info = eng.store_table(name, res.table, source=conn, kind="pull", query=query, ttl_s=ttl_s, truncated=res.truncated)
    notes = list(res.notes)
    if res.truncated:
        notes.append(f"the source had more rows than the limit of {limit:,}: the cached table is incomplete. Filter "
                     f"or aggregate in the query, or raise --max-rows")
    # an aggregate pulled from the source is usually the answer itself: show a small result whole, so the analyst
    # does not need a second call to read it; a big one gets a five-row glimpse
    show = res.table.num_rows if res.table.num_rows <= SMALL_RESULT_ROWS else 5
    return ok(f"cache.{name}: {info['rows']:,} rows × {len(info['columns'])} columns pulled from {conn}",
              table=table_result(res.table, show), notes=notes, saved_table=f"cache.{name}",
              hint=f"query it with: da sql \"SELECT … FROM cache.{name}\"")


@command("refresh", "Re-read a cached table from its source (same query as before).",
         [Arg("name", "cache table name")], group="Get data")
def cmd_refresh(name: str) -> dict:
    name = name.lower().removeprefix("cache.")
    eng = engine()
    rec = eng.catalog_entry(name)
    if rec is None:
        return fail(f"no cached table '{name}'", "da tables lists them")
    if rec["kind"] == "pull":
        return cmd_pull(rec["source"], rec["query"], name, None if not rec["ttl_s"] else rec["ttl_s"] / 3600, True)
    if rec["kind"] == "auto":
        info = eng.ensure_remote(rec["source"], rec["src_schema"], rec["src_object"], refresh=True)
        return ok(f"cache.{name}: {info['rows']:,} rows re-read from {rec['source']}")
    return fail(f"cache.{name} was derived from other tables, not pulled from a source",
                "re-run the SQL that created it with --save-as")


# ====================================================================== analyse
@command("sql", "Run DuckDB SQL across everything local: cache.<name>, files.<name>, and source tables written as "
                "<connection>.<schema>.<table> (small ones are copied into the cache automatically).",
         [Arg("query", "DuckDB SQL", required=False),
          Arg("--save-as", "also store the result as cache.<name>", required=False, dest="save_as"),
          Arg("--out", "also write the result to this file in the workspace (.parquet, .csv, .json, .xlsx)", required=False),
          Arg("--rows", "rows to show (default 20, max 200)", "int", False, dest="rows")],
         group="Analyse", stdin="query",
         examples=['da sql "SELECT region, SUM(amount) AS fees FROM cache.txns_2026 t JOIN files.branch_master b USING (branch_code) GROUP BY 1 ORDER BY 2 DESC"',
                   "da sql --save-as fees_by_region --out outputs/fees_by_region.csv <<'SQL'\nSELECT …\nSQL"])
def cmd_sql(query: str | None = None, save_as: str | None = None, out: str | None = None, rows: int | None = None) -> dict:
    if not query or not query.strip():
        return fail("give the SQL to run", "da sql \"SELECT …\"  or, for long queries:  da sql <<'SQL' … SQL")
    eng = engine()
    try:                                             # the calculations of the semantic layer are functions here
        from . import semantic
        semantic.ensure_macros(eng)
    except Exception as e:
        print(f"[commands] semantic calcs not loaded: {type(e).__name__}: {e}", flush=True)
    t0 = time.time()
    table, notes = eng.run(query)
    ms = int((time.time() - t0) * 1000)
    if table is None:
        return ok(f"statement executed · {ms} ms", notes=notes)
    show = max(1, min(int(rows or config.settings()["preview_rows"]), 200))
    saved, extra = [], {}
    if save_as:
        name = save_as.lower().removeprefix("cache.")
        eng.store_table(name, table, source=None, kind="derived", query=query)
        extra["saved_table"] = f"cache.{name}"
    if out:
        saved.append(eng.write_result(table, out))
    elif table.num_rows > show and not save_as:
        saved.append(eng.write_result(table))       # the rows not shown stay reachable
    return ok(f"{table.num_rows:,} row(s) × {table.num_columns} column(s) · {ms} ms", table=table_result(table, show),
              notes=notes, saved=saved, **extra)


@command("tables", "Everything queryable right now: cached tables (with where they came from), file tables, scratch tables.",
         group="Analyse")
def cmd_tables() -> dict:
    eng = engine()
    rows = []
    for c in eng.catalog():
        origin = {"pull": f"pulled from {c['source']}", "auto": f"copy of {_ref_label(c['source'], c['src_schema'], c['src_object'])}",
                  "derived": "result of a query"}.get(c["kind"], c["kind"])
        rows.append([f"cache.{c['name']}", c["rows"], origin, _age(c["age_s"]) + (" (stale)" if c["stale"] else "")])
    for f in eng.file_objects():
        rows.append([f["table"], "?", f"file {f['file']}", "live"])
    for t in eng.scratch_tables():
        rows.append([t["table"], t["rows"] if t["rows"] is not None else "?", "scratch (lost on restart)", ""])
    if not rows:
        return ok("no local tables yet", hint="da conn list / da schema <conn> to find data, da pull to fetch it, "
                                              "da files for files")
    return ok(f"{len(rows)} table(s)", table=rows_table(["table", "rows", "origin", "age"], rows),
              hint="da describe <table> for columns, da profile <table> for statistics")


@command("describe", "Columns and types of any queryable table.", [Arg("table", "e.g. cache.txns, files.branch_master, erp.core.accounts")],
         group="Analyse")
def cmd_describe(table: str) -> dict:
    cols = engine().describe(table)
    return ok(f"{table}: {len(cols)} columns", table=rows_table(["column", "type"], [[c["name"], c["type"]] for c in cols]))


@command("profile", "Statistics for every column of a table: nulls, distinct values, min, max, mean, quartiles. "
                    "Use it before analysing unfamiliar data.",
         [Arg("table", "any queryable table")], group="Analyse", examples=["da profile files.branch_master"])
def cmd_profile(table: str) -> dict:
    eng = engine()
    eng.describe(table)                              # validates the name and auto-pulls a source table
    res, notes = eng.run(f"SELECT column_name, column_type, count, null_percentage, approx_unique, min, max, avg, q25, q50, q75 "
                         f"FROM (SUMMARIZE SELECT * FROM {table})")
    n = res.column("count")[0].as_py() if res.num_rows else 0
    return ok(f"{table}: {n:,} rows, {res.num_rows} columns profiled", table=table_result(res, 200), notes=notes)


@command("export", "Write a table or a query result to a file in the workspace.",
         [Arg("source", "a table name, or a SELECT statement"),
          Arg("--to", "target file (.parquet, .csv, .json, .jsonl, .xlsx), e.g. outputs/fees.csv", dest="to")],
         group="Analyse", examples=["da export cache.fees_by_region --to outputs/fees_by_region.xlsx"])
def cmd_export(source: str, to: str) -> dict:
    eng = engine()
    sql = source if source.strip().lower().startswith(("select", "with", "from", "(")) else f"SELECT * FROM {source}"
    table, notes = eng.run(sql)
    if table is None:
        return fail("the statement returned no rows to export")
    path = eng.write_result(table, to)
    return ok(f"{table.num_rows:,} row(s) written", saved=[path], notes=notes)


@command("drop", "Remove a table from the cache.", [Arg("name", "cache table name")], group="Analyse")
def cmd_drop(name: str) -> dict:
    name = name.lower().removeprefix("cache.")
    if engine().drop(name):
        return ok(f"cache.{name} removed")
    return fail(f"no cached table '{name}'", "da tables lists them")
