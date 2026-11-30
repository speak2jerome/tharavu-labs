"""Looking at pictures: `da look`.

The analyst's model reads text; left to itself it cannot tell whether the chart it just drew has overlapping
labels, what a scanned page says, or what a Power BI capture shows. `da look` gives it eyes in three tiers, each
tried only when the cheaper one is not enough:

  1. facts   No model. What kind of file, its size in pixels or pages, whether a PDF has a text layer, whether an
             image is nearly blank. Often this already answers "did the chart come out?".
  2. text    No model. A PDF's text layer, page by page, within a budget.
  3. see     The loaded model's own vision. Qwen3.8 is a vision model; only its projector was not loaded. The
             projector is now started on the CPU (`--no-mmproj-offload`), so it costs about 0.9 GB of system RAM
             and no VRAM. The picture is scaled down, sent in a side call of its own, and only the answer (a few
             hundred tokens of text) enters the analyst's conversation, never the image.

Answers are cached by the file's content, the page, the region and the question, so looking twice is free.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from . import config
from .commands import Arg, command, fail, ok

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
SIDES = {"low": 768, "normal": 1280, "high": 1920}        # longest side in pixels sent to the model
ANSWER_TOKENS = 380
TEXT_BUDGET = 1500                                        # tokens of PDF text returned without the model

SYSTEM = ("You are the eyes of a data analyst who cannot see images. Report only what is visible in the image. Read "
          "titles, labels and numbers exactly as written; when something cannot be read, say so instead of guessing. "
          "Plain text, no Markdown headings, no introduction, no advice unless asked. Stay under 170 words.")
DEFAULT_QUESTION = ("Describe this image for the analyst in four short parts: WHAT (the kind of chart, table or page, and its "
                    "title); LAYOUT (axes, categories, series, or the blocks of a page); NUMBERS (the values you can read "
                    "exactly, the most important first; do not estimate bar heights); PROBLEMS (overlapping or cut-off "
                    "labels, empty areas, text too small to read, a legend covering data; or 'none visible').")


class CannotLook(RuntimeError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


def vision_ready() -> bool:
    """Is the model server running with its vision projector?"""
    if config.settings().get("vision") == "off":
        return False
    try:
        import httpx

        from . import llm
        if llm.backend()["kind"] == "cloud":
            return True                         # a hosted model is asked; one that cannot read images says so
        props = httpx.get(llm.base_url() + "/props", timeout=4).json()
        return bool((props.get("modalities") or {}).get("vision"))
    except Exception:
        return False


def _cache_dir() -> Path:
    d = config.STATE / "look_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ====================================================================== tier 1: facts
def image_facts(path: Path) -> dict:
    from PIL import Image, ImageStat
    with Image.open(path) as im:
        w, h = im.size
        small = im.convert("RGB").resize((96, 96))
        grey = small.convert("L")
        spread = ImageStat.Stat(grey).stddev[0]
        colours = small.quantize(6).convert("RGB").getcolors(96 * 96) or []
    colours.sort(reverse=True)
    top = [{"share": round(n / (96 * 96), 2), "rgb": "#%02x%02x%02x" % c} for n, c in colours[:3]]
    facts = {"kind": "image", "width": w, "height": h, "bytes": path.stat().st_size, "top_colours": top, "contrast": round(spread, 1)}
    if spread < 4:
        facts["warning"] = "the image is almost one flat colour: it is probably blank or the chart did not render"
    elif top and top[0]["share"] > 0.97:
        facts["warning"] = "almost all of the image is one colour: very little is drawn on it"
    return facts


def pdf_facts(path: Path) -> dict:
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    pages = len(reader.pages)
    chars = []
    for p in reader.pages[:min(pages, 30)]:
        try:
            chars.append(len((p.extract_text() or "").strip()))
        except Exception:
            chars.append(0)
    return {"kind": "pdf", "pages": pages, "bytes": path.stat().st_size, "title": str((reader.metadata or {}).get("/Title") or "") or None,
            "text_layer": sum(1 for c in chars if c > 40), "checked_pages": len(chars),
            "chars_per_page": int(sum(chars) / max(1, len(chars)))}


def pdf_text(path: Path, pages: list[int] | None, budget: int = TEXT_BUDGET) -> tuple[str, int]:
    """Text of the given pages (1-based; all when None) within a token budget. Returns (text, pages left out)."""
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    wanted = pages or list(range(1, len(reader.pages) + 1))
    out, used, skipped = [], 0, 0
    for n in wanted:
        if not 1 <= n <= len(reader.pages):
            continue
        t = " ".join((reader.pages[n - 1].extract_text() or "").split())
        if not t:
            continue
        cost = len(t) // 4
        if used + cost > budget and out:
            skipped += 1
            continue
        if cost > budget:
            t = t[:budget * 4] + " …"
        out.append(f"[page {n}] {t}")
        used += cost
    return "\n\n".join(out), skipped


# ====================================================================== rendering to an image
def render_pdf_page(path: Path, page: int, side: int) -> Path:
    import pypdfium2 as pdfium

    from . import hostos
    with hostos.PDFIUM:                              # one at a time: the analyst asks for several pages at once
        pdf = pdfium.PdfDocument(str(path))
        try:
            if not 1 <= page <= len(pdf):
                raise CannotLook(f"the PDF has {len(pdf)} page(s); there is no page {page}")
            pg = pdf[page - 1]
            try:
                w, h = pg.get_size()
                bitmap = pg.render(scale=side / max(w, h))
                try:
                    img = bitmap.to_pil().copy()     # its own pixels: nothing of PDFium's is touched outside the lock
                finally:
                    bitmap.close()
            finally:
                pg.close()
        finally:
            pdf.close()
    out = _cache_dir() / f"render_{hashlib.sha1(f'{path}|{page}|{side}|{path.stat().st_mtime}'.encode()).hexdigest()[:16]}.png"
    img.save(out)
    return out


def render_slide(path: Path, slide: int) -> Path:
    from .reports import pdf as office
    folder = _cache_dir() / f"deck_{_sha(path)[:16]}"
    if not folder.exists() or not any(folder.glob("slide_*.png")):
        try:
            office.pptx_to_images(path, folder, width_px=1600)
        except Exception as e:
            raise CannotLook(f"the deck could not be drawn: {str(e)[:200] or type(e).__name__}",
                             "pictures of slides need Microsoft PowerPoint or LibreOffice on the user's computer; without either, "
                             "check the deck with da deck check and say that it was not looked at") from None
    target = folder / f"slide_{slide:02d}.png"
    if not target.exists():
        raise CannotLook(f"the deck has {len(list(folder.glob('slide_*.png')))} slide(s); there is no slide {slide}")
    return target


def prepare(image: Path, side: int, region: str | None) -> tuple[Path, dict]:
    """Crop (optional) and scale an image for the model. Returns (file to send, what was done)."""
    from PIL import Image
    with Image.open(image) as im:
        im = im.convert("RGB")
        w, h = im.size
        info = {"original": [w, h]}
        if region:
            try:
                x, y, rw, rh = [float(v) for v in region.replace(" ", "").split(",")]
            except ValueError:
                raise CannotLook("--region is x,y,width,height: fractions of the image (0.5,0,0.5,0.5 = top right quarter) or pixels") from None
            if max(x, y, rw, rh) <= 1.0:
                x, y, rw, rh = x * w, y * h, rw * w, rh * h
            box = (max(0, int(x)), max(0, int(y)), min(w, int(x + rw)), min(h, int(y + rh)))
            if box[2] - box[0] < 16 or box[3] - box[1] < 16:
                raise CannotLook("that region is empty or outside the image")
            im = im.crop(box)
            info["region"] = list(box)
        if max(im.size) > side:
            ratio = side / max(im.size)
            im = im.resize((max(1, int(im.size[0] * ratio)), max(1, int(im.size[1] * ratio))), Image.LANCZOS)
        info["sent"] = list(im.size)
        out = _cache_dir() / f"send_{hashlib.sha1(f'{image}|{side}|{region}|{image.stat().st_mtime}'.encode()).hexdigest()[:16]}.png"
        im.save(out, optimize=True)
    return out, info


# ====================================================================== tier 3: the model looks
def see(image: Path, question: str | None, detail: str = "normal", region: str | None = None, refresh: bool = False) -> dict:
    """{"answer", "seconds", "cached", "sent": [w, h]}. Raises CannotLook when the model has no eyes right now."""
    side = SIDES.get(detail, SIDES["normal"])
    q = " ".join((question or DEFAULT_QUESTION).split())
    key = hashlib.sha256(f"{_sha(image)}|{side}|{region or ''}|{q}".encode()).hexdigest()[:32]
    cached = _cache_dir() / f"answer_{key}.json"
    if cached.exists() and not refresh:
        rec = json.loads(cached.read_text(encoding="utf-8"))
        rec["cached"] = True
        return rec
    if not vision_ready():
        raise CannotLook("the model's vision is not loaded",
                         "the runtime starts with it when the projector file is present (scripts/get_vision_projector.py) and "
                         "image reading is on in the Studio's settings; until then use the facts above, da pbi read for a "
                         "report's numbers, or the PDF's text")
    from . import llm
    to_send, info = prepare(image, side, region)
    try:
        r = llm.complete(SYSTEM, q, max_tokens=ANSWER_TOKENS, temperature=0.1, timeout=300, images=[to_send])
    except llm.LlmUnavailable as e:
        raise CannotLook(f"the model could not look at the image: {e}", "try again in a moment; --detail low sends a smaller picture") from None
    answer = r["text"] + (" … (the answer was cut at its length limit: ask a narrower question)" if r.get("finish") == "length" else "")
    rec = {"answer": answer, "seconds": r["seconds"], "sent": info["sent"], "prompt_tokens": r.get("prompt_tokens"),
           "question": q if question else None, "at": time.time()}
    cached.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    rec["cached"] = False
    return rec


# ====================================================================== command
@command("look", "See an image, a PDF page or a slide: what it shows, its numbers and labels, and whether it is drawn "
                 "properly. Give a question to get a specific answer. Use it to check a chart you made or a Power BI capture.",
         [Arg("path", "workspace path: .png .jpg .pdf .pptx"),
          Arg("question", "what you want to know (default: a full description)", required=False),
          Arg("--page", "page of a PDF or slide of a deck (default 1)", "int", False, None, "page"),
          Arg("--region", "look at part of the image: x,y,width,height as fractions (0.5,0,0.5,1 = right half) or pixels", required=False),
          Arg("--detail", "low | normal | high: how large a picture is sent (default normal)", required=False, default="normal"),
          Arg("--text", "PDF only: return the text layer instead of looking", "bool", False, False, "text_only"),
          Arg("--refresh", "look again instead of using the remembered answer", "bool", False, False)],
         group="Look", examples=['da look outputs/fee_by_region.png', 'da look outputs/pbi/overview.png "Do any labels overlap or get cut off?"',
                                 'da look data/branch_operations_memo.pdf --page 2', 'da look outputs/review.pptx --page 3 "Is the chart readable?"'])
def cmd_look(path: str, question: str | None = None, page: int | None = None, region: str | None = None, detail: str = "normal",
             text_only: bool = False, refresh: bool = False) -> dict:
    f = config.in_workspace(path, must_exist=True)
    ext = f.suffix.lower()
    if detail not in SIDES:
        return fail("--detail is low, normal or high")
    rel = config.rel(f)
    notes: list[str] = []
    try:
        if ext in IMAGE_EXT:
            facts = image_facts(f)
            notes.append(f"{facts['width']}×{facts['height']} px, {facts['bytes'] // 1024} KB")
            if facts.get("warning"):
                notes.append(facts["warning"])
            image = f
        elif ext == ".pdf":
            facts = pdf_facts(f)
            notes.append(f"{facts['pages']} page(s); " + (f"text layer on {facts['text_layer']} of the first {facts['checked_pages']}"
                                                         if facts["text_layer"] else "no text layer (scanned or drawn pages)"))
            if text_only or (facts["text_layer"] and question is None and page is None):
                text, skipped = pdf_text(f, [page] if page else None)
                if text:
                    if skipped:
                        notes.append(f"{skipped} more page(s) did not fit: da look {rel} --page N --text")
                    return ok(f"{rel}: text of {'page ' + str(page) if page else 'the document'}", text=text, notes=notes,
                              hint=f'to see how a page looks (charts, tables, layout): da look {rel} --page N "<question>"')
                notes.append("no text could be extracted; looking at the page instead")
            image = render_pdf_page(f, page or 1, SIDES[detail])
            notes.append(f"looking at page {page or 1}")
        elif ext in (".pptx", ".ppt"):
            image = render_slide(f, page or 1)
            notes.append(f"looking at slide {page or 1}")
        else:
            return fail(f"cannot look at a {ext or 'file without extension'}", "images (.png .jpg), PDFs and decks (.pptx) can be looked at; "
                                                                                "tables and text are read with da sql or cat")
        r = see(image, question, detail=detail, region=region, refresh=refresh)
    except CannotLook as e:
        if notes:
            return ok(f"{rel}: could not be looked at, but: " + "; ".join(notes), notes=[str(e)], hint=e.hint)
        return fail(str(e), e.hint)
    notes.append(f"sent as {r['sent'][0]}×{r['sent'][1]} px" + (f", region {region}" if region else "") +
                 (", answer remembered from an earlier look" if r["cached"] else f", {r['seconds']:.0f} s"))
    return ok(f"looked at {rel}", text=r["answer"], notes=notes,
              hint='ask something specific for a sharper answer: da look <file> "<question>"; --region zooms in; numbers are best verified from the data')
