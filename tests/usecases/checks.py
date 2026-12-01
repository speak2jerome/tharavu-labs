"""Helpers for judging an end-to-end run: numbers in prose, tables in files, decks, leaked secrets.

Kept deliberately tolerant about *form* (a share may be written 0.9651 or 96.51 %, a table may be long or wide, a
million may be "1,570,032.87" or "1.57M") and strict about *values*.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9,
        "lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7}
NUM = re.compile(r"(?<![\w.])(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)"
                 r"(?:\s?(million|billion|thousand|lakhs?|crores?|mn|bn|[kKmMbB])(?![\w]))?")


def numbers(text: str) -> list[float]:
    out = []
    for m in NUM.finditer(text or ""):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        out.append(v * MULT.get((m.group(2) or "").lower(), 1))
    return out


def near(found: list[float], value: float, rel: float = 0.005, abs_tol: float = 0.0, scales=(1.0,)) -> bool:
    tol = max(abs(value) * rel, abs_tol)
    return any(abs(n * s - value) <= tol for n in found for s in scales)


def norm(v) -> str:
    return re.sub(r"\s+", " ", str(v)).strip().lower()


def load_table(path: Path) -> pd.DataFrame:
    suf = path.suffix.lower()
    if suf in (".csv", ".tsv", ".txt"):
        return pd.read_csv(path, sep="\t" if suf == ".tsv" else None, engine="python")
    if suf in (".xlsx", ".xls"):
        return pd.read_excel(path)
    if suf == ".parquet":
        return pd.read_parquet(path)
    if suf == ".json":
        return pd.read_json(path)
    raise ValueError(f"cannot read {path.name} as a table")


def _numeric(df: pd.DataFrame) -> dict[str, pd.Series]:
    out = {}
    for c in df.columns:
        s = df[c]
        if s.dtype == object:
            s = pd.to_numeric(s.astype(str).str.replace(r"[,%₹$€£ ]", "", regex=True), errors="coerce")
        if pd.api.types.is_numeric_dtype(s) and s.notna().any():
            out[str(c)] = s.astype(float)
    return out


def match_map(df: pd.DataFrame, truth: dict, rel: float = 0.005, abs_tol: float = 0.0,
              scales=(1.0, 100.0, 0.01)) -> tuple[bool, str]:
    """Is there a key column and a numeric column in `df` that reproduce {key: value}?"""
    keys = {norm(k): float(v) for k, v in truth.items()}
    for kc in df.columns:
        col = df[kc].map(norm)
        if not set(keys) <= set(col):
            continue
        sub = df[col.isin(keys)]
        if sub[kc].map(norm).duplicated().any():
            continue
        idx = sub[kc].map(norm)
        best = ""
        for name, s in _numeric(sub).items():
            if name == str(kc):
                continue
            vals = dict(zip(idx, s))
            for sc in scales:
                bad = [k for k, v in keys.items() if not (abs(vals[k] * sc - v) <= max(abs(v) * rel, abs_tol))]
                if not bad:
                    return True, f"column '{name}' matches by '{kc}'" + ("" if sc == 1 else f" (×{sc:g})")
                if len(bad) < len(keys) and not best:
                    best = f"closest column '{name}': off for {', '.join(bad[:4])} (e.g. {bad[0]}: {vals[bad[0]]:g} vs {keys[bad[0]]:g})"
        return False, best or f"key column '{kc}' found but no numeric column matches"
    return False, f"no column holds all of: {', '.join(truth)}"


def match_nested(df: pd.DataFrame, truth: dict, rel: float = 0.005, abs_tol: float = 0.0) -> tuple[bool, str]:
    """{outer: {inner: value}} against a long table (outer, inner, value) or a wide one (either orientation)."""
    outer = {norm(k) for k in truth}
    inner = {norm(k) for v in truth.values() for k in v}
    flat = {(norm(o), norm(i)): float(x) for o, d in truth.items() for i, x in d.items()}
    cols = {c: set(df[c].map(norm)) for c in df.columns}
    # long form
    oc = next((c for c, vals in cols.items() if outer <= vals), None)
    ic = next((c for c, vals in cols.items() if inner <= vals and c != oc), None)
    if oc is not None and ic is not None:
        key = list(zip(df[oc].map(norm), df[ic].map(norm)))
        for name, s in _numeric(df).items():
            if name in (str(oc), str(ic)):
                continue
            vals = {}
            for k, v in zip(key, s):
                vals[k] = vals.get(k, 0.0) + (0.0 if pd.isna(v) else float(v))
            bad = [k for k, v in flat.items() if k not in vals or abs(vals[k] - v) > max(abs(v) * rel, abs_tol)]
            if not bad:
                return True, f"long table: column '{name}' matches by ('{oc}', '{ic}')"
        return False, f"long table by ('{oc}', '{ic}') but no numeric column matches all {len(flat)} cells"
    # wide form: rows = outer and columns = inner, or the other way round
    for rows, across, flip in ((outer, inner, False), (inner, outer, True)):
        rc = next((c for c, vals in cols.items() if rows <= vals), None)
        named = {norm(c): c for c in df.columns}
        if rc is None or not across <= set(named):
            continue
        num = _numeric(df)
        idx = df[rc].map(norm)
        bad = []
        for (o, i), v in flat.items():
            r, c = (i, o) if flip else (o, i)
            s = num.get(str(named[c]))
            hit = s[idx == r] if s is not None else []
            if len(hit) != 1 or abs(float(hit.iloc[0]) - v) > max(abs(v) * rel, abs_tol):
                bad.append((o, i))
        if not bad:
            return True, f"wide table by '{rc}' matches"
        return False, f"wide table by '{rc}': {len(bad)} of {len(flat)} cells off, e.g. {bad[0]}"
    return False, "could not find the two dimensions in the table"


def pairs_in(df: pd.DataFrame, pattern_a: str, pattern_b: str) -> set[tuple[str, str]]:
    """All (a, b) pairs found row-wise, a and b being the first cells matching each regex (e.g. branch code, date)."""
    out = set()
    ra, rb = re.compile(pattern_a), re.compile(pattern_b)
    for row in df.astype(str).itertuples(index=False):
        a = next((ra.search(x).group(0) for x in row if ra.search(x)), None)
        b = next((rb.search(x).group(0) for x in row if rb.search(x)), None)
        if a and b:
            out.add((a.upper(), b))
    return out


def deck_facts(path: Path) -> dict:
    from pptx import Presentation
    from pptx.util import Emu
    prs = Presentation(str(path))
    charts = pictures = 0
    texts, outside, per_slide, plotted = [], 0, [], []
    w, h = prs.slide_width, prs.slide_height
    for slide in prs.slides:
        per_slide.append(len(texts))
        for sh in slide.shapes:
            if getattr(sh, "has_chart", False) and sh.has_chart:
                charts += 1
                try:                                          # the figures a native chart draws are figures of the deck too
                    plotted += [float(v) for plot in sh.chart.plots for s in plot.series for v in s.values if v is not None]
                except Exception:
                    pass
            if sh.shape_type == 13:
                pictures += 1
            if sh.has_text_frame:
                texts.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                texts += [c.text for r in sh.table.rows for c in r.cells]
            if sh.left is not None and (sh.left < -Emu(9525) or sh.top < -Emu(9525) or sh.left + sh.width > w + Emu(9525)
                                        or sh.top + sh.height > h + Emu(9525)):
                outside += 1
    starts = per_slide + [len(texts)]
    return {"slides": len(prs.slides), "charts": charts, "pictures": pictures, "text": "\n".join(texts),
            "slide_texts": ["\n".join(texts[a:b]) for a, b in zip(starts, starts[1:])], "plotted": plotted,
            "shapes_outside": outside}


def pdf_pages(path: Path) -> int:
    from pypdf import PdfReader
    return len(PdfReader(str(path)).pages)


def image_ok(path: Path, min_bytes: int = 8000, min_side: int = 300) -> tuple[bool, str]:
    from PIL import Image
    if not path.is_file():
        return False, "missing"
    if path.stat().st_size < min_bytes:
        return False, f"only {path.stat().st_size} bytes"
    with Image.open(path) as im:
        if min(im.size) < min_side:
            return False, f"tiny image {im.size}"
        colours = len(set(im.convert("RGB").resize((64, 64)).getdata()))
    return (colours > 8, f"{im.size[0]}×{im.size[1]}, {colours} colours in a 64×64 sample")


def leaked(blob: str, secrets: set[str]) -> list[str]:
    """Which stored secret values occur in `blob` (plain, JSON-escaped or URL-encoded)? Returns masked names."""
    from urllib.parse import quote
    hits = []
    for s in secrets:
        if len(s) < 4:
            continue
        forms = {s, json.dumps(s)[1:-1], quote(s, safe="")}
        if any(f in blob for f in forms):
            hits.append(s[:2] + "…" + f"({len(s)} chars)")
    return hits
