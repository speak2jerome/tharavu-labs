"""Reasoning that a model signs and wants back unchanged (da_server/thinking.py).

Found by UC-18 on Claude Opus 5.5: a definition was edited mid-chat, the standing instructions (the system prompt)
were written afresh for the next turn, and Anthropic refused the whole conversation: "Invalid `signature` in
`thinking` block. The block is bound to a different conversation. … The `system` prompt differs from the one this
block was created with." The same chat on Sonnet and Haiku passed only because they had not thought at those steps.
"""
from __future__ import annotations

import json

from da_server import thinking

REAL = ('Anthropic (Claude) refused the request for Claude Opus 5.5: messages.5.content.0: Invalid `signature` in `thinking` block. The block is '
        'bound to a different conversation. Remove the block, or set `thinking.block_binding.prefix_mismatch_behavior` to "drop_block". That '
        'setting requires the `thinking-binding-controls-2026-08-01` value in the `anthropic-beta` header. The `system` prompt differs from '
        'the one this block was created with.')


def test_the_refusal_is_recognised_and_nothing_else_is():
    assert thinking.refused_for_its_notes(REAL)
    assert thinking.refused_for_its_notes('{"type":"error","error":{"message":"messages.3.content.0: Invalid `signature` in `thinking` block."}}')
    for other in (None, "", '"thinking.type.enabled" is not supported for this model.', "budget of $3 exhausted", "401: the API key was rejected",
                  "This API key is not scoped to a workspace"):
        assert not thinking.refused_for_its_notes(other), other


def test_a_chat_keeps_the_instructions_it_began_with_and_is_told_what_changed(tmp_path):
    first = "# Start\n\nRules.\n\n## Definitions\n\n- fee_income: SUM(amount)\n- region: branch region\n\n## What this chat remembers\n\n- nothing yet\n"
    text, note = thinking.standing_for(tmp_path, first)
    assert text == first and note is None                                     # the first time: as written
    assert thinking.standing_for(tmp_path, first) == (first, None)            # nothing changed: nothing said

    second = first.replace("- fee_income: SUM(amount)", "- fee_income: SUM(amount) FILTER (WHERE channel <> 'internal')").replace(
        "- nothing yet", "- The fiscal year starts in April")
    text, note = thinking.standing_for(tmp_path, second)
    assert text == first, "the file the model's reasoning was signed under is given again, unchanged"
    assert note.startswith("[Your standing instructions (AGENTS.md) have changed") and note.endswith("]")
    assert "channel <> 'internal'" in note and "The fiscal year starts in April" in note
    assert "(under “Definitions”)" in note and "(under “What this chat remembers”)" in note, "each change says where it belongs"
    assert "No longer there:" in note and "- fee_income: SUM(amount)\n" in note + "\n" and "- nothing yet" in note
    assert "- region: branch region" not in note, "what did not change is not repeated"
    assert thinking.standing_for(tmp_path, second) == (first, None), "a change is told once"

    third = second + "\n## Sources\n\n- crm: learned today\n"
    text, note = thinking.standing_for(tmp_path, third)
    assert text == first and "crm: learned today" in note and "channel <> 'internal'" not in note, "only what is new since the last telling"

    huge = second + "\n".join(f"- line {i} " + "x" * 60 for i in range(400))
    _, note = thinking.standing_for(tmp_path, huge)
    assert len(note) <= thinking.NOTE_LIMIT + 200 and "shortened" in note
    assert thinking.changes("same\n", "same\n") is None and thinking.changes("a\n\n\nb\n", "a\nb\n") is None      # blank lines are not news


def pi_session(tmp_path, refused: bool = True):
    home = tmp_path / "s_test"
    (home / "sessions").mkdir(parents=True)
    msg = lambda role, content, **kw: {"type": "message", "id": role[:2], "message": {"role": role, "content": content, **kw}}      # noqa: E731
    entries = [
        {"type": "session", "version": 3, "id": "s_test", "cwd": "/workspace"},
        msg("system", "You are an analyst."),
        msg("user", [{"type": "text", "text": "Fee income by region?"}]),
        msg("assistant", [{"type": "thinking", "thinking": "", "thinkingSignature": "sig-AAAA"}, {"type": "text", "text": "Looking."},
                          {"type": "toolCall", "id": "t1", "name": "bash", "arguments": {"command": "da sem query"}}]),
        msg("toolResult", [{"type": "text", "text": "ok: 5 rows"}], toolCallId="t1"),
        msg("assistant", [{"type": "thinking", "thinking": "", "thinkingSignature": "sig-BBBB"}, {"type": "text", "text": "West leads."}]),
        msg("assistant", [{"type": "redacted_thinking", "data": "xxxx"}]),                       # a turn that was only reasoning
    ]
    if refused:
        entries += [msg("system", "You are an analyst. (changed)"), msg("user", [{"type": "text", "text": "And by month?"}]),
                    msg("assistant", [], errorMessage="400 Invalid signature", stopReason="error")]
    f = home / "sessions" / "2026-12-01T00-00-00-000Z_s_test.jsonl"
    f.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return home, f


def test_the_signed_notes_are_taken_out_of_the_harness_history_and_nothing_else(tmp_path):
    home, f = pi_session(tmp_path)
    assert thinking.forget(home, "pi") == 3
    kept = [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines()]
    text = json.dumps(kept)
    assert "thinking" not in text and "sig-AAAA" not in text
    roles = [e["message"]["role"] for e in kept if e["type"] == "message"]
    assert roles == ["system", "user", "assistant", "toolResult", "assistant", "assistant", "system"], roles
    assert "And by month?" not in text and "errorMessage" not in text, "the refused message is about to be sent again: it is not kept twice"
    assert [b["type"] for b in kept[3]["message"]["content"]] == ["text", "toolCall"] and "da sem query" in text and "West leads." in text
    assert kept[6]["message"]["content"] == [{"type": "text", "text": "(no text)"}], "a turn must not be left empty"
    assert thinking.forget(home, "pi") == 0, "there is nothing left to take out"

    # another harness: its history is not one this knows how to read, so it is not touched
    home2, f2 = pi_session(tmp_path / "other")
    before = f2.read_bytes()
    assert thinking.forget(home2, "opencode") == 0 and f2.read_bytes() == before
    assert thinking.forget(tmp_path / "nowhere", "pi") == 0
