"""Contract checks for a connector: does it keep the rules the gateway relies on?

    from tharavu_labs.testing import check_connector
    problems = check_connector(MyConnector, params={"path": "shop.duckdb"}, sample_query="SELECT * FROM orders")
    assert problems == [], problems

It needs a source it can really reach (a file, a test database, a mock server): the checks read from it. Nothing is
written to the vault; the connector is constructed directly.
"""
from __future__ import annotations

import json
import re

import pyarrow as pa

from da_server.connectors.base import Connector, Field, Result
from da_server.sqlguard import ReadOnlyViolation

WRITES = ("INSERT INTO {t} VALUES (1)", "UPDATE {t} SET x = 1", "DELETE FROM {t}", "DROP TABLE {t}", "CREATE TABLE zz_probe (x INT)")


def check_class(cls) -> list[str]:
    """What can be told without connecting: the declarations."""
    out = []
    if not (isinstance(cls, type) and issubclass(cls, Connector)):
        return ["it is not a subclass of tharavu_labs.sdk.Connector"]
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", str(cls.type or "")):
        out.append(f"`type` must be a lowercase word (it names the connector in stored connections): got {cls.type!r}")
    if not cls.label:
        out.append("`label` is empty: it is what the user sees in the list of source types")
    if cls.category not in ("Database", "NoSQL", "File", "API", "Power BI", "Other"):
        out.append(f"`category` is one of Database, NoSQL, File, API, Other: got {cls.category!r}")
    keys = set()
    for f in cls.fields:
        if not isinstance(f, Field):
            out.append("`fields` holds Field objects")
            continue
        if f.key in keys:
            out.append(f"two fields share the key '{f.key}'")
        keys.add(f.key)
        if f.kind not in ("text", "number", "password", "select", "bool", "path", "textarea"):
            out.append(f"field '{f.key}': kind '{f.kind}' is not one of text, number, password, select, bool, path, textarea")
        if f.secret != (f.kind == "password"):
            out.append(f"field '{f.key}': a secret is declared with kind 'password' and secret=True, both")
        if f.kind == "select" and not f.options:
            out.append(f"field '{f.key}': a select needs options")
        if re.search(r"pass|secret|token|key$|credential", f.key, re.I) and not f.secret:
            out.append(f"field '{f.key}' looks like a credential but is not marked secret=True: it would be stored in plain text and shown")
    try:
        json.dumps(cls.describe())
    except (TypeError, ValueError) as e:
        out.append(f"describe() is not JSON: {e}")
    for m in ("test", "objects", "columns", "read_object"):
        if getattr(cls, m) is getattr(Connector, m):
            out.append(f"{m}() is not implemented")
    if not cls.query_help:
        out.append("`query_help` is empty: one or two lines telling the analyst what `da pull` expects for this source")
    return out


def check_connector(cls, params: dict | None = None, secrets: dict | None = None, sample_query: str | None = None,
                    max_objects: int = 5) -> list[str]:
    """Every way `cls` breaks the connector contract, in words (empty list: it keeps it)."""
    out = check_class(cls)
    if out and "not a subclass" in out[0]:
        return out
    try:
        p, s = _split(cls, params or {}, secrets or {})
    except ValueError as e:
        return out + [f"the parameters given do not satisfy its own fields: {e}"]
    secret_values = [str(v) for v in s.values() if v and len(str(v)) >= 4]

    def leak(text: str, where: str) -> None:
        for v in secret_values:
            if v in text:
                out.append(f"{where} contains a secret value")

    try:
        c = cls("check", p, s, "read")
    except Exception as e:
        return out + [f"it could not be constructed: {type(e).__name__}: {e}"]
    try:
        try:
            detail = c.test()
            if not isinstance(detail, str) or not detail:
                out.append("test() must return a short description of the server (a non-empty string)")
            else:
                leak(detail, "what test() returns")
        except Exception as e:
            leak(str(e), "the error of test()")
            return out + [f"test() failed against the source given: {type(e).__name__}: {str(e)[:200]}"]
        try:
            objs = c.objects()
        except Exception as e:
            return out + [f"objects() failed: {type(e).__name__}: {str(e)[:200]}"]
        if not isinstance(objs, list) or any(not isinstance(o, dict) or not o.get("name") for o in objs):
            return out + ["objects() must return a list of {schema, name, kind, rows}"]
        if not objs:
            out.append("objects() returned nothing: give the check a source that has at least one table")
        for o in objs[:max_objects]:
            label = ".".join(x for x in (o.get("schema"), o["name"]) if x)
            try:
                cols = c.columns(o.get("schema"), o["name"])
                if not cols or any(not isinstance(x, dict) or not x.get("name") or "type" not in x for x in cols):
                    out.append(f"columns({label}) must return [{{name, type}}]")
            except Exception as e:
                out.append(f"columns({label}) failed: {type(e).__name__}: {str(e)[:160]}")
                continue
            try:
                r = c.read_object(o.get("schema"), o["name"], 2)
                if not isinstance(r, Result) or not isinstance(r.table, pa.Table):
                    out.append(f"read_object({label}) must return a Result holding a pyarrow Table")
                else:
                    if r.table.num_rows > 2:
                        out.append(f"read_object({label}, max_rows=2) returned {r.table.num_rows} rows: max_rows is not honoured")
                    total = None
                    try:
                        total = c.count(o.get("schema"), o["name"])
                    except Exception as e:
                        out.append(f"count({label}) raised instead of returning None: {type(e).__name__}")
                    if total is not None and total > 2 and not r.truncated:
                        out.append(f"read_object({label}, max_rows=2): the table has {total} rows but `truncated` is False")
                    got, want = set(r.table.column_names), {x["name"] for x in cols}
                    if cols and not (got <= want or want <= got):
                        out.append(f"{label}: columns() says {sorted(want)[:6]} but the rows have {sorted(got)[:6]}")
            except Exception as e:
                out.append(f"read_object({label}) failed: {type(e).__name__}: {str(e)[:160]}")
        try:
            c.read_object(None, "zz_no_such_object_zz", 1)
            out.append("reading an object that does not exist did not raise")
        except Exception as e:
            leak(str(e), "the error for a missing object")
        if sample_query:
            try:
                r = c.query(sample_query, 3)
                if not isinstance(r, Result) or r.table.num_rows > 3:
                    out.append("query(sample_query, max_rows=3) must return a Result of at most 3 rows")
            except Exception as e:
                out.append(f"query(sample_query) failed: {type(e).__name__}: {str(e)[:160]}")
        if cls.dialect is not None and objs:
            target = objs[0]["name"]
            for w in WRITES:
                try:
                    c.query(w.format(t=target), 1)
                    out.append(f"a write was not refused in read mode: {w.format(t=target)}  (call self.guard(query) first in query())")
                    break
                except ReadOnlyViolation:
                    continue
                except Exception as e:
                    out.append(f"a write was stopped by the source ({type(e).__name__}), not by self.guard(query): do not rely on the source's permissions")
                    break
        elif cls.dialect is None and getattr(cls, "query", None) is not Connector.query and sample_query is None:
            pass
    finally:
        try:
            c.close()
        except Exception as e:
            out.append(f"close() raised: {type(e).__name__}")
    return list(dict.fromkeys(out))


def _split(cls, params: dict, secrets: dict) -> tuple[dict, dict]:
    """connectors.validate for a class that is not registered."""
    merged = {**params, **secrets}
    p, s, missing = {}, {}, []
    for f in cls.fields:
        v = merged.get(f.key)
        if v in (None, ""):
            if f.required and f.default is None:
                missing.append(f.label)
            continue
        (s if f.secret else p)[f.key] = v
    if missing:
        raise ValueError("missing required field(s): " + ", ".join(missing))
    return p, s
