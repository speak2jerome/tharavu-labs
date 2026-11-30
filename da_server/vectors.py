"""Text as vectors: who makes them (embedders) and where they are kept and searched (stores).

Embedders
---------
* ``minilm``   all-MiniLM-L6-v2 through ONNX Runtime, on the CPU (384 numbers per text). It understands meaning:
               "attrition" finds a passage about "customers leaving". Chroma ships the runner; the model file
               (about 80 MB) is fetched once, the first time it is used, into the user's cache folder.
* ``hash``     no model at all: words, word pairs and word pieces hashed into 512 numbers. It only knows shared
               wording, but it always works: offline, on any machine, at once.
* ``endpoint`` an OpenAI-compatible ``/v1/embeddings`` server the user runs (settings ``embedding_endpoint``,
               ``embedding_model``).

``auto`` is ``minilm`` when it can be loaded, else ``hash``. A collection remembers which embedder made its
vectors: a question is turned into a vector by the same one, never by whatever happens to be configured today.

Stores
------
* ``chroma``   a Chroma database on disk under ``state/vectors/chroma`` (no server, no telemetry).
* ``builtin``  the same interface over SQLite and numpy, for an installation without Chroma. Exact search; fine
               up to some tens of thousands of passages.

Neither holds the passages' text of record: that is library.py's SQLite, which also has the full-text index the
vector results are combined with.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import zlib

import numpy as np

from . import config

_lock = threading.RLock()


# ====================================================================== embedders
class Embedder:
    name = ""
    dim = 0

    def embed(self, texts: list[str]) -> np.ndarray:
        """One unit-length row per text."""
        raise NotImplementedError


def _unit(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    if m.ndim == 1:
        m = m.reshape(1, -1)
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


class MiniLM(Embedder):
    name, dim = "minilm-l6-v2", 384

    def __init__(self):
        from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
        self._ef = ONNXMiniLM_L6_V2(preferred_providers=["CPUExecutionProvider"])
        self._ef(["warm up"])                                   # loads (and the first time, fetches) the model

    def embed(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 64):
            out.extend(self._ef([t[:4000] or " " for t in texts[i:i + 64]]))
        return _unit(np.asarray(out, dtype=np.float32))


_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_STOP = frozenset("a an and are as at be by for from has have in is it its of on or that the this to was were will with "
                  "which what when where who how not no can may our their your we you they he she".split())


class Hashing(Embedder):
    """Words, neighbouring word pairs and word pieces, each hashed to a slot with a sign (the "hashing trick").
    Two texts are close when they share wording; plural and tense differences are softened by the word pieces."""
    name, dim = "hash-512", 512

    def _features(self, text: str):
        words = [w for w in _WORD.findall(text.lower()) if w not in _STOP]
        for w in words:
            yield w, 1.0
            if len(w) >= 6:
                for i in range(len(w) - 3):
                    yield "#" + w[i:i + 4], 0.25
        for a, b in zip(words, words[1:]):
            yield a + " " + b, 0.6

    def embed(self, texts: list[str]) -> np.ndarray:
        m = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for feat, weight in self._features(text or ""):
                h = zlib.crc32(feat.encode("utf-8"))
                m[row, h % self.dim] += weight if (h >> 16) & 1 else -weight
        m = np.sign(m) * np.log1p(np.abs(m))
        return _unit(m)


class Endpoint(Embedder):
    def __init__(self, url: str, model: str):
        self.url, self.model = url.rstrip("/"), model
        self.name = f"endpoint:{model}"
        self.dim = self.embed(["dimension probe"]).shape[1]

    def embed(self, texts: list[str]) -> np.ndarray:
        import httpx
        base = self.url if self.url.endswith("/embeddings") else self.url + ("/embeddings" if self.url.endswith("/v1") else "/v1/embeddings")
        out = []
        for i in range(0, len(texts), 32):
            r = httpx.post(base, json={"model": self.model, "input": [t[:8000] or " " for t in texts[i:i + 32]]}, timeout=120)
            r.raise_for_status()
            out.extend(d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d.get("index", 0)))
        return _unit(np.asarray(out, dtype=np.float32))


_embedders: dict[str, Embedder] = {}
_minilm_failed: str | None = None


def _minilm() -> Embedder | None:
    global _minilm_failed
    if _minilm_failed:
        return None
    try:
        return MiniLM()
    except Exception as e:                       # Chroma or ONNX Runtime missing, or the model could not be fetched
        _minilm_failed = f"{type(e).__name__}: {str(e)[:200]}"
        print(f"[vectors] the MiniLM embedder is not available ({_minilm_failed}); using word hashing", flush=True)
        return None


def embedder(name: str | None = None) -> Embedder:
    """An embedder by the name a collection recorded, or (name None) the one the settings ask for."""
    s = config.settings()
    with _lock:
        if name is None:
            choice = s.get("embedding") or "auto"
            if choice == "endpoint" and s.get("embedding_endpoint") and s.get("embedding_model"):
                name = f"endpoint:{s['embedding_model']}"
            elif choice == "hash":
                name = Hashing.name
            else:
                name = MiniLM.name if (MiniLM.name in _embedders or _minilm_failed is None) else Hashing.name
        if name in _embedders:
            return _embedders[name]
        if name == MiniLM.name:
            e = _minilm()
            if e is None:
                e = _embedders.get(Hashing.name) or Hashing()
        elif name.startswith("endpoint:"):
            if not s.get("embedding_endpoint"):
                raise RuntimeError("these vectors were made by an embedding server that is no longer configured "
                                   "(Settings → Documents): set it again, or re-index the collection")
            e = Endpoint(s["embedding_endpoint"], name.split(":", 1)[1])
        else:
            e = Hashing()
        _embedders[e.name] = e
        return e


def available(name: str) -> bool:
    """Can texts be embedded with this embedder right now (to search a collection made with it)?"""
    try:
        return embedder(name).name == name
    except Exception:
        return False


# ====================================================================== stores
class Store:
    name = ""

    def upsert(self, coll: str, ids: list[str], vectors: np.ndarray, metas: list[dict]) -> None:
        raise NotImplementedError

    def query(self, coll: str, vector: np.ndarray, k: int, where: dict | None = None) -> list[tuple[str, float]]:
        """[(id, similarity 0..1)] best first."""
        raise NotImplementedError

    def delete(self, coll: str, where: dict) -> None:
        raise NotImplementedError

    def drop(self, coll: str) -> None:
        raise NotImplementedError

    def count(self, coll: str) -> int:
        raise NotImplementedError


class ChromaStore(Store):
    name = "chroma"

    def __init__(self):
        import chromadb
        from chromadb.config import Settings
        path = config.STATE / "vectors" / "chroma"
        path.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))

    def _coll(self, coll: str, create: bool = True):
        if create:
            return self.client.get_or_create_collection(coll, metadata={"hnsw:space": "cosine"}, embedding_function=None)
        try:
            return self.client.get_collection(coll, embedding_function=None)
        except Exception:
            return None

    def upsert(self, coll, ids, vectors, metas):
        c = self._coll(coll)
        for i in range(0, len(ids), 2000):                       # Chroma limits the size of one batch
            c.upsert(ids=ids[i:i + 2000], embeddings=vectors[i:i + 2000].tolist(), metadatas=metas[i:i + 2000])

    def query(self, coll, vector, k, where=None):
        c = self._coll(coll, create=False)
        if c is None:
            return []
        n = c.count()
        if n == 0:
            return []
        r = c.query(query_embeddings=[np.asarray(vector, dtype=np.float32).ravel().tolist()], n_results=min(k, n),
                    where=where or None, include=["distances"])
        return [(i, max(0.0, 1.0 - float(d))) for i, d in zip(r["ids"][0], r["distances"][0])]

    def delete(self, coll, where):
        c = self._coll(coll, create=False)
        if c is not None:
            c.delete(where=where)

    def drop(self, coll):
        try:
            self.client.delete_collection(coll)
        except Exception:
            pass

    def count(self, coll):
        c = self._coll(coll, create=False)
        return c.count() if c is not None else 0


class BuiltinStore(Store):
    """SQLite for keeping, numpy for searching: every vector of the collection is compared (exact, no index)."""
    name = "builtin"

    def __init__(self):
        path = config.STATE / "vectors" / "builtin.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute("CREATE TABLE IF NOT EXISTS vectors (coll TEXT, id TEXT, doc TEXT, vec BLOB, PRIMARY KEY (coll, id))")
        self.db.execute("CREATE INDEX IF NOT EXISTS vectors_doc ON vectors (coll, doc)")
        self._cache: dict[str, tuple[list[str], list[str], np.ndarray]] = {}

    def _load(self, coll: str):
        if coll not in self._cache:
            rows = self.db.execute("SELECT id, doc, vec FROM vectors WHERE coll = ?", (coll,)).fetchall()
            mat = np.vstack([np.frombuffer(r[2], dtype=np.float32) for r in rows]) if rows else np.zeros((0, 1), dtype=np.float32)
            self._cache[coll] = ([r[0] for r in rows], [r[1] for r in rows], mat)
        return self._cache[coll]

    def upsert(self, coll, ids, vectors, metas):
        with _lock:
            self.db.executemany("INSERT OR REPLACE INTO vectors VALUES (?,?,?,?)",
                                [(coll, i, str(m.get("doc") or ""), np.asarray(v, dtype=np.float32).tobytes())
                                 for i, v, m in zip(ids, vectors, metas)])
            self._cache.pop(coll, None)

    def query(self, coll, vector, k, where=None):
        with _lock:
            ids, docs, mat = self._load(coll)
        if not ids:
            return []
        q = np.asarray(vector, dtype=np.float32).ravel()
        if mat.shape[1] != q.shape[0]:
            return []
        sims = mat @ q
        if where and where.get("doc"):
            keep = np.array([d == where["doc"] for d in docs])
            sims = np.where(keep, sims, -2.0)
        order = np.argsort(-sims)[:k]
        return [(ids[i], float(max(0.0, sims[i]))) for i in order if sims[i] > -1.5]

    def delete(self, coll, where):
        with _lock:
            if where.get("doc"):
                self.db.execute("DELETE FROM vectors WHERE coll = ? AND doc = ?", (coll, where["doc"]))
            self._cache.pop(coll, None)

    def drop(self, coll):
        with _lock:
            self.db.execute("DELETE FROM vectors WHERE coll = ?", (coll,))
            self._cache.pop(coll, None)

    def count(self, coll):
        return int(self.db.execute("SELECT count(*) FROM vectors WHERE coll = ?", (coll,)).fetchone()[0])


_stores: dict[str, Store] = {}


def store(name: str | None = None) -> Store:
    """A store by the name a collection recorded, or (name None) the one the settings ask for."""
    with _lock:
        if name is None:
            choice = config.settings().get("vector_store") or "auto"
            name = "builtin" if choice == "builtin" else "chroma"
        if name in _stores:
            return _stores[name]
        s: Store
        if name == "chroma":
            try:
                s = ChromaStore()
            except Exception as e:                    # not installed, or its files cannot be opened
                print(f"[vectors] Chroma is not available ({type(e).__name__}: {str(e)[:160]}); using the built-in store", flush=True)
                s = _stores.get("builtin") or BuiltinStore()
        else:
            s = BuiltinStore()
        _stores[s.name] = s
        return s


def reset() -> None:
    """Forget the open stores and embedders (tests; after the settings change)."""
    global _minilm_failed
    with _lock:
        for s in _stores.values():
            try:
                s.db.close()                                 # type: ignore[attr-defined]
            except Exception:
                pass
        _stores.clear()
        _embedders.clear()
        _minilm_failed = None


def describe() -> dict:
    """What is in use, for the Studio's settings and `tharavu doctor`."""
    try:
        e = embedder()
        emb = {"name": e.name, "dim": e.dim}
    except Exception as ex:
        emb = {"name": None, "error": str(ex)[:200]}
    return {"store": store().name, "embedder": emb, "minilm_problem": _minilm_failed}
