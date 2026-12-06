"""What the user keeps, changed from the chat (R-023, Phase E): memory, their definitions and their knowledge base.

The user says "remember that …", "forget what you saved about …", "fee income means posted fees only from now on",
"add this file to the knowledge base", "take the old policy out". The analyst does it with a command here (or the
ones that already exist: `da remember`, `da sem suggest`), and says what changed and where to see it.

What belongs to the user changes only with their say-so: removing a memory saved in another chat, adding to or
taking out of their knowledge base, and retiring one of their definitions each wait for a click on the approval card
(approvals.py). What the analyst saved in this same chat it may take back on its own.
"""
from __future__ import annotations

import hashlib

from . import config, context, guides, ingest, library, memory
from .approvals import approvals, on_decided
from .commands import Arg, command, fail, ok, rows_table


# ---------------------------------------------------------------------------------------------- memory
def _matching_facts(words: str) -> list[dict]:
    ws = [w for w in words.lower().split() if len(w) > 2]
    scored = []
    for f in memory.facts():
        t = f["text"].lower()
        hit = sum(1 for w in ws if w in t)
        if hit and (hit >= max(1, len(ws) // 2) or words.lower() in t):
            scored.append((hit, f))
    return [f for _, f in sorted(scored, key=lambda x: -x[0])]


@command("forget", "Take a saved fact out of memory. With words: lists the facts that match, each with its id. With --id: "
                   "removes that one (a fact saved in another chat waits for the user's approval).",
         [Arg("words", "what the fact is about", required=False), Arg("--id", "the fact's id (from the list)", "int", required=False)],
         group="Memory", examples=['da forget "fiscal year"', "da forget --id 12"])
def cmd_forget(words: str | None = None, id: int | None = None) -> dict:  # noqa: A002 — the flag is --id
    if id is None:
        if not (words or "").strip():
            return fail("say what to forget: da forget \"<words>\"")
        found = _matching_facts(words)
        if not found:
            return ok(f"nothing saved matches \"{words}\"", hint="da recall searches earlier chats too")
        return ok(f"{len(found)} saved fact(s) match", table=rows_table(["id", "fact", "kind", "saved by"],
                                                                         [[f["id"], f["text"], f["kind"], f["by"]] for f in found[:12]]),
                  hint="remove one: da forget --id <id> (show the user which, if more than one could be meant)")
    fact = next((f for f in memory.facts() if f["id"] == int(id)), None)
    if fact is None:
        return fail(f"there is no saved fact {id}", "da forget \"<words>\" lists them with their ids")
    if not (fact["by"] == "analyst" and fact.get("session") and fact["session"] == context.session()):
        approvals().require("memory_forget", f"{fact['id']}:{fact['text']}", "Forget a saved fact",
                            f"The analyst asks to remove this from memory, so later chats no longer know it:\n\n> {fact['text']}",
                            payload={"fact": fact["id"]})
    memory.delete_fact(fact["id"])
    return ok(f"forgotten: {fact['text']}", hint="tell the user it is gone (they see memory under Memory in the Studio)")


# ---------------------------------------------------------------------------------------------- the knowledge base
def _collection(name: str | None) -> tuple[dict | None, dict | None]:
    """The user's collection by name or id (None: the only one, or ask), and an error result."""
    colls = library.collections("kb", counts=False)
    if name:
        n = name.strip().lower()
        c = next((x for x in colls if x["id"] == name or x["name"].lower() == n), None)
        if c is None:
            c = next((x for x in colls if n in x["name"].lower()), None)
        if c is None:
            return None, fail(f"there is no collection '{name}'", "collections: " + (", ".join(x["name"] for x in colls) or "none yet")
                              + ". Pass --new to make one")
        return c, None
    if len(colls) == 1:
        return colls[0], None
    if not colls:
        return None, fail("the knowledge base has no collection yet", "name one to make: --collection \"<name>\" --new")
    return None, fail("which collection?", "--collection \"<name>\"; there are: " + ", ".join(x["name"] for x in colls))


def _ensure_collection(name: str | None, new: bool) -> tuple[dict | None, dict | None]:
    if new and name:
        try:
            return library.create_collection(name, "Made from a chat"), None
        except library.LibraryError as e:
            if "already" not in str(e):
                return None, fail(str(e))
    return _collection(name)


@command("kb add", "Add a file of the workspace to the user's knowledge base (it is read, cut into parts and indexed). The user "
                   "approves first: the knowledge base is theirs.",
         [Arg("path", "the file, relative to the workspace (e.g. uploads/policy.pdf)"),
          Arg("--collection", "the collection's name", required=False), Arg("--new", "make the collection if it does not exist", "bool", False, False)],
         group="Documents", examples=['da kb add uploads/fee_policy_2026.pdf --collection Policies', 'da kb add notes/glossary.md --collection "Data dictionary" --new'])
def cmd_kb_add(path: str, collection: str | None = None, new: bool = False) -> dict:
    try:
        src = config.in_workspace(path)
    except PermissionError as e:
        return fail(str(e))
    if not src.is_file():
        return fail(f"there is no file {path}", "da files lists the workspace's files")
    if src.suffix.lower() not in ingest.SUPPORTED:
        return fail(f"{src.suffix or 'this kind of file'} cannot be read into the knowledge base",
                    "PDF, Word, PowerPoint, Markdown, HTML, text, CSV and Excel can")
    c, err = _ensure_collection(collection, new)
    if err:
        return err
    sha = hashlib.sha1(src.read_bytes()).hexdigest()[:16]
    approvals().require("kb_add", f"{c['id']}:{sha}", f"Add “{src.name}” to your knowledge base ({c['name']})",
                        f"The analyst asks to add {path} ({src.stat().st_size:,} bytes) to the collection “{c['name']}”, so that later "
                        "chats can look things up in it.", payload={"collection": c["id"], "path": path})
    doc = library.add(c["id"], src, name=src.name, by="analyst")
    if doc["status"] != "ready":
        return fail(f"{src.name} could not be read: {doc['error']}")
    return ok(f"added {src.name} to {c['name']}: {doc['parts']} parts", hint="tell the user; they see it under Knowledge in the Studio")


@command("kb note", "Save a short text in the user's knowledge base, as a document (a glossary entry, a rule written down, "
                    "a summary the user asked to keep). The user approves first.",
         [Arg("title", "its title"), Arg("text", "the text (Markdown)"), Arg("--collection", "the collection's name", required=False),
          Arg("--new", "make the collection if it does not exist", "bool", False, False)],
         group="Documents", examples=['da kb note "Glossary: active customer" "An active customer has at least one posted transaction in the period." --collection Glossary --new'])
def cmd_kb_note(title: str, text: str, collection: str | None = None, new: bool = False) -> dict:
    if len((text or "").strip()) < 10:
        return fail("the note is empty")
    c, err = _ensure_collection(collection, new)
    if err:
        return err
    approvals().require("kb_add", f"{c['id']}:note:{hashlib.sha1((title + text).encode()).hexdigest()[:16]}",
                        f"Save the note “{title}” in your knowledge base ({c['name']})", text[:1500],
                        payload={"collection": c["id"], "title": title})
    doc = library.add_text(c["id"], title, text, by="analyst")
    return ok(f"saved “{doc['name']}” in {c['name']}", hint="tell the user; they see it under Knowledge in the Studio")


@command("kb remove", "Take a document out of the user's knowledge base. The user approves first.",
         [Arg("document", "its name (or part of it)"), Arg("--collection", "the collection's name", required=False)],
         group="Documents", examples=['da kb remove "Fee schedule 2025" --collection Policies'])
def cmd_kb_remove(document: str, collection: str | None = None) -> dict:
    colls = [c for c in library.collections("kb", counts=False) if not collection or c["name"].lower() == collection.strip().lower()]
    doc = library.find_document(document, [c["id"] for c in colls])
    if doc is None:
        return fail(f"no document '{document}' in the knowledge base", "da kb list shows them")
    cname = next((c["name"] for c in colls if c["id"] == doc["collection"]), doc["collection"])
    approvals().require("kb_remove", doc["id"], f"Take “{doc['name']}” out of your knowledge base ({cname})",
                        f"The analyst asks to remove {doc['name']} ({doc['parts']} parts) from “{cname}”. Later chats will no longer "
                        "find it; add it again from the Knowledge panel to bring it back.", payload={"doc": doc["id"]})
    library.remove(doc["id"])
    return ok(f"removed {doc['name']} from {cname}")


# ---------------------------------------------------------------------------------------------- definitions
@command("sem suggest-retire", "Propose to take one of the user's definitions out of force (it stays in the history). The user "
                               "accepts or declines in the Studio.",
         [Arg("name", "the definition's name"), Arg("--note", "why")], group="Semantic layer",
         examples=['da sem suggest-retire fee_income_old --note "replaced by fee_income (posted fees only)"'])
def cmd_sem_suggest_retire(name: str, note: str) -> dict:
    from . import semantic
    name = name.strip().lower()
    d = semantic.head("user", name)
    if d is None or d["status"] != "active":
        return fail(f"the user has no definition '{name}' in force", "da sem list shows them")
    if not (note or "").strip():
        return fail("say why, so the user can decide: --note \"<the reason>\"")
    approvals().request("semantic_retire", f"Retire the definition “{d['body'].get('label') or name}”",
                        f"The analyst proposes to take `{name}` out of force.\n\nWhy: {note}\n\nIt stays in the history and can be put "
                        "back under Semantic layer.", payload={"name": name, "note": note})
    return ok("proposed to the user", hint="the user decides in the Studio; until then it stays in force")


@on_decided("semantic_retire")
def _retire_decided(req: dict) -> None:
    from . import semantic
    p = req.get("payload") or {}
    if req.get("state") == "allowed" and p.get("name"):
        semantic.set_status("user", p["name"], "deprecated", "user", f"accepted the analyst's proposal: {p.get('note', '')}"[:400],
                            req.get("session"))


guides.register("keeping", """\
# Keeping what the user tells you: memory, definitions, documents

When the user asks you to keep, change or drop something for later chats, do it with a command, and then say in one
line what changed and where they can see it (Memory, Semantic layer or Knowledge in the Studio). Never say it is
saved when no command saved it.

| The user says | You run | Their say-so |
|---|---|---|
| "Remember that the financial year starts in April" | `da remember "<one sentence>" --kind rule` | not needed |
| "Forget what you saved about X" | `da forget "<words>"`, then `da forget --id <id>` | asked, unless you saved it in this chat |
| "Fee income means posted fees only, from now on" | `da sem suggest metric fee_income --filter "…" --note "<their words>"` | they accept the proposal |
| "Drop / retire that definition" | `da sem suggest-retire <name> --note "<why>"` | they accept |
| "Add this file to the knowledge base" | `da kb add <path> --collection "<name>"` (`--new` to make the collection) | asked |
| "Write that down in the knowledge base" | `da kb note "<title>" "<text>" --collection "<name>"` | asked |
| "Take the old policy out of the knowledge base" | `da kb remove "<document>"` | asked |

- A definition goes in the semantic layer, not in memory: it is then used by `da sem query` and by every chat.
  A fact about the user or how they like things goes in memory. A document goes in the knowledge base.
- Your own working definitions (`da sem define`) are yours; a definition the user states is theirs: propose it
  with `da sem suggest` so that it lands in their space when they accept.
- When a command answers that it waits for approval, tell the user what you asked for and stop: they click it in the
  Studio and say so, then you carry on.
""")
