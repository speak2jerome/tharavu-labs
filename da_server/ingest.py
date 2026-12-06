"""Documents into parts: read the text of a file, then cut it into passages a search can return.

Reading keeps what makes a passage findable later: the page it is on (PDF, slides) and the headings it sits
under (Word, Markdown, HTML). Cutting follows the document's own structure first (headings, paragraphs) and only
splits a paragraph when it is longer than a part may be; neighbouring parts share a little text, so a sentence cut
at a boundary is whole in one of them.

Nothing here needs a model or the network.
"""
from __future__ import annotations

import csv
import html as html_lib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path

TEXT_EXT = {".txt", ".md", ".markdown", ".rst", ".log", ".text"}
CODE_EXT = {".py", ".sql", ".r", ".js", ".ts", ".sh", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".dax", ".tmdl", ".m"}
HTML_EXT = {".html", ".htm"}
TABLE_EXT = {".csv", ".tsv", ".xlsx", ".xlsm"}
DOC_EXT = {".pdf", ".docx", ".pptx"} | TEXT_EXT | CODE_EXT | HTML_EXT | {".json", ".jsonl", ".xml"}
SUPPORTED = DOC_EXT | TABLE_EXT

TARGET = 900           # characters a part aims for (about 220 tokens: what the MiniLM embedder reads of a text)
HARD = 1400            # a part is never longer than this
OVERLAP = 140          # characters shared with the part before
MIN = 220              # a part is not closed at a heading or a page while it is shorter than this
TABLE_ROWS = 4000      # rows of a table read as text (a table is better queried: files.<name>)


class CannotRead(ValueError):
    """The file's text could not be read; the message says why in words a user can act on."""


@dataclass
class Block:
    text: str
    page: int | None = None
    heading: str = ""          # the headings it sits under, outermost first; for a heading: including itself
    head: bool = False         # the block is a heading


@dataclass
class Part:
    n: int
    text: str
    page: int | None
    heading: str


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").replace("­", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------------------------------------- readers
def _pdf(path: Path) -> tuple[list[Block], dict]:
    blocks: list[Block] = []
    pages = 0
    try:
        import pypdfium2 as pdfium

        from . import hostos
        texts: list[str] = []
        with hostos.PDFIUM:                          # PDFium is one thread at a time (a look at a page may be running)
            pdf = pdfium.PdfDocument(str(path))
            try:
                pages = len(pdf)
                for i in range(pages):
                    page = pdf[i]
                    tp = page.get_textpage()
                    try:
                        texts.append(tp.get_text_bounded())
                    finally:
                        tp.close()
                        page.close()
            finally:
                pdf.close()
        for i, text in enumerate(texts):
            blocks += _paragraphs(text, page=i + 1)
    except ImportError:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        pages = len(reader.pages)
        for i, page in enumerate(reader.pages):
            blocks += _paragraphs(page.extract_text() or "", page=i + 1)
    except Exception as e:
        raise CannotRead(f"the PDF could not be read ({type(e).__name__}): it may be damaged or protected") from None
    if pages and sum(len(b.text) for b in blocks) < 40 * pages:
        raise CannotRead("this PDF has almost no text in it: it looks scanned (pictures of pages). Look at single pages "
                         "with `da look <file> --page n`")
    return blocks, {"pages": pages}


def _paragraphs(text: str, page: int | None = None, heading: str = "") -> list[Block]:
    text = _clean(text)
    # PDF text breaks every line; a blank line is a paragraph, a single break inside one is a space
    paras = [re.sub(r"(?<![.:;!?])\n(?=[a-z(])", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    return [Block(p, page, heading) for p in paras if p]


def _docx(path: Path) -> tuple[list[Block], dict]:
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        doc = docx.Document(str(path))
    except Exception as e:
        raise CannotRead(f"the Word file could not be read ({type(e).__name__})") from None
    blocks: list[Block] = []
    trail: list[str] = []
    for el in doc.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(el, doc)
            text = p.text.strip()
            if not text:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            m = re.match(r"(?:Heading|Title)\s*(\d)?", style)
            if m:
                level = int(m.group(1) or 1)
                trail = trail[:level - 1] + [text]
                blocks.append(Block(text, None, " › ".join(trail), head=True))
            else:
                blocks.append(Block(text, None, " › ".join(trail)))
        elif tag == "tbl":
            rows = [" | ".join(" ".join(c.text.split()) for c in r.cells) for r in Table(el, doc).rows]
            if rows:
                blocks.append(Block("\n".join(rows), None, " › ".join(trail)))
    return blocks, {}


def _pptx(path: Path) -> tuple[list[Block], dict]:
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
    except Exception as e:
        raise CannotRead(f"the presentation could not be read ({type(e).__name__})") from None
    blocks: list[Block] = []
    for i, slide in enumerate(prs.slides, 1):
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None and slide.shapes.title.has_text_frame else ""
        lines = []
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip() and sh.text_frame.text.strip() != title:
                lines.append(sh.text_frame.text.strip())
            elif getattr(sh, "has_table", False) and sh.has_table:
                lines += [" | ".join(" ".join(c.text.split()) for c in r.cells) for r in sh.table.rows]
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append("Speaker notes: " + notes)
        text = "\n".join(lines).strip()
        if title or text:
            blocks.append(Block((title + "\n" + text).strip(), i, title))
    return blocks, {"pages": len(prs.slides)}


_MD_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def _markdown(text: str) -> list[Block]:
    blocks: list[Block] = []
    trail: list[str] = []
    buf: list[str] = []
    fence = False

    def flush():
        body = "\n".join(buf).strip()
        if body:
            for para in re.split(r"\n\s*\n", body):
                if para.strip():
                    blocks.append(Block(para.strip(), None, " › ".join(trail)))
        buf.clear()

    for line in _clean(text).split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else _MD_HEAD.match(line)
        if m:
            flush()
            level = len(m.group(1))
            trail[:] = trail[:level - 1] + [m.group(2)]
            blocks.append(Block(m.group(2), None, " › ".join(trail), head=True))
        else:
            buf.append(line)
    flush()
    return blocks


def _html(raw: str) -> list[Block]:
    text = None
    try:
        import trafilatura
        text = trafilatura.extract(raw, include_tables=True, include_comments=False, output_format="markdown")
    except Exception:
        text = None
    if not text:
        body = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
        body = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|section|article)>|<br\s*/?>", "\n\n", body)
        text = html_lib.unescape(re.sub(r"<[^>]+>", " ", body))
    return _markdown(text)


def _table_as_text(path: Path) -> tuple[list[Block], dict]:
    """A small table as lines of `column: value`, so a data dictionary or a price list kept in a sheet is
    searchable like any other document."""
    blocks: list[Block] = []
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        text = _decode(path.read_bytes())
        try:
            dialect = csv.Sniffer().sniff(text[:8000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if ext == ".tsv" else csv.excel
        sheets = [("", list(csv.reader(io.StringIO(text), dialect)))]
    else:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            sheets = [(ws.title, [list(r) for r in ws.iter_rows(values_only=True, max_row=TABLE_ROWS + 1)]) for ws in wb.worksheets]
        finally:
            wb.close()
    for name, rows in sheets:
        rows = [r for r in rows if any(c not in (None, "") for c in r)][:TABLE_ROWS + 1]
        if not rows:
            continue
        head = [str(c).strip() if c not in (None, "") else f"column {i + 1}" for i, c in enumerate(rows[0])]
        for r in rows[1:]:
            cells = [f"{h}: {' '.join(str(v).split())}" for h, v in zip(head, r) if v not in (None, "")]
            if cells:
                blocks.append(Block(" | ".join(cells), None, name))
    return blocks, {}


def read(path: Path) -> tuple[list[Block], dict]:
    """(blocks in reading order, facts: {kind, pages?, chars}). Raises CannotRead."""
    path = Path(path)
    ext = path.suffix.lower()
    info: dict = {}
    if ext == ".pdf":
        blocks, info = _pdf(path)
        kind = "pdf"
    elif ext == ".docx":
        blocks, info = _docx(path)
        kind = "word"
    elif ext == ".pptx":
        blocks, info = _pptx(path)
        kind = "slides"
    elif ext in TABLE_EXT:
        blocks, info = _table_as_text(path)
        kind = "table"
    elif ext in HTML_EXT:
        blocks, kind = _html(_decode(path.read_bytes())), "html"
    elif ext in (".md", ".markdown"):
        blocks, kind = _markdown(_decode(path.read_bytes())), "markdown"
    elif ext in (".json", ".jsonl"):
        raw = _decode(path.read_bytes())
        try:
            raw = json.dumps(json.loads(raw), indent=1, ensure_ascii=False) if ext == ".json" else raw
        except ValueError:
            pass
        blocks, kind = _paragraphs(raw), "json"
    elif ext in TEXT_EXT | CODE_EXT | {".xml"} or ext == "":
        raw = path.read_bytes()
        if b"\x00" in raw[:4000]:
            raise CannotRead("this is not a text file")
        blocks, kind = _paragraphs(_decode(raw)), "text"
    else:
        raise CannotRead(f"files of type {ext or '(none)'} cannot be read as text. Readable: PDF, Word (.docx), PowerPoint "
                         "(.pptx), Markdown, text, HTML, CSV, Excel")
    blocks = [b for b in blocks if b.text.strip()]
    if not blocks:
        raise CannotRead("no text was found in this file")
    return blocks, {"kind": kind, "chars": sum(len(b.text) for b in blocks), **info}


def text_of(path: Path, limit: int | None = None) -> str:
    """The whole text of a file, headings as lines of their own (for small files that go in with a message)."""
    blocks, _ = read(path)
    out, last = [], None
    for b in blocks:
        if b.heading and b.heading != last:
            last = b.heading
        out.append(b.text)
    text = "\n\n".join(out)
    return text if limit is None else text[:limit]


# ---------------------------------------------------------------------------------------------- cutting
_SENT = re.compile(r"(?<=[.!?;:])\s+|\n")


def _split_long(text: str, hard: int) -> list[str]:
    """A paragraph longer than a part may be, cut at sentence ends (at spaces when a sentence is too long itself)."""
    out, cur = [], ""
    for piece in _SENT.split(text):
        piece = piece.strip()
        if not piece:
            continue
        while len(piece) > hard:
            cut = piece.rfind(" ", 0, hard)
            cut = cut if cut > hard // 2 else hard
            if cur:
                out.append(cur)
                cur = ""
            out.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if len(cur) + len(piece) + 1 > hard and cur:
            out.append(cur)
            cur = piece
        else:
            cur = (cur + " " + piece).strip()
    if cur:
        out.append(cur)
    return out


def _section(heading: str) -> str:
    return " › ".join(heading.split(" › ")[:2])


def cut(blocks: list[Block], target: int = TARGET, hard: int = HARD, overlap: int = OVERLAP) -> list[Part]:
    """Blocks into parts of about `target` characters. A part ends where a section (the two outermost heading
    levels) ends or the text has run on for two pages, unless it would be only a few lines; each part carries the
    page it starts on and the headings above its first paragraph. A heading always stays with what follows it."""
    parts: list[Part] = []
    cur: list[str] = []
    size = 0
    page: int | None = None
    heading = ""
    fresh = True                           # nothing but carried-over words in `cur` yet
    after_head = False                     # the piece before this one was a heading: no break here
    prev_heading = ""

    def emit():
        nonlocal cur, size, fresh
        text = "\n\n".join(cur).strip()
        if text:
            parts.append(Part(len(parts), text, page, heading))
        cur, size, fresh = [], 0, True

    for b in blocks:
        pieces = [b.text] if len(b.text) <= hard else _split_long(b.text, target)
        for piece in pieces:
            if not fresh and not after_head:
                new_section = _section(b.heading) != _section(prev_heading)
                far = b.page is not None and page is not None and b.page - page >= 2
                full = size + len(piece) > target
                if full or ((new_section or far) and size >= MIN) or (b.head and size >= target * 0.6):
                    tail = "\n\n".join(cur)[-overlap:] if overlap and full and not b.head and not new_section else ""
                    emit()
                    if tail and " " in tail:
                        tail = tail[tail.index(" ") + 1:]             # start the shared words at a word
                        cur, size = ["… " + tail], len(tail) + 2
            if fresh:
                page, heading, fresh = b.page, b.heading, False
            cur.append(("## " + piece) if b.head else piece)
            size += len(piece) + 2
            after_head = b.head
            prev_heading = b.heading
    emit()
    return parts


# ---------------------------------------------------------------------------------------------- other ways to cut
# "auto" is cut() above, with its size fitted to the embedder; the others are for documents it does not suit, chosen
# per collection (or per document) in the Studio's Knowledge panel.
STRATEGIES = {
    "auto": "Optimal: by the document's own structure (sections, pages, paragraphs), sized for the embedder",
    "fixed": "Fixed size: windows of the same length, overlapping, whatever the structure",
    "paragraphs": "Paragraphs: one part per paragraph, short ones joined",
    "headings": "Sections: one part per heading and what follows it",
    "pages": "Pages: one part per page or slide",
    "sentences": "Sentences: a few sentences per part, overlapping by one",
}


def size_for(embedder: str | None) -> int:
    """The part size an embedder reads well: MiniLM reads about 256 tokens (≈ 900 characters); a model behind an
    endpoint usually takes 512 or more; word hashing has no limit but finer parts find better."""
    e = (embedder or "").lower()
    if e.startswith("endpoint:"):
        return 1800
    return TARGET


def _windows(text: str, size: int, overlap: int) -> list[str]:
    out, i = [], 0
    while i < len(text):
        end = min(len(text), i + size)
        if end < len(text):
            sp = text.rfind(" ", i + size // 2, end)
            end = sp if sp > 0 else end
        out.append(text[i:end].strip())
        if end >= len(text):
            break
        i = max(end - overlap, i + 1)
    return [w for w in out if w]


def cut_with(blocks: list[Block], strategy: str = "auto", size: int | None = None, overlap: int | None = None,
             embedder: str | None = None) -> list[Part]:
    """Blocks into parts, by a strategy (STRATEGIES). `size` and `overlap` in characters (None: fitted to the
    embedder). Every part keeps the page it starts on and the headings above it."""
    if strategy not in STRATEGIES:
        raise ValueError(f"no such way of cutting: {strategy} (choose from {', '.join(STRATEGIES)})")
    size = max(200, min(8000, int(size or size_for(embedder))))
    overlap = max(0, min(size // 2, int(OVERLAP * size / TARGET if overlap is None else overlap)))
    hard = HARD if size == TARGET else size + size // 2          # the default cuts exactly as it always has
    if strategy == "auto":
        return cut(blocks, target=size, hard=hard, overlap=overlap)
    parts: list[Part] = []

    def add(text: str, page, heading: str) -> None:
        for piece in ([text] if len(text) <= hard else _windows(text, size, overlap)):
            if piece.strip():
                parts.append(Part(len(parts), piece.strip(), page, heading))

    if strategy == "fixed":
        text, starts = "", []                  # the whole text, and where each block starts (for its page and heading)
        for b in blocks:
            starts.append((len(text), b.page, b.heading))
            text += (("## " + b.text) if b.head else b.text) + "\n\n"
        for w in _windows(text.strip(), size, overlap):
            at = text.find(w[:60])
            meta = next(((p, h) for s, p, h in reversed(starts) if s <= max(at, 0)), (None, ""))
            parts.append(Part(len(parts), w, meta[0], meta[1]))
        return parts
    if strategy == "sentences":
        sents = [(s.strip(), b.page, b.heading) for b in blocks for s in _SENT.split(b.text) if s.strip()]
        i = 0
        while i < len(sents):
            j, n = i, 0
            while j < len(sents) and (n == 0 or n + len(sents[j][0]) <= size):
                n += len(sents[j][0]) + 1
                j += 1
            add(" ".join(s for s, _, _ in sents[i:j]), sents[i][1], sents[i][2])
            i = j - 1 if j - i > 1 and overlap else j          # one sentence shared with the next part
        return parts
    groups: list[tuple[list[str], int | None, str]] = []
    for b in blocks:
        text = ("## " + b.text) if b.head else b.text
        if strategy == "paragraphs":
            # a heading opens a part of its own and keeps the paragraph after it; a paragraph joins the part before
            # only while that part is still short (or is just a heading)
            prev = groups[-1][0] if groups else None
            joins = prev is not None and not b.head and (prev[-1].startswith("## ") or len("\n\n".join(prev)) < MIN)
            if joins:
                prev.append(text)
            else:
                groups.append(([text], b.page, b.heading))
        elif strategy == "headings":
            if b.head or not groups:
                groups.append(([text], b.page, b.heading))
            else:
                groups[-1][0].append(text)
        else:                                              # pages
            if not groups or (b.page is not None and b.page != groups[-1][1]):
                groups.append(([text], b.page, b.heading))
            else:
                groups[-1][0].append(text)
    for texts, page, heading in groups:
        add("\n\n".join(texts), page, heading)
    return parts


def describe(info: dict) -> str:
    """`PDF, 148 pages, 412,000 characters` for messages."""
    names = {"pdf": "PDF", "word": "Word document", "slides": "presentation", "table": "table", "html": "web page",
             "markdown": "Markdown", "json": "JSON", "text": "text"}
    bits = [names.get(info.get("kind"), "file")]
    if info.get("pages"):
        bits.append(f"{info['pages']} {'slides' if info.get('kind') == 'slides' else 'pages'}")
    if info.get("chars") is not None:
        bits.append(f"{info['chars']:,} characters")
    return ", ".join(bits)
