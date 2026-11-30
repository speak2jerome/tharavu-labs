"""A deck as a PDF and as pictures of its slides.

Where Microsoft PowerPoint is installed (Windows) it does the export itself, through COM, so the PDF is exactly the
deck. PowerPoint is a single-instance application: automating it attaches to the window the user may already have
open. So this module never quits a PowerPoint it did not start, never touches presentations it did not open, and
opens its own copy without a window.

Everywhere else (macOS, Linux, a Windows machine without Office) LibreOffice converts the deck, when it is
installed: the layout is close, fonts that are not on the machine are substituted. Without either, the .pptx is
still written and the caller is told what was not made and why.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import psutil

PP_SAVE_AS_PDF = 32
QUIT_WAIT_S = 8                   # how long a PowerPoint this module started gets to exit after Quit
_lock = threading.Lock()          # one export at a time: PowerPoint's object model is not re-entrant


def _pids() -> set[int]:
    return {p.pid for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").upper() == "POWERPNT.EXE"}


class _PowerPoint:
    """Open one presentation read-only and without a window; leave everything else as it was.

    "Ours" is decided by process id, not by "was PowerPoint running": the processes that appear when this export
    asks for PowerPoint are the ones it may quit, and it waits for them to be gone before returning. Without the
    wait, an export that follows immediately attaches to the instance that is still shutting down and then, seeing
    PowerPoint "already running", leaves a process behind (found by test)."""

    def __init__(self, path: Path):
        self.path, self.app, self.pres = Path(path).resolve(), None, None
        self.ours: set[int] = set()

    def __enter__(self):
        import pythoncom
        import win32com.client.dynamic
        pythoncom.CoInitialize()
        before = _pids()
        try:
            self.app = win32com.client.dynamic.Dispatch("PowerPoint.Application")
        except Exception as e:
            pythoncom.CoUninitialize()
            raise RuntimeError(f"PowerPoint is not available ({type(e).__name__}); the .pptx was written, but PDF and "
                               "image export need Microsoft PowerPoint") from None
        self.ours = _pids() - before
        self.pres = self.app.Presentations.Open(str(self.path), True, False, False)     # ReadOnly, Untitled, WithWindow
        return self                # callers use .pres and keep no reference of their own: a COM object that outlives
        #                            this block keeps PowerPoint alive after Quit and faults when it is finally released

    def __exit__(self, *exc):
        import gc
        import pythoncom
        quit_ours = False
        try:
            try:
                if self.pres is not None:
                    self.pres.Close()
            except Exception:
                pass
            self.pres = None
            try:
                # quit only a PowerPoint this export started and that has nothing else open
                quit_ours = bool(self.ours) and self.app is not None and self.app.Presentations.Count == 0
                if quit_ours:
                    self.app.Quit()
            except Exception:
                pass
        finally:
            self.pres = self.app = None
            gc.collect()
            pythoncom.CoUninitialize()
        if quit_ours:
            procs = []
            for pid in self.ours:
                try:
                    procs.append(psutil.Process(pid))
                except psutil.Error:
                    pass
            _, alive = psutil.wait_procs(procs, timeout=QUIT_WAIT_S)
            for p in alive:                                  # asked to quit, nothing open, still there: end it
                try:
                    p.terminate()
                except psutil.Error:
                    pass
            psutil.wait_procs(alive, timeout=5)


NEITHER = ("a PDF of the deck needs Microsoft PowerPoint or LibreOffice on this computer; the .pptx was written "
           "and opens in PowerPoint, Keynote, Google Slides and LibreOffice")


def _by_libreoffice(pptx_path: Path, pdf_path: Path) -> dict:
    from . import convert
    r = convert.to_pdf(pptx_path, pdf_path)
    if not r["ok"]:
        return {"ok": False, "error": f"LibreOffice could not convert the deck: {r['error']}"}
    try:
        from pypdf import PdfReader
        pages = len(PdfReader(str(pdf_path)).pages)
    except Exception:  # noqa: BLE001
        pages = None
    return {"ok": True, "path": str(pdf_path), "pages": pages, "by": "LibreOffice"}


def pptx_to_pdf(pptx_path: Path, pdf_path: Path, timeout_s: int = 180) -> dict:
    """{"ok": True, "path": str, "pages": n, "by": "PowerPoint" | "LibreOffice"} or {"ok": False, "error": "..."}."""
    from . import convert
    pptx_path, pdf_path = Path(pptx_path), Path(pdf_path).resolve()
    if not pptx_path.is_file():
        return {"ok": False, "error": f"no such deck: {pptx_path.name}"}
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if not convert.has_com("PowerPoint"):
        return _by_libreoffice(pptx_path, pdf_path) if convert.soffice() else {"ok": False, "error": NEITHER}
    if not _lock.acquire(timeout=timeout_s):
        return {"ok": False, "error": "another export is still running"}
    try:
        with _PowerPoint(pptx_path) as pp:
            pages = int(pp.pres.Slides.Count)
            pp.pres.SaveAs(str(pdf_path), PP_SAVE_AS_PDF)
        t0 = time.time()
        while not pdf_path.exists() and time.time() - t0 < 20:
            time.sleep(0.2)
        if not pdf_path.exists():
            return {"ok": False, "error": "PowerPoint did not write the PDF"}
        return {"ok": True, "path": str(pdf_path), "pages": pages, "by": "PowerPoint"}
    except Exception as e:  # COM errors carry little structure; the message is what helps
        if convert.soffice():                                 # PowerPoint is there but would not: try the other way
            r = _by_libreoffice(pptx_path, pdf_path)
            if r["ok"]:
                return r
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    finally:
        _lock.release()


def pptx_to_images(pptx_path: Path, out_dir: Path, width_px: int = 1600) -> list[Path]:
    """One PNG per slide (slide_01.png, …), for visual checks and previews. Raises RuntimeError when neither
    PowerPoint nor LibreOffice is there to draw them."""
    from . import convert
    pptx_path, out_dir = Path(pptx_path), Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    if not convert.has_com("PowerPoint"):
        if not convert.soffice():
            raise RuntimeError("pictures of the slides need Microsoft PowerPoint or LibreOffice on this computer")
        import shutil
        import tempfile

        import pypdfium2
        tmp = Path(tempfile.mkdtemp(prefix="tharavu_deck_"))
        try:
            r = _by_libreoffice(pptx_path, tmp / (pptx_path.stem + ".pdf"))
            if not r["ok"]:
                raise RuntimeError(r["error"])
            from .. import hostos
            with hostos.PDFIUM:                      # PDFium is one thread at a time
                doc = pypdfium2.PdfDocument(r["path"])
                try:
                    for i in range(len(doc)):
                        page = doc[i]
                        target = out_dir / f"slide_{i + 1:02d}.png"
                        bitmap = page.render(scale=width_px / page.get_width())
                        try:
                            bitmap.to_pil().save(target)
                        finally:
                            bitmap.close()
                            page.close()
                        out.append(target)
                finally:
                    doc.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return out
    with _lock, _PowerPoint(pptx_path) as pp:
        height = int(width_px * pp.pres.PageSetup.SlideHeight / pp.pres.PageSetup.SlideWidth)
        for i in range(1, int(pp.pres.Slides.Count) + 1):
            target = out_dir / f"slide_{i:02d}.png"
            pp.pres.Slides(i).Export(str(target), "PNG", width_px, height)
            out.append(target)
    return out
