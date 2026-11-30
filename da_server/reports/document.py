"""Long documents: reports, papers, proposals, manuals of tens of pages.

A language model cannot write forty pages in one answer, and should not try: it loses the thread, repeats itself
and cannot revise one part without rewriting the rest. So a long document here is a *project*:

    documents/<name>/document.json        title, author, look, and the outline: an ordered list of sections
    documents/<name>/sections/NN-<id>.md  one Markdown file per section, written one at a time

`build` assembles the sections into one document — a cover, a table of contents, numbered headings, numbered
figures and tables with captions, cross-references, callouts, notes, running page numbers — and writes it as Word
(.docx), as a self-contained web page (.html) and, where Word or LibreOffice is installed, as PDF. A single
Markdown file builds the same way, for something shorter.

Markdown, with these additions (all optional):

    ![Fee income by month](outputs/trend.png){#fig:trend width=80%}      a numbered figure
    Table: Fee income by region {#tbl:regions}                           a caption for the table below it
    ::: table outputs/regions.csv                                        a table taken from a file or a table
    caption: Fee income by region
    columns: region, fee_income
    formats: fee_income=#,##0
    :::
    ::: kpis                                                             a row of headline figures
    Fee income | ₹1.80M | +6.1% vs target
    :::
    > **Note:** …        > **Warning:** …        > **Key point:** …      callouts
    As @fig:trend shows … see @tbl:regions and @sec:method               references, numbered at build time
    {{fee_income}} or {{fee_income|#,##0}}                               a value from the document's data
    A claim.[^1]   and later   [^1]: Its source.                         notes
    \\pagebreak
"""
from __future__ import annotations

import base64
import html as html_lib
import json
import math
import re
import time
from pathlib import Path

from . import deck_themes as themes
from .deck import inside, load_rows, num, pretty

KINDS = ("report", "paper", "proposal", "manual", "memo", "brief")
PAGES = {"A4": (8.27, 11.69), "Letter": (8.5, 11.0)}
MARGINS = {"normal": 1.0, "narrow": 0.75, "wide": 1.25}
CALLOUTS = {"note": "Note", "warning": "Warning", "key": "Key point", "tip": "Tip", "important": "Important"}
SLUG = re.compile(r"[^a-z0-9]+")
STYLE_KEYS = {"theme", "page", "margins", "font_size", "numbered", "toc", "cover", "header", "footer"}
META_KEYS = {"title", "subtitle", "author", "date", "kind", "style", "sections", "data", "data_file", "abstract", "confidential"}


class DocumentError(ValueError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


def slug(text: str, limit: int = 40) -> str:
    s = SLUG.sub("-", str(text).lower()).strip("-")[:limit].strip("-")
    return s or "section"


def words(text: str) -> int:
    """Words of prose in a section file: comments, directives' settings, code and table rules do not count."""
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"^:::.*?^:::\s*$", " ", text, flags=re.S | re.M)
    text = re.sub(r"^\s*\|?[\s:|-]{3,}\|?\s*$", " ", text, flags=re.M)
    return len(re.findall(r"[A-Za-z0-9][\w'’%.,-]*", text))


# ====================================================================== Markdown (the subset a report needs)
_INLINE = re.compile(r"\*\*(.+?)\*\*|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|\[\^([\w-]+)\]|@(fig|tbl|sec):([\w-]+)")
_HEAD = re.compile(r"^(#{1,4})\s+(.*?)\s*(?:\{#(?:sec:)?([\w-]+)\})?\s*#*\s*$")
_IMG = re.compile(r"^!\[(.*?)\]\(([^)]+?)\)\s*(?:\{([^}]*)\})?\s*$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_CAPTION = re.compile(r"^Table:\s*(.*?)\s*(?:\{#(?:tbl:)?([\w-]+)\})?\s*$", re.I)
_NOTE_DEF = re.compile(r"^\[\^([\w-]+)\]:\s*(.*)$")
_VAR = re.compile(r"\{\{\s*([\w.]+)\s*(?:\|\s*([^}]+?)\s*)?\}\}")
_CALLOUT = re.compile(r"^(?:\*\*(Note|Warning|Key point|Tip|Important)\s*:?\*\*:?|\[!(NOTE|WARNING|KEY|TIP|IMPORTANT)\])\s*(.*)$", re.I)


def fmt_value(v, f: str | None) -> str:
    """A value as text in a number format like "#,##0", "#,##0.0", "0.0%" (percent formats take a fraction)."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return ""
        f = (f or "").strip()
        dec = len(f.split(".")[1].rstrip("%").rstrip()) if "." in f else 0
        if "%" in f:
            return f"{v:.{dec}%}"
        if f:
            return f"{v:,.{dec}f}" if "," in f else f"{v:.{dec}f}"
        return f"{v:,.2f}" if isinstance(v, float) and not float(v).is_integer() else f"{v:,.0f}"
    return str(v)


def inlines(text: str, b: bool = False, i: bool = False) -> list[dict]:
    """A line of Markdown as runs: {"text", "b", "i"} · {"text", "code"} · {"text", "href"} · {"note": id} · {"ref": "fig:id"}."""
    out: list[dict] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append({"text": text[pos:m.start()], "b": b, "i": i})
        if m.group(1) is not None:
            out += inlines(m.group(1), True, i)
        elif m.group(2) is not None:
            out += inlines(m.group(2), b, True)
        elif m.group(3) is not None:
            out.append({"text": m.group(3), "code": True})
        elif m.group(4) is not None:
            out.append({"text": m.group(4), "href": m.group(5), "b": b, "i": i})
        elif m.group(6) is not None:
            out.append({"note": m.group(6)})
        else:
            out.append({"ref": f"{m.group(7)}:{m.group(8)}"})
        pos = m.end()
    if pos < len(text):
        out.append({"text": text[pos:], "b": b, "i": i})
    return out


def _settings(lines: list[str]) -> tuple[dict, list[str]]:
    """`key: value` lines at the top of a directive, then whatever else is in it."""
    conf, rest = {}, []
    for ln in lines:
        m = re.match(r"^\s*([a-z_]+)\s*:\s*(.*)$", ln)
        if m and not rest:
            conf[m.group(1)] = m.group(2).strip()
        elif ln.strip():
            rest.append(ln)
    return conf, rest


def _row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(md: str, notes: dict[str, str] | None = None) -> list[dict]:
    """Markdown into blocks. Types: h, p, list, table, datatable, fig, callout, quote, code, kpis, pagebreak, rule."""
    notes = notes if notes is not None else {}
    md = re.sub(r"<!--.*?-->", "", md.replace("\r\n", "\n"), flags=re.S)
    lines = md.split("\n")
    blocks: list[dict] = []
    para: list[str] = []
    caption: tuple[str, str | None] | None = None
    i = 0

    def flush():
        if para:
            blocks.append({"t": "p", "runs": inlines(" ".join(s.strip() for s in para))})
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            blocks.append({"t": "code", "text": "\n".join(lines[i + 1:j]), "lang": s[3:].strip()})
            i = j + 1
            continue
        if s.startswith(":::") and len(s) > 3:
            flush()
            kind, _, arg = s[3:].strip().partition(" ")
            j = i + 1
            while j < len(lines) and lines[j].strip() != ":::":
                j += 1
            body = lines[i + 1:j]
            kind = kind.lower()
            if kind == "table":
                conf, _ = _settings(body)
                blocks.append({"t": "datatable", "source": arg.strip() or conf.get("source", ""), "caption": conf.get("caption", ""),
                               "id": conf.get("id"), "columns": [c.strip() for c in conf.get("columns", "").split(",") if c.strip()],
                               "limit": int(conf["limit"]) if str(conf.get("limit", "")).isdigit() else None,
                               "formats": dict(p.split("=", 1) for p in re.split(r"\s*;\s*", conf.get("formats", "")) if "=" in p)})
            elif kind == "kpis":
                items = []
                for ln in body:
                    cells = _row(ln)
                    if len(cells) >= 2 and cells[0]:
                        items.append({"label": cells[0], "value": cells[1], "delta": cells[2] if len(cells) > 2 else ""})
                blocks.append({"t": "kpis", "items": items[:5]})
            elif kind in CALLOUTS:
                blocks.append({"t": "callout", "kind": kind, "paras": [inlines(p.strip().replace("\n", " ")) for p in re.split(r"\n\s*\n", "\n".join(body)) if p.strip()]})
            else:
                blocks.append({"t": "p", "runs": inlines(" ".join(x.strip() for x in body))})
            i = j + 1
            continue
        if not s:
            flush()
            i += 1
            continue
        if s in ("\\pagebreak", "---pagebreak---", "\\newpage"):
            flush()
            blocks.append({"t": "pagebreak"})
            i += 1
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            flush()
            blocks.append({"t": "rule"})
            i += 1
            continue
        m = _NOTE_DEF.match(s)
        if m:
            flush()
            notes[m.group(1)] = m.group(2)
            i += 1
            continue
        m = _HEAD.match(s)
        if m:
            flush()
            blocks.append({"t": "h", "level": len(m.group(1)), "text": m.group(2), "id": m.group(3)})
            i += 1
            continue
        m = _CAPTION.match(s)
        if m and (i + 1 < len(lines) and lines[i + 1].lstrip().startswith("|") or blocks and blocks[-1]["t"] == "table" and not blocks[-1].get("caption")):
            flush()
            if blocks and blocks[-1]["t"] == "table" and not blocks[-1].get("caption") and not (i + 1 < len(lines) and lines[i + 1].lstrip().startswith("|")):
                blocks[-1]["caption"], blocks[-1]["id"] = m.group(1), m.group(2)
            else:
                caption = (m.group(1), m.group(2))
            i += 1
            continue
        m = _IMG.match(s)
        if m:
            flush()
            attrs = m.group(3) or ""
            fid = re.search(r"#(?:fig:)?([\w-]+)", attrs)
            width = re.search(r"width\s*=\s*(\d+)\s*%?", attrs)
            blocks.append({"t": "fig", "caption": m.group(1), "path": m.group(2).strip(), "id": fid.group(1) if fid else None,
                           "width": min(100, int(width.group(1))) if width else None})
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.fullmatch(r"\|?[\s:|-]+\|?", lines[i + 1].strip()) and "-" in lines[i + 1]:
            flush()
            head = _row(s)
            aligns = ["right" if c.strip().endswith(":") and not c.strip().startswith(":") else "left" for c in _row(lines[i + 1])]
            j = i + 2
            rows = []
            while j < len(lines) and lines[j].strip().startswith("|"):
                r = _row(lines[j])
                rows.append((r + [""] * len(head))[:len(head)])
                j += 1
            blocks.append({"t": "table", "columns": head, "rows": rows, "aligns": aligns, "caption": caption[0] if caption else "",
                           "id": caption[1] if caption else None})
            caption = None
            i = j
            continue
        if s.startswith(">"):
            flush()
            j = i
            quote = []
            while j < len(lines) and lines[j].strip().startswith(">"):
                quote.append(lines[j].strip()[1:].strip())
                j += 1
            text = "\n".join(quote).strip()
            m = _CALLOUT.match(text.split("\n", 1)[0])
            if m:
                kind = (m.group(1) or m.group(2)).lower().replace(" point", "")
                body = (m.group(3) + ("\n" + text.split("\n", 1)[1] if "\n" in text else "")).strip()
                blocks.append({"t": "callout", "kind": kind if kind in CALLOUTS else "note",
                               "paras": [inlines(p.replace("\n", " ").strip()) for p in re.split(r"\n\s*\n", body) if p.strip()]})
            else:
                blocks.append({"t": "quote", "runs": inlines(text.replace("\n", " "))})
            i = j
            continue
        m = _ITEM.match(line)
        if m:
            flush()
            items = []
            ordered = m.group(2)[0].isdigit()
            j = i
            while j < len(lines):
                mm = _ITEM.match(lines[j])
                if mm:
                    items.append([min(2, len(mm.group(1).replace("\t", "    ")) // 2), mm.group(2)[0].isdigit(), mm.group(3)])
                elif lines[j].strip() and lines[j].startswith((" ", "\t")) and items:
                    items[-1][2] += " " + lines[j].strip()
                else:
                    break
                j += 1
            blocks.append({"t": "list", "ordered": ordered, "items": [{"level": lv, "ordered": o, "runs": inlines(t)} for lv, o, t in items]})
            i = j
            continue
        para.append(line)
        i += 1
    flush()
    return blocks


# ====================================================================== projects
def project_dir(workspace: Path, name: str) -> Path:
    return inside(workspace, f"documents/{slug(name, 60)}")


def parse_outline(outline: str) -> list[dict]:
    """"Executive summary: the finding in a page (~300 words) | Findings > By region | Appendix: Data sources" into
    section records. `A > B` puts B under A; "Appendix:" marks an appendix; "(~N words)" sets a length to aim for."""
    out: list[dict] = []
    seen: set[str] = set()
    parents: dict[str, str] = {}
    for raw in [p.strip() for p in re.split(r"\s*\|\s*|\n+", outline or "") if p.strip()]:
        target = None
        m = re.search(r"\(\s*~?\s*(\d{2,5})\s*words?\s*\)", raw, re.I)
        if m:
            target = int(m.group(1))
            raw = (raw[:m.start()] + raw[m.end():]).strip()
        appendix = bool(re.match(r"appendix\s*:\s*", raw, re.I))
        raw = re.sub(r"^appendix\s*:\s*", "", raw, flags=re.I)
        path, _, brief = raw.partition(":")
        parts = [p.strip() for p in path.split(">") if p.strip()]
        if not parts:
            continue
        for depth, title in enumerate(parts[:2]):
            key = " > ".join(parts[:depth + 1]).lower()
            last = depth == len(parts[:2]) - 1
            if key in parents and not last:               # "Findings > A | Findings > B": one Findings holds both
                continue
            sid = base = slug(title)
            n = 2
            while sid in seen:
                sid, n = f"{base}-{n}", n + 1
            seen.add(sid)
            parents[key] = sid
            out.append({"id": sid, "title": title, "level": depth + 1, "brief": brief.strip() if last else "",
                        "words": target if last else None, "appendix": appendix})
    return out


def new_project(workspace: Path, name: str, title: str, outline: str, subtitle: str = "", author: str = "", kind: str = "report",
                theme: str = "light") -> dict:
    folder = project_dir(workspace, name)
    if (folder / "document.json").exists():
        raise DocumentError(f"there is already a document '{folder.name}'", f"da document status {folder.name}, or pick another name")
    sections = parse_outline(outline)
    if len(sections) < 2:
        raise DocumentError("a long document needs an outline of at least two sections",
                            '--outline "Executive summary: the answer in a page | Background | Findings > By region | Recommendations"')
    if kind not in KINDS:
        raise DocumentError(f"kind must be one of: {', '.join(KINDS)}")
    if theme not in themes.THEMES:
        raise DocumentError(f"theme must be one of: {', '.join(themes.THEMES)}")
    (folder / "sections").mkdir(parents=True, exist_ok=True)
    for n, s in enumerate(sections, 1):
        s["file"] = f"sections/{n:02d}-{s['id']}.md"
        aim = f" Aim for about {s['words']} words." if s.get("words") else ""
        (folder / s["file"]).write_text(f"<!-- {s['title']}. {s['brief'] or 'Write this section.'}{aim}\n     Replace this comment with the text. "
                                        "Do not repeat the section's title: the builder adds it. Sub-headings start at #. -->\n", encoding="utf-8")
    meta = {"title": title.strip(), "subtitle": subtitle.strip(), "author": author.strip(), "date": time.strftime("%B %Y"), "kind": kind,
            "style": {"theme": theme, "page": "A4", "numbered": True, "toc": True, "cover": True}, "data": {}, "sections": sections}
    (folder / "document.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"folder": folder, "meta": meta}


def load_project(folder: Path) -> dict:
    f = folder / "document.json"
    if not f.is_file():
        raise DocumentError(f"there is no document '{folder.name}'", "da document new <name> --title … --outline …")
    try:
        meta = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        raise DocumentError(f"documents/{folder.name}/document.json is not valid JSON: {e}", "fix the quotes, commas and brackets") from None
    if not isinstance(meta, dict) or not isinstance(meta.get("sections"), list) or not meta.get("title"):
        raise DocumentError(f'documents/{folder.name}/document.json needs "title" and "sections"')
    return meta


def save_project(folder: Path, meta: dict) -> None:
    (folder / "document.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")


def status(folder: Path, meta: dict) -> list[dict]:
    out = []
    secs = meta["sections"]
    for n, s in enumerate(secs, 1):
        f = folder / s.get("file", "")
        text = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
        w = words(text)
        target = s.get("words")
        parent = n < len(secs) and secs[n].get("level", 1) > s.get("level", 1)
        state = ("group" if parent and w < 5 else "missing" if not f.is_file() else "empty" if w < 5
                 else "short" if target and w < 0.6 * target else "written")
        out.append({"n": n, "id": s["id"], "title": s["title"], "level": s.get("level", 1), "file": f"documents/{folder.name}/{s.get('file', '')}",
                    "words": w, "target": target, "state": state, "appendix": bool(s.get("appendix")), "brief": s.get("brief", "")})
    return out


def from_file(path: Path) -> tuple[dict, str]:
    """A single Markdown file as a document: optional front matter (`---` … `---` of key: value lines), then the text."""
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    meta: dict = {"style": {"toc": False, "cover": False, "numbered": False}}
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if m:
        for ln in m.group(1).split("\n"):
            k, sep, v = ln.partition(":")
            k, v = k.strip().lower(), v.strip().strip('"\'')
            if not sep or not k:
                continue
            if k in STYLE_KEYS:
                meta["style"][k] = {"true": True, "false": False, "yes": True, "no": False}.get(v.lower(), v)
            else:
                meta[k] = v
        text = text[m.end():]
    if not meta.get("title"):
        h = re.search(r"^#\s+(.+)$", text, re.M)
        meta["title"] = h.group(1).strip() if h else path.stem.replace("_", " ").replace("-", " ").title()
        if h and text[:h.start()].strip() == "":
            text = text[h.end():]                       # the first heading was the title: do not print it twice
    return meta, text


# ====================================================================== assembling
class Assembled:
    """Sections turned into one run of blocks, with numbers given to headings, figures and tables, references
    resolved, values filled in, and everything that could not be done listed in `problems`."""

    def __init__(self, workspace: Path, meta: dict, texts: list[tuple[dict | None, str]], table_loader=None):
        self.ws, self.meta = Path(workspace), meta
        self.style = {"theme": "light", "page": "A4", "margins": "normal", "font_size": 11, "numbered": True, "toc": True, "cover": True,
                      **(meta.get("style") or {})}
        self.theme = themes.resolve(self.style["theme"] if not themes.problems(self.style.get("theme")) else "light")
        self.problems: list[str] = []
        self.notes: dict[str, str] = {}
        self.note_order: list[str] = []
        self.refs: dict[str, str] = {}
        self.anchors: dict[str, str] = {}
        self.blocks: list[dict] = []
        self.toc: list[dict] = []
        self.loader = table_loader
        self.data = self._data()
        self.figures = self.tables = 0
        counters = [0, 0, 0, 0]
        appendix = 0
        numbered = bool(self.style.get("numbered"))
        raw: list[dict] = []
        for sec, text in texts:
            text = self._fill(text, sec["title"] if sec else "")
            base = 0
            if sec is not None:
                level = int(sec.get("level", 1))
                raw.append({"t": "h", "level": level, "text": sec["title"], "id": sec["id"], "appendix": bool(sec.get("appendix")), "section": True})
                base = level
            for b in parse(text, self.notes):
                if b["t"] == "h":
                    b["level"] = min(4, b["level"] + base)
                raw.append(b)
        in_appendix = False
        for b in raw:
            if b["t"] == "h":
                lv = b["level"]
                if b.get("appendix") and lv == 1:
                    in_appendix = True
                    appendix += 1
                    counters = [0, 0, 0, 0]
                    label = f"Appendix {chr(64 + appendix)}"
                    b["number"], b["label"] = chr(64 + appendix), f"{label}: {b['text']}"
                else:
                    if lv == 1 and b.get("section") and in_appendix and not b.get("appendix"):
                        in_appendix = False
                    counters[lv - 1] += 1
                    for k in range(lv, 4):
                        counters[k] = 0
                    nums = ".".join(str(c) for c in counters[:lv])
                    if in_appendix:
                        nums = chr(64 + appendix) + ("." + ".".join(str(c) for c in counters[1:lv]) if lv > 1 else "")
                    b["number"] = nums if numbered and lv <= 3 else ""
                    b["label"] = (f"{nums}  " if b["number"] else "") + b["text"]
                b["anchor"] = f"sec-{len(self.toc) + 1}"
                if b.get("id"):
                    self.refs[f"sec:{b['id']}"] = (f"Appendix {b['number']}" if in_appendix and lv == 1 else f"Section {b['number']}") if b["number"] else f"“{b['text']}”"
                    self.anchors[f"sec:{b['id']}"] = b["anchor"]
                if lv <= 3:
                    self.toc.append({"level": lv, "label": b["label"], "anchor": b["anchor"]})
            elif b["t"] == "fig":
                self.figures += 1
                b["n"], b["anchor"] = self.figures, f"fig-{self.figures}"
                if b.get("id"):
                    self.refs[f"fig:{b['id']}"], self.anchors[f"fig:{b['id']}"] = f"Figure {self.figures}", b["anchor"]
                try:
                    p = inside(self.ws, b["path"])
                    if not p.is_file():
                        raise ValueError(f"picture not found: {b['path']} (save the chart first)")
                    b["file"] = p
                except ValueError as e:
                    self.problems.append(str(e))
                    b["file"] = None
            elif b["t"] in ("table", "datatable"):
                if b["t"] == "datatable":
                    self._load_table(b)
                if b.get("caption"):
                    self.tables += 1
                    b["n"], b["anchor"] = self.tables, f"tbl-{self.tables}"
                    if b.get("id"):
                        self.refs[f"tbl:{b['id']}"], self.anchors[f"tbl:{b['id']}"] = f"Table {self.tables}", b["anchor"]
            self.blocks.append(b)
        self._resolve()

    def _data(self) -> dict:
        data = dict(self.meta.get("data") or {})
        if self.meta.get("data_file"):
            try:
                more = json.loads(inside(self.ws, self.meta["data_file"]).read_text(encoding="utf-8"))
                if isinstance(more, dict):
                    data = {**more, **data}
            except (OSError, ValueError) as e:
                self.problems.append(f"data_file {self.meta['data_file']} could not be read: {e}")
        return data

    def _lookup(self, key: str):
        cur = self.data
        for part in key.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return None
        return cur

    def _fill(self, text: str, where: str) -> str:
        def sub(m):
            v = self._lookup(m.group(1))
            if v is None:
                self.problems.append(f"{{{{{m.group(1)}}}}} is not in the document's data" + (f" (section “{where}”)" if where else "")
                                     + ': add it under "data" in document.json, or write the value')
                return m.group(0)
            return fmt_value(v, m.group(2))
        return _VAR.sub(sub, text)

    def _load_table(self, b: dict) -> None:
        src = b.get("source") or ""
        try:
            limit = int(b.get("limit") or 40)
            if re.search(r"\.(csv|tsv|txt|parquet|pq|xlsx|xlsm|json)$", src, re.I):
                cols, rows = load_rows(self.ws, src, limit + 1)
            elif self.loader is not None and re.fullmatch(r"[\w$]+(\.[\w$\"]+){1,2}", src):
                cols, rows = self.loader(src, limit + 1)
            else:
                raise ValueError(f"'{src}' is neither a data file in the workspace (outputs/x.csv) nor a table (cache.x, files.x)")
            if b.get("columns"):
                low = {c.lower(): i for i, c in enumerate(cols)}
                missing = [c for c in b["columns"] if c.lower() not in low]
                if missing:
                    raise ValueError(f"column(s) {missing} are not in {src}; it has: {', '.join(cols)}")
                idx = [low[c.lower()] for c in b["columns"]]
                cols, rows = [cols[k] for k in idx], [[r[k] for k in idx] for r in rows]
            b["truncated"] = len(rows) > limit
            rows = rows[:limit]
            fmts = {k.strip().lower(): v.strip() for k, v in (b.get("formats") or {}).items()}
            numeric = [any(isinstance(r[k], (int, float)) and not isinstance(r[k], bool) for r in rows) for k in range(len(cols))]
            b["columns_shown"] = [pretty(c) for c in cols]
            b["rows"] = [[fmt_value(v, fmts.get(cols[k].lower())) for k, v in enumerate(r)] for r in rows]
            b["aligns"] = ["right" if n else "left" for n in numeric]
            if b["truncated"]:
                b["caption"] = (b.get("caption") or src) + f" (first {limit} rows)"
        except Exception as e:                           # a file that does not parse, a table the engine does not know, …
            self.problems.append(f"table {src or '(no source)'}: {str(e).splitlines()[0][:240]}")
            b["columns_shown"], b["rows"], b["aligns"] = ["(table could not be read)"], [[str(e)[:200]]], ["left"]
        b["columns"] = b.pop("columns_shown")
        b["t"] = "table"

    def _resolve(self) -> None:
        def fix(runs: list[dict]) -> None:
            for r in runs:
                if "ref" in r:
                    key = r.pop("ref")
                    if key in self.refs:
                        r.update(text=self.refs[key], anchor=self.anchors.get(key))
                    else:
                        r["text"] = f"[{key}?]"
                        self.problems.append(f"@{key} points at nothing: give the figure, table or heading that id "
                                             + {"fig": "({#fig:" + key[4:] + "} after the picture)", "tbl": "(Table: … {#tbl:" + key[4:] + "})",
                                                "sec": "(# Heading {#" + key[4:] + "}, or a section's id from the outline)"}[key[:3]])
                elif "note" in r:
                    nid = r["note"]
                    if nid not in self.notes:
                        self.problems.append(f"[^{nid}] has no text: add a line “[^{nid}]: …”")
                        self.notes[nid] = "(missing)"
                    if nid not in self.note_order:
                        self.note_order.append(nid)
                    r["sup"] = str(self.note_order.index(nid) + 1)
        for b in self.blocks:
            if b["t"] in ("p", "quote"):
                fix(b["runs"])
            elif b["t"] == "list":
                for it in b["items"]:
                    fix(it["runs"])
            elif b["t"] == "callout":
                for p in b["paras"]:
                    fix(p)

    @property
    def word_count(self) -> int:
        def n(runs):
            return sum(len(str(r.get("text", "")).split()) for r in runs)
        total = 0
        for b in self.blocks:
            if b["t"] in ("p", "quote"):
                total += n(b["runs"])
            elif b["t"] == "list":
                total += sum(n(it["runs"]) for it in b["items"])
            elif b["t"] == "callout":
                total += sum(n(p) for p in b["paras"])
        return total


def assemble_project(workspace: Path, folder: Path, table_loader=None) -> Assembled:
    meta = load_project(folder)
    texts = []
    for s in meta["sections"]:
        f = folder / s.get("file", "")
        texts.append((s, f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""))
    a = Assembled(workspace, meta, texts, table_loader)
    for st in status(folder, meta):
        if st["state"] in ("missing", "empty"):
            a.problems.append(f"section {st['n']} “{st['title']}” is not written yet ({st['file']})")
    return a


def assemble_file(workspace: Path, path: Path, table_loader=None) -> Assembled:
    meta, text = from_file(path)
    return Assembled(workspace, meta, [(None, text)], table_loader)


# ====================================================================== Word
def write_docx(a: Assembled, out: Path) -> None:
    import docx
    from docx.enum.section import WD_ORIENT  # noqa: F401  (kept for landscape sections later)
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    c, fonts = a.theme["colors"], a.theme["fonts"]
    light = not themes.is_dark(c["bg"])
    ink = c["fg"] if light else "1F1D1A"                      # paper is white whatever the theme's ground is
    muted = c["muted"] if light else "5F5A54"
    accent = c["accent"] if themes.contrast(c["accent"], "FFFFFF") >= 3 else (c["accent2"] if themes.contrast(c["accent2"], "FFFFFF") >= 3 else "333333")
    panel = c["panel"] if light else "F3F1EC"
    rule = c["line"] if light else "D9D5CC"
    on_accent = "FFFFFF" if themes.contrast("FFFFFF", accent) >= themes.contrast("111111", accent) else "111111"
    size = float(a.style.get("font_size") or 11)
    doc = docx.Document()
    ids = iter(range(1, 100000))

    def rgbc(h):
        return RGBColor.from_string(h)

    def set_font(style, name):
        style.font.name = name
        rpr = style.element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts")
            rpr.append(rf)
        for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            rf.set(qn(attr), name)
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            if qn(attr) in rf.attrib:
                del rf.attrib[qn(attr)]

    st = doc.styles
    normal = st["Normal"]
    set_font(normal, fonts["body"])
    normal.font.size, normal.font.color.rgb = Pt(size), rgbc(ink)
    normal.paragraph_format.space_after, normal.paragraph_format.line_spacing = Pt(size * 0.65), 1.22
    for lv, (hs, col, before) in {1: (size + 9, ink, 22), 2: (size + 4, accent, 16), 3: (size + 1.5, ink, 12), 4: (size, muted, 10)}.items():
        h = st[f"Heading {lv}"]
        set_font(h, fonts["heading"])
        h.font.size, h.font.bold, h.font.italic, h.font.color.rgb = Pt(hs), True, False, rgbc(col)
        h.paragraph_format.space_before, h.paragraph_format.space_after, h.paragraph_format.keep_with_next = Pt(before), Pt(6), True
    cap = st["Caption"]
    set_font(cap, fonts["body"])
    cap.font.size, cap.font.bold, cap.font.italic, cap.font.color.rgb = Pt(size - 1.5), False, False, rgbc(muted)
    for name in ("List Bullet", "List Bullet 2", "List Bullet 3"):
        set_font(st[name], fonts["body"])
        st[name].paragraph_format.space_after = Pt(size * 0.3)

    sec = doc.sections[0]
    pw, ph = PAGES.get(str(a.style.get("page")), PAGES["A4"])
    mg = MARGINS.get(str(a.style.get("margins")), 1.0)
    sec.page_width, sec.page_height = Inches(pw), Inches(ph)
    sec.left_margin = sec.right_margin = Inches(mg)
    sec.top_margin, sec.bottom_margin = Inches(mg), Inches(mg)
    text_w = pw - 2 * mg

    def shade(el_pr, fill):
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        el_pr.append(shd)

    def borders(parent, tag, **edges):
        b = OxmlElement(tag)
        for edge, (sz, color) in edges.items():
            e = OxmlElement(f"w:{edge}")
            e.set(qn("w:val"), "single" if sz else "nil")
            e.set(qn("w:sz"), str(sz))
            e.set(qn("w:space"), "0")
            e.set(qn("w:color"), color)
            b.append(e)
        parent.append(b)

    def field(par, instr, shown=""):
        run = par.add_run()
        parts = []
        for kind in ("begin", "separate", "end"):
            if kind == "separate":
                it = OxmlElement("w:instrText")
                it.set(qn("xml:space"), "preserve")
                it.text = instr
                parts.append(it)
            fc = OxmlElement("w:fldChar")
            fc.set(qn("w:fldCharType"), kind)
            parts.append(fc)
            if kind == "separate":
                t = OxmlElement("w:t")
                t.text = shown
                parts.append(t)
        for p_ in parts:
            run._r.append(p_)
        return run

    def bookmark(par, name):
        n = str(next(ids))
        s_ = OxmlElement("w:bookmarkStart")
        s_.set(qn("w:id"), n)
        s_.set(qn("w:name"), name)
        e_ = OxmlElement("w:bookmarkEnd")
        e_.set(qn("w:id"), n)
        par._p.insert(1 if par._p.pPr is not None else 0, s_)
        par._p.append(e_)

    def link(par, text, url=None, anchor=None, color=None, bold=False, italic=False, underline=True):
        h = OxmlElement("w:hyperlink")
        if anchor:
            h.set(qn("w:anchor"), anchor)
        else:
            h.set(qn("r:id"), par.part.relate_to(url, RT.HYPERLINK, is_external=True))
        r = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        for tag, on in (("w:b", bold), ("w:i", italic)):
            if on:
                rpr.append(OxmlElement(tag))
        col = OxmlElement("w:color")
        col.set(qn("w:val"), color or accent)
        rpr.append(col)
        if underline:
            u = OxmlElement("w:u")
            u.set(qn("w:val"), "single")
            rpr.append(u)
        r.append(rpr)
        t = OxmlElement("w:t")
        t.set(qn("xml:space"), "preserve")
        t.text = text
        r.append(t)
        h.append(r)
        par._p.append(h)

    def add_runs(par, runs, size_pt=None, color=None):
        for r in runs:
            if r.get("sup"):
                x = par.add_run(r["sup"])
                x.font.superscript = True
                continue
            text = r.get("text", "")
            if r.get("href"):
                link(par, text, url=r["href"], bold=r.get("b"), italic=r.get("i"))
                continue
            if r.get("anchor"):
                link(par, text, anchor=r["anchor"], underline=False)
                continue
            x = par.add_run(text)
            x.bold, x.italic = bool(r.get("b")) or None, bool(r.get("i")) or None
            if r.get("code"):
                x.font.name, x.font.size = "Consolas", Pt((size_pt or size) - 1)
            if size_pt:
                x.font.size = Pt(size_pt if not r.get("code") else size_pt - 1)
            if color:
                x.font.color.rgb = rgbc(color)

    # ---- cover
    meta = a.meta
    if a.style.get("cover"):
        for _ in range(5):
            doc.add_paragraph()
        p = doc.add_paragraph()
        r = p.add_run((meta.get("kind") or "").upper())
        r.font.size, r.font.bold, r.font.color.rgb = Pt(size), True, rgbc(accent)
        p = doc.add_paragraph()
        p.paragraph_format.space_after, p.paragraph_format.line_spacing = Pt(10), 1.02
        r = p.add_run(meta["title"])
        r.font.name, r.font.size, r.font.bold, r.font.color.rgb = fonts["heading"], Pt(34 if len(meta["title"]) < 50 else 28), True, rgbc(ink)
        r._r.get_or_add_rPr().find(qn("w:rFonts")).set(qn("w:hAnsi"), fonts["heading"])
        if meta.get("subtitle"):
            p = doc.add_paragraph()
            r = p.add_run(meta["subtitle"])
            r.font.size, r.font.color.rgb = Pt(size + 5), rgbc(muted)
        p = doc.add_paragraph()
        borders(p._p.get_or_add_pPr(), "w:pBdr", bottom=(18, accent))
        p.paragraph_format.space_after = Pt(14)
        line = "   ·   ".join(str(x) for x in (meta.get("author"), meta.get("date")) if x)
        if line:
            p = doc.add_paragraph()
            r = p.add_run(line)
            r.font.size, r.font.color.rgb = Pt(size), rgbc(muted)
        if meta.get("confidential"):
            p = doc.add_paragraph()
            r = p.add_run(str(meta["confidential"]) if isinstance(meta["confidential"], str) else "Confidential")
            r.font.size, r.font.bold, r.font.color.rgb = Pt(size - 1), True, rgbc(accent)
        if meta.get("abstract"):
            for _ in range(2):
                doc.add_paragraph()
            p = doc.add_paragraph()
            add_runs(p, inlines(str(meta["abstract"])), color=muted)
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        sec.different_first_page_header_footer = True
    # ---- running footer: title on the left, page x of y on the right
    foot = sec.footer.paragraphs[0]
    for stop in list(foot.paragraph_format.tab_stops):          # the Footer style's own stops are for another page width
        foot.paragraph_format.tab_stops.clear_all()
        break
    from docx.enum.text import WD_TAB_ALIGNMENT
    foot.paragraph_format.tab_stops.add_tab_stop(Inches(text_w), alignment=WD_TAB_ALIGNMENT.RIGHT)
    fpr = foot._p.get_or_add_pPr()
    tabs = fpr.find(qn("w:tabs"))
    if tabs is not None:                                         # switch off the stops inherited from the style
        for pos in ("4680", "9360", "4513", "9026"):
            clear = OxmlElement("w:tab")
            clear.set(qn("w:val"), "clear")
            clear.set(qn("w:pos"), pos)
            tabs.insert(0, clear)
    r = foot.add_run(str(a.style.get("footer") or meta["title"])[:90])
    r.font.size, r.font.color.rgb = Pt(size - 2.5), rgbc(muted)
    r = foot.add_run("\tPage ")
    r.font.size, r.font.color.rgb = Pt(size - 2.5), rgbc(muted)
    for instr in ("PAGE", "NUMPAGES"):
        fr = field(foot, instr, "1")
        fr.font.size, fr.font.color.rgb = Pt(size - 2.5), rgbc(muted)
        if instr == "PAGE":
            r = foot.add_run(" of ")
            r.font.size, r.font.color.rgb = Pt(size - 2.5), rgbc(muted)
    if a.style.get("header"):
        hp = sec.header.paragraphs[0]
        r = hp.add_run(str(a.style["header"])[:90])
        r.font.size, r.font.color.rgb = Pt(size - 2.5), rgbc(muted)
    # ---- contents: a real TOC field (Word fills in page numbers), shown meanwhile as linked entries
    if a.style.get("toc") and a.toc:
        p = doc.add_paragraph()
        r = p.add_run("Contents")
        r.font.name, r.font.size, r.font.bold, r.font.color.rgb = fonts["heading"], Pt(size + 9), True, rgbc(ink)
        p.paragraph_format.space_after = Pt(10)
        first = last = None
        for n, e in enumerate(a.toc):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.28 * (e["level"] - 1))
            p.paragraph_format.space_after = Pt(2 if e["level"] > 1 else 4)
            if n == 0:
                first = p
                run = p.add_run()
                fc = OxmlElement("w:fldChar")
                fc.set(qn("w:fldCharType"), "begin")
                fc.set(qn("w:dirty"), "true")
                it = OxmlElement("w:instrText")
                it.set(qn("xml:space"), "preserve")
                it.text = ' TOC \\o "1-3" \\h \\z \\u '
                fs = OxmlElement("w:fldChar")
                fs.set(qn("w:fldCharType"), "separate")
                for el in (fc, it, fs):
                    run._r.append(el)
            link(p, e["label"], anchor=e["anchor"], color=ink, bold=e["level"] == 1, underline=False)
            last = p
        if first is not None:
            run = last.add_run()
            fe = OxmlElement("w:fldChar")
            fe.set(qn("w:fldCharType"), "end")
            run._r.append(fe)
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def cell_text(cell, text, bold=False, color=None, align=None, size_pt=None):
        cell.text = ""
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        if align == "right":
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        add_runs(p, inlines(str(text)) if not bold else [{"text": str(text), "b": True}], size_pt=size_pt or size - 1.5, color=color)

    first_h1 = True
    for b in a.blocks:
        t = b["t"]
        if t == "h":
            if b["level"] == 1 and b.get("section") and not first_h1 and a.style.get("cover"):
                doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)      # each main section starts a page in a long document
            first_h1 = first_h1 and b["level"] != 1
            p = doc.add_heading(level=min(4, b["level"]))
            p.add_run(b["label"])
            bookmark(p, b["anchor"])
        elif t == "p":
            add_runs(doc.add_paragraph(), b["runs"])
        elif t == "quote":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.4)
            borders(p._p.get_or_add_pPr(), "w:pBdr", left=(18, rule))
            add_runs(p, [{**r, "i": True} if "text" in r and not r.get("code") else r for r in b["runs"]], color=muted)
        elif t == "list":
            counters = [0, 0, 0]
            for it in b["items"]:
                lv = it["level"]
                if it["ordered"]:
                    counters[lv] += 1
                    for k in range(lv + 1, 3):
                        counters[k] = 0
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Inches(0.3 + 0.3 * lv)
                    p.paragraph_format.first_line_indent = Inches(-0.3)
                    p.paragraph_format.space_after = Pt(size * 0.3)
                    p.paragraph_format.tab_stops.add_tab_stop(Inches(0.3 + 0.3 * lv))
                    label = f"{counters[lv]}." if lv == 0 else (f"{chr(96 + counters[lv])})" if lv == 1 else f"{counters[lv]})")
                    add_runs(p, [{"text": label + "\t"}] + it["runs"])
                else:
                    counters[lv] = 0
                    p = doc.add_paragraph(style=("List Bullet", "List Bullet 2", "List Bullet 3")[lv])
                    add_runs(p, it["runs"])
        elif t == "code":
            for ln in (b["text"] or " ").split("\n"):
                p = doc.add_paragraph()
                p.paragraph_format.space_after, p.paragraph_format.line_spacing = Pt(0), 1.0
                shade(p._p.get_or_add_pPr(), panel)
                r = p.add_run(ln or " ")
                r.font.name, r.font.size = "Consolas", Pt(size - 2)
            doc.add_paragraph().paragraph_format.space_after = Pt(2)
        elif t == "pagebreak":
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        elif t == "rule":
            p = doc.add_paragraph()
            borders(p._p.get_or_add_pPr(), "w:pBdr", bottom=(6, rule))
        elif t == "fig":
            if b.get("file") is None:
                p = doc.add_paragraph()
                r = p.add_run(f"[picture missing: {b['path']}]")
                r.font.color.rgb, r.italic = rgbc("B93A2B"), True
            else:
                from PIL import Image
                with Image.open(b["file"]) as im:
                    iw, ih = im.size
                w = text_w * (b.get("width") or 100) / 100
                w = min(w, (ph - 2 * mg - 1.2) * iw / ih)                    # never taller than a page
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.keep_with_next, p.paragraph_format.space_after = True, Pt(4)
                p.add_run().add_picture(str(b["file"]), width=Inches(w))
            p = doc.add_paragraph(style="Caption")
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_runs(p, [{"text": f"Figure {b['n']}", "b": True}, {"text": ": " if b["caption"] else ""}] + inlines(b["caption"]), size_pt=size - 1.5, color=muted)
            bookmark(p, b["anchor"])
        elif t == "table":
            if b.get("caption"):
                p = doc.add_paragraph(style="Caption")
                p.paragraph_format.keep_with_next, p.paragraph_format.space_after = True, Pt(4)
                add_runs(p, [{"text": f"Table {b['n']}", "b": True}, {"text": ": "}] + inlines(b["caption"]), size_pt=size - 1.5, color=muted)
                bookmark(p, b["anchor"])
            cols, rows = b["columns"], b["rows"]
            tbl = doc.add_table(rows=len(rows) + 1, cols=len(cols))
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            tbl.autofit = False
            tpr = tbl._tbl.tblPr
            borders(tpr, "w:tblBorders", top=(4, rule), bottom=(4, rule), insideH=(4, rule), left=(0, rule), right=(0, rule), insideV=(0, rule))
            lens = [max(len(str(cols[k])), *(len(str(r[k])) for r in rows)) if rows else len(str(cols[k])) for k in range(len(cols))]
            lens = [min(max(x, 5), 42) for x in lens]
            aligns = b.get("aligns") or ["left"] * len(cols)
            for k in range(len(cols)):
                w = Inches(text_w * lens[k] / sum(lens))
                for row in tbl.rows:
                    row.cells[k].width = w
            hdr = tbl.rows[0]
            tr_pr = hdr._tr.get_or_add_trPr()
            tr_pr.append(OxmlElement("w:tblHeader"))
            for k, name in enumerate(cols):
                shade(hdr.cells[k]._tc.get_or_add_tcPr(), accent)
                cell_text(hdr.cells[k], name, bold=True, color=on_accent, align=aligns[k] if k < len(aligns) else None)
            for ri, r in enumerate(rows, 1):
                for k, v in enumerate(r):
                    if ri % 2 == 0:
                        shade(tbl.rows[ri].cells[k]._tc.get_or_add_tcPr(), panel)
                    cell_text(tbl.rows[ri].cells[k], v, align=aligns[k] if k < len(aligns) else None)
            doc.add_paragraph().paragraph_format.space_after = Pt(4)
        elif t == "callout":
            tbl = doc.add_table(rows=1, cols=1)
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            cell = tbl.rows[0].cells[0]
            tcp = cell._tc.get_or_add_tcPr()
            shade(tcp, panel)
            borders(tcp, "w:tcBorders", left=(24, accent if b["kind"] != "warning" else "B93A2B"))
            cell.text = ""
            for n, para in enumerate(b["paras"] or [[]]):
                p = cell.paragraphs[0] if n == 0 else cell.add_paragraph()
                p.paragraph_format.space_after = Pt(3)
                add_runs(p, ([{"text": CALLOUTS[b["kind"]] + ". ", "b": True}] if n == 0 else []) + para, size_pt=size - 0.5)
            doc.add_paragraph().paragraph_format.space_after = Pt(4)
        elif t == "kpis" and b["items"]:
            tbl = doc.add_table(rows=1, cols=len(b["items"]))
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            for k, it in enumerate(b["items"]):
                cell = tbl.rows[0].cells[k]
                tcp = cell._tc.get_or_add_tcPr()
                shade(tcp, panel)
                borders(tcp, "w:tcBorders", top=(18, accent), left=(12, "FFFFFF"), right=(12, "FFFFFF"))
                cell.text = ""
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                r = p.add_run(it["label"].upper())
                r.font.size, r.font.bold, r.font.color.rgb = Pt(size - 3), True, rgbc(muted)
                p = cell.add_paragraph()
                p.paragraph_format.space_after = Pt(0)
                r = p.add_run(it["value"])
                r.font.name, r.font.size, r.font.bold, r.font.color.rgb = fonts["heading"], Pt(size + 9), True, rgbc(ink)
                if it.get("delta"):
                    p = cell.add_paragraph()
                    down = it["delta"].strip().startswith(("-", "−", "▼"))
                    r = p.add_run(it["delta"])
                    r.font.size, r.font.color.rgb = Pt(size - 2), rgbc("B93A2B" if down else "2B7A4B")
            doc.add_paragraph().paragraph_format.space_after = Pt(4)
    if a.note_order:
        p = doc.add_heading(level=1)
        p.add_run("Notes")
        for n, nid in enumerate(a.note_order, 1):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Inches(0.3), Inches(-0.3)
            add_runs(p, [{"text": f"{n}.\t"}] + inlines(a.notes[nid]), size_pt=size - 1)
    settings = doc.settings.element
    uf = OxmlElement("w:updateFields")
    uf.set(qn("w:val"), "true")
    settings.append(uf)
    doc.core_properties.title = meta["title"]
    doc.core_properties.author = str(meta.get("author") or "Tharavu Labs")
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))


# ====================================================================== HTML (one self-contained page)
def _esc(s) -> str:
    return html_lib.escape(str(s), quote=True)


def _html_runs(runs: list[dict]) -> str:
    out = []
    for r in runs:
        if r.get("sup"):
            out.append(f'<sup><a href="#note-{_esc(r["sup"])}">{_esc(r["sup"])}</a></sup>')
            continue
        t = _esc(r.get("text", ""))
        if r.get("code"):
            t = f"<code>{t}</code>"
        if r.get("b"):
            t = f"<strong>{t}</strong>"
        if r.get("i"):
            t = f"<em>{t}</em>"
        if r.get("href") and re.match(r"https?://|mailto:", r["href"]):
            t = f'<a href="{_esc(r["href"])}" rel="noopener">{t}</a>'
        elif r.get("anchor"):
            t = f'<a href="#{_esc(r["anchor"])}">{t}</a>'
        out.append(t)
    return "".join(out)


def write_html(a: Assembled, out: Path) -> None:
    c, fonts = a.theme["colors"], a.theme["fonts"]
    m = a.meta
    body: list[str] = []
    for b in a.blocks:
        t = b["t"]
        if t == "h":
            lv = min(4, b["level"]) + 1
            body.append(f'<h{lv} id="{b["anchor"]}">{_esc(b["label"])}</h{lv}>')
        elif t == "p":
            body.append(f"<p>{_html_runs(b['runs'])}</p>")
        elif t == "quote":
            body.append(f"<blockquote>{_html_runs(b['runs'])}</blockquote>")
        elif t == "list":
            html, stack = [], []
            for it in b["items"]:
                tag = "ol" if it["ordered"] else "ul"
                while len(stack) > it["level"] + 1:
                    html.append(f"</li></{stack.pop()}>")
                if len(stack) == it["level"] + 1:
                    html.append("</li>")
                while len(stack) < it["level"] + 1:
                    html.append(f"<{tag}>")
                    stack.append(tag)
                html.append(f"<li>{_html_runs(it['runs'])}")
            while stack:
                html.append(f"</li></{stack.pop()}>")
            body.append("".join(html))
        elif t == "code":
            body.append(f"<pre><code>{_esc(b['text'])}</code></pre>")
        elif t == "rule":
            body.append("<hr>")
        elif t == "pagebreak":
            body.append('<div class="pagebreak"></div>')
        elif t == "fig":
            if b.get("file") is not None:
                mime = "image/png" if b["file"].suffix.lower() == ".png" else "image/jpeg"
                src = f"data:{mime};base64," + base64.b64encode(b["file"].read_bytes()).decode()
                img = f'<img src="{src}" alt="{_esc(b["caption"])}" style="width:{b.get("width") or 100}%">'
            else:
                img = f'<p class="missing">[picture missing: {_esc(b["path"])}]</p>'
            body.append(f'<figure id="{b["anchor"]}">{img}<figcaption><strong>Figure {b["n"]}</strong>{": " if b["caption"] else ""}{_html_runs(inlines(b["caption"]))}</figcaption></figure>')
        elif t == "table":
            al = b.get("aligns") or []
            head = "".join(f'<th class="{al[k] if k < len(al) else "left"}">{_esc(x)}</th>' for k, x in enumerate(b["columns"]))
            rows = "".join("<tr>" + "".join(f'<td class="{al[k] if k < len(al) else "left"}">{_html_runs(inlines(str(v)))}</td>' for k, v in enumerate(r)) + "</tr>" for r in b["rows"])
            cap = f'<caption id="{b["anchor"]}"><strong>Table {b["n"]}</strong>: {_html_runs(inlines(b["caption"]))}</caption>' if b.get("caption") else ""
            body.append(f'<div class="tablewrap"><table>{cap}<thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>')
        elif t == "callout":
            paras = "".join(f"<p>{('<strong>' + CALLOUTS[b['kind']] + '.</strong> ') if n == 0 else ''}{_html_runs(p)}</p>" for n, p in enumerate(b["paras"]))
            body.append(f'<aside class="callout {b["kind"]}">{paras}</aside>')
        elif t == "kpis":
            tiles = "".join(f'<div class="kpi"><div class="l">{_esc(i["label"])}</div><div class="v">{_esc(i["value"])}</div>'
                            + (f'<div class="d {"down" if i["delta"].strip().startswith(("-", "−", "▼")) else "up"}">{_esc(i["delta"])}</div>' if i.get("delta") else "")
                            + "</div>" for i in b["items"])
            body.append(f'<div class="kpis">{tiles}</div>')
    if a.note_order:
        body.append('<h2 id="notes">Notes</h2><ol class="notes">' + "".join(f'<li id="note-{n}">{_html_runs(inlines(a.notes[k]))}</li>' for n, k in enumerate(a.note_order, 1)) + "</ol>")
    toc = "".join(f'<a class="l{e["level"]}" href="#{e["anchor"]}">{_esc(e["label"])}</a>' for e in a.toc) if a.style.get("toc") else ""
    meta_line = " · ".join(_esc(x) for x in (m.get("author"), m.get("date")) if x)
    css = f"""
:root {{ --bg:#{c['bg']}; --fg:#{c['fg']}; --muted:#{c['muted']}; --panel:#{c['panel']}; --line:#{c['line']}; --accent:#{c['accent']};
        --on:#{c['on_accent']}; --good:#{c['good']}; --bad:#{c['bad']}; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:16px/1.6 "{fonts['body']}", system-ui, sans-serif; }}
.wrap {{ display:grid; grid-template-columns:{'270px minmax(0,1fr)' if toc else 'minmax(0,1fr)'}; max-width:1180px; margin:0 auto; }}
nav {{ position:sticky; top:0; align-self:start; max-height:100vh; overflow:auto; padding:32px 18px; border-right:1px solid var(--line); font-size:13.5px; }}
nav a {{ display:block; color:var(--muted); text-decoration:none; padding:3px 0; }} nav a:hover {{ color:var(--accent); }}
nav a.l1 {{ color:var(--fg); font-weight:600; margin-top:8px; }} nav a.l2 {{ padding-left:14px; }} nav a.l3 {{ padding-left:28px; }}
main {{ padding:48px 40px 96px; max-width:820px; }}
header.cover {{ border-bottom:4px solid var(--accent); padding-bottom:22px; margin-bottom:34px; }}
header.cover .k {{ color:var(--accent); font-weight:700; letter-spacing:.08em; font-size:12.5px; text-transform:uppercase; }}
h1,h2,h3,h4,h5 {{ font-family:"{fonts['heading']}", system-ui, sans-serif; line-height:1.22; }}
h1 {{ font-size:38px; margin:.2em 0 .25em; }} h2 {{ font-size:26px; margin:2em 0 .5em; }} h3 {{ font-size:20px; color:var(--accent); margin:1.6em 0 .4em; }}
h4 {{ font-size:17px; margin:1.3em 0 .3em; }} h5 {{ font-size:15px; color:var(--muted); }}
.sub {{ font-size:20px; color:var(--muted); }} .meta {{ color:var(--muted); font-size:14px; margin-top:10px; }}
a {{ color:var(--accent); }} code {{ background:var(--panel); padding:1px 5px; border-radius:4px; font:13.5px Consolas, monospace; }}
pre {{ background:var(--panel); padding:14px 16px; border-radius:8px; overflow:auto; }} pre code {{ background:none; padding:0; }}
blockquote {{ margin:1em 0; padding:2px 18px; border-left:4px solid var(--line); color:var(--muted); font-style:italic; }}
figure {{ margin:1.6em 0; text-align:center; }} figure img {{ max-width:100%; border-radius:6px; }}
figcaption, caption {{ color:var(--muted); font-size:13.5px; margin-top:8px; text-align:center; caption-side:top; padding-bottom:8px; }}
.tablewrap {{ overflow-x:auto; margin:1.4em 0; }} table {{ border-collapse:collapse; width:100%; font-size:14.5px; }}
th {{ background:var(--accent); color:var(--on); text-align:left; padding:8px 10px; }} td {{ padding:7px 10px; border-bottom:1px solid var(--line); }}
tbody tr:nth-child(even) td {{ background:var(--panel); }} .right {{ text-align:right; font-variant-numeric:tabular-nums; }}
.callout {{ background:var(--panel); border-left:5px solid var(--accent); padding:10px 18px; margin:1.3em 0; border-radius:0 8px 8px 0; }}
.callout.warning {{ border-left-color:var(--bad); }} .callout p {{ margin:.4em 0; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin:1.4em 0; }}
.kpi {{ background:var(--panel); border-top:4px solid var(--accent); padding:12px 14px; border-radius:0 0 8px 8px; }}
.kpi .l {{ font-size:11.5px; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); font-weight:700; }}
.kpi .v {{ font:700 26px "{fonts['heading']}", sans-serif; }} .kpi .d.up {{ color:var(--good); }} .kpi .d.down {{ color:var(--bad); }} .kpi .d {{ font-size:13px; }}
.missing {{ color:var(--bad); font-style:italic; }} .notes {{ font-size:14px; color:var(--muted); }} hr {{ border:0; border-top:1px solid var(--line); margin:2em 0; }}
@media (max-width:860px) {{ .wrap {{ grid-template-columns:1fr; }} nav {{ position:static; max-height:none; border-right:0; border-bottom:1px solid var(--line); }} main {{ padding:28px 18px 64px; }} }}
@media print {{ nav {{ display:none; }} .wrap {{ display:block; }} .pagebreak {{ break-after:page; }} h2 {{ break-before:page; }} body {{ background:#fff; color:#000; }} }}
"""
    cover = (f'<header class="cover"><div class="k">{_esc(m.get("kind") or "")}</div><h1>{_esc(m["title"])}</h1>'
             + (f'<div class="sub">{_esc(m["subtitle"])}</div>' if m.get("subtitle") else "") + (f'<div class="meta">{meta_line}</div>' if meta_line else "")
             + (f'<p class="meta">{_html_runs(inlines(str(m["abstract"])))}</p>' if m.get("abstract") else "") + "</header>")
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{_esc(m['title'])}</title><style>{css}</style></head><body><div class=\"wrap\">"
            + (f"<nav>{toc}</nav>" if toc else "") + f"<main>{cover}{''.join(body)}</main></div></body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")


def write_markdown(a: Assembled, folder: Path | None, texts: list[tuple[dict | None, str]], out: Path) -> None:
    """The sections joined into one Markdown file (headings shifted to their place in the outline)."""
    parts = [f"# {a.meta['title']}\n"]
    if a.meta.get("subtitle"):
        parts.append(f"*{a.meta['subtitle']}*\n")
    for sec, text in texts:
        if sec is not None:
            parts.append("#" * (int(sec.get("level", 1)) + 1) + " " + sec["title"] + "\n")
            shift = int(sec.get("level", 1)) + 1
            text = re.sub(r"^(#{1,4})(\s)", lambda m: "#" * min(6, len(m.group(1)) + shift) + m.group(2), text, flags=re.M)
        parts.append(re.sub(r"<!--.*?-->", "", text, flags=re.S).strip() + "\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(parts), encoding="utf-8")


GUIDE = """\
# Long documents

`da document` builds a designed Word document (and a PDF and a web page) from Markdown. For anything longer than
a few pages, do not write it in one go: make a project, then write one section at a time.

    da document new fee-review --title "Fee income review, 2026 H1" --theme ocean --kind report \\
        --outline "Executive summary: the answer in one page (~250 words) | Background | Method: sources, period, definitions |
                   Findings > Fee income by region | Findings > Why East fell | Recommendations | Appendix: Data sources"
    da document status fee-review              the outline: each section's file, words written, what is left
    (write each section into its file, one per step:  cat > documents/fee-review/sections/01-executive-summary.md <<'MD' … MD)
    da document check fee-review               missing pictures, tables that do not load, dangling references
    da document build fee-review --pdf         → outputs/fee-review.docx, .html and .pdf
    da document add fee-review "Risks: what could change the picture" --after findings     more sections later
    da document build notes/memo.md            a single Markdown file builds the same way (front matter: title, author, theme …)

**How to write a long document well**
1. Do the analysis first. Save every chart (outputs/*.png) and every table (CSV, or a cache table) before you
   write. A document is built on evidence that already exists.
2. Outline it with `da document new`: what each section must say, and roughly how long. `A > B` nests B under A.
3. Write one section per step, into its own file. Start at `#` for sub-headings; do not repeat the section's
   title. 300 to 800 words is a good section. Say something specific in every paragraph: a number, a comparison,
   a cause. Keep the terms and figures the same from section to section (re-read the summary before the last).
4. `da document status` between sections; `da document check` before building; then look at a page:
   `da look outputs/<name>.pdf --page 3`.

**Markdown, plus**
- A figure: `![What it shows](outputs/trend.png){#fig:trend width=80%}`; refer to it as `@fig:trend`.
- A table from data: `::: table outputs/regions.csv` (or `cache.fees_by_region`), then lines `caption: …`,
  `columns: a, b`, `limit: 20`, `formats: fee_income=#,##0; share=0.0%`, closed by `:::`. Or a Markdown table
  with a line `Table: caption {#tbl:id}` above it. Refer to it as `@tbl:id`.
- Headline figures: `::: kpis` then one line per figure `Label | Value | change`, closed by `:::`.
- Callouts: `> **Note:** …`, `> **Warning:** …`, `> **Key point:** …`. Notes: `[^1]` and `[^1]: the source`.
- `@sec:<id>` refers to a section by its id from the outline. `\\pagebreak` starts a page.
- Values kept in one place: put them under "data" in document.json and write `{{fee_income|#,##0}}`.

Look: "style" in document.json: theme (the deck themes: `da deck themes`), page (A4 | Letter), margins
(normal | narrow | wide), font_size, numbered, toc, cover. The table of contents, numbering of headings, figures
and tables, and page numbers are made by the builder.
"""
