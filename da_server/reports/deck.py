"""Decks from a JSON spec.

The analyst is a local language model. Asked to write python-pptx by hand it produces uneven slides: text running
off the page, boxes that almost line up, charts with default styling. So it writes a small JSON spec instead and
this module does the layout: one grid, one type scale, one palette, native (editable) PowerPoint charts, pictures
fitted without distortion, text sized to its box. `validate_spec` explains what is wrong with a spec in words the
model can act on.
"""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

W, H = 13.333, 7.5                       # 16:9, inches
MX = 0.62                                # left / right margin
TITLE_Y, TITLE_H = 0.52, 0.95
BODY_Y, BODY_BOTTOM = 1.72, 6.72
FOOT_Y = 7.02
CW = W - 2 * MX                          # content width

THEMES = {
    "light": {"bg": "FFFFFF", "fg": "1F1D1A", "muted": "655F57", "faint": "9A948A", "panel": "F5F3EF", "line": "DDD8CF",
              "accent": "B9571F", "on_accent": "FFFFFF", "good": "2B7A4B", "bad": "B93A2B"},
    "dark": {"bg": "1B1A18", "fg": "EDEAE4", "muted": "A8A299", "faint": "7A756C", "panel": "272522", "line": "3B3833",
             "accent": "E8A15C", "on_accent": "1B1A18", "good": "67C08A", "bad": "F08878"},
}
SERIES = ["2C6AA3", "4A9D7A", "8E5BA8", "C2453A", "6B7280", "D9A441"]       # after the accent; distinct in grey too
FONT, FONT_BOLD = "Segoe UI", "Segoe UI Semibold"
SLIDE_TYPES = ("title", "section", "bullets", "kpis", "chart", "image", "table", "two_column", "comparison", "callout", "closing")
CHART_TYPES = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "stacked_column": XL_CHART_TYPE.COLUMN_STACKED,
               "bar": XL_CHART_TYPE.BAR_CLUSTERED, "stacked_bar": XL_CHART_TYPE.BAR_STACKED,
               "line": XL_CHART_TYPE.LINE_MARKERS, "area": XL_CHART_TYPE.AREA, "pie": XL_CHART_TYPE.PIE,
               "doughnut": XL_CHART_TYPE.DOUGHNUT, "scatter": XL_CHART_TYPE.XY_SCATTER}
COMMON = {"type", "title", "notes", "source"}
KEYS = {
    "title": {"subtitle"}, "section": {"subtitle"}, "bullets": {"bullets"}, "kpis": {"kpis", "bullets"},
    "chart": {"chart", "categories", "series", "x_title", "y_title", "number_format", "data_labels", "bullets", "data"},
    "image": {"image", "caption", "bullets"}, "table": {"columns", "rows", "formats", "data"},
    "two_column": {"left", "right"}, "comparison": {"columns"}, "callout": {"text", "attribution"}, "closing": {"bullets", "subtitle"},
}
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
    if p.is_absolute() or p.drive or raw.startswith("/"):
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
    if spec.get("theme", "light") not in THEMES:
        errs.append(f'"theme" must be one of: {", ".join(THEMES)}')
    if "accent" in spec and not re.fullmatch(r"#?[0-9A-Fa-f]{6}", str(spec["accent"])):
        errs.append('"accent" must be a hex colour such as "#B9571F"')
    slides = spec.get("slides")
    if not isinstance(slides, list) or not slides:
        return errs + ['"slides" must be a non-empty list']
    if len(slides) > 40:
        errs.append(f"{len(slides)} slides is too many for one deck (limit 40); a readout is usually 6 to 10")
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
        if t != "callout" and (not isinstance(s.get("title"), str) or not s["title"].strip()):
            errs.append(f'{where}: "title" is required' + (" (state the slide's message)" if t in ("chart", "image", "table", "kpis") else ""))
        if t in ("bullets", "closing") and (t == "bullets" or "bullets" in s):
            _bullets_ok(s.get("bullets"), where, errs)
        if "bullets" in s and t in ("chart", "image", "kpis"):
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


def fit_size(text: str, width_in: float, max_lines: int, sizes: tuple) -> tuple[int, str, bool]:
    """Largest font size from `sizes` at which `text` fits `max_lines` in a box `width_in` wide; when even the
    smallest does not fit, the text is cut. Returns (size, text, was_cut). Average glyph width ≈ 0.5 em."""
    text = " ".join(str(text).split())
    for size in sizes:
        per_line = max(8, int(width_in * 72 / (size * 0.52)))
        if len(text) <= per_line * max_lines:
            return size, text, False
    size = sizes[-1]
    room = max(8, int(width_in * 72 / (size * 0.52))) * max_lines
    return size, text[: room - 1].rstrip() + "…", True


class Deck:
    def __init__(self, spec: dict, workspace: Path):
        self.spec, self.ws = spec, workspace
        self.t = dict(THEMES[spec.get("theme", "light")])
        if spec.get("accent"):
            self.t["accent"] = str(spec["accent"]).lstrip("#").upper()
        self.palette = [self.t["accent"], *SERIES]
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self.blank = self.prs.slide_layouts[6]
        self.warnings: list[str] = []
        self.n = 0

    # -- basics
    def slide(self, bg: str | None = None):
        s = self.prs.slides.add_slide(self.blank)
        fill = s.background.fill
        fill.solid()
        fill.fore_color.rgb = rgb(bg or self.t["bg"])
        self.n += 1
        return s

    def rect(self, s, x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE, line=None):
        r = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        r.fill.solid()
        r.fill.fore_color.rgb = rgb(color)
        if line:
            r.line.color.rgb = rgb(line)
            r.line.width = Pt(0.75)
        else:
            r.line.fill.background()
        r.shadow.inherit = False
        if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            r.adjustments[0] = 0.06
        return r

    def text(self, s, x, y, w, h, text, size=14, color=None, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
             font=None, italic=False, spacing=1.08):
        box = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = box.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
        tf.vertical_anchor = anchor
        p = tf.paragraphs[0]
        p.alignment = align
        p.line_spacing = spacing
        r = p.add_run()
        r.text = str(text)
        f = r.font
        f.size, f.bold, f.italic = Pt(size), bold and not font, italic
        f.name = font or (FONT_BOLD if bold else FONT)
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
            mark.font.size, mark.font.name = Pt(size if lv == 0 else size - 2), FONT
            mark.font.color.rgb = rgb(self.t["accent"] if lv == 0 else self.t["faint"])
            r = p.add_run()
            r.text = " ".join(str(t).split())
            r.font.size, r.font.name = Pt(size if lv == 0 else size - 2), FONT
            r.font.color.rgb = rgb((color or self.t["fg"]) if lv == 0 else self.t["muted"])
            tabs = pPr.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tabLst", {})
            tab = tabs.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tab", {"pos": str(int(left)), "algn": "l"})
            tabs.append(tab)
            pPr.append(tabs)
        return box

    def header(self, s, title: str, source: str | None = None):
        """The title in its fixed place, the footer, the slide number, an optional source line."""
        self.rect(s, MX, TITLE_Y - 0.16, 0.62, 0.065, self.t["accent"])
        size, text, cut = fit_size(title, CW, 2, (28, 26, 24, 22, 20))
        if cut:
            self.warnings.append(f"slide {self.n}: the title was too long and was shortened; aim for under 90 characters")
        self.text(s, MX, TITLE_Y, CW, TITLE_H, text, size=size, bold=True, anchor=MSO_ANCHOR.TOP, spacing=1.0)
        self.footer(s, source)

    def footer(self, s, source: str | None = None, color: str | None = None):
        c = color or self.t["faint"]
        foot = self.spec.get("footer") or self.spec.get("title", "")
        self.text(s, MX, FOOT_Y, CW - 1.2, 0.26, fit_size(foot, CW - 1.2, 1, (10,))[1], size=10, color=c)
        self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=c, align=PP_ALIGN.RIGHT)
        if source:
            self.text(s, MX, FOOT_Y - 0.3, CW, 0.24, "Source: " + fit_size(source, CW, 1, (9,))[1], size=9, color=c, italic=True)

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

    # -- slide types
    def s_title(self, d: dict):
        s = self.slide()
        self.rect(s, 0, 0, 0.42, H, self.t["accent"])
        size, text, _ = fit_size(d["title"], W - 2.2, 3, (44, 40, 36, 32, 28))
        self.text(s, 1.1, 2.15, W - 2.2, 2.3, text, size=size, bold=True, anchor=MSO_ANCHOR.BOTTOM, spacing=0.98)
        sub = d.get("subtitle") or self.spec.get("subtitle")
        if sub:
            self.text(s, 1.1, 4.62, W - 2.2, 1.0, fit_size(sub, W - 2.2, 2, (20, 18, 16))[1], size=20, color=self.t["muted"])
        meta = "  ·  ".join(str(x) for x in (self.spec.get("author"), self.spec.get("date")) if x)
        if meta:
            self.text(s, 1.1, 6.55, W - 2.2, 0.3, meta, size=12, color=self.t["faint"])
        return s

    def s_section(self, d: dict):
        s = self.slide(self.t["accent"])
        size, text, _ = fit_size(d["title"], W - 2.4, 2, (40, 36, 32, 28))
        self.text(s, 1.2, 2.6, W - 2.4, 1.7, text, size=size, bold=True, color=self.t["on_accent"], anchor=MSO_ANCHOR.BOTTOM, spacing=1.0)
        if d.get("subtitle"):
            self.text(s, 1.2, 4.45, W - 2.4, 0.9, fit_size(d["subtitle"], W - 2.4, 2, (18,))[1], size=18, color=self.t["on_accent"])
        self.text(s, W - MX - 1.0, FOOT_Y, 1.0, 0.26, str(self.n), size=10, color=self.t["on_accent"], align=PP_ALIGN.RIGHT)
        return s

    def s_bullets(self, d: dict):
        s = self.slide()
        self.header(s, d["title"], d.get("source"))
        self.bullets(s, MX, BODY_Y, CW * 0.86, self.body_height(d), d["bullets"], size=20)
        return s

    def s_closing(self, d: dict):
        s = self.slide()
        self.rect(s, 0, 0, 0.42, H, self.t["accent"])
        self.text(s, 1.1, 0.9, W - 2.2, 1.1, fit_size(d["title"], W - 2.2, 2, (34, 30, 26))[1], size=34, bold=True)
        y = 2.15
        if d.get("subtitle"):
            self.text(s, 1.1, y, W - 2.2, 0.6, fit_size(d["subtitle"], W - 2.2, 2, (18,))[1], size=18, color=self.t["muted"])
            y += 0.8
        if d.get("bullets"):
            self.bullets(s, 1.1, y, W - 2.6, 6.5 - y, d["bullets"], size=20)
        self.footer(s)
        return s

    def s_kpis(self, d: dict):
        s = self.slide()
        self.header(s, d["title"], d.get("source"))
        k = d["kpis"]
        gap = 0.28
        cw = (CW - gap * (len(k) - 1)) / len(k)
        ch = 2.35
        for i, item in enumerate(k):
            x = MX + i * (cw + gap)
            self.rect(s, x, BODY_Y, cw, ch, self.t["panel"], MSO_SHAPE.ROUNDED_RECTANGLE)
            self.rect(s, x, BODY_Y, 0.07, ch, self.t["accent"])
            self.text(s, x + 0.3, BODY_Y + 0.26, cw - 0.5, 0.32, fit_size(str(item["label"]).upper(), cw - 0.5, 1, (12, 11, 10))[1],
                      size=12, color=self.t["muted"], bold=True)
            vsize, vtext, _ = fit_size(str(item["value"]), cw - 0.5, 1, (44, 40, 36, 32, 28, 24))
            self.text(s, x + 0.3, BODY_Y + 0.62, cw - 0.5, 0.95, vtext, size=vsize, bold=True, anchor=MSO_ANCHOR.MIDDLE)
            if item.get("delta") not in (None, ""):
                trend = item.get("trend") or ("down" if str(item["delta"]).strip().startswith(("-", "−", "(")) else "up")
                good = item.get("good", trend == "up")
                arrow = {"up": "▲ ", "down": "▼ ", "flat": "■ "}.get(trend, "")
                color = self.t["muted"] if trend == "flat" else (self.t["good"] if good else self.t["bad"])
                self.text(s, x + 0.3, BODY_Y + 1.6, cw - 0.5, 0.3, arrow + str(item["delta"]), size=14, color=color, bold=True)
            if item.get("note"):
                self.text(s, x + 0.3, BODY_Y + 1.92, cw - 0.5, 0.34, fit_size(item["note"], cw - 0.5, 1, (11, 10))[1], size=11, color=self.t["faint"])
        if d.get("bullets"):
            y = BODY_Y + ch + 0.42
            self.bullets(s, MX, y, CW * 0.9, BODY_BOTTOM - y - (0.3 if d.get("source") else 0), d["bullets"], size=17)
        return s

    def chart_shape(self, s, d: dict, x, y, w, h):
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
        ch.font.size, ch.font.name = Pt(12), FONT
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
                    run.font.size, run.font.bold, run.font.name = Pt(11), False, FONT
                    run.font.color.rgb = rgb(self.t["muted"])
        return frame

    def s_chart(self, d: dict):
        s = self.slide()
        self.header(s, d["title"], d.get("source"))
        h = self.body_height(d)
        if d.get("bullets"):
            cw = CW * 0.66
            self.chart_shape(s, d, MX, BODY_Y, cw, h)
            self.side_panel(s, MX + cw + 0.3, BODY_Y, CW - cw - 0.3, h, d["bullets"])
        else:
            self.chart_shape(s, d, MX, BODY_Y, CW, h)
        return s

    def side_panel(self, s, x, y, w, h, bullets):
        self.rect(s, x, y, w, h, self.t["panel"], MSO_SHAPE.ROUNDED_RECTANGLE)
        self.bullets(s, x + 0.28, y + 0.3, w - 0.56, h - 0.6, bullets, size=15)

    def s_image(self, d: dict):
        s = self.slide()
        self.header(s, d["title"], d.get("source"))
        h = self.body_height(d) - (0.36 if d.get("caption") else 0)
        w = CW * 0.66 if d.get("bullets") else CW
        pic = self.picture(s, d["image"], MX, BODY_Y, w, h)
        if d.get("caption"):
            self.text(s, MX, BODY_Y + h + 0.08, w, 0.28, fit_size(d["caption"], w, 1, (11,))[1], size=11, color=self.t["faint"], italic=True,
                      align=PP_ALIGN.LEFT if d.get("bullets") else PP_ALIGN.CENTER)
        if d.get("bullets"):
            self.side_panel(s, MX + w + 0.3, BODY_Y, CW - w - 0.3, self.body_height(d), d["bullets"])
        return pic and s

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
                run.text = str(cols[c]) if r == 0 else fit_size(cells[r - 1][c], w * widths[c] / total - 0.24, 2, (size,))[1]
                run.font.size, run.font.name = Pt(size), (FONT_BOLD if r == 0 else FONT)
                run.font.bold = False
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
            self.header(s, d["title"] + (f" ({i + 1} of {len(pages)})" if len(pages) > 1 else ""), d.get("source"))
            self.table_shape(s, cols, page, MX, BODY_Y, CW, self.body_height(d), d.get("formats"))
            self.notes(s, d)
            last = s
        return last

    def block(self, s, b: dict, x, y, w, h):
        if b.get("heading"):
            self.text(s, x, y, w, 0.4, fit_size(b["heading"], w, 1, (17, 15))[1], size=17, bold=True, color=self.t["accent"])
            y, h = y + 0.55, h - 0.55
        if "image" in b:
            cap = 0.34 if b.get("caption") else 0
            self.picture(s, b["image"], x, y, w, h - cap)
            if cap:
                self.text(s, x, y + h - cap + 0.06, w, 0.28, fit_size(b["caption"], w, 1, (11,))[1], size=11, color=self.t["faint"], italic=True)
        elif "bullets" in b:
            self.bullets(s, x, y, w, h, b["bullets"], size=17)
        else:
            size, text, cut = fit_size(b["text"], w, int(h / 0.36), (17, 16, 15, 14, 13))
            if cut:
                self.warnings.append(f"slide {self.n}: a text block was too long and was shortened")
            self.text(s, x, y, w, h, text, size=size, spacing=1.2)

    def s_two_column(self, d: dict):
        s = self.slide()
        self.header(s, d["title"], d.get("source"))
        gap = 0.5
        w = (CW - gap) / 2
        h = self.body_height(d)
        self.block(s, d["left"], MX, BODY_Y, w, h)
        self.block(s, d["right"], MX + w + gap, BODY_Y, w, h)
        return s

    def s_comparison(self, d: dict):
        s = self.slide()
        self.header(s, d["title"], d.get("source"))
        cols = d["columns"]
        gap = 0.3
        w = (CW - gap * (len(cols) - 1)) / len(cols)
        h = self.body_height(d)
        for i, c in enumerate(cols):
            x = MX + i * (w + gap)
            self.rect(s, x, BODY_Y, w, h, self.t["panel"], MSO_SHAPE.ROUNDED_RECTANGLE)
            self.rect(s, x, BODY_Y, w, 0.07, self.palette[i % len(self.palette)])
            self.text(s, x + 0.3, BODY_Y + 0.3, w - 0.6, 0.5, fit_size(c["heading"], w - 0.6, 1, (19, 17, 15))[1], size=19, bold=True)
            self.bullets(s, x + 0.3, BODY_Y + 0.98, w - 0.6, h - 1.25, c["bullets"], size=15)
        return s

    def s_callout(self, d: dict):
        s = self.slide()
        if d.get("title"):
            self.header(s, d["title"], d.get("source"))
        else:
            self.footer(s, d.get("source"))
        y = 2.2 if d.get("title") else 1.7
        size, text, cut = fit_size(d["text"], W - 3.2, 5, (34, 30, 27, 24, 21))
        if cut:
            self.warnings.append(f"slide {self.n}: the callout text was shortened; a callout is one sentence")
        self.rect(s, 1.25, y, 0.09, 3.1, self.t["accent"])
        self.text(s, 1.65, y, W - 3.2, 3.1, text, size=size, bold=True, anchor=MSO_ANCHOR.MIDDLE, spacing=1.12)
        if d.get("attribution"):
            self.text(s, 1.65, y + 3.3, W - 3.2, 0.4, "— " + str(d["attribution"]), size=14, color=self.t["muted"])
        return s

    def build(self) -> None:
        for d in self.spec["slides"]:
            s = getattr(self, "s_" + d["type"])(d)
            if d["type"] != "table" and s is not None and s is not True:
                self.notes(s, d)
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
            "slides": len(deck.prs.slides), "warnings": deck.warnings}


def deck_schema() -> dict:
    block = {"type": "object", "description": 'one of "bullets", "image" (workspace PNG/JPG) or "text"; optional "heading", "caption"'}
    bullets = {"type": "array", "items": {"oneOf": [{"type": "string"}, {"type": "object", "properties": {"text": {"type": "string"}, "sub": {"type": "array"}}}]}}
    return {
        "type": "object", "required": ["title", "slides"],
        "properties": {
            "title": {"type": "string"}, "subtitle": {"type": "string"}, "author": {"type": "string"}, "date": {"type": "string"},
            "theme": {"enum": list(THEMES)}, "accent": {"type": "string", "description": "hex colour, e.g. #B9571F"},
            "footer": {"type": "string"},
            "slides": {"type": "array", "items": {"type": "object", "required": ["type"], "properties": {
                "type": {"enum": list(SLIDE_TYPES)}, "title": {"type": "string"}, "notes": {"type": "string"}, "source": {"type": "string"},
                "subtitle": {"type": "string"}, "bullets": bullets,
                "kpis": {"type": "array", "items": {"type": "object", "required": ["label", "value"], "properties": {
                    "label": {}, "value": {}, "delta": {}, "trend": {"enum": ["up", "down", "flat"]}, "good": {"type": "boolean"}, "note": {}}}},
                "chart": {"enum": list(CHART_TYPES)}, "categories": {"type": "array"},
                "series": {"type": "array", "items": {"type": "object", "properties": {"name": {}, "values": {"type": "array"}, "points": {"type": "array"}}}},
                "x_title": {}, "y_title": {}, "number_format": {"description": 'e.g. "#,##0", "#,##0.0", "0%"'}, "data_labels": {"type": "boolean"},
                "data": {"type": "object", "description": 'chart: {"file", "category", "series": [...]}; table: {"file", "columns"?, "limit"?}'},
                "image": {"type": "string"}, "caption": {"type": "string"},
                "columns": {"type": "array", "description": "table: column names; comparison: [{heading, bullets}]"},
                "rows": {"type": "array"}, "formats": {"type": "object"}, "left": block, "right": block,
                "text": {"type": "string"}, "attribution": {"type": "string"}}}},
        },
    }


GUIDE = """\
# Decks

Write a JSON spec, then `da deck build <spec.json> --pdf`. The generator does layout, fonts, colours and charts.
`da deck check <spec.json>` validates without building. Paths are workspace paths (outputs/…).

Top level: "title", "subtitle", "author", "date", "theme" ("light" | "dark"), "footer", "slides": [ … ]
Every slide: "type", "title" (state the message, not the topic), optional "notes" (speaker notes), "source".

| type | fields |
|---|---|
| title | subtitle |
| section | subtitle (a divider between parts) |
| bullets | bullets: ["…", {"text": "…", "sub": ["…"]}]  (at most 6) |
| kpis | kpis: 2 to 5 of {"label", "value", "delta", "trend": "up|down|flat", "good": true|false, "note"}; optional bullets |
| chart | chart: column | stacked_column | bar | stacked_bar | line | area | pie | doughnut | scatter; categories: […]; series: [{"name", "values": […]}]; x_title, y_title, number_format ("#,##0", "0.0%"), bullets (commentary beside the chart). Or data: {"file": "outputs/x.csv", "category": "col", "series": ["col", …]} |
| image | image: "outputs/chart.png" (a seaborn chart or a Power BI capture), caption, bullets |
| table | columns: […], rows: [[…]], formats: {"col": "#,##0.0"}. Or data: {"file": "…", "columns": […], "limit": 12} |
| two_column | left, right: each {"heading", and one of "bullets" | "image" | "text"} |
| comparison | columns: 2 or 3 of {"heading", "bullets": […]} |
| callout | text (one sentence), attribution |
| closing | bullets (next steps), subtitle |

Rules for a deck worth presenting
1. One message per slide, and the title says it: "East fee income fell 24% in June", not "East region".
2. Every number has a unit, a period and something to compare with (target, last period, another region).
3. A readout is 6 to 10 slides: title, the answer (kpis or callout), the evidence (charts, one table), what to do (closing).
Charts built from "series" are native PowerPoint charts the user can edit; use "image" for seaborn or Power BI pictures.

Example
{"title": "Fee income review, 2026 H1", "author": "Analytics", "date": "July 2026", "slides": [
 {"type": "title", "title": "Fee income review, 2026 H1", "subtitle": "Where we stand against target"},
 {"type": "kpis", "title": "West carries the half; East is slipping", "kpis": [
   {"label": "Fee income", "value": "1.80M", "delta": "+6.1% vs target", "trend": "up"},
   {"label": "East, June vs May", "value": "-24%", "delta": "third monthly fall", "trend": "down"}]},
 {"type": "chart", "title": "West earns twice any other region", "chart": "bar", "categories": ["West", "East", "North"],
  "series": [{"name": "Fee income", "values": [768609, 362187, 322167]}], "number_format": "#,##0", "source": "Core banking, posted fees"},
 {"type": "image", "title": "East has declined every month since March", "image": "outputs/east_trend.png"},
 {"type": "closing", "title": "Next steps", "bullets": ["Review East pricing by 31 July", "Add the three missing branches to the master"]}]}
"""


def deck_guide() -> str:
    return GUIDE
