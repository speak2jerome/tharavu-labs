"""Shared by the skills: options, reading the data through the gateway, charts, and the output format.

A skill prints what `da` commands print, so the analyst reads one format everywhere:
    ok: <the finding in one line>
    <a few lines of evidence>
    note: <a caveat>          saved: <a file>          hint: <what to do next>
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # /opt/da, where da.py lives
import da  # noqa: E402

WORKSPACE = os.environ.get("DA_WORKSPACE", "/workspace")


def fail(message: str, hint: str | None = None, code: int = 1):
    print(f"error: {message}")
    if hint:
        print(f"hint: {hint}")
    sys.exit(code)


def parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--table", help="a table: cache.x, files.x, conn.schema.table")
    p.add_argument("--sql", help="or a SELECT (DuckDB SQL) that returns the rows to analyse")
    p.add_argument("--name", help="base name for the files this skill saves (default: the skill's name)")
    p.add_argument("--max-rows", type=int, default=500_000, help="refuse more rows than this (aggregate in SQL first)")
    return p


def load(args, columns: list[str] | None = None):
    """The rows as a DataFrame. With `columns`, only those are fetched from a --table."""
    if not args.sql and not args.table:
        fail("give the data: --table <table> or --sql \"<SELECT>\"")
    cols = ", ".join('"' + c.replace('"', '""') + '"' for c in columns) if columns and args.table and not args.sql else "*"
    query = args.sql or f"SELECT {cols} FROM {args.table}"
    try:
        n = int(da.sql(f"SELECT count(*) AS n FROM ({query}) q")["n"].iloc[0])
        if n > args.max_rows:
            fail(f"{n:,} rows is more than --max-rows {args.max_rows:,}", "aggregate or filter in --sql first, or raise --max-rows")
        df = da.sql(query)
    except da.DaError as e:
        fail(e.message, e.hint)
    if df.empty:
        fail("the data has no rows")
    return tidy(df)


def tidy(df):
    """Exact decimals and dates come out of the engine as Python objects, which pandas treats as text. Turn them
    into numbers and timestamps, so that a DECIMAL amount is a number to every skill."""
    import datetime
    import decimal

    import pandas as pd
    for c in df.columns:
        s = df[c]
        if s.dtype != object:
            continue
        sample = s.dropna().head(200)
        if sample.empty:
            continue
        if all(isinstance(v, decimal.Decimal) for v in sample):
            df[c] = pd.to_numeric(s, errors="coerce").astype(float)
        elif all(isinstance(v, (datetime.date, datetime.datetime)) for v in sample):
            df[c] = pd.to_datetime(s, errors="coerce")
    return df


def need(df, *cols: str) -> None:
    missing = [c for c in cols if c and c not in df.columns]
    if missing:
        fail(f"no column {', '.join(missing)}", "columns: " + ", ".join(map(str, df.columns)))


def out_path(args, default: str, ext: str = "png") -> tuple[str, str]:
    """(absolute path to write, workspace-relative path to report)."""
    rel = f"outputs/{(args.name or default).strip().replace(' ', '_')}.{ext}"
    full = os.path.join(WORKSPACE, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    return full, rel


def plotting():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import seaborn as sns
    sns.set_theme(style="whitegrid", context="talk")
    return plt, sns


def num(x, digits: int = 2) -> str:
    """A number for reading: thousands separators, no noise."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    if x != x:
        return "n/a"
    if abs(x) >= 1000 or x == int(x):
        return f"{x:,.0f}" if abs(x) >= 100 or x == int(x) else f"{x:,.{digits}f}"
    return f"{x:,.{digits}f}" if abs(x) >= 0.01 else f"{x:.2g}"


def pval(p: float) -> str:
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def table(rows: list[list], header: list[str]) -> str:
    return "\n".join([" | ".join(header)] + [" | ".join(num(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else str(c) for c in r) for r in rows])
