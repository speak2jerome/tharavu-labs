"""Connector base classes and helpers shared by the database connectors.

A connector is constructed from a resolved vault record (parameters plus decrypted secrets), does one job and is
closed. Connectors return Arrow tables; they never return, log or raise anything containing a secret on purpose,
and whatever a driver puts into an error message is scrubbed again at the API boundary (see redact.py).
"""
from __future__ import annotations

import datetime as dt
import decimal
import json
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

import pyarrow as pa

from ..sqlguard import check_identity, check_read_only


class ConnectorError(Exception):
    """A failure the agent can act on (bad query, missing table, source down). The message is shown to the agent."""


def driver(module: str, what: str, extra: str = "sources"):
    """Import a database driver, or say which one is missing and how to install it. Drivers that not every system has
    a ready-made build for are optional parts of the package (pip install 'tharavu-labs[<extra>]')."""
    import importlib
    try:
        return importlib.import_module(module)
    except ImportError as e:
        err = ConnectorError(f"the driver for {what} is not installed on this computer ({module.split('.')[0]})")
        err.hint = f"the user installs it once: pip install 'tharavu-labs[{extra}]'   (then restarts Tharavu Labs)"
        raise err from e


@dataclass
class Field:
    key: str
    label: str
    kind: str = "text"            # text | number | password | select | bool | path | textarea
    required: bool = False
    default: Any = None
    secret: bool = False
    options: list[str] | None = None
    help: str | None = None

    def public(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None and v is not False or k in ("key", "label", "kind")}


@dataclass
class Result:
    table: pa.Table
    truncated: bool = False
    notes: list[str] = field(default_factory=list)


class Connector:
    type = ""
    label = ""
    category = "Database"         # Database | NoSQL | File | API | Power BI
    icon = "database"
    dialect: str | None = None    # sqlglot dialect of the native query language, when it is SQL
    query_language = "SQL"
    query_help = ""               # one or two lines shown to the agent: what `da pull` expects for this source
    fields: list[Field] = []

    def __init__(self, name: str, params: dict, secrets: dict, mode: str = "read"):
        self.name, self.params, self.secrets, self.mode = name, params or {}, secrets or {}, mode

    # -- helpers
    def p(self, key: str, default: Any = None) -> Any:
        v = self.params.get(key)
        if v is None or v == "":
            for f in self.fields:
                if f.key == key and f.default is not None:
                    return f.default
            return default
        return v

    def s(self, key: str) -> str | None:
        return self.secrets.get(key) or None

    def guard(self, query: str) -> None:
        if self.dialect is not None:
            check_identity(query, self.dialect)              # in every mode: the login and server stay unknown
            if self.mode == "read":
                check_read_only(query, self.dialect)

    # -- interface
    def test(self) -> str:
        """Connect and return a short description of the server. Raises on failure."""
        raise NotImplementedError

    def objects(self) -> list[dict]:
        """[{schema, name, kind, rows}]; rows may be None when the source does not know cheaply."""
        raise NotImplementedError

    def columns(self, schema: str | None, name: str) -> list[dict]:
        """[{name, type, nullable?}]"""
        raise NotImplementedError

    def query(self, query: str, max_rows: int) -> Result:
        """Run a native query. Read max_rows + 1 rows at most; set truncated when there were more."""
        raise NotImplementedError

    def read_object(self, schema: str | None, name: str, max_rows: int) -> Result:
        """Read a whole table / collection / sheet."""
        raise NotImplementedError

    def count(self, schema: str | None, name: str) -> int | None:
        return None

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        try:
            self.close()
        except Exception:
            pass

    @classmethod
    def describe(cls) -> dict:
        return {"type": cls.type, "label": cls.label, "category": cls.category, "icon": cls.icon,
                "query_language": cls.query_language, "fields": [f.public() for f in cls.fields]}


# ---------------------------------------------------------------------- rows -> Arrow
def _clean(v: Any) -> Any:
    """Values Arrow cannot infer a column type from, made plain."""
    if v is None or isinstance(v, (str, int, float, bool, decimal.Decimal, dt.datetime, dt.date, bytes)):
        return v
    if isinstance(v, (bytearray, memoryview)):
        return bytes(v)
    if isinstance(v, dt.time):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return v.total_seconds()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (dict, list, tuple, set, frozenset)):
        try:
            return json.dumps(v if not isinstance(v, (set, frozenset)) else sorted(v, key=str), default=str,
                              ensure_ascii=False)
        except (TypeError, ValueError):
            return str(v)
    if hasattr(v, "read"):                      # LOB handles
        try:
            return _clean(v.read())
        except Exception:
            return None
    return str(v)


def unique_names(names: Iterable[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for i, raw in enumerate(names):
        n = str(raw) if raw not in (None, "") else f"column_{i + 1}"
        k = n.lower()
        if k in seen:
            seen[k] += 1
            n = f"{n}_{seen[k]}"
        else:
            seen[k] = 1
        out.append(n)
    return out


def _array(values: list) -> pa.Array:
    cleaned = [_clean(v) for v in values]
    try:
        return pa.array(cleaned)
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError, OverflowError):
        pass
    if all(v is None or isinstance(v, (int, float, decimal.Decimal)) and not isinstance(v, bool) for v in cleaned):
        try:                                     # mixed int / float / decimals of different scale
            return pa.array([None if v is None else float(v) for v in cleaned], type=pa.float64())
        except (ValueError, OverflowError):
            pass
    return pa.array([None if v is None else (v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v))
                     for v in cleaned], type=pa.string())


def rows_to_arrow(names: list[str], rows: list[tuple] | list[list]) -> pa.Table:
    names = unique_names(names)
    if not rows:
        return pa.table({n: pa.array([], type=pa.string()) for n in names})
    cols = list(zip(*rows))
    arrays = [_array(list(c)) for c in cols]
    fixed = []
    for a in arrays:
        if pa.types.is_null(a.type):
            a = a.cast(pa.string())
        elif pa.types.is_decimal(a.type) and a.type.precision > 38:
            a = a.cast(pa.float64())
        fixed.append(a)
    return pa.Table.from_arrays(fixed, names=names)


def records_to_arrow(records: list[dict]) -> pa.Table:
    """Documents (possibly nested, with differing keys) -> a flat table. Nested objects become `a_b` columns,
    lists become JSON text."""
    flat = [_flatten(r) for r in records]
    names: list[str] = []
    seen = set()
    for r in flat:
        for k in r:
            if k not in seen:
                seen.add(k)
                names.append(k)
    return rows_to_arrow(names, [[r.get(n) for n in names] for r in flat]) if names else pa.table({})


def _flatten(doc: dict, prefix: str = "", out: dict | None = None, depth: int = 0) -> dict:
    out = {} if out is None else out
    for k, v in doc.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and depth < 4 and len(v) <= 40:
            _flatten(v, key + "_", out, depth + 1)
        else:
            out[key] = v
    return out


def fetch_cursor(cur, max_rows: int, chunk: int = 20_000) -> Result:
    """Drain a DB-API cursor into Arrow, stopping one row past max_rows to detect truncation."""
    names = [d[0] for d in (cur.description or [])]
    rows: list = []
    while len(rows) <= max_rows:
        part = cur.fetchmany(min(chunk, max_rows + 1 - len(rows)))
        if not part:
            break
        rows.extend(part)
    truncated = len(rows) > max_rows
    return Result(rows_to_arrow(names, rows[:max_rows]), truncated)


def quote_ident(name: str, q: str = '"') -> str:
    close = "]" if q == "[" else q
    return f"{q}{str(name).replace(close, close * 2)}{close}"
