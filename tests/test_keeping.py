"""Changing what the user keeps from the chat (R-023 Phase E): forget a memory, add to and take out of the knowledge
base, propose to retire one of the user's definitions; each through the user's approval where it is theirs."""
from __future__ import annotations

import pytest

from da_server import approvals as appr_mod, config, context, guides, library, memory, semantic
from da_server.commands import REGISTRY, dispatch, load_optional
from da_server.sessions import store

load_optional()


@pytest.fixture()
def asked(monkeypatch):
    """The user's approval, given at once; what was asked is kept."""
    calls = []
    monkeypatch.setattr(appr_mod.Approvals, "require", lambda self, kind, key, action, detail="", wait_s=None, payload=None:
                        calls.append({"kind": kind, "action": action, "payload": payload}))
    return calls


def test_the_commands_and_the_guide_are_there():
    assert {"forget", "kb add", "kb note", "kb remove", "sem suggest-retire"} <= set(REGISTRY)
    assert "da guide keeping" in guides.get("start")
    g = guides.get("keeping")
    assert "da forget" in g and "da kb add" in g and "da sem suggest-retire" in g and "Never say it is" in g


def test_forget_lists_then_removes_with_approval(asked):
    f = memory.add_fact("The financial year at the bank starts on 1 April.", "rule", by="user")
    r = dispatch("forget", {"words": "financial year"})
    assert r["ok"] and any(row[0] == f["id"] for row in r["table"]["rows"])
    r = dispatch("forget", {"id": f["id"]})
    assert r["ok"] and asked and asked[-1]["kind"] == "memory_forget"
    assert all(x["id"] != f["id"] for x in memory.facts())
    assert not dispatch("forget", {"id": f["id"]})["ok"]
    sid = store().create()["id"]                                   # one the analyst saved in this chat: no approval
    context.begin(sid, 1, None)
    try:
        mine = memory.add_fact("Charts for this user use the brand orange.", "preference", by="analyst", session=sid)
        n = len(asked)
        assert dispatch("forget", {"id": mine["id"]})["ok"] and len(asked) == n
    finally:
        context.end()
    assert dispatch("forget", {"words": "zzzz nothing like it"})["summary"].startswith("nothing saved matches")


def test_kb_add_note_remove(asked, tmp_path):
    (config.WORKSPACE / "notes").mkdir(exist_ok=True)
    src = config.WORKSPACE / "notes" / "glossary_test.md"
    src.write_text("# Glossary\n\nAn active customer has at least one posted transaction in the period.\n", encoding="utf-8")
    name = f"Glossary {tmp_path.name}"
    try:
        r = dispatch("kb add", {"path": "notes/glossary_test.md", "collection": name, "new": True})
        assert r["ok"], r
        assert asked[-1]["kind"] == "kb_add"
        c = next(x for x in library.collections("kb") if x["name"] == name)
        assert [d["name"] for d in library.documents(c["id"])] == ["glossary_test.md"]
        assert library.documents(c["id"])[0]["added_by"] == "analyst"
        r = dispatch("kb note", {"title": "Dormant account", "text": "An account with no customer transaction for 24 months.", "collection": name})
        assert r["ok"] and len(library.documents(c["id"])) == 2
        r = dispatch("kb remove", {"document": "glossary_test", "collection": name})
        assert r["ok"] and asked[-1]["kind"] == "kb_remove" and len(library.documents(c["id"])) == 1
        assert not dispatch("kb add", {"path": "notes/nope.md", "collection": name})["ok"]
        (config.WORKSPACE / "notes" / "x.bin").write_bytes(b"\x00\x01")
        assert "cannot be read" in dispatch("kb add", {"path": "notes/x.bin", "collection": name})["error"]
        assert not dispatch("kb add", {"path": "../outside.md", "collection": name})["ok"]
        assert "no collection" in dispatch("kb add", {"path": "notes/glossary_test.md", "collection": "No such one zz"})["error"]
    finally:
        for x in library.collections("kb"):
            if x["name"] == name:
                library.delete_collection(x["id"])
        src.unlink(missing_ok=True)


def test_retiring_a_users_definition_is_proposed(monkeypatch):
    semantic.define("user", "rule", "fy_rule_test", {"text": "The financial year starts on 1 April."}, "user")
    try:
        assert not dispatch("sem suggest-retire", {"name": "nope_zz", "note": "x"})["ok"]
        r = dispatch("sem suggest-retire", {"name": "fy_rule_test", "note": "the bank moved to calendar years"})
        assert r["ok"] and semantic.head("user", "fy_rule_test")["status"] == "active"      # nothing changes yet
        req = next(x for x in appr_mod.approvals().list() if x["kind"] == "semantic_retire" and (x.get("payload") or {}).get("name") == "fy_rule_test")
        appr_mod.approvals().decide(req["id"], "allow")
        assert semantic.head("user", "fy_rule_test")["status"] == "deprecated"
    finally:
        try:
            semantic.set_status("user", "fy_rule_test", "deleted", "user")
        except KeyError:
            pass
