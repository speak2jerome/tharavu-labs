"""Decks from a JSON spec.

The analyst is a language model. Asked to write python-pptx by hand it produces uneven slides: text running off
the page, boxes that almost line up, charts with default styling. So it writes a JSON spec and this module does
the drawing: text sized to its box, native (editable) PowerPoint charts, pictures fitted without distortion.

What the spec does *not* fix is the look. The analyst chooses it (R-011.11): one of the themes in deck_themes.py or
a theme of its own (colours, typefaces, the style of titles, covers and cards); a layout per slide; a background
per slide; and, where no slide type fits, a free-form slide whose elements it places on a grid. `validate_spec`
explains what is wrong with a spec in words the model can act on, and the build warns about what it had to cut.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from . import deck_themes as themes

W, H = 13.333, 7.5                       # 16:9, inches
MX = 0.62                                # left / right margin
TITLE_Y, TITLE_H = 0.52, 0.95
BODY_Y, BODY_BOTTOM = 1.72, 6.72
FOOT_Y = 7.02
CW = W - 2 * MX                          # content width

THEMES = themes.THEMES
SLIDE_TYPES = ("title", "section", "bullets", "kpis", "chart", "image", "table", "two_column", "comparison", "callout", "closing",
               "agenda", "big_number", "timeline", "process", "image_grid", "chart_grid", "text", "free")
CHART_TYPES = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "stacked_column": XL_CHART_TYPE.COLUMN_STACKED,
               "bar": XL_CHART_TYPE.BAR_CLUSTERED, "stacked_bar": XL_CHART_TYPE.BAR_STACKED,
               "line": XL_CHART_TYPE.LINE_MARKERS, "area": XL_CHART_TYPE.AREA, "pie": XL_CHART_TYPE.PIE,
               "doughnut": XL_CHART_TYPE.DOUGHNUT, "scatter": XL_CHART_TYPE.XY_SCATTER}
COMMON = {"type", "title", "notes", "source", "layout", "background", "takeaway"}
CHART_KEYS = {"chart", "categories", "series", "x_title", "y_title", "number_format", "data_labels", "data"}
KEYS = {
    "title": {"subtitle"}, "section": {"subtitle"}, "bullets": {"bullets", "lead"}, "kpis": {"kpis", "bullets"},
    "chart": CHART_KEYS | {"bullets"},
    "image": {"image", "caption", "bullets"}, "table": {"columns", "rows", "formats", "data"},
    "two_column": {"left", "right"}, "comparison": {"columns"}, "callout": {"text", "attribution"}, "closing": {"bullets", "subtitle"},
    "agenda": {"items"}, "big_number": {"value", "label", "context", "delta", "trend", "good", "bullets"},
    "timeline": {"events"}, "process": {"steps"}, "image_grid": {"images"}, "chart_grid": {"charts"},
    "text": {"text", "paragraphs", "lead"}, "free": {"elements", "grid"},
}
# the forms a slide type can take; the first is what it gets when "layout" is not given ("auto": the theme decides)
LAYOUTS = {
    "title": ("auto", *themes.STYLE["cover"]), "closing": ("auto", *themes.STYLE["cover"]),
    "section": ("auto", *themes.STYLE["section"]),
    "bullets": ("list", "cards", "numbered", "split"), "kpis": ("cards", "strip", "hero"),
    "chart": ("left", "right", "full"), "image": ("left", "right", "full", "bleed"),
    "callout": ("bar", "quote", "big"), "comparison": ("cards", "columns"),
}
BACKGROUNDS = ("accent", "accent2", "panel", "dark", "light")
ELEMENT_KINDS = ("heading", "text", "bullets", "kpi", "number", "chart", "image", "table", "shape", "line")
ELEMENT_KEYS = {"kind", "at", "box", "text", "bullets", "label", "value", "delta", "trend", "good", "note", "image", "caption",
                "columns", "rows", "formats", "shape", "fill", "color", "size", "bold", "italic", "align", "valign", "border"} | CHART_KEYS
SHAPES = {"rect": MSO_SHAPE.RECTANGLE, "round": MSO_SHAPE.ROUNDED_RECTANGLE, "circle": MSO_SHAPE.OVAL, "chevron": MSO_SHAPE.CHEVRON,
          "arrow": MSO_SHAPE.RIGHT_ARROW, "triangle": MSO_SHAPE.ISOSCELES_TRIANGLE, "diamond": MSO_SHAPE.DIAMOND}
GRID = (12, 8)
GUTTER = 0.18
TOP_KEYS = {"title", "subtitle", "author", "date", "theme", "accent", "footer", "slides"}


class DeckSpecError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ====================================================================== values and files
def num(v) -> float | None:
    """A number from what a model writes: 12, "1,234.5", "12%", "₹ 4.2", "(300)"."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("−", "-")
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^0-9.eE+-]", "", s.strip("()"))
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x


def inside(workspace: Path, rel: str) -> Path:
    raw = str(rel).replace("\\", "/")
    raw = raw[len("/workspace/"):] if raw.startswith("/workspace/") else raw
    p = Path(raw)
    # a drive letter is refused on every system (on Linux "C:/x" would otherwise be a folder named "C:")
    if p.is_absolute() or p.drive or raw.startswith("/") or (len(raw) > 1 and raw[1] == ":" and raw[0].isalpha()):
        raise ValueError(f"'{rel}' must be a path inside the workspace, e.g. outputs/chart.png")
    full = (workspace / p).resolve()
    if workspace.resolve() not in full.parents:
        raise ValueError(f"'{rel}' is outside the workspace")
    return full


def load_rows(workspace: Path, rel: str, limit: int = 2000) -> tuple[list[str], list[list]]:
    path = inside(workspace, rel)
    if not path.is_file():
        raise ValueError(f"data file not found: {rel}")
    import pandas as pd
    ext = path.suffix.lower()
    if ext in (".parquet", ".pq"):
        df = pd.read_parquet(path)
    elif ext in (".csv", ".tsv", ".txt"):
        df = pd.read_csv(path, sep=None, engine="python")
    elif ext in (".xlsx", ".xlsm"):
        df = pd.read_excel(path)
    elif ext == ".json":
        df = pd.read_json(path)
    else:
        raise ValueError(f"unsupported data file type '{ext}' (use .csv, .parquet, .xlsx or .json)")
    df = df.head(limit)
    rows = [[None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in r] for r in df.itertuples(index=False, name=None)]
    return [str(c) for c in df.columns], rows


# ====================================================================== validation
def _bullets_ok(v, where: str, errs: list[str]) -> None:
    if not isinstance(v, list) or not v:
        errs.append(f'{where}: "bullets" must be a non-empty list of strings')
        return
    for i, b in enumerate(v):
        if isinstance(b, str):
            continue
        if not (isinstance(b, dict) and isinstance(b.get("text"), str)):
            errs.append(f'{where}: bullets[{i}] must be a string or {{"text": "...", "sub": ["..."]}}')
        elif "sub" in b and not (isinstance(b["sub"], list) and all(isinstance(x, str) for x in b["sub"])):
            errs.append(f'{where}: bullets[{i}].sub must be a list of strings')


def _chart_ok(s: dict, where: str, errs: list[str], workspace: Path | None) -> None:
    kind = s.get("chart", "column")
    if kind not in CHART_TYPES:
        errs.append(f'{where}: unknown "chart" \'{kind}\'; use one of: {", ".join(CHART_TYPES)}')
        return
    if "data" in s:
        d = s["data"]
        if not (isinstance(d, dict) and d.get("file") and d.get("category") and d.get("series")):
            errs.append(f'{where}: "data" needs "file", "category" (a column name) and "series" (a list of column names)')
        elif workspace is not None:
            try:
                cols, _ = load_rows(workspace, d["file"], 5)
                missing = [c for c in [d["category"], *list(d["series"])] if c not in cols]
                if missing:
                    errs.append(f"{where}: column(s) {missing} not in {d['file']}; it has: {', '.join(cols)}")
            except ValueError as e:
                errs.append(f"{where}: {e}")
        return
    series = s.get("series")
    if not isinstance(series, list) or not series:
        errs.append(f'{where}: a chart needs "series": [{{"name": "...", "values": [...]}}] (or "data" from a file)')
        return
    if kind == "scatter":
        for i, se in enumerate(series):
            if not (isinstance(se, dict) and isinstance(se.get("points"), list) and se["points"]
                    and all(isinstance(p, (list, tuple)) and len(p) == 2 for p in se["points"])):
                errs.append(f'{where}: scatter series[{i}] needs "points": [[x, y], ...]')
        return
    cats = s.get("categories")
    if not isinstance(cats, list) or not cats:
        errs.append(f'{where}: a {kind} chart needs "categories": ["...", ...]')
        return
    for i, se in enumerate(series):
        if not isinstance(se, dict) or not isinstance(se.get("values"), list):
            errs.append(f'{where}: series[{i}] must be {{"name": "...", "values": [...]}}')
            continue
        if len(se["values"]) != len(cats):
            errs.append(f'{where}: "categories" has {len(cats)} items but series "{se.get("name", i)}" has {len(se["values"])} values')
        bad = [v for v in se["values"] if v is not None and num(v) is None]
        if bad:
            errs.append(f'{where}: series "{se.get("name", i)}" has values that are not numbers: {bad[:3]}')
    if kind in ("pie", "doughnut") and len(series) != 1:
        errs.append(f"{where}: a {kind} chart takes exactly one series")


def _block_ok(b, where: str, errs: list[str], workspace: Path | None) -> None:
    if not isinstance(b, dict) or not ({"bullets", "image", "text"} & set(b)):
        errs.append(f'{where} must be an object with "bullets", "image" or "text" (optional "heading")')
        return
    extra = set(b) - {"bullets", "image", "text", "heading", "caption"}
    if extra:
        errs.append(f"{where}: unknown key(s) {sorted(extra)}; allowed: heading, bullets, image, text, caption")
    if "bullets" in b:
        _bullets_ok(b["bullets"], where, errs)
    if "image" in b:
        _image_ok(b["image"], where, errs, workspace)


def _image_ok(rel, where: str, errs: list[str], workspace: Path | None) -> None:
    if not isinstance(rel, str) or not rel.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp")):
        errs.append(f'{where}: "image" must be a PNG or JPG path in the workspace, e.g. outputs/chart.png')
    elif workspace is not None:
        try:
            if not inside(workspace, rel).is_file():
                errs.append(f"{where}: image not found: {rel} (save the chart first, then build the deck)")
        except ValueError as e:
            errs.append(f"{where}: {e}")


def _str(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _items_ok(v, where: str, errs: list[str], name: str, lo: int, hi: int, need: tuple, allowed: set, plain: bool = False) -> bool:
    """A list of `lo`..`hi` objects, each with the keys in `need` (or, with `plain`, a string)."""
    if not isinstance(v, list) or not lo <= len(v) <= hi:
        shape = "{" + ", ".join(f'"{k}": "…"' for k in need) + "}"
        errs.append(f'{where}: "{name}" must be a list of {lo} to {hi} items, each {shape}' + (" or a string" if plain else ""))
        return False
    ok_ = True
    for j, it in enumerate(v):
        if plain and _str(it):
            continue
        if not isinstance(it, dict) or any(it.get(k) in (None, "") for k in need):
            errs.append(f'{where}: {name}[{j}] needs ' + " and ".join(f'"{k}"' for k in need))
            ok_ = False
        elif set(it) - allowed:
            errs.append(f"{where}: {name}[{j}] has unknown key(s) {sorted(set(it) - allowed)}; allowed: {', '.join(sorted(allowed))}")
            ok_ = False
    return ok_


def _color_ok(v) -> bool:
    return isinstance(v, str) and (v in themes.COLOR_KEYS or v == "none" or bool(themes.HEX.fullmatch(v)))


def _free_ok(s: dict, where: str, errs: list[str], workspace: Path | None) -> None:
    grid = s.get("grid", list(GRID))
    if not (isinstance(grid, list) and len(grid) == 2 and all(isinstance(g, int) and 2 <= g <= 24 for g in grid)):
        errs.append(f'{where}: "grid" is [columns, rows], each 2 to 24 (default [12, 8])')
        grid = list(GRID)
    els = s.get("elements")
    if not isinstance(els, list) or not 1 <= len(els) <= 30:
        errs.append(f'{where}: "elements" must be a list of 1 to 30 elements, each {{"kind": "…", "at": [column, row, columns wide, rows high], …}}')
        return
    for j, e in enumerate(els):
        w = f"{where}: elements[{j}]"
        if not isinstance(e, dict) or e.get("kind") not in ELEMENT_KINDS:
            errs.append(f'{w} needs "kind": one of {", ".join(ELEMENT_KINDS)}')
            continue
        w = f"{where}: elements[{j}] ({e['kind']})"
        extra = set(e) - ELEMENT_KEYS
        if extra:
            errs.append(f"{w}: unknown key(s) {sorted(extra)}")
        if ("at" in e) == ("box" in e):
            errs.append(f'{w}: give its place as "at": [column, row, columns wide, rows high] on the {grid[0]}×{grid[1]} grid '
                        f'(or "box": [x, y, width, height] in inches on the {W:.2f}×{H:.1f} slide), one of the two')
        elif "at" in e:
            a = e["at"]
            if not (isinstance(a, list) and len(a) == 4 and all(isinstance(x, int) and x >= 1 for x in a)):
                errs.append(f'{w}: "at" is four whole numbers from 1: [column, row, columns wide, rows high]')
            elif a[0] + a[2] - 1 > grid[0] or a[1] + a[3] - 1 > grid[1]:
                errs.append(f'{w}: "at" {a} runs off the {grid[0]}×{grid[1]} grid (column + width - 1 must be at most {grid[0]}, '
                            f'row + height - 1 at most {grid[1]})')
        else:
            b = e["box"]
            if not (isinstance(b, list) and len(b) == 4 and all(isinstance(x, (int, float)) for x in b)) or b[2] <= 0 or b[3] <= 0:
                errs.append(f'{w}: "box" is [x, y, width, height] in inches')
            elif b[0] < 0 or b[1] < 0 or b[0] + b[2] > W + 0.01 or b[1] + b[3] > H + 0.01:
                errs.append(f'{w}: "box" {b} hangs off the slide, which is {W:.2f} wide and {H:.1f} high')
        k = e["kind"]
        if k in ("heading", "text") and not _str(e.get("text")):
            errs.append(f'{w}: "text" is required')
        if k == "bullets":
            _bullets_ok(e.get("bullets"), w, errs)
        if k in ("kpi", "number") and e.get("value") in (None, ""):
            errs.append(f'{w}: "value" is required' + (' (and "label")' if k == "kpi" else ""))
        if k == "chart":
            _chart_ok(e, w, errs, workspace)
        if k == "image":
            _image_ok(e.get("image"), w, errs, workspace)
        if k == "table":
            cols, rows = e.get("columns"), e.get("rows")
            if not isinstance(cols, list) or not cols or not isinstance(rows, list) or any(not isinstance(r, list) or len(r) != len(cols) for r in rows):
                errs.append(f'{w}: a table needs "columns": […] and "rows": [[…], …] with as many cells as columns')
        if k == "shape" and e.get("shape", "rect") not in SHAPES:
            errs.append(f'{w}: "shape" must be one of: {", ".join(SHAPES)}')
        for key in ("fill", "color", "border"):
            if key in e and not _color_ok(e[key]):
                errs.append(f'{w}: "{key}" is a theme colour ({", ".join(themes.COLOR_KEYS)}), "none", or a hex colour such as "#0B5C85"')
        if "align" in e and e["align"] not in ("left", "center", "right"):
            errs.append(f'{w}: "align" is left, center or right')
        if "valign" in e and e["valign"] not in ("top", "middle", "bottom"):
            errs.append(f'{w}: "valign" is top, middle or bottom')
        if "size" in e and not (isinstance(e["size"], (int, float)) and 8 <= e["size"] <= 200):
            errs.append(f'{w}: "size" is a font size in points, 8 to 200')


def validate_spec(spec, workspace: Path | None = None) -> list[str]:
    """Every problem with a deck spec, as a message that says where it is and how to fix it."""
    errs: list[str] = []
    if not isinstance(spec, dict):
        return ['the spec must be a JSON object: {"title": "...", "slides": [...]}']
    extra = set(spec) - TOP_KEYS
    if extra:
        errs.append(f"unknown top-level key(s) {sorted(extra)}; allowed: {', '.join(sorted(TOP_KEYS))}")
    if not isinstance(spec.get("title"), str) or not spec.get("title", "").strip():
        errs.append('"title" (the deck title) is required')
    errs += themes.problems(spec.get("theme"))
    if "accent" in spec and not re.fullmatch(r"#?[0-9A-Fa-f]{6}", str(spec["accent"])):
        errs.append('"accent" must be a hex colour such as "#B9571F"')
    slides = spec.get("slides")
    if not isinstance(slides, list) or not slides:
        return errs + ['"slides" must be a non-empty list']
    if len(slides) > 60:
        errs.append(f"{len(slides)} slides is too many for one deck (limit 60); a readout is usually 6 to 12")
    for i, s in enumerate(slides):
        where = f"slides[{i}]"
        if not isinstance(s, dict):
            errs.append(f"{where} must be an object")
            continue
        t = s.get("type")
        if t not in SLIDE_TYPES:
            errs.append(f'{where}: unknown "type" \'{t}\'; use one of: {", ".join(SLIDE_TYPES)}')
            continue
        where = f"slides[{i}] ({t})"
        extra = set(s) - COMMON - KEYS[t]
        if extra:
            errs.append(f"{where}: unknown key(s) {sorted(extra)}; allowed: {', '.join(sorted(COMMON | KEYS[t]))}")
        if t not in ("callout", "free", "big_number") and (not isinstance(s.get("title"), str) or not s["title"].strip()):
            errs.append(f'{where}: "title" is required' + (" (state the slide's message)" if t in ("chart", "image", "table", "kpis") else ""))
        if "layout" in s:
            if t not in LAYOUTS:
                errs.append(f'{where}: a {t} slide has one form, so no "layout" (layouts exist for: {", ".join(LAYOUTS)})')
            elif s["layout"] not in LAYOUTS[t]:
                errs.append(f'{where}: "layout" must be one of: {", ".join(LAYOUTS[t])}')
        if "background" in s and not (s["background"] in BACKGROUNDS or themes.HEX.fullmatch(str(s["background"]))):
            errs.append(f'{where}: "background" is one of {", ".join(BACKGROUNDS)}, or a hex colour such as "#0F2A43"')
        if "takeaway" in s and not _str(s["takeaway"]):
            errs.append(f'{where}: "takeaway" is one sentence shown under the title')
        if t in ("bullets", "closing") and (t == "bullets" or "bullets" in s):
            _bullets_ok(s.get("bullets"), where, errs)
        if "bullets" in s and t in ("chart", "image", "kpis", "big_number"):
            _bullets_ok(s["bullets"], where, errs)
        if t == "kpis":
            k = s.get("kpis")
            if not isinstance(k, list) or not 2 <= len(k) <= 5:
                errs.append(f'{where}: "kpis" must be a list of 2 to 5 items, each {{"label": "...", "value": "..."}}')
            else:
                for j, item in enumerate(k):
                    if not isinstance(item, dict) or "label" not in item or "value" not in item:
                        errs.append(f'{where}: kpis[{j}] needs "label" and "value" (optional "delta", "trend": up|down|flat, "good": true|false, "note")')
                    elif set(item) - {"label", "value", "delta", "trend", "good", "note"}:
                        errs.append(f"{where}: kpis[{j}] has unknown key(s) {sorted(set(item) - {'label', 'value', 'delta', 'trend', 'good', 'note'})}")
        if t == "chart":
            _chart_ok(s, where, errs, workspace)
        if t == "image":
            _image_ok(s.get("image"), where, errs, workspace)
        if t == "table":
            if "data" in s:
                d = s["data"]
                if not (isinstance(d, dict) and d.get("file")):
                    errs.append(f'{where}: "data" needs "file" (optional "columns": [...], "limit": n)')
                elif workspace is not None:
                    try:
                        cols, _ = load_rows(workspace, d["file"], 5)
                        missing = [c for c in d.get("columns") or [] if c not in cols]
                        if missing:
                            errs.append(f"{where}: column(s) {missing} not in {d['file']}; it has: {', '.join(cols)}")
                    except ValueError as e:
                        errs.append(f"{where}: {e}")
            else:
                cols, rows = s.get("columns"), s.get("rows")
                if not isinstance(cols, list) or not cols or not isinstance(rows, list):
                    errs.append(f'{where}: a table needs "columns": [...] and "rows": [[...], ...] (or "data": {{"file": "..."}})')
                else:
                    bad = [j for j, r in enumerate(rows) if not isinstance(r, list) or len(r) != len(cols)]
                    if bad:
                        errs.append(f"{where}: row(s) {bad[:5]} do not have {len(cols)} cells like the header")
                    if len(cols) > 8:
                        errs.append(f"{where}: {len(cols)} columns will not be readable on a slide (limit 8)")
        if t == "two_column":
            for side in ("left", "right"):
                _block_ok(s.get(side), f'{where}: "{side}"', errs, workspace)
        if t == "comparison":
            c = s.get("columns")
            if not isinstance(c, list) or not 2 <= len(c) <= 3:
                errs.append(f'{where}: "columns" must be 2 or 3 items, each {{"heading": "...", "bullets": [...]}}')
            else:
                for j, col in enumerate(c):
                    if not isinstance(col, dict) or not isinstance(col.get("heading"), str):
                        errs.append(f'{where}: columns[{j}] needs a "heading"')
                    else:
                        _bullets_ok(col.get("bullets"), f"{where}: columns[{j}]", errs)
        if t == "callout" and (not isinstance(s.get("text"), str) or not s["text"].strip()):
            errs.append(f'{where}: "text" (the one message) is required')
        if t == "agenda":
            _items_ok(s.get("items"), where, errs, "items", 2, 9, ("title",), {"title", "text"}, plain=True)
        if t == "big_number" and s.get("value") in (None, ""):
            errs.append(f'{where}: "value" (the number, as you want it shown: "24%", "₹1.8M") is required; add "label" and "context"')
        if t == "timeline":
            _items_ok(s.get("events"), where, errs, "events", 2, 7, ("when", "title"), {"when", "title", "text"})
        if t == "process":
            _items_ok(s.get("steps"), where, errs, "steps", 2, 6, ("title",), {"title", "text"})
        if t == "image_grid" and _items_ok(s.get("images"), where, errs, "images", 2, 4, ("image",), {"image", "caption"}):
            for j, im in enumerate(s["images"]):
                _image_ok(im.get("image"), f"{where}: images[{j}]", errs, workspace)
        if t == "chart_grid":
            c = s.get("charts")
            if not isinstance(c, list) or not 2 <= len(c) <= 4:
                errs.append(f'{where}: "charts" must be 2 to 4 charts, each like a chart slide without bullets: {{"title", "chart", "categories", "series"}}')
            else:
                for j, ch in enumerate(c):
                    if not isinstance(ch, dict):
                        errs.append(f"{where}: charts[{j}] must be an object")
                        continue
                    if set(ch) - CHART_KEYS - {"title"}:
                        errs.append(f"{where}: charts[{j}] has unknown key(s) {sorted(set(ch) - CHART_KEYS - {'title'})}")
                    _chart_ok(ch, f"{where}: charts[{j}]", errs, workspace)
        if t == "text":
            p = s.get("paragraphs")
            if not _str(s.get("text")) and not (isinstance(p, list) and p and all(_str(x) for x in p)):
                errs.append(f'{where}: give "text" (paragraphs separated by a blank line) or "paragraphs": ["…", "…"]')
        if t == "free":
            _free_ok(s, where, errs, workspace)
    return errs


# ====================================================================== drawing primitives
def pretty(name: str) -> str:
    """A column name as a label: fee_income -> Fee income. Names that already look like labels are left alone."""
    s = str(name)
    if "_" not in s and not s.islower():
        return s
    s = s.replace("_", " ").strip()
    return s[:1].upper() + s[1:]


def rgb(hexstr: str) -> RGBColor:
    return RGBColor.from_string(hexstr.lstrip("#").upper())


# how wide a typeface runs against Segoe UI (the estimate below was measured for it)
FONT_WIDTH = {"Segoe UI": 1.0, "Segoe UI Semibold": 1.0, "Calibri": 0.93, "Arial": 1.0, "Georgia": 1.13, "Cambria": 1.02,
              "Century Gothic": 1.12, "Trebuchet MS": 1.04, "Verdana": 1.17, "Tahoma": 1.02, "Garamond": 0.92,
              "Times New Roman": 0.95, "Consolas": 1.1, "Courier New": 1.2}


def fit_size(text: str, width_in: float, max_lines: int, sizes: tuple, em: float = 0.52) -> tuple[int, str, bool]:
    """Largest font size from `sizes` at which `text` fits `max_lines` in a box `width_in` wide; when even the
    smallest does not fit, the text is cut. Returns (size, text, was_cut). `em`: average glyph width as a share of
    the font size (about half for running text; figures and capitals run wider)."""
    text = " ".join(str(text).split())
    for size in sizes:
        per_line = max(8 if em <= 0.52 else 3, int(width_in * 72 / (size * em)))
        if len(text) <= per_line * max_lines:
            return size, text, False
    size = sizes[-1]
    room = max(8 if em <= 0.52 else 3, int(width_in * 72 / (size * em))) * max_lines
    return size, text[: max(1, room - 1)].rstrip() + "…", True


class Deck:
    def __init__(self, spec: dict, workspace: Path):
        self.spec, self.ws = spec, workspace
        self.theme = themes.resolve(spec.get("theme"), spec.get("accent"))
        self.base = dict(self.theme["colors"])
        self.t = dict(self.base)
        self.st, self.fonts = self.theme["style"], self.theme["fonts"]
        self.font = self.fonts["body"]
        self.palette = list(self.theme["series"])
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self.blank = self.prs.slide_layouts[6]
        self.warnings: list[str] = []
        self.n = 0
        self.sections = 0

    # -- basics
    def face(self, bold: bool = False) -> tuple[str, bool]:
        """(typeface, bold flag) for display text (`bold`) or running text. A theme may name a semibold face of its
        own for display text; otherwise the heading face is set in bold."""
        if not bold:
            return self.font, False
        if self.fonts.get("heading_bold"):
            return self.fonts["heading_bold"], False
        return self.fonts["heading"], True

    def fit(self, text, width_in: float, max_lines: int, sizes: tuple, num: bool = False) -> tuple[int, str, bool]:
        """fit_size for this deck's typeface. `num`: a figure set large (digits, currency signs and % run wide)."""
        return fit_size(text, width_in, max_lines, sizes, em=(0.62 if num else 0.52) * FONT_WIDTH.get(self.fonts["heading"], 1.05))

    def nlines(self, text, width_in: float, size: float) -> int:
        """How many lines a text takes at a size, by the same estimate."""
        per = max(3, int(width_in * 72 / (size * 0.52 * FONT_WIDTH.get(self.fonts["heading"], 1.05))))
        return max(1, -(-len(" ".join(str(text).split())) // per))

    def col(self, v, default: str = "fg") -> str | None:
        """A colour given as a theme name ("accent", "muted", …), a hex value, or "none"."""
        if v is None:
            return self.t[default]
        if v == "none":
            return None
        if v in self.t:
            return self.t[v]
        return themes.clean_hex(v) if themes.HEX.fullmatch(str(v)) else self.t[default]

    def slide(self, bg: str | None = None):
        s = self.prs.slides.add_slide(self.blank)
        fill = s.background.fill
        fill.solid()
        fill.fore_color.rgb = rgb(bg or self.t["bg"])
        self.n += 1
        return s

    def rect(self, s, x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE, line=None, weight: float = 0.75, radius: float | None = None):
        r = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        if color is None:
            r.fill.background()
        else:
            r.fill.solid()
            r.fill.fore_color.rgb = rgb(color)
        if line:
            r.line.color.rgb = rgb(line)
            r.line.width = Pt(weight)
        else:
            r.line.fill.background()
        r.shadow.inherit = False
        if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            r.adjustments[0] = 0.06 if radius is None else max(0.0, min(0.5, radius))
        return r

    def panel(self, s, x, y, w, h, fill: str = "panel"):
        """A card in the theme's style: soft (rounded, filled), flat (square, filled) or outline."""
        radius = float(self.st.get("radius") or 0)
        shape = MSO_SHAPE.ROUNDED_RECTANGLE if radius > 0 else MSO_SHAPE.RECTANGLE
        if self.st["cards"] == "outline":
            return self.rect(s, x, y, w, h, None, shape, line=self.t["line"], weight=1.25, radius=radius)
        return self.rect(s, x, y, w, h, self.t[fill], shape, radius=radius)

    def line(self, s, x1, y1, x2, y2, color, weight: float = 1.0):
        ln = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
        ln.line.color.rgb = rgb(color)
        ln.line.width = Pt(weight)
        return ln

    def text(self, s, x, y, w, h, text, size=14, color=None, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
             font=None, italic=False, spacing=1.08):
        box = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = box.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
        tf.vertical_anchor = anchor
        parts = str(text).split("\n\n") if "\n\n" in str(text) else [str(text)]
        name, is_bold = self.face(bold)
        for i, part in enumerate(parts):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = align
            p.line_spacing = spacing
            if len(parts) > 1:
                p.space_after = Pt(size * 0.55)
            r = p.add_run()
            r.text = part
            f = r.font
            f.size, f.italic = Pt(size), italic
            f.name, f.bold = font or name, is_bold and not font
            f.color.rgb = rgb(color or self.t["fg"])
        return box

    def bullets(self, s, x, y, w, h, items, size=18, color=None):
        """Bullets with one level of sub-bullets, sized so the list fits the box."""
        flat: list[tuple[int, str]] = []
        for b in items:
            if isinstance(b, str):
                flat.append((0, b))
            else:
                flat.append((0, b.get("text", "")))
                flat += [(1, x_) for x_ in b.get("sub") or []]
        if len(flat) > 9:
            self.warnings.append(f"slide {self.n}: {len(flat)} bullet lines is a lot for one slide; the last ones were dropped")
            flat = flat[:9]
        chars = max(10, int(w * 72 / (size * 0.52)))
        lines = sum(max(1, -(-len(t) // (chars - 2 * lv))) for lv, t in flat)
        while size > 12 and lines * size * 1.45 / 72 + len(flat) * 0.10 > h:
            size -= 1
            chars = max(10, int(w * 72 / (size * 0.52)))
            lines = sum(max(1, -(-len(t) // (chars - 2 * lv))) for lv, t in flat)
        box = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = box.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
        for i, (lv, t) in enumerate(flat):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.line_spacing = 1.12
            p.space_after = Pt(size * (0.5 if lv == 0 else 0.25))
            # hanging indent: wrapped lines start under the text, not under the bullet mark
            hang = Pt(size * 1.0) if lv == 0 else Pt((size - 2) * 1.0)
            left = hang if lv == 0 else Pt(size * 1.0) + hang
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", str(int(left)))
            pPr.set("indent", str(-int(hang)))
            mark = p.add_run()
            mark.text = ("•\t" if lv == 0 else "–\t")
            mark.font.size, mark.font.name = Pt(size if lv == 0 else size - 2), self.font
            mark.font.color.rgb = rgb(self.t["accent"] if lv == 0 else self.t["faint"])
            r = p.add_run()
            r.text = " ".join(str(t).split())
            r.font.size, r.font.name = Pt(size if lv == 0 else size - 2), self.font
            r.font.color.rgb = rgb((color or self.t["fg"]) if lv == 0 else self.t["muted"])
            tabs = pPr.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tabLst", {})
            tab = tabs.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tab", {"pos": str(int(left)), "algn": "l"})
            tabs.append(tab)
            pPr.append(tabs)
        return box

    def header(self, s, title: str, source: str | None = None, takeaway: str | None = None) -> float:
        """The title in the theme's style, the footer, the slide number, an optional source line and takeaway.
        Returns where the body starts."""
        style = self.st["header"]
        centre = self.st["align"] == "center"
        align = PP_ALIGN.CENTER if centre else PP_ALIGN.LEFT
        color, ty, th, anchor = self.t["fg"], TITLE_Y, TITLE_H, MSO_ANCHOR.TOP
        if style == "band":
            self.rect(s, 0, 0, W, 1.42, self.t["accent"])
            color, ty, th, anchor = self.t["on_accent"], 0.2, 1.02, MSO_ANCHOR.MIDDLE
        elif style == "bar":
            self.rect(s, (W - 0.62) / 2 if centre else MX, TITLE_Y - 0.16, 0.62, 0.065, self.t["accent"])
        elif style == "side":
            self.rect(s, 0, 0, 0.2, H, self.t["accent"])
        size, text, cut = self.fit(title, CW, 2, (28, 26, 24, 22, 20))
        if cut:
            self.warnings.append(f"slide {self.n}: the title was too long and was shortened; aim for under 90 characters")
        self.text(s, MX, ty, CW, th, text, size=size, bold=True, color=color, align=align, anchor=anchor, spacing=1.0)
        if style == "underline":
            self.line(s, MX, TITLE_Y + TITLE_H + 0.05, W - MX, TITLE_Y + TITLE_H + 0.05, self.t["accent"], 1.5)
        self.footer(s, source)
        if takeaway:
            self.text(s, MX, BODY_Y, CW, 0.42, self.fit(takeaway, CW, 1, (17, 16, 15, 14))[1], size=17, bold=True,
                      color=self.t["accent"], align=align)
            return BODY_Y + 0.58
        return BODY_Y

    def footer(self, s, source: str | None = None, color: str | None = None):
        c = color or self.t["faint"]
        foot = self.spec.get("footer") or self.spec.get("title", "")
        self.text(s, MX, FOOT_Y, CW - 1.2, 0.26, self.fit(foot, CW - 1.2, 1, (10,))[1], size=10, color=c)
        self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=c, align=PP_ALIGN.RIGHT)
        if source:
            self.text(s, MX, FOOT_Y - 0.3, CW, 0.24, "Source: " + self.fit(source, CW, 1, (9,))[1], size=9, color=c, italic=True)

    def notes(self, s, spec: dict):
        if spec.get("notes"):
            s.notes_slide.notes_text_frame.text = str(spec["notes"])

    def picture(self, s, rel: str, x, y, w, h):
        """A picture fitted inside the box without distortion, centred."""
        path = inside(self.ws, rel)
        with Image.open(path) as im:
            iw, ih = im.size
        scale = min(w / iw, h / ih)
        pw, ph = iw * scale, ih * scale
        return s.shapes.add_picture(str(path), Inches(x + (w - pw) / 2), Inches(y + (h - ph) / 2), Inches(pw), Inches(ph))

    def body_height(self, spec: dict) -> float:
        return BODY_BOTTOM - BODY_Y - (0.3 if spec.get("source") else 0.0)

    def avail(self, spec: dict, y0: float) -> float:
        """Height left for the body below `y0`."""
        return BODY_BOTTOM - y0 - (0.3 if spec.get("source") else 0.0)

    def layout(self, d: dict, auto: str | None = None) -> str:
        v = d.get("layout") or LAYOUTS[d["type"]][0]
        return auto if v == "auto" and auto else v

    # -- covers, dividers, closing
    def s_title(self, d: dict):
        s = self.slide()
        style = self.layout(d, self.st["cover"])
        sub = d.get("subtitle") or self.spec.get("subtitle")
        meta = "  ·  ".join(str(x) for x in (self.spec.get("author"), self.spec.get("date")) if x)
        t = self.t
        if style == "band":
            bh = 2.75
            self.rect(s, 0, H - bh, W, bh, t["accent"])
            size, text, _ = self.fit(d["title"], W - 2.0, 3, (44, 40, 36, 32, 28))
            self.text(s, 1.0, 0.9, W - 2.0, H - bh - 1.25, text, size=size, bold=True, anchor=MSO_ANCHOR.BOTTOM, spacing=0.98)
            if sub:
                self.text(s, 1.0, H - bh + 0.45, W - 2.0, 1.1, self.fit(sub, W - 2.0, 2, (20, 18, 16))[1], size=20, color=t["on_accent"])
            if meta:
                self.text(s, 1.0, H - 0.8, W - 2.0, 0.3, meta, size=12, color=t["on_accent"])
        elif style == "split":
            pw = W * 0.44
            self.rect(s, 0, 0, pw, H, t["accent"])
            self.rect(s, pw, H - 1.15, 0.42, 1.15, t["accent2"])
            size, text, _ = self.fit(d["title"], pw - 1.5, 5, (40, 36, 32, 28, 24))
            self.text(s, 0.8, 1.0, pw - 1.5, H - 2.0, text, size=size, bold=True, color=t["on_accent"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.0)
            if sub:
                self.text(s, pw + 1.0, 2.2, W - pw - 1.7, 2.6, self.fit(sub, W - pw - 1.7, 4, (24, 22, 20, 18))[1], size=24,
                          color=t["fg"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.15)
            if meta:
                self.text(s, pw + 1.0, 6.35, W - pw - 1.7, 0.3, meta, size=12, color=t["faint"])
        elif style == "center":
            self.line(s, W / 2 - 0.7, 1.95, W / 2 + 0.7, 1.95, t["accent"], 2.5)
            size, text, _ = self.fit(d["title"], W - 3.0, 3, (44, 40, 36, 32, 28))
            self.text(s, 1.5, 2.2, W - 3.0, 2.2, text, size=size, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, spacing=1.0)
            if sub:
                self.text(s, 2.0, 4.6, W - 4.0, 0.9, self.fit(sub, W - 4.0, 2, (20, 18, 16))[1], size=20, color=t["muted"], align=PP_ALIGN.CENTER)
            if meta:
                self.text(s, 2.0, 6.45, W - 4.0, 0.3, meta, size=12, color=t["faint"], align=PP_ALIGN.CENTER)
        elif style == "frame":
            self.rect(s, 0.45, 0.45, W - 0.9, H - 0.9, None, line=t["fg"], weight=1.25)
            self.rect(s, W - 0.45 - 1.0, 0.45, 1.0, 1.0, t["accent2"])
            size, text, _ = self.fit(d["title"], W - 3.4, 3, (44, 40, 36, 32, 28))
            self.text(s, 1.15, 2.1, W - 3.4, 2.5, text, size=size, bold=True, anchor=MSO_ANCHOR.BOTTOM, spacing=0.98)
            if sub:
                self.text(s, 1.15, 4.8, W - 3.4, 0.9, self.fit(sub, W - 3.4, 2, (20, 18, 16))[1], size=20, color=t["muted"])
            if meta:
                self.text(s, 1.15, 6.3, W - 3.4, 0.3, meta, size=12, color=t["faint"])
        else:                                                    # stripe
            self.rect(s, 0, 0, 0.42, H, t["accent"])
            size, text, _ = self.fit(d["title"], W - 2.2, 3, (44, 40, 36, 32, 28))
            self.text(s, 1.1, 2.15, W - 2.2, 2.3, text, size=size, bold=True, anchor=MSO_ANCHOR.BOTTOM, spacing=0.98)
            if sub:
                self.text(s, 1.1, 4.62, W - 2.2, 1.0, self.fit(sub, W - 2.2, 2, (20, 18, 16))[1], size=20, color=t["muted"])
            if meta:
                self.text(s, 1.1, 6.55, W - 2.2, 0.3, meta, size=12, color=t["faint"])
        return s

    def s_section(self, d: dict):
        self.sections += 1
        style = self.layout(d, self.st["section"])
        t = self.t
        number = f"{self.sections:02d}"
        if style == "left":
            s = self.slide()
            pw = W * 0.34
            self.rect(s, 0, 0, pw, H, t["accent"])
            self.text(s, 0.8, 2.3, pw - 1.4, 2.6, number, size=96, bold=True, color=t["on_accent"], anchor=MSO_ANCHOR.MIDDLE)
            size, text, _ = self.fit(d["title"], W - pw - 1.8, 3, (40, 36, 32, 28))
            self.text(s, pw + 0.9, 2.0, W - pw - 1.8, 2.2, text, size=size, bold=True, anchor=MSO_ANCHOR.BOTTOM, spacing=1.0)
            if d.get("subtitle"):
                self.text(s, pw + 0.9, 4.4, W - pw - 1.8, 1.0, self.fit(d["subtitle"], W - pw - 1.8, 2, (18,))[1], size=18, color=t["muted"])
            self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=t["faint"], align=PP_ALIGN.RIGHT)
        elif style == "number":
            s = self.slide()
            self.text(s, 1.1, 1.0, 5.0, 2.3, number, size=130, bold=True, color=t["line"], anchor=MSO_ANCHOR.TOP)
            self.line(s, 1.2, 3.75, 2.6, 3.75, t["accent"], 2.5)
            size, text, _ = self.fit(d["title"], W - 2.4, 2, (40, 36, 32, 28))
            self.text(s, 1.2, 3.95, W - 2.4, 1.5, text, size=size, bold=True, spacing=1.0)
            if d.get("subtitle"):
                self.text(s, 1.2, 5.55, W - 2.4, 0.8, self.fit(d["subtitle"], W - 2.4, 2, (18,))[1], size=18, color=t["muted"])
            self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=t["faint"], align=PP_ALIGN.RIGHT)
        else:                                                    # fill
            s = self.slide(t["accent"])
            size, text, _ = self.fit(d["title"], W - 2.4, 2, (40, 36, 32, 28))
            self.text(s, 1.2, 2.6, W - 2.4, 1.7, text, size=size, bold=True, color=t["on_accent"], anchor=MSO_ANCHOR.BOTTOM, spacing=1.0)
            if d.get("subtitle"):
                self.text(s, 1.2, 4.45, W - 2.4, 0.9, self.fit(d["subtitle"], W - 2.4, 2, (18,))[1], size=18, color=t["on_accent"])
            self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=t["on_accent"], align=PP_ALIGN.RIGHT)
        return s

    def s_closing(self, d: dict):
        s = self.slide()
        style = self.layout(d, self.st["cover"])
        t = self.t
        if style == "split":
            pw = W * 0.38
            self.rect(s, 0, 0, pw, H, t["accent"])
            size, text, _ = self.fit(d["title"], pw - 1.4, 4, (34, 30, 26, 22))
            self.text(s, 0.8, 1.0, pw - 1.4, 3.4, text, size=size, bold=True, color=t["on_accent"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.0)
            if d.get("subtitle"):
                self.text(s, 0.8, 4.7, pw - 1.4, 1.6, self.fit(d["subtitle"], pw - 1.4, 4, (17, 16, 15))[1], size=17, color=t["on_accent"])
            if d.get("bullets"):
                self.bullets(s, pw + 0.8, 1.25, W - pw - 0.8 - MX, 5.2, d["bullets"], size=20)
            self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=t["faint"], align=PP_ALIGN.RIGHT)
            return s
        x = 1.1
        if style == "band":
            self.rect(s, 0, 0, W, 0.5, t["accent"])
        elif style == "frame":
            self.rect(s, 0.45, 0.45, W - 0.9, H - 1.15, None, line=t["fg"], weight=1.25)
        elif style == "center":
            self.line(s, x, 0.72, x + 1.4, 0.72, t["accent"], 2.5)
        else:
            self.rect(s, 0, 0, 0.42, H, t["accent"])
        self.text(s, x, 0.9, W - 2.2, 1.1, self.fit(d["title"], W - 2.2, 2, (34, 30, 26))[1], size=34, bold=True)
        y = 2.15
        if d.get("subtitle"):
            self.text(s, x, y, W - 2.2, 0.6, self.fit(d["subtitle"], W - 2.2, 2, (18,))[1], size=18, color=t["muted"])
            y += 0.8
        if d.get("bullets"):
            self.bullets(s, x, y, W - 2.6, 6.3 - y, d["bullets"], size=20)
        self.footer(s)
        return s

    # -- lists
    def _flat(self, items, limit: int) -> list[tuple[str, list[str]]]:
        out = [(b, []) if isinstance(b, str) else (b.get("text", ""), list(b.get("sub") or [])) for b in items]
        if len(out) > limit:
            self.warnings.append(f"slide {self.n}: {len(out)} items is too many for this layout; only the first {limit} are shown")
        return out[:limit]

    def s_bullets(self, d: dict):
        layout = self.layout(d)
        if layout == "split":
            s = self.slide()
            pw = W * 0.34
            self.rect(s, 0, 0, pw, H, self.t["accent"])
            size, text, cut = self.fit(d["title"], pw - 1.3, 5, (30, 28, 26, 24, 22, 20))
            if cut:
                self.warnings.append(f"slide {self.n}: the title was too long and was shortened; aim for under 90 characters")
            self.text(s, 0.7, 0.95, pw - 1.3, 3.0, text, size=size, bold=True, color=self.t["on_accent"], spacing=1.0)
            if d.get("lead"):
                self.text(s, 0.7, 4.2, pw - 1.3, 2.3, self.fit(d["lead"], pw - 1.3, 7, (15, 14, 13))[1], size=15, color=self.t["on_accent"], spacing=1.2)
            self.bullets(s, pw + 0.7, 1.0, W - pw - 0.7 - MX, 5.5 - (0.3 if d.get("source") else 0), d["bullets"], size=20)
            self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=self.t["faint"], align=PP_ALIGN.RIGHT)
            if d.get("source"):
                self.text(s, pw + 0.7, FOOT_Y - 0.3, W - pw - 0.7 - MX, 0.24, "Source: " + self.fit(d["source"], W - pw - 2, 1, (9,))[1], size=9,
                          color=self.t["faint"], italic=True)
            return s
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        if d.get("lead") and layout != "split":
            self.text(s, MX, y0, CW * 0.9, 0.8, self.fit(d["lead"], CW * 0.9, 2, (18, 17, 16))[1], size=18, color=self.t["muted"], spacing=1.15)
            y0, h = y0 + 0.95, h - 0.95
        if layout == "cards":
            items = self._flat(d["bullets"], 6)
            n = len(items)
            cols = n if n <= 3 else (2 if n == 4 else 3)
            rows = math.ceil(n / cols)
            gap = 0.26
            cw, ch = (CW - gap * (cols - 1)) / cols, (h - gap * (rows - 1)) / rows
            if rows == 1:
                ch = min(ch, 3.2)
            for i, (text, subs) in enumerate(items):
                r, c = divmod(i, cols)
                x, y = MX + c * (cw + gap), y0 + r * (ch + gap)
                self.panel(s, x, y, cw, ch)
                self.rect(s, x + 0.26, y + 0.26, 0.5, 0.5, self.t["accent"], MSO_SHAPE.OVAL)
                self.text(s, x + 0.26, y + 0.26, 0.5, 0.5, str(i + 1), size=15, bold=True, color=self.t["on_accent"], align=PP_ALIGN.CENTER,
                          anchor=MSO_ANCHOR.MIDDLE)
                room = ch - 1.15
                tsize, ttext, _ = self.fit(text, cw - 0.52, 3 if subs else max(2, int(room / 0.36)), (20, 19, 18, 17, 16, 15, 14))
                th = self.nlines(ttext, cw - 0.52, tsize) * tsize * 1.25 / 72
                self.text(s, x + 0.26, y + 0.95, cw - 0.52, th + 0.1, ttext, size=tsize, bold=True, spacing=1.08)
                if subs and room - th > 0.45:
                    rest = room - th - 0.2
                    self.text(s, x + 0.26, y + 1.12 + th, cw - 0.52, rest, self.fit(" · ".join(subs), cw - 0.52, max(1, int(rest / 0.28)), (14, 13, 12))[1],
                              size=14, color=self.t["muted"], spacing=1.15)
        elif layout == "numbered":
            items = self._flat(d["bullets"], 6)
            row = h / len(items)
            for i, (text, subs) in enumerate(items):
                y = y0 + i * row
                if i:
                    self.line(s, MX, y, MX + CW * 0.9, y, self.t["line"], 0.75)
                self.text(s, MX, y + 0.08, 1.0, row - 0.16, f"{i + 1:02d}", size=min(30, int(row * 40)), bold=True, color=self.t["accent"],
                          anchor=MSO_ANCHOR.MIDDLE)
                full = text + ((" — " + "; ".join(subs)) if subs else "")
                size, shown, _ = self.fit(full, CW * 0.9 - 1.2, max(1, int(row / 0.36)), (20, 18, 17, 16, 15, 14))
                self.text(s, MX + 1.2, y + 0.08, CW * 0.9 - 1.2, row - 0.16, shown, size=size, anchor=MSO_ANCHOR.MIDDLE, spacing=1.12)
        else:
            self.bullets(s, MX, y0, CW * 0.86, h, d["bullets"], size=20)
        return s

    def s_agenda(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        items = [(it, "") if isinstance(it, str) else (it["title"], it.get("text") or "") for it in d["items"]]
        cols = 1 if len(items) <= 5 else 2
        per = math.ceil(len(items) / cols)
        gap = 0.6
        cw = (CW - gap * (cols - 1)) / cols
        row = min(1.22, h / per)
        for i, (title, text) in enumerate(items):
            c, r = divmod(i, per)
            x, y = MX + c * (cw + gap), y0 + r * row
            self.text(s, x, y, 1.0, row - 0.14, f"{i + 1:02d}", size=30, bold=True, color=self.t["accent"], anchor=MSO_ANCHOR.MIDDLE)
            self.line(s, x + 1.08, y + 0.12, x + 1.08, y + row - 0.16, self.t["line"], 1.0)
            tsize, ttext, _ = self.fit(title, cw - 1.4, 1 if text else 2, (22, 20, 19, 18, 17, 16, 15))
            self.text(s, x + 1.3, y + (0.1 if text else 0), cw - 1.4, 0.46 if text else row - 0.14, ttext, size=tsize, bold=True,
                      anchor=MSO_ANCHOR.TOP if text else MSO_ANCHOR.MIDDLE)
            if text:
                self.text(s, x + 1.3, y + 0.58, cw - 1.4, row - 0.7, self.fit(text, cw - 1.4, 2, (14, 13, 12))[1], size=14, color=self.t["muted"])
        return s

    def s_text(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        paras = [p.strip() for p in (d.get("paragraphs") or re.split(r"\n\s*\n", d.get("text") or "")) if str(p).strip()]
        if d.get("lead"):
            self.text(s, MX, y0, CW * 0.92, 1.0, self.fit(d["lead"], CW * 0.92, 2, (22, 20, 18))[1], size=22, bold=True, spacing=1.12)
            y0, h = y0 + 1.15, h - 1.15
        total = sum(len(p) for p in paras)
        cols = 2 if total > 620 else 1
        gap = 0.55
        cw = (CW * (1.0 if cols == 2 else 0.78) - gap * (cols - 1)) / cols
        groups: list[list[str]] = [[] for _ in range(cols)]
        run = 0
        for p in paras:
            groups[min(cols - 1, int(run / max(1, total) * cols))].append(p)
            run += len(p)
        for c, group in enumerate(groups):
            body = "\n\n".join(group)
            lines = lambda size: sum(max(1, -(-len(p) // max(10, int(cw * 72 / (size * 0.5))))) + 0.6 for p in group)   # noqa: E731
            size = next((z for z in (17, 16, 15, 14, 13, 12) if lines(z) * z * 1.32 / 72 <= h), 12)
            if lines(size) * size * 1.32 / 72 > h * 1.05:
                self.warnings.append(f"slide {self.n}: the text is too long for one slide and will run over; cut it or split the slide")
            self.text(s, MX + c * (cw + gap), y0, cw, h, body, size=size, spacing=1.22)
        return s

    # -- numbers
    def _delta(self, s, item: dict, x, y, w, size=14, align=PP_ALIGN.LEFT):
        if item.get("delta") in (None, ""):
            return
        trend = item.get("trend") or ("down" if str(item["delta"]).strip().startswith(("-", "−", "(")) else "up")
        good = item.get("good", trend == "up")
        arrow = {"up": "▲ ", "down": "▼ ", "flat": "■ "}.get(trend, "")
        color = self.t["muted"] if trend == "flat" else (self.t["good"] if good else self.t["bad"])
        self.text(s, x, y, w, 0.34, arrow + str(item["delta"]), size=size, color=color, bold=True, align=align)

    def s_kpis(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        k = d["kpis"]
        layout = self.layout(d)
        ch = 2.35
        if layout == "hero":
            h = self.avail(d, y0) - (1.3 if d.get("bullets") else 0)
            lw = CW * 0.46
            first, rest = k[0], k[1:]
            self.panel(s, MX, y0, lw, h)
            self.text(s, MX + 0.4, y0 + 0.35, lw - 0.8, 0.34, self.fit(str(first["label"]).upper(), lw - 0.8, 1, (13, 12, 11))[1], size=13,
                      color=self.t["muted"], bold=True)
            vsize, vtext, _ = self.fit(str(first["value"]), lw - 0.8, 1, (80, 72, 64, 56, 48, 40), num=True)
            self.text(s, MX + 0.4, y0 + 0.8, lw - 0.8, h - 2.0, vtext, size=vsize, bold=True, color=self.t["accent"], anchor=MSO_ANCHOR.MIDDLE)
            self._delta(s, first, MX + 0.4, y0 + h - 1.05, lw - 0.8, 16)
            if first.get("note"):
                self.text(s, MX + 0.4, y0 + h - 0.62, lw - 0.8, 0.34, self.fit(first["note"], lw - 0.8, 1, (12, 11))[1], size=12, color=self.t["faint"])
            x, w = MX + lw + 0.5, CW - lw - 0.5
            row = h / max(1, len(rest))
            for i, item in enumerate(rest):
                y = y0 + i * row
                if i:
                    self.line(s, x, y, x + w, y, self.t["line"], 0.75)
                self.text(s, x, y + 0.14, w * 0.55, 0.32, self.fit(str(item["label"]).upper(), w * 0.55, 1, (12, 11, 10))[1], size=12,
                          color=self.t["muted"], bold=True)
                vsize, vtext, _ = self.fit(str(item["value"]), w * 0.45, 1, (34, 30, 26, 22), num=True)
                self.text(s, x + w * 0.55, y + 0.05, w * 0.45, row - 0.1, vtext, size=vsize, bold=True, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
                self._delta(s, item, x, y + 0.5, w * 0.55, 13)
                if item.get("note") and row > 1.05:
                    self.text(s, x, y + 0.86, w * 0.55, 0.3, self.fit(item["note"], w * 0.55, 1, (11, 10))[1], size=11, color=self.t["faint"])
            ch = h
        elif layout == "strip":
            cw = CW / len(k)
            for i, item in enumerate(k):
                x = MX + i * cw
                if i:
                    self.line(s, x, y0 + 0.15, x, y0 + ch - 0.15, self.t["line"], 1.0)
                pad = 0.0 if i == 0 else 0.35
                self.text(s, x + pad, y0 + 0.1, cw - pad - 0.2, 0.32, self.fit(str(item["label"]).upper(), cw - pad - 0.2, 1, (12, 11, 10))[1],
                          size=12, color=self.t["muted"], bold=True)
                vsize, vtext, _ = self.fit(str(item["value"]), cw - pad - 0.2, 1, (54, 48, 44, 40, 36, 32, 28), num=True)
                self.text(s, x + pad, y0 + 0.5, cw - pad - 0.2, 1.1, vtext, size=vsize, bold=True, color=self.t["accent"] if i == 0 else None,
                          anchor=MSO_ANCHOR.MIDDLE)
                self._delta(s, item, x + pad, y0 + 1.68, cw - pad - 0.2)
                if item.get("note"):
                    self.text(s, x + pad, y0 + 2.0, cw - pad - 0.2, 0.34, self.fit(item["note"], cw - pad - 0.2, 1, (11, 10))[1], size=11, color=self.t["faint"])
        else:
            gap = 0.28
            cw = (CW - gap * (len(k) - 1)) / len(k)
            for i, item in enumerate(k):
                x = MX + i * (cw + gap)
                self.panel(s, x, y0, cw, ch)
                if self.st["cards"] != "outline":
                    self.rect(s, x, y0, 0.07, ch, self.t["accent"])
                self.text(s, x + 0.3, y0 + 0.26, cw - 0.5, 0.32, self.fit(str(item["label"]).upper(), cw - 0.5, 1, (12, 11, 10))[1],
                          size=12, color=self.t["muted"], bold=True)
                vsize, vtext, _ = self.fit(str(item["value"]), cw - 0.5, 1, (44, 40, 36, 32, 28, 24), num=True)
                self.text(s, x + 0.3, y0 + 0.62, cw - 0.5, 0.95, vtext, size=vsize, bold=True, anchor=MSO_ANCHOR.MIDDLE)
                self._delta(s, item, x + 0.3, y0 + 1.6, cw - 0.5)
                if item.get("note"):
                    self.text(s, x + 0.3, y0 + 1.92, cw - 0.5, 0.34, self.fit(item["note"], cw - 0.5, 1, (11, 10))[1], size=11, color=self.t["faint"])
        if d.get("bullets"):
            y = y0 + ch + 0.42
            self.bullets(s, MX, y, CW * 0.9, max(0.6, BODY_BOTTOM - y - (0.3 if d.get("source") else 0)), d["bullets"], size=17)
        return s

    def s_big_number(self, d: dict):
        s = self.slide()
        if d.get("title"):
            y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        else:
            self.footer(s, d.get("source"))
            y0 = 0.9
        h = self.avail(d, y0)
        side = bool(d.get("bullets"))
        w = CW * 0.5 if side else CW
        align = PP_ALIGN.LEFT if side else PP_ALIGN.CENTER
        vh = min(h * 0.5, 2.4)
        top = int(vh * 72 / 1.25)
        vsize, vtext, _ = self.fit(str(d["value"]), w, 1, tuple(z for z in (120, 110, 96, 84, 72, 60, 48) if z <= top) or (48,), num=True)
        y = y0 + max(0.0, (h - vh - 1.9) / 2)
        self.text(s, MX, y, w, vh, vtext, size=vsize, bold=True, color=self.t["accent"], align=align, anchor=MSO_ANCHOR.MIDDLE)
        y += vh + 0.1
        if d.get("label"):
            lsize, ltext, _ = self.fit(d["label"], w, 2, (24, 22, 20, 18))
            lh = self.nlines(ltext, w, lsize) * lsize * 1.25 / 72
            self.text(s, MX, y, w, lh + 0.08, ltext, size=lsize, bold=True, align=align, spacing=1.05)
            y += lh + 0.2
        if d.get("delta") not in (None, ""):
            self._delta(s, d, MX, y, w, 16, align)
            y += 0.42
        if d.get("context"):
            self.text(s, MX if side else MX + CW * 0.12, y, w if side else CW * 0.76, 0.9,
                      self.fit(d["context"], w if side else CW * 0.76, 2, (16, 15, 14))[1], size=16, color=self.t["muted"], align=align, spacing=1.15)
        if side:
            self.panel(s, MX + w + 0.4, y0, CW - w - 0.4, h)
            self.bullets(s, MX + w + 0.7, y0 + 0.32, CW - w - 1.0, h - 0.64, d["bullets"], size=17)
        return s

    # -- sequences
    def s_timeline(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        ev = d["events"]
        yl = y0 + min(1.25, h * 0.3)
        self.line(s, MX + 0.1, yl, W - MX - 0.1, yl, self.t["line"], 2.0)
        step = (CW - 0.2) / len(ev)
        for i, e in enumerate(ev):
            x = MX + 0.1 + step * i
            cx = x + step / 2
            self.rect(s, cx - 0.12, yl - 0.12, 0.24, 0.24, self.palette[0] if i == len(ev) - 1 else self.t["accent"], MSO_SHAPE.OVAL)
            self.text(s, x + 0.08, yl - 0.85, step - 0.16, 0.62, self.fit(str(e["when"]), step - 0.16, 2, (15, 14, 13, 12))[1], size=15, bold=True,
                      color=self.t["accent"], align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.BOTTOM)
            tsize, ttext, _ = self.fit(e["title"], step - 0.2, 2, (16, 15, 14, 13))
            self.text(s, x + 0.1, yl + 0.32, step - 0.2, 0.7, ttext, size=tsize, bold=True, align=PP_ALIGN.CENTER)
            if e.get("text"):
                room = max(0.4, y0 + h - (yl + 1.1))
                self.text(s, x + 0.1, yl + 1.08, step - 0.2, room, self.fit(e["text"], step - 0.2, max(1, int(room / 0.26)), (13, 12, 11))[1],
                          size=13, color=self.t["muted"], align=PP_ALIGN.CENTER, spacing=1.15)
        return s

    def s_process(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        steps = d["steps"]
        gap = 0.34
        bw = (CW - gap * (len(steps) - 1)) / len(steps)
        bh = min(h, 3.7)
        y = y0 + (h - bh) / 2
        for i, st in enumerate(steps):
            x = MX + i * (bw + gap)
            self.panel(s, x, y, bw, bh)
            if self.st["cards"] != "outline":
                self.rect(s, x, y, bw, 0.08, self.palette[i % len(self.palette)])
            self.text(s, x + 0.25, y + 0.3, bw - 0.5, 0.6, str(i + 1), size=28, bold=True, color=self.t["accent"])
            tsize, ttext, _ = self.fit(st["title"], bw - 0.5, 2, (17, 16, 15, 14, 13))
            self.text(s, x + 0.25, y + 1.0, bw - 0.5, 0.75, ttext, size=tsize, bold=True, spacing=1.05)
            if st.get("text"):
                room = bh - 2.0
                self.text(s, x + 0.25, y + 1.82, bw - 0.5, room, self.fit(st["text"], bw - 0.5, max(1, int(room / 0.25)), (13, 12, 11))[1],
                          size=13, color=self.t["muted"], spacing=1.15)
            if i < len(steps) - 1:
                self.text(s, x + bw, y + bh / 2 - 0.3, gap, 0.6, "›", size=24, bold=True, color=self.t["faint"], align=PP_ALIGN.CENTER,
                          anchor=MSO_ANCHOR.MIDDLE)
        return s

    def chart_shape(self, s, d: dict, x, y, w, h, scale: float = 1.0):
        kind = d.get("chart", "column")
        fmt = d.get("number_format") or "#,##0"
        if "data" in d:
            cols, rows = load_rows(self.ws, d["data"]["file"])
            ci = cols.index(d["data"]["category"])
            cats = [str(r[ci]) for r in rows]
            series = [{"name": pretty(name), "values": [r[cols.index(name)] for r in rows]} for name in d["data"]["series"]]
        else:
            cats, series = [str(c) for c in d.get("categories") or []], d["series"]
        if kind in ("bar", "stacked_bar"):
            # PowerPoint draws horizontal bars from the bottom up; reverse so the first category is at the top
            cats = cats[::-1]
            series = [{**se, "values": list(se["values"])[::-1]} for se in series]
        if kind == "scatter":
            data = XyChartData()
            for se in series:
                xs = data.add_series(str(se.get("name", "")))
                for px, py in se["points"]:
                    if num(px) is not None and num(py) is not None:
                        xs.add_data_point(num(px), num(py))
        else:
            if len(cats) > 24 and kind not in ("line", "area"):
                self.warnings.append(f"slide {self.n}: {len(cats)} categories is too many to read; show the top ones or use a line chart")
            data = CategoryChartData(number_format=fmt)
            data.categories = cats
            for se in series:
                data.add_series(str(se.get("name", "")), [num(v) for v in se["values"]])
        frame = s.shapes.add_chart(CHART_TYPES[kind], Inches(x), Inches(y), Inches(w), Inches(h), data)
        ch = frame.chart
        ch.has_title = False                                  # the slide title carries the message
        ch.font.size, ch.font.name = Pt(12 * scale), self.font
        ch.font.color.rgb = rgb(self.t["muted"])
        n_series = len(series)
        pie = kind in ("pie", "doughnut")
        ch.has_legend = n_series > 1 or pie
        if ch.has_legend:
            ch.legend.position = XL_LEGEND_POSITION.RIGHT if pie else XL_LEGEND_POSITION.TOP
            ch.legend.include_in_layout = False
            ch.legend.font.size = Pt(12)
        plot = ch.plots[0]
        points = len(cats) * max(1, n_series)
        labels = d.get("data_labels", points <= 12 and kind != "scatter")
        if labels and kind != "scatter":
            plot.has_data_labels = True
            dl = plot.data_labels
            dl.number_format, dl.number_format_is_linked = ("0%" if pie and "%" in fmt else fmt), False
            dl.font.size = Pt(11)
            dl.font.color.rgb = rgb(self.t["fg"])
            if kind in ("column", "bar"):
                dl.position = XL_LABEL_POSITION.OUTSIDE_END
            elif kind == "line":
                dl.position = XL_LABEL_POSITION.ABOVE
            elif pie:
                dl.show_percentage, dl.show_value = True, False
                dl.number_format = "0%"
                dl.font.color.rgb = rgb("FFFFFF")
        if pie:
            for i, pt in enumerate(cats):
                p = plot.series[0].points[i]
                p.format.fill.solid()
                p.format.fill.fore_color.rgb = rgb(self.palette[i % len(self.palette)])
        else:
            for i, se in enumerate(plot.series):
                color = rgb(self.palette[i % len(self.palette)])
                if kind in ("line", "scatter"):
                    se.format.line.color.rgb = color
                    se.format.line.width = Pt(2.5)
                    se.marker.format.fill.solid()
                    se.marker.format.fill.fore_color.rgb = color
                    se.marker.format.line.color.rgb = color
                    if kind == "scatter":
                        se.format.line.fill.background()
                else:
                    se.format.fill.solid()
                    se.format.fill.fore_color.rgb = color
                    se.format.line.fill.background()
            if kind in ("column", "stacked_column", "bar", "stacked_bar"):
                plot.gap_width = 70
                if "stacked" in kind:
                    plot.overlap = 100
            cat, val = ch.category_axis, ch.value_axis
            val.has_major_gridlines = True
            val.major_gridlines.format.line.color.rgb = rgb(self.t["line"])
            val.major_gridlines.format.line.width = Pt(0.5)
            val.format.line.fill.background()
            val.tick_labels.font.size = Pt(11)
            val.tick_labels.number_format, val.tick_labels.number_format_is_linked = fmt, False
            cat.format.line.color.rgb = rgb(self.t["line"])
            cat.tick_labels.font.size = Pt(11)
            if kind != "scatter":
                cat.has_major_gridlines = False
                cat.tick_label_position = XL_TICK_LABEL_POSITION.LOW
            if labels and kind in ("column", "bar") and n_series == 1:
                val.visible = False                      # the bars are labelled: the axis would only repeat them
                val.has_major_gridlines = False
            for axis, key in ((cat, "x_title"), (val, "y_title")):
                if d.get(key):
                    axis.has_title = True
                    axis.axis_title.text_frame.text = str(d[key])
                    run = axis.axis_title.text_frame.paragraphs[0].runs[0]
                    run.font.size, run.font.bold, run.font.name = Pt(11), False, self.font
                    run.font.color.rgb = rgb(self.t["muted"])
        return frame


    def s_chart(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        layout = self.layout(d)
        if d.get("bullets") and layout != "full":
            cw = CW * 0.66
            if layout == "right":
                self.side_panel(s, MX, y0, CW - cw - 0.3, h, d["bullets"])
                self.chart_shape(s, d, MX + CW - cw, y0, cw, h)
            else:
                self.chart_shape(s, d, MX, y0, cw, h)
                self.side_panel(s, MX + cw + 0.3, y0, CW - cw - 0.3, h, d["bullets"])
        else:
            if d.get("bullets"):
                self.warnings.append(f'slide {self.n}: with "layout": "full" the bullets are not shown; put the point in "takeaway" or the title')
            self.chart_shape(s, d, MX, y0, CW, h)
        return s

    def s_chart_grid(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        charts = d["charts"]
        cols = len(charts) if len(charts) <= 3 else 2
        rows = math.ceil(len(charts) / cols)
        gap = 0.3
        cw, ch = (CW - gap * (cols - 1)) / cols, (h - gap * (rows - 1)) / rows
        for i, c in enumerate(charts):
            r, col = divmod(i, cols)
            x, y = MX + col * (cw + gap), y0 + r * (ch + gap)
            top = 0.0
            if c.get("title"):
                self.text(s, x, y, cw, 0.36, self.fit(c["title"], cw, 1, (14, 13, 12))[1], size=14, bold=True)
                top = 0.42
            self.chart_shape(s, c, x, y + top, cw, ch - top, scale=0.9)
        return s

    def side_panel(self, s, x, y, w, h, bullets):
        self.panel(s, x, y, w, h)
        self.bullets(s, x + 0.28, y + 0.3, w - 0.56, h - 0.6, bullets, size=15)

    def s_image(self, d: dict):
        layout = self.layout(d)
        if layout == "bleed":
            s = self.slide("000000")
            pic = self.picture(s, d["image"], 0, 0, W, H)
            self.rect(s, 0, H - 1.5, W, 1.5, self.base["bg"])
            size, text, _ = self.fit(d["title"], W - 2 * MX - 1.2, 2, (26, 24, 22, 20))
            self.text(s, MX, H - 1.32, W - 2 * MX - 1.2, 0.9, text, size=size, bold=True, color=self.base["fg"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.0)
            if d.get("caption") or d.get("source"):
                self.text(s, MX, H - 0.42, W - 2 * MX - 1.2, 0.26, self.fit(d.get("caption") or ("Source: " + d["source"]), W - 3, 1, (10,))[1],
                          size=10, color=self.base["faint"], italic=True)
            self.text(s, W - MX - 1.0, H - 0.42, 1.0, 0.26, str(self.n), size=10, color=self.base["faint"], align=PP_ALIGN.RIGHT)
            return pic and s
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        full_h = self.avail(d, y0)
        h = full_h - (0.36 if d.get("caption") else 0)
        side = bool(d.get("bullets")) and layout != "full"
        w = CW * 0.66 if side else CW
        x = MX + CW - w if side and layout == "right" else MX
        pic = self.picture(s, d["image"], x, y0, w, h)
        if d.get("caption"):
            self.text(s, x, y0 + h + 0.08, w, 0.28, self.fit(d["caption"], w, 1, (11,))[1], size=11, color=self.t["faint"], italic=True,
                      align=PP_ALIGN.LEFT if side else PP_ALIGN.CENTER)
        if side:
            self.side_panel(s, MX if layout == "right" else MX + w + 0.3, y0, CW - w - 0.3, full_h, d["bullets"])
        return pic and s

    def s_image_grid(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        h = self.avail(d, y0)
        images = d["images"]
        cols = len(images) if len(images) <= 3 else 2
        rows = math.ceil(len(images) / cols)
        gap = 0.3
        cw, ch = (CW - gap * (cols - 1)) / cols, (h - gap * (rows - 1)) / rows
        for i, im in enumerate(images):
            r, c = divmod(i, cols)
            x, y = MX + c * (cw + gap), y0 + r * (ch + gap)
            cap = 0.34 if im.get("caption") else 0
            self.picture(s, im["image"], x, y, cw, ch - cap)
            if cap:
                self.text(s, x, y + ch - cap + 0.06, cw, 0.28, self.fit(im["caption"], cw, 1, (11,))[1], size=11, color=self.t["faint"],
                          italic=True, align=PP_ALIGN.CENTER)
        return s

    def table_shape(self, s, cols, rows, x, y, w, h, formats: dict | None = None):
        formats = formats or {}
        numeric = [all(r[i] is None or isinstance(r[i], (int, float)) and not isinstance(r[i], bool) or
                       (isinstance(r[i], str) and num(r[i]) is not None and re.fullmatch(r"[\s(\-+₹$€£]*[\d,.]+\s*[%)kKmMbB]*", r[i]))
                       for r in rows) and any(r[i] is not None for r in rows) for i in range(len(cols))]

        def show(v, col):
            if v is None:
                return ""
            if isinstance(v, bool):
                return "Yes" if v else "No"
            if isinstance(v, (int, float)):
                f = formats.get(col)
                if f and "%" in f:
                    return f"{v:.{f.count('0') - 1 if '.' in f else 0}%}"
                if f and "." in f:
                    return f"{v:,.{len(f.split('.')[1].rstrip('%'))}f}"
                if isinstance(v, float) and not v.is_integer() and not f:
                    return f"{v:,.2f}"
                return f"{v:,.0f}"
            return str(v)

        cells = [[show(v, cols[i]) for i, v in enumerate(r)] for r in rows]
        widths = [max(len(str(cols[i])), *(len(c[i]) for c in cells)) if cells else len(str(cols[i])) for i in range(len(cols))]
        widths = [min(max(wd, 6), 34) for wd in widths]
        total = sum(widths)
        size = 13 if len(rows) <= 8 and total < 90 else 12 if len(rows) <= 11 and total < 110 else 11
        row_h = min(0.46, h / (len(rows) + 1))
        frame = s.shapes.add_table(len(rows) + 1, len(cols), Inches(x), Inches(y), Inches(w), Inches(row_h * (len(rows) + 1)))
        tbl = frame.table
        tbl.first_row = True
        tbl.horz_banding = False
        tblPr = frame._element.graphic.graphicData.tbl.tblPr
        style = tblPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}tableStyleId")
        if style is not None:
            style.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"      # "No Style, No Grid": our fills, no borders
        for i, wd in enumerate(widths):
            tbl.columns[i].width = Inches(w * wd / total)
        for r in range(len(rows) + 1):
            tbl.rows[r].height = Inches(row_h)
            for c in range(len(cols)):
                cell = tbl.cell(r, c)
                cell.margin_left = cell.margin_right = Inches(0.12)
                cell.margin_top = cell.margin_bottom = Inches(0.03)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                cell.fill.fore_color.rgb = rgb(self.t["accent"] if r == 0 else (self.t["panel"] if r % 2 == 0 else self.t["bg"]))
                tf = cell.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.RIGHT if numeric[c] else PP_ALIGN.LEFT
                run = p.add_run()
                run.text = str(cols[c]) if r == 0 else self.fit(cells[r - 1][c], w * widths[c] / total - 0.24, 2, (size,))[1]
                run.font.size = Pt(size)
                run.font.name, run.font.bold = self.face(r == 0)
                run.font.color.rgb = rgb(self.t["on_accent"] if r == 0 else self.t["fg"])
        return frame

    def s_table(self, d: dict):
        if "data" in d:
            cols, rows = load_rows(self.ws, d["data"]["file"], int(d["data"].get("limit") or 200))
            if d["data"].get("columns"):
                idx = [cols.index(c) for c in d["data"]["columns"]]
                cols, rows = [cols[i] for i in idx], [[r[i] for i in idx] for r in rows]
            d = {**d, "formats": {pretty(k): v for k, v in (d.get("formats") or {}).items()}}
            cols = [pretty(c) for c in cols]
            if len(cols) > 8:
                self.warnings.append(f"slide {self.n + 1}: only the first 8 of {len(cols)} columns are shown; pick columns with data.columns")
                cols, rows = cols[:8], [r[:8] for r in rows]
        else:
            cols, rows = list(d["columns"]), [list(r) for r in d["rows"]]
        per = 12
        pages = [rows[i:i + per] for i in range(0, len(rows), per)] or [[]]
        if len(pages) > 3:
            self.warnings.append(f"slide {self.n + 1}: the table has {len(rows)} rows; only the first {per * 3} are shown. "
                                 "Put the full table in an Excel file and show the top rows here")
            pages = pages[:3]
        last = None
        for i, page in enumerate(pages):
            s = self.slide()
            y0 = self.header(s, d["title"] + (f" ({i + 1} of {len(pages)})" if len(pages) > 1 else ""), d.get("source"),
                             d.get("takeaway") if i == 0 else None)
            self.table_shape(s, cols, page, MX, y0, CW, self.avail(d, y0), d.get("formats"))
            self.notes(s, d)
            last = s
        return last

    def block(self, s, b: dict, x, y, w, h):
        if b.get("heading"):
            self.text(s, x, y, w, 0.4, self.fit(b["heading"], w, 1, (17, 15))[1], size=17, bold=True, color=self.t["accent"])
            y, h = y + 0.55, h - 0.55
        if "image" in b:
            cap = 0.34 if b.get("caption") else 0
            self.picture(s, b["image"], x, y, w, h - cap)
            if cap:
                self.text(s, x, y + h - cap + 0.06, w, 0.28, self.fit(b["caption"], w, 1, (11,))[1], size=11, color=self.t["faint"], italic=True)
        elif "bullets" in b:
            self.bullets(s, x, y, w, h, b["bullets"], size=17)
        else:
            size, text, cut = self.fit(b["text"], w, int(h / 0.36), (17, 16, 15, 14, 13))
            if cut:
                self.warnings.append(f"slide {self.n}: a text block was too long and was shortened")
            self.text(s, x, y, w, h, text, size=size, spacing=1.2)


    def s_two_column(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        gap = 0.5
        w = (CW - gap) / 2
        h = self.avail(d, y0)
        self.block(s, d["left"], MX, y0, w, h)
        self.block(s, d["right"], MX + w + gap, y0, w, h)
        return s

    def s_comparison(self, d: dict):
        s = self.slide()
        y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
        cols = d["columns"]
        plain = self.layout(d) == "columns"
        gap = 0.5 if plain else 0.3
        w = (CW - gap * (len(cols) - 1)) / len(cols)
        h = self.avail(d, y0)
        for i, c in enumerate(cols):
            x = MX + i * (w + gap)
            color = self.palette[i % len(self.palette)]
            if plain:
                self.text(s, x, y0, w, 0.5, self.fit(c["heading"], w, 1, (20, 18, 16))[1], size=20, bold=True, color=color)
                self.line(s, x, y0 + 0.6, x + w, y0 + 0.6, color, 2.0)
                self.bullets(s, x, y0 + 0.85, w, h - 0.95, c["bullets"], size=16)
            else:
                self.panel(s, x, y0, w, h)
                if self.st["cards"] != "outline":
                    self.rect(s, x, y0, w, 0.07, color)
                self.text(s, x + 0.3, y0 + 0.3, w - 0.6, 0.5, self.fit(c["heading"], w - 0.6, 1, (19, 17, 15))[1], size=19, bold=True)
                self.bullets(s, x + 0.3, y0 + 0.98, w - 0.6, h - 1.25, c["bullets"], size=15)
        return s

    def s_callout(self, d: dict):
        layout = self.layout(d)
        if layout == "big":
            keep = self.t
            self.t = themes.on(keep["accent"], {"colors": self.base})
            s = self.slide()
            size, text, cut = self.fit(d["text"], W - 3.0, 4, (44, 40, 36, 32, 28, 24))
            if d.get("title"):
                self.text(s, 1.5, 0.9, W - 3.0, 0.5, self.fit(str(d["title"]).upper(), W - 3.0, 1, (14, 13))[1], size=14, bold=True,
                          color=self.t["muted"], align=PP_ALIGN.CENTER)
            self.text(s, 1.5, 1.7, W - 3.0, 3.6, text, size=size, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, spacing=1.1)
            if d.get("attribution"):
                self.text(s, 1.5, 5.5, W - 3.0, 0.4, "— " + str(d["attribution"]), size=15, color=self.t["muted"], align=PP_ALIGN.CENTER)
            self.footer(s, d.get("source"), self.t["muted"])
            self.t = keep
        else:
            s = self.slide()
            if d.get("title"):
                self.header(s, d["title"], d.get("source"))
            else:
                self.footer(s, d.get("source"))
            y = 2.2 if d.get("title") else 1.7
            size, text, cut = self.fit(d["text"], W - 3.2, 5, (34, 30, 27, 24, 21))
            if layout == "quote":
                self.text(s, 1.1, y - 0.75, 1.6, 1.6, "“", size=130, bold=True, color=self.t["accent"])
                self.text(s, 2.2, y, W - 4.0, 3.1, text, size=size, italic=True, font=self.fonts["heading"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.15)
                if d.get("attribution"):
                    self.text(s, 2.2, y + 3.3, W - 4.0, 0.4, "— " + str(d["attribution"]), size=14, color=self.t["muted"])
            else:
                self.rect(s, 1.25, y, 0.09, 3.1, self.t["accent"])
                self.text(s, 1.65, y, W - 3.2, 3.1, text, size=size, bold=True, anchor=MSO_ANCHOR.MIDDLE, spacing=1.12)
                if d.get("attribution"):
                    self.text(s, 1.65, y + 3.3, W - 3.2, 0.4, "— " + str(d["attribution"]), size=14, color=self.t["muted"])
        if cut:
            self.warnings.append(f"slide {self.n}: the callout text was shortened; a callout is one sentence")
        return s

    # -- free-form
    def _place(self, e: dict, canvas: tuple, grid) -> tuple[float, float, float, float]:
        if "box" in e:
            return tuple(float(v) for v in e["box"])
        x0, y0, cw, ch = canvas
        cols, rows = grid
        col, row, cs, rs = e["at"]
        uw, uh = (cw - GUTTER * (cols - 1)) / cols, (ch - GUTTER * (rows - 1)) / rows
        return (x0 + (col - 1) * (uw + GUTTER), y0 + (row - 1) * (uh + GUTTER), cs * uw + (cs - 1) * GUTTER, rs * uh + (rs - 1) * GUTTER)

    def s_free(self, d: dict):
        """A slide whose elements the analyst places itself, on a grid over the body (or the whole slide when the
        slide has no title)."""
        s = self.slide()
        if d.get("title"):
            y0 = self.header(s, d["title"], d.get("source"), d.get("takeaway"))
            canvas = (MX, y0, CW, self.avail(d, y0))
        else:
            self.footer(s, d.get("source"))
            canvas = (MX, 0.55, CW, 6.2 - (0.3 if d.get("source") else 0))
        grid = tuple(d.get("grid") or GRID)
        al = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}
        va = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}
        boxes = []
        for j, e in enumerate(d["elements"]):
            x, y, w, h = self._place(e, canvas, grid)
            k = e["kind"]
            keep = self.t
            fill = self.col(e.get("fill"), "panel") if "fill" in e else None
            pad = 0.0
            if k != "shape" and k != "line" and (fill or e.get("border")):
                self.rect(s, x, y, w, h, fill, MSO_SHAPE.ROUNDED_RECTANGLE if float(self.st.get("radius") or 0) > 0 else MSO_SHAPE.RECTANGLE,
                          line=self.col(e["border"], "line") if e.get("border") else None, weight=1.25, radius=float(self.st.get("radius") or 0))
                pad = 0.22
                if fill:
                    self.t = themes.on(fill, {"colors": self.base})          # text on a filled card reads against the card
            ix, iy, iw, ih = x + pad, y + pad, w - 2 * pad, h - 2 * pad
            color = self.col(e.get("color")) if e.get("color") else None
            align = al.get(e.get("align"), PP_ALIGN.LEFT)
            if k in ("heading", "text"):
                head = k == "heading"
                sizes = (e["size"],) if e.get("size") else ((30, 26, 24, 22, 20, 18) if head else (18, 17, 16, 15, 14, 13, 12))
                size, text, cut = self.fit(e["text"], iw, max(1, int(ih * 72 / (sizes[-1] * 1.3))), tuple(int(z) for z in sizes))
                for z in sizes:                                   # the largest size at which the text fits the box's height too
                    per = max(8, int(iw * 72 / (z * 0.52)))
                    if -(-len(" ".join(str(e["text"]).split())) // per) * z * 1.3 / 72 <= ih + 0.05:
                        size = int(z)
                        break
                if cut:
                    self.warnings.append(f"slide {self.n}: element {j + 1} ({k}) did not fit its box and was shortened; give it more rows or less text")
                self.text(s, ix, iy, iw, ih, text if cut else e["text"], size=size, bold=e.get("bold", head), italic=bool(e.get("italic")),
                          color=color, align=align, anchor=va.get(e.get("valign"), MSO_ANCHOR.TOP), spacing=1.0 if head else 1.18)
            elif k == "bullets":
                self.bullets(s, ix, iy, iw, ih, e["bullets"], size=int(e.get("size") or 17), color=color)
            elif k in ("kpi", "number"):
                big = k == "number"
                lab = 0.36 if e.get("label") else 0
                extra = (0.36 if e.get("delta") not in (None, "") else 0) + (0.3 if e.get("note") else 0)
                if e.get("label") and not big:
                    self.text(s, ix, iy, iw, 0.32, self.fit(str(e["label"]).upper(), iw, 1, (12, 11, 10))[1], size=12, color=self.t["muted"], bold=True, align=align)
                if big and e.get("label"):
                    extra += 0.4
                vh = max(0.4, ih - (0 if big else lab) - extra)
                top = int(e["size"]) if e.get("size") else max(20, min(110 if big else 54, int(vh * 72 / 1.3)))
                sizes = tuple(z for z in (top, 96, 80, 64, 54, 44, 36, 30, 24, 20) if z <= top)
                vsize, vtext, _ = self.fit(str(e["value"]), iw, 1, sizes, num=True)
                self.text(s, ix, iy + (0 if big else lab), iw, vh, vtext, size=vsize, bold=True, color=color or (self.t["accent"] if big else None),
                          align=align, anchor=MSO_ANCHOR.MIDDLE)
                yy = iy + (0 if big else lab) + vh
                if big and e.get("label"):
                    self.text(s, ix, yy, iw, 0.34, self.fit(str(e["label"]), iw, 1, (15, 14, 13, 12))[1], size=15, bold=True, align=align)
                    yy += 0.36
                self._delta(s, e, ix, yy, iw, 13, align)
                if e.get("note"):
                    self.text(s, ix, yy + (0.34 if e.get("delta") not in (None, "") else 0), iw, 0.3, self.fit(e["note"], iw, 1, (11, 10))[1], size=11,
                              color=self.t["faint"], align=align)
            elif k == "chart":
                self.chart_shape(s, e, ix, iy, iw, ih, scale=0.92 if iw < 6 else 1.0)
            elif k == "image":
                cap = 0.32 if e.get("caption") else 0
                self.picture(s, e["image"], ix, iy, iw, ih - cap)
                if cap:
                    self.text(s, ix, iy + ih - cap + 0.05, iw, 0.26, self.fit(e["caption"], iw, 1, (11,))[1], size=11, color=self.t["faint"], italic=True, align=PP_ALIGN.CENTER)
            elif k == "table":
                rows = [list(r) for r in e["rows"]]
                room = max(1, int(ih / 0.3) - 1)
                if len(rows) > room:
                    self.warnings.append(f"slide {self.n}: element {j + 1} (table) shows {room} of {len(rows)} rows; give it more rows on the grid")
                self.table_shape(s, list(e["columns"]), rows[:room], ix, iy, iw, ih, e.get("formats"))
            elif k == "shape":
                shape = SHAPES[e.get("shape", "rect")]
                self.rect(s, x, y, w, h, self.col(e.get("fill", "accent"), "accent"), shape, line=self.col(e["border"], "line") if e.get("border") else None,
                          weight=1.25, radius=float(self.st.get("radius") or 0.06))
                if e.get("text"):
                    on_fill = themes.on(self.col(e.get("fill", "accent"), "accent") or self.t["bg"], {"colors": self.base})
                    self.text(s, x + 0.12, y, w - 0.24, h, self.fit(e["text"], w - 0.24, max(1, int(h / 0.3)), (int(e.get("size") or 16), 14, 12))[1],
                              size=int(e.get("size") or 16), bold=e.get("bold", True), color=color or on_fill["fg"], align=al.get(e.get("align"), PP_ALIGN.CENTER),
                              anchor=MSO_ANCHOR.MIDDLE)
            elif k == "line":
                c = self.col(e.get("color"), "line")
                if w >= h:
                    self.line(s, x, y + h / 2, x + w, y + h / 2, c, float(e.get("size") or 1.5))
                else:
                    self.line(s, x + w / 2, y, x + w / 2, y + h, c, float(e.get("size") or 1.5))
            self.t = keep
            if k not in ("shape", "line"):
                boxes.append((j + 1, k, x, y, w, h))
        for a in range(len(boxes)):
            for b in range(a + 1, len(boxes)):
                _, ka, ax, ay, aw, ah = boxes[a]
                _, kb, bx, by, bw, bh = boxes[b]
                ox, oy = min(ax + aw, bx + bw) - max(ax, bx), min(ay + ah, by + bh) - max(ay, by)
                if ox > 0.05 and oy > 0.05 and ox * oy > 0.25 * min(aw * ah, bw * bh):
                    self.warnings.append(f"slide {self.n}: elements {boxes[a][0]} ({ka}) and {boxes[b][0]} ({kb}) lie on top of each other; "
                                         "give them different cells of the grid (a shape may sit behind others, the rest should not overlap)")
        return s

    def build(self) -> None:
        for d in self.spec["slides"]:
            bg = d.get("background")
            if bg:
                hexv = {"dark": "14171C", "light": "FFFFFF"}.get(bg) or self.base.get(bg) or themes.clean_hex(bg)
                self.t = themes.on(hexv, {"colors": self.base})
            else:
                self.t = dict(self.base)
            s = getattr(self, "s_" + d["type"])(d)
            if d["type"] != "table" and s is not None and s is not True:
                self.notes(s, d)
        self.t = dict(self.base)
        kinds = [d["type"] for d in self.spec["slides"] if d["type"] not in ("title", "section", "closing")]
        if len(kinds) >= 6:
            top = max(set(kinds), key=kinds.count)
            if kinds.count(top) / len(kinds) >= 0.7:
                self.warnings.append(f"{kinds.count(top)} of the {len(kinds)} content slides are '{top}' slides. Let the form follow the content: "
                                     "kpis or big_number for the headline figures, a chart for a comparison or a trend, comparison for options, "
                                     "timeline or process for a sequence, callout for the one message (da deck guide layouts)")
        self.prs.core_properties.title = str(self.spec.get("title", ""))
        self.prs.core_properties.author = str(self.spec.get("author") or "Tharavu Labs")


def build_deck(spec: dict, workspace: Path, out_path: Path) -> dict:
    """Render a deck spec to a .pptx. Raises DeckSpecError with every problem when the spec is invalid."""
    errs = validate_spec(spec, workspace)
    if errs:
        raise DeckSpecError(errs)
    deck = Deck(spec, Path(workspace))
    deck.build()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    deck.prs.save(str(out_path))
    return {"ok": True, "path": out_path.resolve().relative_to(Path(workspace).resolve()).as_posix(),
            "slides": len(deck.prs.slides), "warnings": deck.warnings, "theme": deck.theme["name"]}


def deck_schema() -> dict:
    block = {"type": "object", "description": 'one of "bullets", "image" (workspace PNG/JPG) or "text"; optional "heading", "caption"'}
    bullets = {"type": "array", "items": {"oneOf": [{"type": "string"}, {"type": "object", "properties": {"text": {"type": "string"}, "sub": {"type": "array"}}}]}}
    return {
        "type": "object", "required": ["title", "slides"],
        "properties": {
            "title": {"type": "string"}, "subtitle": {"type": "string"}, "author": {"type": "string"}, "date": {"type": "string"},
            "theme": {"oneOf": [{"enum": list(THEMES)}, {"type": "object", "properties": {
                "base": {"enum": list(THEMES)}, "colors": {"type": "object", "description": ", ".join(themes.COLOR_KEYS)},
                "fonts": {"type": "object", "description": "heading, body"},
                "style": {"type": "object", "description": "; ".join(f"{k}: {' | '.join(v)}" for k, v in themes.STYLE.items()) + "; radius: 0-0.5"}}}]},
            "accent": {"type": "string", "description": "hex colour, e.g. #B9571F"},
            "footer": {"type": "string"},
            "slides": {"type": "array", "items": {"type": "object", "required": ["type"], "properties": {
                "type": {"enum": list(SLIDE_TYPES)}, "title": {"type": "string"}, "notes": {"type": "string"}, "source": {"type": "string"},
                "layout": {"description": "; ".join(f"{k}: {' | '.join(v)}" for k, v in LAYOUTS.items())},
                "background": {"description": " | ".join(BACKGROUNDS) + " | #hex"}, "takeaway": {"type": "string"},
                "subtitle": {"type": "string"}, "bullets": bullets, "lead": {"type": "string"},
                "kpis": {"type": "array", "items": {"type": "object", "required": ["label", "value"], "properties": {
                    "label": {}, "value": {}, "delta": {}, "trend": {"enum": ["up", "down", "flat"]}, "good": {"type": "boolean"}, "note": {}}}},
                "chart": {"enum": list(CHART_TYPES)}, "categories": {"type": "array"},
                "series": {"type": "array", "items": {"type": "object", "properties": {"name": {}, "values": {"type": "array"}, "points": {"type": "array"}}}},
                "x_title": {}, "y_title": {}, "number_format": {"description": 'e.g. "#,##0", "#,##0.0", "0%"'}, "data_labels": {"type": "boolean"},
                "data": {"type": "object", "description": 'chart: {"file", "category", "series": [...]}; table: {"file", "columns"?, "limit"?}'},
                "image": {"type": "string"}, "caption": {"type": "string"},
                "columns": {"type": "array", "description": "table: column names; comparison: [{heading, bullets}]"},
                "rows": {"type": "array"}, "formats": {"type": "object"}, "left": block, "right": block,
                "text": {"type": "string"}, "paragraphs": {"type": "array"}, "attribution": {"type": "string"},
                "items": {"type": "array"}, "value": {}, "label": {}, "context": {}, "events": {"type": "array"}, "steps": {"type": "array"},
                "images": {"type": "array"}, "charts": {"type": "array"},
                "elements": {"type": "array", "description": "free: {kind: " + " | ".join(ELEMENT_KINDS) + ", at: [col, row, wide, high], …}"},
                "grid": {"type": "array"}}}},
        },
    }


GUIDE = """\
# Decks

Write a JSON spec, then `da deck build <spec.json> --pdf`. `da deck check <spec.json>` validates without building.
You design the deck: the theme, the form of every slide, and free-form slides where no type fits. The builder
draws it (text sized to its box, native charts, fitted pictures) and warns about what did not fit.

**1. Choose a look that suits the audience and the subject.** `da deck themes` describes the 13 themes
(light, dark, ink, ocean, forest, sunset, slate, mono, paper, midnight, berry, sand, carbon). Do not default to
"light": a board paper, a product launch and a field report should not look alike. Or make your own:
"theme": {"base": "ocean", "colors": {"accent": "#7A1F5C", "bg": "#FBF7F2"}, "fonts": {"heading": "Georgia"},
"style": {"header": "bar|underline|band|side|plain", "cover": "stripe|band|split|center|frame",
"section": "fill|left|number", "cards": "soft|flat|outline", "align": "left|center", "radius": 0.12}}.

**2. Let the form follow the content.** Top level: "title", "subtitle", "author", "date", "theme", "footer",
"slides". Every slide: "type", "title" (the message, not the topic); optional "layout", "background" (accent |
accent2 | panel | dark | light | "#hex"), "takeaway" (one sentence under the title), "notes", "source".

| type | fields | layouts |
|---|---|---|
| title, closing | subtitle; closing: bullets | auto, stripe, band, split, center, frame |
| section | subtitle | auto, fill, left, number |
| agenda | items: ["…"] or [{"title", "text"}] | |
| bullets | bullets: ["…", {"text", "sub": ["…"]}], lead | list, cards, numbered, split |
| text | text (paragraphs) or paragraphs: ["…"], lead | |
| kpis | kpis: 2-5 of {"label", "value", "delta", "trend", "good", "note"}, bullets | cards, strip, hero |
| big_number | value, label, context, delta, bullets | |
| chart | chart: column, stacked_column, bar, stacked_bar, line, area, pie, doughnut, scatter; categories; series: [{"name", "values"}]; x_title, y_title, number_format, bullets. Or data: {"file", "category", "series"} | left, right, full |
| chart_grid | charts: 2-4 of {"title", …a chart} | |
| image | image: "outputs/x.png", caption, bullets | left, right, full, bleed |
| image_grid | images: 2-4 of {"image", "caption"} | |
| table | columns, rows, formats. Or data: {"file", "columns", "limit"} | |
| two_column | left, right: each {"heading", and "bullets" or "image" or "text"} | |
| comparison | columns: 2-3 of {"heading", "bullets"} | cards, columns |
| timeline | events: 2-7 of {"when", "title", "text"} | |
| process | steps: 2-6 of {"title", "text"} | |
| callout | text (one sentence), attribution | bar, quote, big |
| free | elements you place yourself on a 12×8 grid: `da deck guide free` | |

**3. Rules for a deck worth presenting**
1. One message per slide, and the title says it: "East fee income fell 24% in June", not "East region".
2. Every number has a unit, a period and something to compare with (target, last period, another region).
3. Vary the slides. Headline figures are kpis or a big_number, not bullets; a sequence is a timeline or a
   process; a choice is a comparison; the one thing to remember is a callout. Three bullet slides in a row is a
   sign that the form was not chosen.
4. A readout is 6 to 12 slides: cover, the answer, the evidence, what to do. Use section slides in longer decks.
5. Look at it before you hand it over: `da look outputs/<deck>.pptx --slide 2 "is anything cut off or crowded?"`

Example
{"title": "Fee income review, 2026 H1", "author": "Analytics", "date": "July 2026", "theme": "ocean", "slides": [
 {"type": "title", "title": "Fee income review, 2026 H1", "subtitle": "Where we stand against target"},
 {"type": "kpis", "layout": "hero", "title": "West carries the half; East is slipping", "kpis": [
   {"label": "Fee income", "value": "1.80M", "delta": "+6.1% vs target", "trend": "up"},
   {"label": "East, June vs May", "value": "-24%", "delta": "third monthly fall", "trend": "down"}]},
 {"type": "chart", "title": "West earns twice any other region", "chart": "bar", "categories": ["West", "East", "North"],
  "series": [{"name": "Fee income", "values": [768609, 362187, 322167]}], "takeaway": "43% of fee income from 21% of branches"},
 {"type": "callout", "layout": "big", "text": "Fix service in East before touching price."},
 {"type": "closing", "title": "Next steps", "bullets": ["Review East pricing by 31 July", "Add the three missing branches"]}]}
"""

FREE_GUIDE = """\
# Free-form slides

{"type": "free", "title": "…" (optional), "elements": [ … ]}. With a title the grid covers the body below it;
without one it covers the whole slide. The grid is 12 columns × 8 rows ("grid": [columns, rows] changes it).
Each element says what it is and where: "at": [column, row, columns wide, rows high], counted from 1.
"box": [x, y, width, height] in inches (slide: 13.33 × 7.5) places it exactly instead.

| kind | fields |
|---|---|
| heading | text; size, color, align |
| text | text (a blank line starts a paragraph); size, bold, italic, color, align, valign |
| bullets | bullets: […]; size |
| kpi | label, value, delta, trend, good, note (a tile) |
| number | value, label, delta, note (one big figure) |
| chart | the fields of a chart slide: chart, categories, series … or data |
| image | image: "outputs/x.png", caption |
| table | columns, rows, formats |
| shape | shape: rect, round, circle, chevron, arrow, triangle, diamond; fill; text |
| line | a rule: horizontal when wider than high; color, size (weight) |

Any element takes "fill" (a card behind it: panel, accent, accent2, bg or "#hex"; its text then reads against
that fill) and "border". Colours are theme names (fg, muted, faint, accent, accent2, good, bad) or "#hex".

Compose like a designer: a wide element for the main thing, smaller ones around it; leave cells empty; align
edges to the same columns; never put two elements in the same cells (a shape may sit behind others).

{"type": "free", "title": "Fee income depends on four branches", "elements": [
 {"kind": "number", "value": "43%", "label": "of fee income from 4 branches", "at": [1, 1, 4, 4], "fill": "accent"},
 {"kind": "chart", "chart": "bar", "categories": ["Pune", "Thane", "Nashik", "Surat"], "series": [{"name": "Fee income", "values": [41, 38, 33, 29]}], "at": [5, 1, 8, 5]},
 {"kind": "text", "text": "Losing any one of them costs more than the whole North region earns.", "at": [1, 5, 4, 3], "color": "muted"},
 {"kind": "kpi", "label": "Branches", "value": "19", "at": [5, 6, 4, 3], "fill": "panel"},
 {"kind": "kpi", "label": "Median branch", "value": "₹7.2M", "at": [9, 6, 4, 3], "fill": "panel"}]}
"""

LAYOUT_GUIDE = """\
# Deck layouts

"layout" changes the form of a slide; "background" its ground; "takeaway" adds one sentence under the title.

| type | layout | what you get |
|---|---|---|
| title, closing | stripe · band · split · center · frame | a stripe down the left · a colour band along the bottom · a colour panel carrying the title · centred between rules · a thin frame with a corner block ("auto": the theme's own) |
| section | fill · left · number | the whole slide in the accent · a colour panel with the section's number · a large pale number above the title |
| bullets | list · cards · numbered · split | a list · one card per point (up to 6) · large numerals with a rule between points · the title on a colour panel, the points beside it ("lead": a sentence on the panel) |
| kpis | cards · strip · hero | a tile per figure · figures in a row separated by rules · the first figure large, the others listed beside it |
| chart | left · right · full | chart left with the bullets in a panel on the right · mirrored · the chart alone across the slide |
| image | left · right · full · bleed | as for a chart; bleed fills the slide with the picture and sets the title on a strip below |
| comparison | cards · columns | a card per option · plain columns under coloured rules |
| callout | bar · quote · big | the sentence beside an accent bar · set as a quotation · centred on a slide filled with the accent |

Types with one form: agenda, text, big_number, chart_grid, image_grid, table, two_column, timeline, process.
A slide of your own design: `da deck guide free`.
"""


def deck_guide(topic: str | None = None) -> str:
    return {"free": FREE_GUIDE, "layouts": LAYOUT_GUIDE}.get((topic or "").lower(), GUIDE)
