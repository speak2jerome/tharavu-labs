"""Memory across chats.

Two kinds of thing are remembered, on the host (STATE/memory.sqlite), never in the sandbox:

  facts       one sentence each, durable: a definition ("fee income = posted fee transactions"), a preference
              ("amounts in lakhs"), a rule about the data, a piece of context. Written by the user in the Studio or
              by the analyst with `da remember`.
  summaries   one per chat: what was asked and what was found, written by the model when a turn ends (a short
              side call), with the files that were produced. The full transcript of every chat is kept anyway;
              the summary is what makes it findable.

What a chat remembers is a setting of that chat, chosen when it starts and changeable later:

  memory = "none"     nothing: no facts in its instructions, `da recall` answers that memory is off
  memory = "facts"    the facts are in its standing instructions; older chats are searched on demand (`da recall`)
  memory = "recent"   the facts and the summaries of the last few chats
  continue_from       a specific earlier chat whose summary and answers it starts from

  save = true/false   whether this chat is itself remembered (its summary stored, `da remember` allowed)

The memory text a chat starts with is frozen at its first turn (a snapshot in the chat's folder): what the model
is told at the top of its context must not change from turn to turn, or the whole context is recomputed.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time

from . import config, context, guides
from .commands import Arg, command, fail, ok, rows_table
from .sessions import store

MODES = ("none", "facts", "recent")
KINDS = ("definition", "preference", "rule", "context")
MAX_FACTS_SHOWN = 30
RECENT_CHATS = 5
_lock = threading.RLock()
_db: sqlite3.Connection | None = None


def db() -> sqlite3.Connection:
    global _db
    with _lock:
        if _db is None:
            path = config.STATE / "memory.sqlite"
            path.parent.mkdir(parents=True, exist_ok=True)
            _db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
            _db.executescript("""
                CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, kind TEXT, by TEXT,
                    session TEXT, created_at REAL, pinned INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS summaries (session TEXT PRIMARY KEY, title TEXT, summary TEXT, asked TEXT,
                    files TEXT, turns INTEGER, updated_at REAL, by_model INTEGER);
                CREATE VIRTUAL TABLE IF NOT EXISTS mem_fts USING fts5(kind UNINDEXED, ref UNINDEXED, text, tokenize='porter unicode61');
            """)
        return _db


def close() -> None:
    global _db
    with _lock:
        if _db is not None:
            _db.close()
            _db = None


def _index(kind: str, ref: str, text: str) -> None:
    d = db()
    d.execute("DELETE FROM mem_fts WHERE kind = ? AND ref = ?", (kind, ref))
    if text:
        d.execute("INSERT INTO mem_fts (kind, ref, text) VALUES (?,?,?)", (kind, ref, text))


# ====================================================================== facts
def add_fact(text: str, kind: str = "context", by: str = "analyst", session: str | None = None, pinned: bool = False) -> dict:
    text = " ".join((text or "").split())[:400]
    if len(text) < 8:
        raise ValueError("a fact is a full sentence")
    kind = kind if kind in KINDS else "context"
    with _lock:
        d = db()
        dup = d.execute("SELECT id FROM facts WHERE lower(text) = lower(?)", (text,)).fetchone()
        if dup:
            return {"id": dup[0], "duplicate": True}
        cur = d.execute("INSERT INTO facts (text, kind, by, session, created_at, pinned) VALUES (?,?,?,?,?,?)",
                        (text, kind, by, session, time.time(), 1 if pinned else 0))
        _index("fact", str(cur.lastrowid), text)
        return {"id": int(cur.lastrowid), "duplicate": False}


def facts() -> list[dict]:
    with _lock:
        cur = db().execute("SELECT id, text, kind, by, session, created_at, pinned FROM facts ORDER BY pinned DESC, created_at DESC")
        return [{"id": r[0], "text": r[1], "kind": r[2], "by": r[3], "session": r[4], "created_at": r[5], "pinned": bool(r[6])} for r in cur]


def update_fact(fact_id: int, text: str | None = None, kind: str | None = None, pinned: bool | None = None) -> bool:
    with _lock:
        d = db()
        row = d.execute("SELECT text, kind, pinned FROM facts WHERE id = ?", (int(fact_id),)).fetchone()
        if row is None:
            return False
        new_text = " ".join(text.split())[:400] if text is not None else row[0]
        d.execute("UPDATE facts SET text = ?, kind = ?, pinned = ? WHERE id = ?",
                  (new_text, kind if kind in KINDS else row[1], row[2] if pinned is None else int(bool(pinned)), int(fact_id)))
        _index("fact", str(fact_id), new_text)
        return True


def delete_fact(fact_id: int) -> bool:
    with _lock:
        d = db()
        n = d.execute("DELETE FROM facts WHERE id = ?", (int(fact_id),)).rowcount
        d.execute("DELETE FROM mem_fts WHERE kind = 'fact' AND ref = ?", (str(fact_id),))
        return n > 0


# ====================================================================== chat summaries
def _chat_material(sid: str) -> dict:
    """What a summary is written from: the user's messages, the analyst's answers, the files made."""
    asked, answers, files = [], [], []
    texts: dict[str, str] = {}
    main: set[str] = set()
    for ev in store().events(sid):
        t = ev["type"]
        if t == "turn_start":
            asked.append(" ".join(str(ev.get("text") or "").split()))
        elif t == "message_start" and not ev.get("aux"):
            main.add(ev["msg"])
        elif t == "block_start" and ev.get("kind") == "text":
            texts[ev["msg"] + "/" + str(ev["index"])] = ""
        elif t == "block_delta":
            key = ev["msg"] + "/" + str(ev["index"])
            if key in texts:
                texts[key] += ev.get("text", "")
        elif t == "message_end" and ev.get("finish") == "stop" and ev["msg"] in main:
            final = " ".join(v for k, v in texts.items() if k.startswith(ev["msg"] + "/")).strip()
            if final:
                answers.append(final)
        elif t == "artifact":
            if ev["path"] not in files and not ev["path"].startswith(("cache/", "notes/.", ".tharavu/")):
                files.append(ev["path"])
    return {"asked": asked, "answers": answers, "files": files[-20:]}


SUMMARY_SYSTEM = ("You write the memory entry for a finished data-analysis chat, for the same analyst to find later. "
                  "Plain text, at most 90 words, no preamble. Say what was asked, what was found (keep the key numbers "
                  "with their units and period), which sources were used, and anything left open. Do not invent anything.")


def summarise(sid: str, use_model: bool = True) -> dict | None:
    """Write (or rewrite) the memory entry of a chat. Returns the stored record, or None when the chat is not to be
    remembered or is empty."""
    try:
        meta = store().get(sid)
    except KeyError:
        return None
    if meta.get("save_memory") is False:
        return None
    m = _chat_material(sid)
    if not m["asked"] or not m["answers"]:
        return None
    fallback = f"Asked: {m['asked'][0][:240]}" + (f" (+{len(m['asked']) - 1} follow-ups)" if len(m["asked"]) > 1 else "") + \
               f" Answer: {re.sub(r'[#*`|]', '', m['answers'][-1])[:420]}"
    summary, by_model = fallback, False
    if use_model and config.settings().get("memory_auto_summary", True):
        try:
            from . import llm
            convo = []
            for i, q in enumerate(m["asked"]):
                convo.append(f"USER: {q[:700]}")
                if i < len(m["answers"]):
                    convo.append(f"ANALYST: {m['answers'][i][:1800]}")
            body = "\n\n".join(convo)[-9000:] + ("\n\nFILES: " + ", ".join(m["files"]) if m["files"] else "")
            r = llm.complete(SUMMARY_SYSTEM, body, max_tokens=220, temperature=0.1, timeout=120)
            if len(r["text"]) > 30:
                summary, by_model = " ".join(r["text"].split())[:900], True
        except Exception as e:                           # no model, busy, timeout: the plain digest will do
            print(f"[memory] summary by the model skipped: {type(e).__name__}: {e}", flush=True)
    rec = {"session": sid, "title": meta.get("title") or "", "summary": summary, "asked": m["asked"][0][:300],
           "files": m["files"], "turns": int(meta.get("turns") or len(m["asked"])), "updated_at": time.time(), "by_model": by_model}
    with _lock:
        db().execute("INSERT OR REPLACE INTO summaries VALUES (?,?,?,?,?,?,?,?)",
                     (sid, rec["title"], summary, rec["asked"], json.dumps(rec["files"]), rec["turns"], rec["updated_at"], int(by_model)))
        _index("chat", sid, f"{rec['title']}. {summary} {' '.join(m['asked'])[:2000]}")
    return rec


def summaries(limit: int = 50) -> list[dict]:
    with _lock:
        cur = db().execute("SELECT session, title, summary, asked, files, turns, updated_at, by_model FROM summaries "
                           "ORDER BY updated_at DESC LIMIT ?", (int(limit),))
        return [{"session": r[0], "title": r[1], "summary": r[2], "asked": r[3], "files": json.loads(r[4] or "[]"), "turns": r[5],
                 "updated_at": r[6], "by_model": bool(r[7])} for r in cur]


def forget_chat(sid: str) -> None:
    with _lock:
        db().execute("DELETE FROM summaries WHERE session = ?", (sid,))
        db().execute("DELETE FROM mem_fts WHERE kind = 'chat' AND ref = ?", (sid,))


def forget_everything() -> None:
    with _lock:
        d = db()
        d.execute("DELETE FROM facts")
        d.execute("DELETE FROM summaries")
        d.execute("DELETE FROM mem_fts")


def search(query: str, limit: int = 6) -> list[dict]:
    words = re.findall(r"[\w]+", query.lower())
    if not words:
        return []
    match = " OR ".join(f'"{w}"' for w in words[:12])
    with _lock:
        try:
            cur = db().execute("SELECT kind, ref, snippet(mem_fts, 2, '', '', ' … ', 28), bm25(mem_fts) FROM mem_fts "
                               "WHERE mem_fts MATCH ? ORDER BY bm25(mem_fts) LIMIT ?", (match, int(limit)))
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            rows = []
    return [{"kind": r[0], "ref": r[1], "snippet": r[2], "score": round(-r[3], 3)} for r in rows]


def on_turn_end(sid: str, turn: int, status: str) -> None:
    """Runtime hook: remember the chat after a turn that produced an answer. Off the turn's thread."""
    if status != "done":
        return
    threading.Thread(target=lambda: summarise(sid), daemon=True, name=f"memory-{sid}").start()


# ====================================================================== what a chat starts with
def mode_of(sid: str | None) -> str:
    if sid is None:
        return config.settings().get("memory_default") or "facts"
    try:
        m = store().get(sid).get("memory")
    except KeyError:
        m = None
    return m if m in MODES else (config.settings().get("memory_default") or "facts")


def compose(sid: str | None) -> str | None:
    """The memory section for a chat, by its mode."""
    mode = mode_of(sid)
    meta = {}
    if sid:
        try:
            meta = store().get(sid)
        except KeyError:
            meta = {}
    parts: list[str] = []
    if mode != "none":
        fs = facts()[:MAX_FACTS_SHOWN]
        if fs:
            parts.append("Facts to rely on:\n" + "\n".join(f"- ({f['kind']}) {f['text']}" for f in fs))
    if mode == "recent":
        recent = [s for s in summaries(RECENT_CHATS + 1) if s["session"] != sid][:RECENT_CHATS]
        if recent:
            parts.append("Recent chats:\n" + "\n".join(
                f"- {time.strftime('%d %b', time.localtime(s['updated_at']))} · \"{s['title'][:60]}\" ({s['session']}): {s['summary'][:420]}"
                for s in recent))
    src = meta.get("continue_from")
    if src:
        with _lock:
            row = db().execute("SELECT title, summary, files FROM summaries WHERE session = ?", (src,)).fetchone()
        mat = None
        try:
            mat = _chat_material(src)
        except Exception:
            mat = None
        if row or mat:
            lines = [f"This chat continues an earlier one: \"{(row[0] if row else '')[:80]}\" ({src})."]
            if row:
                lines.append(f"Its summary: {row[1][:900]}")
                files = json.loads(row[2] or "[]")
                if files:
                    lines.append("Files it produced (still in the workspace): " + ", ".join(files[:12]))
            if mat and mat["answers"]:
                lines.append("Its last answer:\n" + mat["answers"][-1][:1800])
            parts.append("\n".join(lines))
    if not parts and mode == "none":
        # What a chat starts with and whether it is kept are two choices of the user's (found in T-034: "remember
        # that …" was refused in a chat that merely started clean).
        keeps = meta.get("save_memory") is not False
        return ("## Memory\n\nThis chat starts clean: nothing from earlier chats is known here, and `da recall` is switched off. "
                + ("If the user asks you to remember something for later chats, `da remember \"…\"` still saves it."
                   if keeps else "Nothing from this chat is kept either: `da remember` is switched off too."))
    head = ("## What you remember\n\nFrom earlier chats and from the user. `da recall \"<words>\"` searches everything else "
            "that was discussed before. When the user tells you something that will matter again (a definition, a "
            "preference, a rule about the data), save it in one sentence: `da remember \"…\"`. A rule about one table "
            "goes on the table instead: `da know <table> --note \"…\"`.")
    return head + ("\n\n" + "\n\n".join(parts) if parts else "\n\nNothing has been remembered yet.")


@guides.section(30)
def _memory_section(sid: str | None) -> str | None:
    """Frozen per chat at its first turn, so the top of the model's context does not move under it."""
    if sid is None:
        return None
    snap = store().folder / sid / "memory_snapshot.md"
    try:
        if snap.exists():
            return snap.read_text(encoding="utf-8") or None
    except OSError:
        pass
    text = compose(sid) or ""
    try:
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(text, encoding="utf-8")
    except OSError:
        pass
    return text or None


def reset_snapshot(sid: str) -> None:
    """The chat's memory settings changed: build its memory text again at the next turn."""
    try:
        (store().folder / sid / "memory_snapshot.md").unlink()
    except OSError:
        pass


def set_mode(sid: str, mode: str | None = None, save: bool | None = None, continue_from: str | None = None) -> dict:
    patch = {}
    if mode is not None:
        if mode not in MODES:
            raise ValueError(f"memory must be one of: {', '.join(MODES)}")
        patch["memory"] = mode
    if save is not None:
        patch["save_memory"] = bool(save)
        if not save:
            forget_chat(sid)
    if continue_from is not None:
        patch["continue_from"] = continue_from or None
    meta = store().update(sid, **patch) if patch else store().get(sid)
    reset_snapshot(sid)
    return meta


# ====================================================================== commands
def _saving_allowed() -> tuple[bool, str | None]:
    sid = context.session()
    if sid is None:
        return True, None
    try:
        meta = store().get(sid)
    except KeyError:
        return True, sid
    return meta.get("save_memory") is not False, sid      # saving follows "remember this chat", not what the chat started with


@command("remember", "Save one durable fact for future chats: a definition, a preference, a rule about the data, a piece "
                     "of context. One sentence. Not for results of the current task.",
         [Arg("fact", "the fact, as a full sentence"),
          Arg("--kind", "definition | preference | rule | context", required=False, default="context")],
         group="Memory", examples=['da remember "Fee income means the sum of amount over posted fee transactions." --kind definition',
                                   'da remember "The user wants amounts in INR lakhs with one decimal." --kind preference'])
def cmd_remember(fact: str, kind: str = "context") -> dict:
    allowed, sid = _saving_allowed()
    if not allowed:
        return fail("this chat is set not to be remembered, so nothing is saved from it",
                    "carry on without saving; the user chose this (Memory, under the message box)")
    try:
        r = add_fact(fact, kind=kind, by="analyst", session=sid)
    except ValueError as e:
        return fail(str(e))
    return ok("already remembered" if r["duplicate"] else f"remembered (#{r['id']})",
              hint="it will be in the instructions of future chats")


@command("recall", "Search what was discussed and found in earlier chats, and the saved facts. With --chat, the summary and "
                   "last answer of one earlier chat.",
         [Arg("words", "what to look for", required=False), Arg("--chat", "an earlier chat's id (from a search result)", required=False)],
         group="Memory", examples=['da recall "fee income by region"', "da recall --chat s_ab12cd34"])
def cmd_recall(words: str | None = None, chat: str | None = None) -> dict:
    sid = context.session()
    if sid is not None and mode_of(sid) == "none":
        return fail("memory is switched off for this chat", "the user chose that; work from what is in this chat and in the data")
    if chat:
        with _lock:
            row = db().execute("SELECT title, summary, files, updated_at FROM summaries WHERE session = ?", (chat,)).fetchone()
        if row is None:
            return fail(f"no remembered chat '{chat}'", 'da recall "<words>" finds chats by what they were about')
        try:
            mat = _chat_material(chat)
        except Exception:
            mat = {"asked": [], "answers": [], "files": []}
        lines = [f"\"{row[0]}\" · {time.strftime('%d %b %Y', time.localtime(row[3]))}", "", f"Summary: {row[1]}"]
        if mat["asked"]:
            lines += ["", "Asked: " + " | ".join(q[:200] for q in mat["asked"][:6])]
        if mat["answers"]:
            lines += ["", "Last answer:", mat["answers"][-1][:3000]]
        files = json.loads(row[2] or "[]")
        if files:
            lines += ["", "Files (still in the workspace unless deleted): " + ", ".join(files[:15])]
        return ok(f"chat {chat}", text="\n".join(lines))
    if not words or not words.strip():
        return fail("give some words to search for", 'da recall "fee income by region"')
    hits = search(words)
    if not hits:
        return ok(f"nothing remembered matches '{words}'", hint="the data map and da know hold what is known about the data itself")
    rows = []
    for h in hits:
        if h["kind"] == "fact":
            rows.append(["fact", "", h["snippet"]])
        else:
            rows.append(["chat", h["ref"], h["snippet"]])
    return ok(f"{len(rows)} match(es)", table=rows_table(["kind", "chat", "what"], rows),
              hint="da recall --chat <id> gives that chat's summary, last answer and files")


@command("memory", "What is remembered: the saved facts and the most recent chats.", group="Memory")
def cmd_memory() -> dict:
    sid = context.session()
    if sid is not None and mode_of(sid) == "none":
        return ok("memory is switched off for this chat")
    fs, ss = facts(), summaries(8)
    lines = [f"{len(fs)} fact(s):"] + [f"  #{f['id']} ({f['kind']}) {f['text']}" for f in fs[:40]]
    lines += ["", f"recent chats ({len(ss)} shown):"] + [f"  {s['session']} · {s['title'][:50]} · {s['summary'][:160]}" for s in ss]
    return ok(f"{len(fs)} fact(s), {len(ss)} recent chat(s)", text="\n".join(lines))
