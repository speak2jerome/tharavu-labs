"""Files attached to a chat.

An attached file is saved in the workspace's `uploads/` folder, where the analyst can reach it like any other
file. What the analyst is *told* about it depends on what it is, so that a large file never has to be poured into
the model's context to be useful:

| The file is | Mode | What the analyst gets with the message |
|---|---|---|
| a table (CSV, Excel, Parquet, JSON) | `table` | its name in SQL (`files.<name>`), rows and columns |
| a short text (up to `attach_inline_chars`) | `inline` | its whole text |
| a longer document (PDF, Word, slides, text) | `indexed` | a line saying it is indexed and how to search and read it |
| a picture | `image` | how to look at it (`da look`) |
| an archive, a Power BI file, a database | `file` | what to do with it |
| a scanned PDF or a type that cannot be read | `file` | that it could not be read as text, and what works instead |

The record of each attachment (what it was found to be) is kept in STATE, not in the workspace: the analyst
cannot edit what it was told.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import time
from pathlib import Path

from . import config, ingest, library, workspaces

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
TABLE_EXT = {".csv", ".tsv", ".parquet", ".pq", ".xlsx", ".xlsm", ".jsonl", ".ndjson"}
ARCHIVE_EXT = {".zip", ".7z", ".tar", ".gz", ".tgz", ".rar"}
POWERBI_EXT = {".pbix", ".pbip", ".pbit"}
DB_EXT = {".sqlite", ".db", ".duckdb"}
_lock = threading.RLock()


class UploadError(ValueError):
    pass


def _records_file(wid: str) -> Path:
    return config.STATE / "uploads" / f"{wid}.json"


def _load(wid: str) -> dict[str, dict]:
    try:
        return json.loads(_records_file(wid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(wid: str, data: dict[str, dict]) -> None:
    f = _records_file(wid)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(f)


def _safe_name(name: str) -> str:
    name = Path((name or "file").replace("\\", "/")).name
    name = re.sub(r'[<>:"|?*\x00-\x1f]+', "_", name).strip(" .")
    return (name or "file")[:120]


def _sha(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _human(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024
    return f"{n} bytes"


def _tables(ws: Path, path: Path) -> list[dict]:
    """The SQL names an attached table file got, with rows and columns (best effort)."""
    from .engine import engine
    out = []
    try:
        eng = engine()
        eng.refresh_files(force=True)
        rel = config.rel(path, ws)
        for f in eng.file_objects():
            if f["file"] != rel:
                continue
            info = {"table": f["table"], "sheet": f.get("sheet"), "rows": None, "columns": None}
            try:
                cols = eng.describe(f["table"])
                info["columns"] = [c["name"] for c in cols]
                t, _ = eng.run(f"SELECT count(*) FROM {f['table']}", timeout_s=20)
                info["rows"] = int(t.column(0)[0].as_py())
            except Exception:
                pass
            out.append(info)
    except Exception as e:
        print(f"[uploads] could not list the tables of {path.name}: {type(e).__name__}: {e}", flush=True)
    return out


def attach(wid: str, filename: str, source) -> dict:
    """Save one attached file into the workspace's uploads/ and work out what it is.
    `source`: a path, or a binary file object. Returns the attachment record (see the module text)."""
    ws = workspaces.path(wid)
    folder = workspaces.ensure("uploads", ws)
    name = _safe_name(filename)
    limit = int(config.settings().get("attach_max_mb") or 300) * 1024 * 1024
    tmp = folder / f".incoming_{time.time_ns()}"
    try:
        if isinstance(source, (str, Path)):
            shutil.copyfile(source, tmp)
        else:
            with open(tmp, "wb") as out:
                shutil.copyfileobj(source, out)
        size = tmp.stat().st_size
        if size == 0:
            raise UploadError(f"{name} is empty")
        if size > limit:
            raise UploadError(f"{name} is {_human(size)}: larger than the limit of {limit // (1024 * 1024)} MB "
                              "(Settings → Documents). Put very large data files in the workspace's data/ folder instead")
        sha = _sha(tmp)
        with _lock:
            known = _load(wid)
            dest = folder / name
            n = 2
            while dest.exists():
                rec = known.get(config.rel(dest, ws))
                if rec and rec.get("sha") == sha:              # the same file attached again: nothing to redo
                    tmp.unlink()
                    return rec
                dest = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
                n += 1
            tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    with workspaces.use(wid):
        rec = _classify(wid, ws, dest, sha)
    with _lock:
        known = _load(wid)
        known[rec["path"]] = rec
        _save(wid, known)
    return rec


def _classify(wid: str, ws: Path, path: Path, sha: str) -> dict:
    ext = path.suffix.lower()
    rec = {"path": config.rel(path, ws), "name": path.name, "bytes": path.stat().st_size, "sha": sha, "at": time.time(),
           "kind": "file", "mode": "file", "detail": "", "chars": None, "pages": None, "parts": None, "tables": [], "doc": None}
    if ext in IMAGE_EXT:
        rec.update(kind="image", mode="image")
        try:
            from PIL import Image
            with Image.open(path) as im:
                rec["detail"] = f"{im.width}×{im.height}"
        except Exception:
            pass
        return rec
    if ext in ARCHIVE_EXT:
        rec.update(kind="archive", detail="an archive: unpack it in the shell, then `da files`")
        return rec
    if ext in POWERBI_EXT:
        rec.update(kind="powerbi", detail="a Power BI file: `da pbi open` reads it")
        return rec
    if ext in DB_EXT:
        rec.update(kind="database", detail="a database file")
        return rec
    if ext in TABLE_EXT:
        rec.update(kind="table", mode="table", tables=_tables(ws, path))
        if rec["tables"]:
            return rec
        rec.update(mode="file", detail="it could not be read as a table")       # fall through: maybe it reads as text
    try:
        blocks, info = ingest.read(path)
    except ingest.CannotRead as e:
        rec.update(kind="document" if ext in ingest.DOC_EXT else rec["kind"], detail=str(e))
        return rec
    except Exception as e:
        rec["detail"] = f"it could not be read ({type(e).__name__})"
        return rec
    rec.update(kind="document", chars=info.get("chars"), pages=info.get("pages"), detail=ingest.describe(info))
    if (info.get("chars") or 0) <= int(config.settings().get("attach_inline_chars") or 6000):
        rec["mode"] = "inline"
        return rec
    doc = library.add(library.uploads_collection(wid), path, name=path.name, by="user", stored_path=rec["path"])
    if doc["status"] == "ready":
        rec.update(mode="indexed", parts=doc["parts"], doc=doc["id"])
    else:
        rec.update(detail=f"{rec['detail']}; indexing failed: {doc['error']}")
    return rec


def records(wid: str) -> list[dict]:
    """What is attached in a workspace (files deleted by hand since are left out), newest first."""
    ws = workspaces.path(wid)
    with _lock:
        known = _load(wid)
    return sorted((r for p, r in known.items() if (ws / p).is_file()), key=lambda r: -r.get("at", 0))


def get(wid: str, path: str) -> dict | None:
    return _load(wid).get(path.replace("\\", "/"))


def remove(wid: str, path: str) -> bool:
    """Take an attachment out: its file, its record and its parts in the index."""
    path = path.replace("\\", "/")
    ws = workspaces.path(wid)
    full = config.in_workspace(path, base=ws)
    if workspaces.sub("uploads", ws).resolve() not in full.parents:
        raise UploadError(f"only files in {workspaces.sub_rel('uploads', ws)}/ are attachments")
    with _lock:
        known = _load(wid)
        rec = known.pop(path, None)
        _save(wid, known)
    if rec and rec.get("doc"):
        try:
            library.remove(rec["doc"], keep_file=True)
        except KeyError:
            pass
    existed = full.is_file()
    full.unlink(missing_ok=True)
    return existed or rec is not None


def public(rec: dict) -> dict:
    """What the Studio shows on an attachment chip and stores with the message."""
    return {k: rec.get(k) for k in ("path", "name", "bytes", "kind", "mode", "detail", "pages", "parts", "chars")} | {
        "tables": [t["table"] for t in rec.get("tables") or []]}


# ---------------------------------------------------------------------------------------------- for the analyst
def prompt_block(wid: str, paths: list[str]) -> tuple[str, list[dict]]:
    """What is added to the user's message about its attachments, and the records of the attachments found."""
    ws = workspaces.path(wid)
    found = []
    for p in dict.fromkeys(str(x).replace("\\", "/") for x in paths or []):
        rec = get(wid, p)
        if rec and (ws / rec["path"]).is_file():
            found.append(rec)
    if not found:
        return "", []
    budget = 3 * int(config.settings().get("attach_inline_chars") or 6000)
    lines = ["", "", "[Attached to this message. The files are in /workspace/uploads.]"]
    for i, r in enumerate(found, 1):
        head = f"{i}. {r['path']}"
        size = _human(r["bytes"])
        if r["mode"] == "table":
            bits = []
            for t in r["tables"]:
                shape = (f" ({t['rows']:,} rows × {len(t['columns'])} columns)" if t.get("rows") is not None and t.get("columns") else "")
                bits.append(f"`{t['table']}`{shape}")
            lines.append(f"{head} — table data, {size}. In SQL: " + ", ".join(bits) + ". `da know <table>` profiles one.")
        elif r["mode"] == "indexed":
            lines.append(f"{head} — {r['detail']}. Too long to read whole: it is indexed in {r['parts']} parts. "
                         f"Find what you need with `da kb search \"<question>\" --in \"{r['name']}\"`, then read around a hit with "
                         f"`da kb read \"{r['name']}\" --part <n> --around 1`" + (" (or `--pages a-b`)." if r.get("pages") else "."))
        elif r["mode"] == "inline":
            text = ""
            try:
                text = ingest.text_of(ws / r["path"])
            except Exception:
                text = ""
            if text and len(text) <= budget:
                budget -= len(text)
                lines.append(f"{head} — {r['detail']}. Its full text:\n<<< {r['name']}\n{text}\n>>>")
            else:
                lines.append(f"{head} — {r['detail']}. Short: read it with `cat \"{r['path']}\"`.")
        elif r["mode"] == "image":
            lines.append(f"{head} — a picture" + (f", {r['detail']}" if r["detail"] else "") + f". See it: `da look \"{r['path']}\" \"<what you want to know>\"`.")
        elif r["kind"] == "archive":
            lines.append(f"{head} — an archive, {size}. Unpack it into data/ in the shell (unzip, tar, or Python's zipfile), then `da files`.")
        elif r["kind"] == "powerbi":
            lines.append(f"{head} — a Power BI file, {size}. `da pbi open \"{r['path']}\"` reads it (see `da guide powerbi`).")
        elif r["kind"] == "database":
            lines.append(f"{head} — a database file, {size}. Read a table with `da sql \"SELECT * FROM sqlite_scan('{r['path']}', '<table>')\"`.")
        else:
            lines.append(f"{head} — {size}. {r['detail'] or 'It could not be read as text.'}")
    return "\n".join(lines), found
