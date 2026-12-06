"""Reasoning that a model signs and wants back unchanged (Claude's "preserved thinking").

Claude's current models return each piece of reasoning as a signed block. The signature records the conversation that
produced it: the system prompt, the tools, and every message before the block. When the harness sends the history
back, the API checks that record, and refuses the request when anything before a block has changed:

    messages.5.content.0: Invalid `signature` in `thinking` block. The block is bound to a different conversation.
    … The `system` prompt differs from the one this block was created with.

The standing instructions (AGENTS.md) are the system prompt, and they used to be written afresh before every turn: a
definition edited, a fact remembered, a source learned mid-chat changed them, and a chat on Claude Opus 5.5 ended
with that refusal on its next message (found by UC-18 on Opus, 2026-12-01). Two things keep that from happening:

* **The standing instructions of a chat stay as they were when the model first read them** (`standing_for`). What has
  changed since is passed on at the end of the user's message, as a note, which is the form the API asks for: the
  history only grows.
* **If a request is refused for this reason all the same** (the harness condensed an old history; a chat from before
  this rule), LLMDyno's proxy (0.7 and later) takes the signed blocks out of that request, sends it again, and keeps
  them out of the rest of the run, so the turn goes on. Should a refusal still reach the Studio, the blocks are taken
  out of the harness's stored history (`forget`) and the message is sent once more. Either way what was said and done
  stays; only the model's private notes go.

Nothing here applies to a model that does not sign its reasoning: for those the instructions are written afresh each
turn, as before.
"""
from __future__ import annotations

import difflib
import json
from pathlib import Path

REFUSAL_MARKS = ("bound to a different conversation", "Invalid `signature` in `thinking` block", "prefix_mismatch_behavior")
NOTE_LIMIT = 5000                  # characters of changed lines passed on with a message


def refused_for_its_notes(error: str | None) -> bool:
    """Is this the provider refusing a request because earlier reasoning no longer matches the conversation?"""
    e = str(error or "")
    return any(m in e for m in REFUSAL_MARKS[:2]) or (REFUSAL_MARKS[2] in e and "thinking" in e)


# ---------------------------------------------------------------------------------------------- standing instructions
def standing_for(folder: Path, fresh: str) -> tuple[str, str | None]:
    """The standing instructions to give a chat whose model signs its reasoning, and what to tell it has changed.

    `folder` is the chat's own (its .turn folder). Returns (the text for AGENTS.md, a note for the user's message or
    None). The first text the chat was given is kept and given again every time; `fresh` is what the instructions
    would be now."""
    folder.mkdir(parents=True, exist_ok=True)
    first, told = folder / "standing_first.md", folder / "standing_told.md"
    try:
        frozen = first.read_text(encoding="utf-8")
    except OSError:
        first.write_text(fresh, encoding="utf-8", newline="\n")
        told.write_text(fresh, encoding="utf-8", newline="\n")
        return fresh, None
    try:
        last = told.read_text(encoding="utf-8")
    except OSError:
        last = frozen
    if fresh == last:
        return frozen, None
    told.write_text(fresh, encoding="utf-8", newline="\n")
    return frozen, changes(last, fresh)


def changes(old: str, new: str) -> str | None:
    """What is different in the standing instructions, as a note the analyst reads with the user's message."""
    a, b = old.splitlines(), new.splitlines()
    added, gone, heading = [], [], {}
    current = ""
    for i, ln in enumerate(b):
        if ln.startswith("#"):
            current = ln.lstrip("# ").strip()
        heading[i] = current
    last_head = None
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag in ("replace", "insert"):
            for j in range(j1, j2):
                if not b[j].strip():
                    continue
                if heading[j] != last_head and not b[j].startswith("#"):
                    last_head = heading[j]
                    if last_head:
                        added.append(f"(under “{last_head}”)")
                added.append(b[j])
        if tag in ("replace", "delete"):
            gone += [ln for ln in a[i1:i2] if ln.strip()]
    if not added and not gone:
        return None
    out = ["[Your standing instructions (AGENTS.md) have changed since you last read them. The file itself is kept as it was when this "
           "conversation began; go by what follows where the two differ."]
    if added:
        out += ["", "New or changed:"] + added
    if gone:
        out += ["", "No longer there:"] + gone
    text = "\n".join(out)
    if len(text) > NOTE_LIMIT:
        text = text[:NOTE_LIMIT].rsplit("\n", 1)[0] + "\n… (shortened: there is more; `da guide start` and the commands it names show the current state)"
    return text + "]"


# ---------------------------------------------------------------------------------------------- the harness's history
def forget(home: Path, harness: str) -> int:
    """Take the signed reasoning blocks out of the harness's stored history of one chat, and the message that was just
    refused with them (it is about to be sent again). Returns how many blocks were removed; 0 when the harness's
    history is not one this knows how to read (nothing is touched then)."""
    if harness != "pi":
        return 0
    removed = 0
    for f in sorted((home / "sessions").glob("*.jsonl")):
        try:
            entries = [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
        except (OSError, ValueError):
            continue
        n = 0
        for e in entries:
            msg = e.get("message") if isinstance(e.get("message"), dict) else None
            if e.get("type") != "message" or not msg or msg.get("role") != "assistant" or not isinstance(msg.get("content"), list):
                continue
            kept = [b for b in msg["content"] if not (isinstance(b, dict) and "thinking" in str(b.get("type", "")).lower())]
            if len(kept) != len(msg["content"]):
                n += len(msg["content"]) - len(kept)
                msg["content"] = kept or [{"type": "text", "text": "(no text)"}]
        # the refused request left the user's message and an assistant entry that only holds the error: both go, the
        # message is sent again
        def is_message(e: dict, role: str) -> bool:
            return e.get("type") == "message" and isinstance(e.get("message"), dict) and e["message"].get("role") == role

        if entries and is_message(entries[-1], "assistant") and (entries[-1]["message"].get("errorMessage") or entries[-1]["message"].get("stopReason") == "error"):
            entries.pop()
            if entries and is_message(entries[-1], "user"):
                entries.pop()
        if n:
            f.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n", encoding="utf-8", newline="\n")
            removed += n
    return removed
