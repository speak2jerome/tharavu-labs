"""The library: documents the analyst can search instead of being handed whole.

Two kinds of collection share one machinery:

* **Knowledge base** collections (`kb`): what the user chooses to keep for the analyst to consult — policies,
  definitions, data dictionaries, past reports, methods. The user adds documents in the Studio, switches a
  collection on by default or not, and picks per chat which ones that chat may search (sessions: `kb`).
* **Uploads** (`uploads`): one collection per workspace, holding the large files attached to chats there
  (uploads.py). It is always searchable from chats in that workspace.

A document is read into text (ingest.py), cut into parts, and each part gets a vector (vectors.py). The parts'
text of record is here, in SQLite, next to a full-text index. A search asks both — the vector store for parts that
*mean* the same, the full-text index for parts that *say* the same (a code, a name, a number) — and merges the two
rankings, so neither a paraphrase nor an exact term is missed.

Nothing here is visible to the sandbox except through `da kb …`, and those commands return passages, never files.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from . import config, context, guides, ingest, vectors
from .commands import Arg, command, fail, ok, rows_table

_lock = threading.RLock()
_db: sqlite3.Connection | None = None
RRF_K = 60


class LibraryError(ValueError):
    pass


def db() -> sqlite3.Connection:
    global _db
    with _lock:
        if _db is None:
            path = config.STATE / "library.sqlite"
            path.parent.mkdir(parents=True, exist_ok=True)
            _db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
            _db.executescript("""
                CREATE TABLE IF NOT EXISTS collections (id TEXT PRIMARY KEY, name TEXT, description TEXT, kind TEXT,
                    workspace TEXT, default_on INTEGER, embedder TEXT, store TEXT, created_at REAL, updated_at REAL);
                CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, collection TEXT, name TEXT, title TEXT, path TEXT,
                    kind TEXT, bytes INTEGER, chars INTEGER, pages INTEGER, parts INTEGER, sha TEXT, status TEXT, error TEXT,
                    added_at REAL, added_by TEXT);
                CREATE INDEX IF NOT EXISTS documents_coll ON documents (collection);
                CREATE TABLE IF NOT EXISTS parts (doc TEXT, n INTEGER, collection TEXT, page INTEGER, heading TEXT, text TEXT,
                    PRIMARY KEY (doc, n));
                CREATE VIRTUAL TABLE IF NOT EXISTS parts_fts USING fts5(text, heading, doc UNINDEXED, n UNINDEXED,
                    collection UNINDEXED, tokenize = 'porter unicode61');
            """)
            # R-023: how a collection cuts and searches, and a document's own way of cutting (added to libraries
            # made before; NULL means the defaults)
            for table, column in (("collections", "settings"), ("documents", "chunking")):
                try:
                    _db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
                except sqlite3.OperationalError:
                    pass                                   # there already
        return _db


DEFAULT_SETTINGS = {"chunking": {"strategy": "auto", "size": None, "overlap": None},
                    "retrieval": {"mode": "hybrid", "k": None, "neighbors": 0, "min_similarity": 0.0}}
MODES = ("hybrid", "meaning", "words")


def clean_settings(s: dict | None, base: dict | None = None) -> dict:
    """A collection's settings, checked, over `base` (the defaults)."""
    out = json.loads(json.dumps(base or DEFAULT_SETTINGS))
    for part in ("chunking", "retrieval"):
        for k, v in ((s or {}).get(part) or {}).items():
            if k not in out[part]:
                raise LibraryError(f"'{k}' is not a {part} setting")
            out[part][k] = v
    c, r = out["chunking"], out["retrieval"]
    if c["strategy"] not in ingest.STRATEGIES:
        raise LibraryError(f"no such way of cutting: {c['strategy']}")
    for k, lo, hi in (("size", 200, 8000), ("overlap", 0, 4000)):
        if c[k] not in (None, ""):
            c[k] = max(lo, min(hi, int(c[k])))
        else:
            c[k] = None
    if r["mode"] not in MODES:
        raise LibraryError(f"no such way of searching: {r['mode']} (choose from {', '.join(MODES)})")
    r["k"] = None if r["k"] in (None, "") else max(1, min(30, int(r["k"])))
    r["neighbors"] = max(0, min(3, int(r["neighbors"] or 0)))
    r["min_similarity"] = max(0.0, min(0.95, float(r["min_similarity"] or 0)))
    return out


def settings_of(c: dict) -> dict:
    try:
        return clean_settings(json.loads(c.get("settings") or "{}"))
    except (ValueError, LibraryError):
        return clean_settings(None)


def close() -> None:
    global _db
    with _lock:
        if _db is not None:
            _db.close()
            _db = None


def _files_dir(cid: str) -> Path:
    return config.STATE / "library" / "files" / cid


# ====================================================================== collections
_COLL = "id, name, description, kind, workspace, default_on, embedder, store, created_at, updated_at, settings"


def _coll_row(r) -> dict:
    d = dict(zip(_COLL.split(", "), r))
    d["default_on"] = bool(d["default_on"])
    d["settings"] = settings_of(d)
    return d


def collections(kind: str | None = "kb", counts: bool = True) -> list[dict]:
    with _lock:
        rows = db().execute(f"SELECT {_COLL} FROM collections" + (" WHERE kind = ?" if kind else "") + " ORDER BY lower(name)",
                            (kind,) if kind else ()).fetchall()
        out = [_coll_row(r) for r in rows]
        if counts:
            for c in out:
                n = db().execute("SELECT count(*), coalesce(sum(parts), 0), coalesce(sum(chars), 0) FROM documents "
                                 "WHERE collection = ? AND status = 'ready'", (c["id"],)).fetchone()
                c["documents"], c["parts"], c["chars"] = int(n[0]), int(n[1]), int(n[2])
    return out


def collection(cid: str) -> dict:
    with _lock:
        r = db().execute(f"SELECT {_COLL} FROM collections WHERE id = ?", (cid,)).fetchone()
    if r is None:
        raise KeyError(cid)
    return _coll_row(r)


def _new_collection(cid: str, name: str, description: str, kind: str, workspace: str | None, default_on: bool) -> dict:
    now = time.time()
    with _lock:
        db().execute(f"INSERT INTO collections ({_COLL}) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (cid, name, description, kind, workspace, 1 if default_on else 0, vectors.embedder().name,
                      vectors.store().name, now, now, None))
    return collection(cid)


def create_collection(name: str, description: str = "", default_on: bool = True) -> dict:
    name = " ".join((name or "").split())[:60]
    if not name:
        raise LibraryError("a collection needs a name")
    if name.lower() in {c["name"].lower() for c in collections(counts=False)}:
        raise LibraryError(f"there is already a collection called '{name}'")
    return _new_collection("kb_" + secrets.token_hex(4), name, (description or "").strip()[:400], "kb", None, default_on)


def update_collection(cid: str, name: str | None = None, description: str | None = None, default_on: bool | None = None,
                      settings: dict | None = None) -> dict:
    """Rename, describe, switch on by default, or change how it cuts and searches. A new way of cutting applies to
    documents added from now on; `reindex` cuts the ones already there again."""
    c = collection(cid)
    if settings is not None:
        new = clean_settings(settings, c["settings"])
        with _lock:
            db().execute("UPDATE collections SET settings = ?, updated_at = ? WHERE id = ?", (json.dumps(new), time.time(), cid))
        c = collection(cid)
    if name is not None:
        name = " ".join(name.split())[:60]
        if not name:
            raise LibraryError("a collection needs a name")
        if name.lower() in {x["name"].lower() for x in collections(counts=False) if x["id"] != cid}:
            raise LibraryError(f"there is already a collection called '{name}'")
        c["name"] = name
    if description is not None:
        c["description"] = description.strip()[:400]
    if default_on is not None:
        c["default_on"] = bool(default_on)
    with _lock:
        db().execute("UPDATE collections SET name = ?, description = ?, default_on = ?, updated_at = ? WHERE id = ?",
                     (c["name"], c["description"], 1 if c["default_on"] else 0, time.time(), cid))
    return collection(cid)


def delete_collection(cid: str) -> None:
    c = collection(cid)
    with _lock:
        d = db()
        d.execute("DELETE FROM parts_fts WHERE collection = ?", (cid,))
        d.execute("DELETE FROM parts WHERE collection = ?", (cid,))
        d.execute("DELETE FROM documents WHERE collection = ?", (cid,))
        d.execute("DELETE FROM collections WHERE id = ?", (cid,))
    try:
        vectors.store(c.get("store")).drop(cid)
    except Exception as e:
        print(f"[library] could not drop the vectors of {cid}: {type(e).__name__}: {e}", flush=True)
    shutil.rmtree(_files_dir(cid), ignore_errors=True)


def uploads_collection(wid: str, create: bool = True) -> str | None:
    """The id of a workspace's uploads collection."""
    cid = "up_" + re.sub(r"[^a-z0-9_-]", "-", wid.lower())
    try:
        collection(cid)
        return cid
    except KeyError:
        if not create:
            return None
    _new_collection(cid, "Attached files", "Files attached to chats in this workspace", "uploads", wid, True)
    return cid


# ====================================================================== documents
_DOC = "id, collection, name, title, path, kind, bytes, chars, pages, parts, sha, status, error, added_at, added_by, chunking"


def _doc_row(r) -> dict:
    d = dict(zip(_DOC.split(", "), r))
    try:
        d["chunking"] = json.loads(d["chunking"]) if d.get("chunking") else None
    except ValueError:
        d["chunking"] = None
    return d


def documents(cid: str | None = None) -> list[dict]:
    with _lock:
        rows = db().execute(f"SELECT {_DOC} FROM documents" + (" WHERE collection = ?" if cid else "") + " ORDER BY lower(name)",
                            (cid,) if cid else ()).fetchall()
    return [_doc_row(r) for r in rows]


def document(doc_id: str) -> dict:
    with _lock:
        r = db().execute(f"SELECT {_DOC} FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if r is None:
        raise KeyError(doc_id)
    return _doc_row(r)


def find_document(name: str, cids: list[str]) -> dict | None:
    """A document by id, exact name, or the one whose name contains the words given (case-insensitive)."""
    name = (name or "").strip().strip('"\'')
    if not name or not cids:
        return None
    docs = [d for c in cids for d in documents(c)]
    asked = name.lower().replace("\\", "/").lstrip("./")
    key = asked.rsplit("/", 1)[-1]

    def by_path(d: dict) -> bool:
        # The path as given, or its last folders and name (uploads/brief.md, brief.md): whole names only. A file kept
        # in the library is stored under its id (d_3f…9b.md), and "ends with" matched the last letters of that:
        # asking for b.md returned whichever document's id happened to end in b (one time in sixteen; CI, 2026-12-01).
        p = (d["path"] or "").lower().replace("\\", "/")
        return bool(asked) and (p == asked or p.endswith("/" + asked))

    for test in (lambda d: d["id"] == name, lambda d: d["name"].lower() == key, by_path,
                 lambda d: Path(d["name"]).stem.lower() == key, lambda d: key in d["name"].lower()):
        hit = [d for d in docs if test(d)]
        if len(hit) == 1:
            return hit[0]
        if len(hit) > 1:
            return sorted(hit, key=lambda d: -d["added_at"])[0]
    return None


def _sha(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _forget_parts(doc: dict) -> None:
    with _lock:
        d = db()
        d.execute("DELETE FROM parts_fts WHERE doc = ?", (doc["id"],))
        d.execute("DELETE FROM parts WHERE doc = ?", (doc["id"],))
    try:
        c = collection(doc["collection"])
        vectors.store(c.get("store")).delete(doc["collection"], {"doc": doc["id"]})
    except Exception as e:
        print(f"[library] could not delete the vectors of {doc['id']}: {type(e).__name__}: {e}", flush=True)


def _cutting(c: dict, chunking: dict | None) -> dict:
    """The way a document is cut: its own (`chunking`), else its collection's."""
    return clean_settings({"chunking": chunking or {}}, c["settings"])["chunking"]


def parts_of(src: Path, c: dict, chunking: dict | None = None) -> tuple[list, dict]:
    blocks, info = ingest.read(src)
    how = _cutting(c, chunking)
    return ingest.cut_with(blocks, how["strategy"], how["size"], how["overlap"], c.get("embedder")), info


def preview(src: Path, cid: str, chunking: dict | None = None, limit: int = 40) -> dict:
    """How a file would be cut with these settings, without keeping anything: {parts: [{n, page, heading, text,
    chars}], total, sizes: {min, median, max}, strategy}."""
    c = collection(cid)
    parts, info = parts_of(Path(src), c, chunking)
    sizes = sorted(len(p.text) for p in parts) or [0]
    return {"total": len(parts), "strategy": _cutting(c, chunking), "kind": info.get("kind"),
            "sizes": {"min": sizes[0], "median": sizes[len(sizes) // 2], "max": sizes[-1]},
            "parts": [{"n": p.n, "page": p.page, "heading": p.heading, "text": p.text[:1200], "chars": len(p.text)} for p in parts[:limit]]}


def add(cid: str, src: Path, name: str | None = None, by: str = "user", stored_path: str | None = None,
        chunking: dict | None = None) -> dict:
    """Read, cut and index a file into a collection. A document of the same name in the collection is replaced.

    `stored_path`: where the file itself lives when it is not copied into the library (an upload stays in its
    workspace: the path relative to it). Without it the file is copied into the library's own folder.
    `chunking`: this document's own way of being cut ({"strategy", "size", "overlap"}); None: the collection's.
    Returns the document record; `status` is "ready", or "error" with `error` saying why it could not be read."""
    c = collection(cid)
    src = Path(src)
    name = (name or src.name).strip() or src.name
    sha = _sha(src)
    if chunking:
        chunking = _cutting(c, chunking)                      # checked now, before anything is stored
    with _lock:
        old = db().execute(f"SELECT {_DOC} FROM documents WHERE collection = ? AND lower(name) = lower(?)", (cid, name)).fetchone()
    if old is not None:
        old = _doc_row(old)
        if old["sha"] == sha and old["status"] == "ready" and (chunking or None) == (old.get("chunking") or None):
            return old                                         # the same file again, cut the same way: nothing to do
        remove(old["id"], keep_file=bool(stored_path))
    doc_id = "d_" + secrets.token_hex(5)
    if stored_path is None:
        dest = _files_dir(cid) / (doc_id + src.suffix.lower())
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        path = dest.name
    else:
        path = stored_path
    rec = {"id": doc_id, "collection": cid, "name": name, "title": Path(name).stem.replace("_", " "), "path": path, "kind": "",
           "bytes": src.stat().st_size, "chars": 0, "pages": None, "parts": 0, "sha": sha, "status": "indexing", "error": None,
           "added_at": time.time(), "added_by": by, "chunking": json.dumps(chunking) if chunking else None}
    with _lock:
        db().execute(f"INSERT INTO documents ({_DOC}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [rec[k] for k in _DOC.split(", ")])
    try:
        parts, info = parts_of(src, c, chunking)
        emb = vectors.embedder(c.get("embedder"))
        if emb.name != c.get("embedder") and not documents_ready(cid):
            with _lock:                                        # an empty collection takes whatever embeds today
                db().execute("UPDATE collections SET embedder = ? WHERE id = ?", (emb.name, cid))
        elif emb.name != c.get("embedder"):
            raise LibraryError(f"this collection's vectors were made with '{c.get('embedder')}', which is not available now")
        vecs = emb.embed([(p.heading + "\n" + p.text) if p.heading else p.text for p in parts])
        vectors.store(c.get("store")).upsert(cid, [f"{doc_id}:{p.n}" for p in parts], vecs,
                                             [{"doc": doc_id, "n": p.n} for p in parts])
        with _lock:
            d = db()
            d.executemany("INSERT INTO parts VALUES (?,?,?,?,?,?)", [(doc_id, p.n, cid, p.page, p.heading, p.text) for p in parts])
            d.executemany("INSERT INTO parts_fts (text, heading, doc, n, collection) VALUES (?,?,?,?,?)",
                          [(p.text, p.heading, doc_id, p.n, cid) for p in parts])
            d.execute("UPDATE documents SET kind = ?, chars = ?, pages = ?, parts = ?, status = 'ready' WHERE id = ?",
                      (info.get("kind"), info.get("chars"), info.get("pages"), len(parts), doc_id))
            d.execute("UPDATE collections SET updated_at = ? WHERE id = ?", (time.time(), cid))
    except Exception as e:
        msg = str(e) if isinstance(e, (ingest.CannotRead, LibraryError)) else f"{type(e).__name__}: {e}"
        with _lock:
            db().execute("UPDATE documents SET status = 'error', error = ? WHERE id = ?", (msg[:400], doc_id))
        _forget_parts(rec)
    return document(doc_id)


def documents_ready(cid: str) -> int:
    with _lock:
        return int(db().execute("SELECT count(*) FROM documents WHERE collection = ? AND status = 'ready'", (cid,)).fetchone()[0])


def add_text(cid: str, name: str, text: str, by: str = "user") -> dict:
    """A note typed or pasted in the Studio, kept as a Markdown document."""
    name = re.sub(r'[\\/:*?"<>|]+', " ", " ".join((name or "").split()))[:80] or "Note"
    if not name.lower().endswith((".md", ".txt")):
        name += ".md"
    if not (text or "").strip():
        raise LibraryError("the note is empty")
    tmp = config.STATE / "runtime" / f"note_{secrets.token_hex(4)}.md"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(text, encoding="utf-8")
    try:
        return add(cid, tmp, name=name, by=by)
    finally:
        tmp.unlink(missing_ok=True)


def remove(doc_id: str, keep_file: bool = False) -> None:
    doc = document(doc_id)
    _forget_parts(doc)
    with _lock:
        db().execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    if not keep_file:
        c = None
        try:
            c = collection(doc["collection"])
        except KeyError:
            pass
        if c is not None and c["kind"] == "kb":
            (_files_dir(doc["collection"]) / doc["path"]).unlink(missing_ok=True)


def file_of(doc: dict) -> Path | None:
    """Where a document's own file is, when it still exists."""
    try:
        c = collection(doc["collection"])
    except KeyError:
        return None
    if c["kind"] == "kb":
        p = _files_dir(c["id"]) / doc["path"]
    else:
        from . import workspaces
        try:
            p = workspaces.path(c["workspace"]) / doc["path"]
        except KeyError:
            return None
    return p if p.is_file() else None


def reindex(cid: str) -> dict:
    """Make every document's vectors again with the embedder and store configured now (after changing either)."""
    c = collection(cid)
    docs = documents(cid)
    try:
        vectors.store(c.get("store")).drop(cid)
    except Exception:
        pass
    with _lock:
        db().execute("UPDATE collections SET embedder = ?, store = ? WHERE id = ?", (vectors.embedder().name, vectors.store().name, cid))
    done = failed = 0
    for d in docs:
        f = file_of(d)
        if f is None:
            failed += 1
            continue
        _forget_parts(d)
        with _lock:
            db().execute("DELETE FROM documents WHERE id = ?", (d["id"],))
        tmp = None
        if c["kind"] == "kb":                                 # add() would copy the file onto itself: move it aside first
            tmp = f.with_name(f.stem + ".re" + f.suffix)       # keeps its extension: that is how it is read
            f.replace(tmp)
        r = add(cid, tmp or f, name=d["name"], by=d["added_by"], stored_path=None if c["kind"] == "kb" else d["path"],
                chunking=d.get("chunking"))
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        done += r["status"] == "ready"
        failed += r["status"] != "ready"
    return {"documents": done, "failed": failed, "embedder": vectors.embedder().name, "store": vectors.store().name}


# ====================================================================== search
_FTS_WORD = re.compile(r"[\w][\w'-]*", re.UNICODE)
_FTS_STOP = frozenset("a an and are as at be by for from has have in is it its of on or that the this to was were will with "
                      "what which when where who how do does did i we you".split())


def _fts_query(text: str) -> str | None:
    words = [w.strip("'-") for w in _FTS_WORD.findall(text.lower())]
    words = [w for w in dict.fromkeys(words) if len(w) > 1 and w not in _FTS_STOP][:24]
    return " OR ".join('"' + w.replace('"', "") + '"' for w in words) if words else None


def search(query: str, cids: list[str], k: int | None = None, doc: str | None = None) -> dict:
    """The parts that best answer `query` among the given collections (or inside one document).
    Returns {"hits": [...], "notes": [...]}; a hit: {doc, name, collection, collection_name, n, page, heading, text,
    score, similarity, by: "meaning" | "words" | "both"}."""
    notes: list[str] = []
    cids = [c for c in dict.fromkeys(cids)]
    if not cids or not (query or "").strip():
        return {"hits": [], "notes": notes}
    colls: dict[str, dict] = {}
    for cid in cids:
        try:
            colls[cid] = collection(cid)
        except KeyError:
            continue
    how = {cid: c["settings"]["retrieval"] for cid, c in colls.items()}      # each collection searches its own way
    k = int(k or 0) or max([h["k"] or 0 for h in how.values()] or [0]) or int(config.settings().get("kb_results") or 6)
    wide = max(24, k * 4)
    ranks: dict[tuple[str, int], dict] = {}
    words_only = {cid for cid, h in how.items() if h["mode"] == "words"}
    meaning_only = {cid for cid, h in how.items() if h["mode"] == "meaning"}

    by_meaning: list[tuple[str, float]] = []
    for cid, c in colls.items():
        if cid in words_only:
            continue
        if not vectors.available(c.get("embedder") or ""):
            notes.append(f"'{c['name']}' was searched by wording only: its vectors were made with '{c.get('embedder')}', "
                         f"which is not available now (re-index the collection in the Studio)")
            continue
        try:
            vec = vectors.embedder(c["embedder"]).embed([query])[0]
            floor = how[cid]["min_similarity"]
            by_meaning += [(pid, sim) for pid, sim in vectors.store(c.get("store")).query(cid, vec, wide, {"doc": doc} if doc else None)
                           if sim >= floor]
        except Exception as e:
            notes.append(f"'{c['name']}' was searched by wording only ({type(e).__name__})")
    by_meaning.sort(key=lambda x: (-x[1], x[0]))
    for rank, (pid, sim) in enumerate(by_meaning[:wide]):
        d, _, n = pid.rpartition(":")
        ranks[(d, int(n))] = {"score": 1.0 / (RRF_K + rank + 1), "similarity": round(sim, 3), "by": "meaning", "words": 10 ** 6}

    fq = _fts_query(query)
    by_words = [cid for cid in colls if cid not in meaning_only]
    if fq and by_words:
        marks = ",".join("?" * len(by_words))
        sql = (f"SELECT doc, n FROM parts_fts WHERE parts_fts MATCH ? AND collection IN ({marks})"
               + (" AND doc = ?" if doc else "") + " ORDER BY bm25(parts_fts, 1.0, 2.0), rowid LIMIT ?")
        try:
            with _lock:
                rows = db().execute(sql, [fq, *by_words, *([doc] if doc else []), wide]).fetchall()
        except sqlite3.OperationalError:
            rows = []
        for rank, (d, n) in enumerate(rows):
            key = (d, int(n))
            add_ = 1.0 / (RRF_K + rank + 1)
            if key in ranks:
                ranks[key]["score"] += add_
                ranks[key]["by"] = "both"
                ranks[key]["words"] = rank
            else:
                ranks[key] = {"score": add_, "similarity": None, "by": "words", "words": rank}

    # Best first. Two parts with the same score (first by meaning and second by wording, and the other way round)
    # are a tie that must not fall either way by chance: the one whose words match better goes first, since a
    # question that names something (a clause, a code, a term) is after that text.
    best = sorted(ranks.items(), key=lambda kv: (-round(kv[1]["score"], 9), kv[1]["words"], -(kv[1]["similarity"] or 0), kv[0]))[:k]
    hits = []
    names = {c["id"]: c["name"] for c in collections(kind=None, counts=False)}
    for (d, n), r in best:
        with _lock:
            row = db().execute("SELECT p.page, p.heading, p.text, d.name, d.collection FROM parts p JOIN documents d ON d.id = p.doc "
                               "WHERE p.doc = ? AND p.n = ?", (d, n)).fetchone()
        if row is None:
            continue
        text, span = row[2], [n, n]
        nb = (how.get(row[4]) or {}).get("neighbors") or 0
        if nb:                                                  # the parts around a hit, for its context
            with _lock:
                around = db().execute("SELECT n, text FROM parts WHERE doc = ? AND n BETWEEN ? AND ? ORDER BY n", (d, n - nb, n + nb)).fetchall()
            if around:
                text, span = "\n\n".join(t for _, t in around), [around[0][0], around[-1][0]]
        hits.append({"doc": d, "name": row[3], "collection": row[4], "collection_name": names.get(row[4], row[4]), "n": n,
                     "page": row[0], "heading": row[1] or "", "text": text, "span": span, "score": round(r["score"], 5),
                     "similarity": r["similarity"], "by": r["by"]})
    return {"hits": hits, "notes": list(dict.fromkeys(notes))}


def read(doc_id: str, part: int | None = None, around: int = 0, pages: tuple[int, int] | None = None,
         limit_chars: int = 9000) -> dict:
    """Part `part` of a document with `around` parts before and after, or the parts on pages a..b, or (neither
    given) its beginning. Returns {"text", "parts": [first, last], "of": total, "truncated"}."""
    doc = document(doc_id)
    with _lock:
        if pages:
            rows = db().execute("SELECT n, page, heading, text FROM parts WHERE doc = ? AND page BETWEEN ? AND ? ORDER BY n",
                                (doc_id, pages[0], pages[1])).fetchall()
        else:
            first = max(0, int(part or 0) - max(0, around))
            last = (int(part) + max(0, around)) if part is not None else 10 ** 9
            rows = db().execute("SELECT n, page, heading, text FROM parts WHERE doc = ? AND n BETWEEN ? AND ? ORDER BY n",
                                (doc_id, first, last)).fetchall()
    out, used, truncated, last_head = [], 0, False, None
    shown: list[int] = []
    for n, page, heading, text in rows:
        if text.startswith("… ") and shown:                    # the words shared with the part before: said once
            cut = text.find("\n\n")
            text = text[cut + 2:] if cut > 0 else text
        if used + len(text) > limit_chars and shown:
            truncated = True
            break
        where = f"[part {n}" + (f" · p. {page}" if page else "")
        if heading and heading != last_head and not text.startswith("## "):
            where += f" · under: {heading}"
        last_head = heading
        out.append(where + "]\n" + text)
        used += len(text)
        shown.append(n)
    return {"text": "\n\n".join(out), "parts": [shown[0], shown[-1]] if shown else [], "of": doc["parts"], "truncated": truncated,
            "document": doc}


# ====================================================================== what a chat may search
def for_session(sid: str | None) -> list[dict]:
    """The collections a chat may search: the knowledge-base collections chosen for it (or those on by default),
    and the uploads of its workspace."""
    from . import workspaces
    chosen = None
    wid = workspaces.current_id()
    if sid:
        try:
            from .sessions import store
            meta = store().get(sid)
            chosen, wid = meta.get("kb"), meta.get("workspace") or workspaces.MAIN
        except KeyError:
            pass
    kb = collections("kb")
    use = [c for c in kb if (c["id"] in chosen if chosen is not None else c["default_on"])]
    up = uploads_collection(wid, create=False)
    if up:
        c = next((x for x in collections("uploads") if x["id"] == up), None)
        if c and c["documents"]:
            use.append(c)
    return use


@guides.section(25)
def _library_section(sid: str | None) -> str | None:
    """Named in the standing instructions so the analyst knows there is something to consult; the names only."""
    use = [c for c in for_session(sid) if c["documents"]]
    if not use:
        return None
    lines = ["## Documents you can search", "",
             "Written knowledge the user gave you. Before you assume how the business defines, decides or measures "
             "something, search here: `da kb search \"<question>\"`, then read around a hit with `da kb read`. Say which "
             "document and page a fact came from. A search returns passages, not the whole document.", ""]
    for c in use:
        docs = [d for d in documents(c["id"]) if d["status"] == "ready"]
        label = "Attached files (uploads/)" if c["kind"] == "uploads" else f"{c['name']}"
        desc = f": {c['description']}" if c["description"] and c["kind"] == "kb" else ""
        names = ", ".join(d["name"] for d in docs[:8]) + (f", +{len(docs) - 8} more" if len(docs) > 8 else "")
        lines.append(f"- **{label}**{desc} — {names}")
    return "\n".join(lines)


# ====================================================================== commands
def _in_use() -> list[dict]:
    return for_session(context.session())


def _scope(where: str | None) -> tuple[list[str], dict | None, dict | None]:
    """--in <collection or document> -> (collection ids, the one document, an error result)."""
    use = _in_use()
    if not use:
        return [], None, fail("there are no documents to search in this chat",
                              "the user adds documents to the knowledge base in the Studio, or attaches files to a message")
    cids = [c["id"] for c in use]
    if not where:
        return cids, None, None
    w = where.strip().strip('"\'').lower()
    coll = next((c for c in use if c["name"].lower() == w or c["id"] == w or (c["kind"] == "uploads" and w in ("uploads", "attached", "attached files"))), None)
    if coll:
        return [coll["id"]], None, None
    doc = find_document(where, cids)
    if doc:
        return [doc["collection"]], doc, None
    return [], None, fail(f"nothing called '{where}' can be searched here", "da kb list shows the collections and documents")


@command("kb list", "The documents you can search: the knowledge-base collections in use for this chat and the files "
                    "attached in this workspace.", [Arg("collection", "list the documents of one collection", required=False)],
         group="Documents", examples=["da kb list", 'da kb list "Credit policy"'])
def cmd_kb_list(collection: str | None = None) -> dict:
    use = _in_use()
    if not use:
        return ok("no documents to search in this chat", hint="the user adds documents to the knowledge base in the Studio, "
                                                               "or attaches files to a message")
    if collection:
        cids, _, err = _scope(collection)
        if err:
            return err
        use = [c for c in use if c["id"] in cids]
    rows = []
    for c in use:
        for d in documents(c["id"]):
            where = "attached" if c["kind"] == "uploads" else c["name"]
            size = (f"{d['pages']} p." if d["pages"] else "") if d["status"] == "ready" else d["status"]
            rows.append([where, d["name"], d["kind"] or "", size, d["parts"] if d["status"] == "ready" else (d["error"] or "")[:60]])
    return ok(f"{len(rows)} document(s) in {len(use)} collection(s)", table=rows_table(["collection", "document", "kind", "size", "parts"], rows),
              hint='da kb search "<question>" [--in "<collection or document>"]')


@command("kb search", "Search the knowledge base and the attached files for passages that answer a question. Finds by "
                      "meaning and by exact wording. Returns passages with the document, page and part number.",
         [Arg("question", "what you want to know, in a full phrase"),
          Arg("--in", "search only this collection or this document", required=False, dest="where"),
          Arg("--k", "how many passages (default 6)", "int", False)],
         group="Documents", examples=['da kb search "how is an active customer defined"',
                                      'da kb search "approval limit for unsecured loans" --in "Credit policy 2026.pdf"'])
def cmd_kb_search(question: str, where: str | None = None, k: int | None = None) -> dict:
    cids, doc, err = _scope(where)
    if err:
        return err
    r = search(question, cids, k=k, doc=doc["id"] if doc else None)
    if not r["hits"]:
        return ok(f"nothing found for \"{question[:80]}\"", notes=r["notes"],
                  hint="try other words for the same thing, or fewer words; da kb list shows what can be searched")
    blocks = []
    for i, h in enumerate(r["hits"], 1):
        where_ = " · ".join(x for x in (h["name"], f"p. {h['page']}" if h["page"] else "", h["heading"]) if x)
        blocks.append(f"[{i}] {where_}   (part {h['n']})\n{h['text']}")
    docs = len({h["doc"] for h in r["hits"]})
    first = r["hits"][0]
    return ok(f"{len(r['hits'])} passage(s) from {docs} document(s)", text="\n\n".join(blocks), notes=r["notes"],
              hint=f'more context: da kb read "{first["name"]}" --part {first["n"]} --around 1. Cite the document and page.')


@command("kb read", "Read a document from the knowledge base or an attached file: one part with its neighbours, a page "
                    "range, or (with neither) its beginning. Use after `da kb search`.",
         [Arg("document", "the document's name (or a distinctive part of it)"),
          Arg("--part", "the part number from a search result", "int", False),
          Arg("--around", "also this many parts before and after (default 1)", "int", False, 1),
          Arg("--pages", "a page or page range instead, e.g. 12 or 12-15", required=False)],
         group="Documents", examples=['da kb read "Credit policy 2026.pdf" --part 31 --around 2', 'da kb read handbook --pages 4-6'])
def cmd_kb_read(document: str, part: int | None = None, around: int = 1, pages: str | None = None) -> dict:
    cids, _, err = _scope(None)
    if err:
        return err
    doc = find_document(document, cids)
    if doc is None:
        return fail(f"there is no document '{document}' here", "da kb list shows the documents")
    if doc["status"] != "ready":
        return fail(f"'{doc['name']}' could not be indexed: {doc['error']}")
    rng = None
    if pages:
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", pages)
        if not m:
            return fail("--pages takes a page or a range: 12 or 12-15")
        rng = (int(m.group(1)), int(m.group(2) or m.group(1)))
        if not doc["pages"]:
            return fail(f"'{doc['name']}' has no pages (it is not a PDF or a slide deck)", "read it by part: --part n")
    r = read(doc["id"], part=part, around=around if part is not None else 0, pages=rng)
    if not r["parts"]:
        return fail("nothing there" + (f": the document has {doc['pages']} page(s)" if rng else f": the document has parts 0 to {doc['parts'] - 1}"))
    more = ""
    if r["truncated"] or r["parts"][1] < r["of"] - 1:
        more = f"next: da kb read \"{doc['name']}\" --part {r['parts'][1] + 2} --around 1"
    return ok(f"{doc['name']}: parts {r['parts'][0]}–{r['parts'][1]} of {r['of']}", text=r["text"], hint=more or None)


guides.register("documents", """\
# Documents: the knowledge base and attached files

The user keeps written knowledge for you (policies, definitions, data dictionaries, earlier reports) in the
**knowledge base**, and attaches files to messages (they land in uploads/). Large documents are not given to
you whole: they are cut into numbered parts and indexed. You retrieve what you need.

    da kb list                                         what can be searched in this chat
    da kb search "<question>"                          the passages that best answer it, across everything
    da kb search "<question>" --in "<document>"        inside one document or one collection
    da kb read "<document>" --part 31 --around 1       a part with the text before and after
    da kb read "<document>" --pages 12-15              by page (PDF, slides)

How to use it well:
- Ask in a full phrase ("which loans need committee approval"), not one keyword. A search finds by meaning
  and by exact wording, so a code or a name works too.
- A passage is a few sentences. Before you rely on it, read around it (`--around`), especially for conditions
  and exceptions that sit in the next paragraph.
- To cover a long document (summarise it, list every obligation): do not search once and stop. Read it in
  order, `da kb read "<document>" --part 0 --around 3`, then follow the `next:` hint, taking notes in notes/ as
  you go.
- Say where a fact came from: the document's name and the page.
- An attached table (CSV, Excel, Parquet) is not searched: it is a table, `files.<name>` in `da sql`.
- An attached picture or a scanned page: `da look <file>`.
""")
