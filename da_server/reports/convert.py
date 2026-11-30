"""Office conversions that need an office program: Word → PDF (with its fields brought up to date), recalculating
a workbook, anything → PDF through LibreOffice.

Which program does the work is decided once per call, by what is on the machine and the `office` setting:

| System | First choice | Otherwise |
|---|---|---|
| Windows | Microsoft Word / Excel / PowerPoint through COM | LibreOffice (`soffice`) |
| macOS, Linux | LibreOffice (`soffice`) | nothing: the caller says what was not made, and why |

COM calls start a program of their own (`DispatchEx`), never attach to a window the user has open, and quit only
what they started.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

_lock = threading.Lock()                 # one conversion at a time: office programs are not re-entrant
WD_PDF = 17
NOWIN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _setting() -> str:
    try:
        from .. import config
        return str(config.settings().get("office") or "auto")
    except Exception:
        return "auto"


def soffice() -> str | None:
    """LibreOffice's command-line program, when it is installed."""
    if _setting() == "none":
        return None
    for name in ("soffice", "libreoffice"):
        hit = shutil.which(name)
        if hit:
            return hit
    places = []
    if os.name == "nt":
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
            if base:
                places.append(Path(base) / "LibreOffice" / "program" / "soffice.exe")
    elif sys.platform == "darwin":
        places.append(Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"))
    else:
        places += [Path("/usr/bin/soffice"), Path("/usr/lib/libreoffice/program/soffice"), Path("/opt/libreoffice/program/soffice"),
                   Path("/snap/bin/libreoffice")]
    return next((str(p) for p in places if p.exists()), None)


_com: dict[str, bool] = {}


def has_com(app: str) -> bool:
    """Is Microsoft Word / Excel / PowerPoint installed (Windows only)? Asked of the registry, not by starting it."""
    if os.name != "nt" or _setting() in ("libreoffice", "none"):
        return False
    if app not in _com:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{app}.Application\\CLSID"):
                _com[app] = True
        except OSError:
            _com[app] = False
    return _com[app]


def available() -> dict:
    return {"word": has_com("Word"), "excel": has_com("Excel"), "powerpoint": has_com("PowerPoint"), "libreoffice": bool(soffice())}


def _soffice_convert(src: Path, target_ext: str, out_dir: Path, timeout: int = 240) -> Path:
    """`soffice --convert-to`. A profile folder of its own, so a LibreOffice the user has open is not in the way."""
    exe = soffice()
    if not exe:
        raise RuntimeError("LibreOffice is not installed")
    profile = Path(tempfile.mkdtemp(prefix="tharavu_lo_"))
    try:
        r = subprocess.run([exe, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore", "--convert-to", target_ext,
                            "--outdir", str(out_dir), str(src)], capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)
        out = out_dir / (src.stem + "." + target_ext.split(":")[0])
        if not out.exists():
            raise RuntimeError("LibreOffice did not produce the file: " + (r.stderr or r.stdout).strip()[-300:])
        return out
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def _word(fn):
    """Run `fn(app)` in a Word of our own."""
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    app = None
    try:
        app = win32com.client.DispatchEx("Word.Application")
        app.Visible = False
        app.DisplayAlerts = 0
        return fn(app)
    finally:
        try:
            if app is not None:
                app.Quit(False)
        except Exception:
            pass
        pythoncom.CoUninitialize()


def docx_to_pdf(docx: Path, pdf: Path, update_fields: bool = True) -> dict:
    """Export a Word document as PDF. With Word, the table of contents and page references are brought up to date
    first and saved back into the .docx. Returns {"ok", "by", "error", "updated"}."""
    docx, pdf = Path(docx).resolve(), Path(pdf).resolve()
    with _lock:
        if has_com("Word"):
            def work(app):
                doc = app.Documents.Open(str(docx), False, False, False)        # ConfirmConversions, ReadOnly, AddToRecentFiles
                try:
                    if update_fields:
                        for i in range(1, doc.TablesOfContents.Count + 1):
                            doc.TablesOfContents(i).Update()
                        doc.Fields.Update()
                        doc.Save()
                    doc.ExportAsFixedFormat(str(pdf), WD_PDF)
                finally:
                    doc.Close(False)
            try:
                _word(work)
                return {"ok": pdf.exists(), "by": "Word", "error": None if pdf.exists() else "Word did not write the PDF", "updated": update_fields}
            except Exception as e:
                err = f"Word could not export it ({type(e).__name__}: {str(e)[:160]})"
                if not soffice():
                    return {"ok": False, "by": "Word", "error": err, "updated": False}
        if soffice():
            try:
                out = _soffice_convert(docx, "pdf", pdf.parent)
                if out != pdf:
                    out.replace(pdf)
                return {"ok": True, "by": "LibreOffice", "error": None, "updated": False}
            except Exception as e:
                return {"ok": False, "by": "LibreOffice", "error": str(e)[:300], "updated": False}
    return {"ok": False, "by": None, "updated": False,
            "error": "a PDF needs Microsoft Word or LibreOffice on this computer; the .docx and the .html were written"}


def update_docx(docx: Path) -> dict:
    """Bring a document's table of contents and fields up to date in place (Word only)."""
    docx = Path(docx).resolve()
    if not has_com("Word"):
        return {"ok": False, "by": None}
    with _lock:
        def work(app):
            doc = app.Documents.Open(str(docx), False, False, False)
            try:
                for i in range(1, doc.TablesOfContents.Count + 1):
                    doc.TablesOfContents(i).Update()
                doc.Fields.Update()
                doc.Save()
            finally:
                doc.Close(False)
        try:
            _word(work)
            return {"ok": True, "by": "Word"}
        except Exception as e:
            return {"ok": False, "by": "Word", "error": f"{type(e).__name__}: {str(e)[:160]}"}


def recalc_xlsx(path: Path) -> dict:
    """Have a spreadsheet program calculate every formula of a workbook and save the values into the file, so that
    programs that only read values (a viewer, pandas, this application's previews) see them.
    Returns {"ok", "by", "error"}."""
    path = Path(path).resolve()
    with _lock:
        if has_com("Excel"):
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            app = None
            try:
                app = win32com.client.DispatchEx("Excel.Application")
                app.Visible = False
                app.DisplayAlerts = False
                app.AskToUpdateLinks = False
                wb = app.Workbooks.Open(str(path), 0, False)                     # UpdateLinks: none, ReadOnly: no
                try:
                    app.CalculateFullRebuild()
                    wb.Save()
                finally:
                    wb.Close(False)
                return {"ok": True, "by": "Excel", "error": None}
            except Exception as e:
                err = f"Excel could not recalculate it ({type(e).__name__}: {str(e)[:160]})"
                if not soffice():
                    return {"ok": False, "by": "Excel", "error": err}
            finally:
                try:
                    if app is not None:
                        app.Quit()
                except Exception:
                    pass
                pythoncom.CoUninitialize()
        if soffice():
            tmp = Path(tempfile.mkdtemp(prefix="tharavu_xl_"))
            try:
                out = _soffice_convert(path, "xlsx:Calc MS Excel 2007 XML", tmp)
                time.sleep(0.1)
                shutil.copyfile(out, path)
                return {"ok": True, "by": "LibreOffice", "error": None}
            except Exception as e:
                return {"ok": False, "by": "LibreOffice", "error": str(e)[:300]}
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    return {"ok": False, "by": None, "error": "no spreadsheet program is installed to calculate the formulas"}


def to_pdf(src: Path, pdf: Path) -> dict:
    """Any office file to PDF through LibreOffice (the fallback for decks where there is no PowerPoint)."""
    src, pdf = Path(src).resolve(), Path(pdf).resolve()
    if not soffice():
        return {"ok": False, "by": None, "error": "LibreOffice is not installed"}
    with _lock:
        try:
            out = _soffice_convert(src, "pdf", pdf.parent)
            if out != pdf:
                out.replace(pdf)
            return {"ok": True, "by": "LibreOffice", "error": None}
        except Exception as e:
            return {"ok": False, "by": "LibreOffice", "error": str(e)[:300]}
