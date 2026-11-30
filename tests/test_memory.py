"""Memory across chats: facts, chat summaries, recall, and what each chat is set to remember."""
from __future__ import annotations

import pytest

from da_server import context, guides, llm, memory
from da_server.sessions import store


def chat(question: str, answer: str, title: str | None = None, files=(), **kw) -> str:
    """A finished chat, written the way the runtime writes it."""
    s = store().create(title or question[:40], **kw)
    sid = s["id"]
    st = store()
    st.append(sid, "turn_start", turn=1, text=question)
    st.append(sid, "message_start", turn=1, msg="m0", conv="aux", aux=True)
    st.append(sid, "block_start", msg="m0", index="text", kind="text")
    st.append(sid, "block_delta", msg="m0", index="text", text="A TITLE THAT IS NOT AN ANSWER")
    st.append(sid, "message_end", msg="m0", finish="stop", usage={}, speed={})
    st.append(sid, "message_start", turn=1, msg="m1", conv="c", aux=False)
    st.append(sid, "block_start", msg="m1", index="think", kind="thinking")
    st.append(sid, "block_delta", msg="m1", index="think", text="private reasoning")
    st.append(sid, "block_start", msg="m1", index="text", kind="text")
    for piece in (answer[:len(answer) // 2], answer[len(answer) // 2:]):
        st.append(sid, "block_delta", msg="m1", index="text", text=piece)
    st.append(sid, "message_end", msg="m1", finish="stop", usage={}, speed={})
    for f in files:
        st.append(sid, "artifact", turn=1, path=f, kind="table", bytes=10)
    st.append(sid, "turn_end", turn=1, status="done", wall_s=1.0, stats={})
    st.update(sid, turns=1)
    return sid


@pytest.fixture(autouse=True)
def clean():
    memory.forget_everything()
    made = []
    yield made
    context.end()
    memory.forget_everything()
    for s in store().list():
        if s["id"] in made or s["title"].startswith(("mem ", "Fee income", "UPI")):
            store().delete(s["id"])


def test_facts_are_kept_once_and_searchable():
    a = memory.add_fact("Fee income means the sum of amount over   posted fee transactions.", kind="definition", by="user")
    assert a["duplicate"] is False
    assert memory.add_fact("fee income means the sum of amount over posted fee transactions.")["duplicate"] is True
    memory.add_fact("The fiscal year starts in April.", kind="nonsense")                  # unknown kind -> context
    with pytest.raises(ValueError):
        memory.add_fact("short")
    fs = memory.facts()
    assert [f["kind"] for f in fs] == ["context", "definition"] and fs[1]["text"].startswith("Fee income means the sum of amount over posted")
    assert memory.search("posted fees")[0]["kind"] == "fact"
    assert memory.update_fact(a["id"], pinned=True) and memory.facts()[0]["id"] == a["id"]   # pinned facts come first
    assert memory.update_fact(a["id"], text="Fee income is posted fee amounts only.")
    assert memory.search("only")[0]["snippet"].startswith("Fee income is posted")
    assert memory.delete_fact(a["id"]) and not memory.delete_fact(a["id"])
    assert all(h["ref"] != str(a["id"]) for h in memory.search("posted fee"))


def test_a_chat_is_summarised_from_what_was_said_not_from_thinking_or_housekeeping(monkeypatch):
    sid = chat("Fee income by region for H1 2026?", "West earns the most: **2,590,899**. Central the least: 188,103.",
               title="Fee income by region", files=["outputs/fee_by_region.csv", "cache/results/r_1.parquet"])
    seen = {}

    def fake(system, user, **kw):
        seen["user"] = user
        return {"text": "Asked for H1 2026 fee income by region; West led with 2,590,899 and Central trailed at 188,103 (erp + branch master).", "seconds": 1}
    monkeypatch.setattr(llm, "complete", fake)
    rec = memory.summarise(sid)
    assert rec["by_model"] and "West led with 2,590,899" in rec["summary"] and rec["files"] == ["outputs/fee_by_region.csv"]
    assert "USER: Fee income by region" in seen["user"] and "ANALYST: West earns the most" in seen["user"]
    assert "private reasoning" not in seen["user"] and "A TITLE THAT IS NOT" not in seen["user"]
    assert "FILES: outputs/fee_by_region.csv" in seen["user"]

    def broken(*a, **k):
        raise llm.LlmUnavailable("no model")
    monkeypatch.setattr(llm, "complete", broken)                                       # no model: a plain digest instead
    rec = memory.summarise(sid)
    assert not rec["by_model"] and rec["summary"].startswith("Asked: Fee income by region") and "2,590,899" in rec["summary"]
    assert memory.summaries()[0]["session"] == sid
    hits = memory.search("fee income region")
    assert hits and hits[0]["kind"] == "chat" and hits[0]["ref"] == sid
    memory.forget_chat(sid)
    assert memory.summaries() == [] and memory.search("fee income region") == []


def test_a_chat_that_is_not_to_be_remembered_is_not():
    sid = chat("mem private question about salaries", "The median salary is 50,000.", save_memory=False)
    assert memory.summarise(sid, use_model=False) is None and memory.summaries() == []
    context.begin(sid, 1)
    from da_server.commands import dispatch
    r = dispatch("remember", {"fact": "The median salary is fifty thousand."})
    assert not r["ok"] and "set not to be remembered" in r["error"] and memory.facts() == []
    assert "`da remember` is switched off too" in memory.compose(store().create("mem neither", memory="none", save_memory=False)["id"])
    empty = store().create("mem empty")["id"]
    assert memory.summarise(empty, use_model=False) is None
    calls = []
    orig = memory.summarise
    try:
        memory.summarise = lambda s, **k: calls.append(s)
        memory.on_turn_end(sid, 1, "stopped")                                          # only finished turns are remembered
        memory.on_turn_end(sid, 1, "error")
        assert calls == []
    finally:
        memory.summarise = orig


def test_what_a_chat_starts_with_depends_on_its_mode():
    memory.add_fact("Amounts are reported in INR lakhs with one decimal.", kind="preference", by="user")
    old = chat("UPI success by app version?", "Version 6.0.0 succeeds 86.3% of the time against 96.5% before.", title="UPI regression")
    memory.summarise(old, use_model=False)

    facts_chat = store().create("mem facts", memory="facts")["id"]
    text = memory.compose(facts_chat)
    assert "(preference) Amounts are reported in INR lakhs" in text and "da recall" in text and "da remember" in text
    assert "UPI regression" not in text

    recent_chat = store().create("mem recent", memory="recent")["id"]
    text = memory.compose(recent_chat)
    assert "INR lakhs" in text and 'Recent chats:' in text and f'"UPI regression" ({old})' in text and "86.3%" in text

    off = store().create("mem off", memory="none")["id"]
    text = memory.compose(off)
    assert "switched off" in text and "INR lakhs" not in text and "UPI" not in text

    cont = store().create("mem continue", memory="none", continue_from=old)["id"]
    text = memory.compose(cont)
    assert "continues an earlier one" in text and "Its last answer:" in text and "86.3%" in text and "INR lakhs" not in text

    default = store().create("mem default")["id"]                                     # the setting decides: facts
    assert memory.mode_of(default) == "facts" and "INR lakhs" in memory.compose(default)


def test_a_chats_memory_text_does_not_move_under_it():
    memory.add_fact("The fiscal year starts in April.", by="user")
    sid = store().create("mem frozen", memory="facts")["id"]
    first = guides.standing(sid)
    assert "The fiscal year starts in April." in first
    memory.add_fact("Branch codes must be upper-cased and trimmed before joining.", kind="rule")
    assert guides.standing(sid) == first                                              # same chat: same instructions
    other = store().create("mem other", memory="facts")["id"]
    assert "Branch codes must be upper-cased" in guides.standing(other)               # a new chat sees the new fact
    memory.set_mode(sid, mode="none")
    assert "switched off" in guides.standing(sid) and "fiscal year" not in guides.standing(sid).split("## Memory")[-1]
    with pytest.raises(ValueError):
        memory.set_mode(sid, mode="everything")
    assert guides.standing(None).count("## What you remember") == 0                   # no chat, no memory section


def test_remember_and_recall_commands(da):
    old = chat("Fee income by region for H1 2026?", "West earns the most: 2,590,899.", title="Fee income by region",
               files=["outputs/fee_by_region.csv"])
    memory.summarise(old, use_model=False)
    sid = store().create("mem commands", memory="facts")["id"]
    context.begin(sid, 1)
    r = da("remember", {"fact": "Only posted transactions count towards fee income.", "kind": "rule"})
    assert r["ok"] and "remembered" in r["summary"]
    assert da("remember", {"fact": "Only posted transactions count towards fee income."})["summary"] == "already remembered"
    assert memory.facts()[0]["session"] == sid and memory.facts()[0]["by"] == "analyst"
    found = da("recall", {"words": "fee income region"})
    assert found["ok"] and ["chat", old] == found["table"]["rows"][0][:2], found
    one = da("recall", {"chat": old})
    assert one["ok"] and "Last answer:" in one["text"] and "2,590,899" in one["text"] and "outputs/fee_by_region.csv" in one["text"]
    assert not da("recall", {"chat": "s_nope"})["ok"] and not da("recall", {})["ok"]
    assert "nothing remembered matches" in da("recall", {"words": "zebra quantum"})["summary"]
    listing = da("memory", {})
    assert "1 fact(s)" in listing["summary"] and "Only posted transactions" in listing["text"]
    memory.set_mode(sid, mode="none")
    assert "switched off" in da("recall", {"words": "fee"})["error"]
    assert "switched off" in da("memory", {})["summary"]
    # Starting clean is not the same as not being remembered: the user's "remember that …" still works (T-034).
    assert "`da remember \"…\"` still saves it" in memory.compose(sid)
    kept = da("remember", {"fact": "Something new and durable to keep."})
    assert kept["ok"] and any("Something new and durable" in f["text"] for f in memory.facts())
    memory.set_mode(sid, save=False)
    assert not da("remember", {"fact": "And this one must not be kept at all."})["ok"]
