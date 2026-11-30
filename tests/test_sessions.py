"""The conversation store: what survives a server that went away in the middle of a turn."""
from __future__ import annotations

import json

from da_server.sessions import SessionStore


def test_a_turn_cut_off_by_a_restart_is_closed_so_the_chat_is_not_busy_for_ever(tmp_path):
    """Found in real use: the Studio stopped during a long turn; after the restart the chat still showed a
    running clock (7 h 39 min) and a Stop button, because its event log had a turn_start and no turn_end."""
    st = SessionStore(tmp_path)
    done, cut = st.create("finished")["id"], st.create("cut off")["id"]
    st.append(done, "turn_start", turn=1, text="q")
    st.append(done, "turn_end", turn=1, status="done", wall_s=2.0, stats={})
    st.update(done, status="idle", turns=1)
    st.append(cut, "turn_start", turn=1, text="first")
    st.append(cut, "turn_end", turn=1, status="done", wall_s=1.0, stats={})
    st.append(cut, "turn_start", turn=2, text="build the deck")
    st.append(cut, "message_start", turn=2, msg="m1", conv="c", aux=False)
    st.append(cut, "block_start", msg="m1", index="tool0", kind="tool_call", id="c1", name="bash")
    st.append(cut, "message_end", msg="m1", finish="tool_calls", usage={}, speed={})
    st.update(cut, status="running", turns=2)                         # ... and here the server dies

    again = SessionStore(tmp_path)
    assert again.get(cut)["status"] == "idle"
    assert json.loads((tmp_path / cut / "session.json").read_text(encoding="utf-8"))["status"] == "idle"   # written, not only remembered
    ends = [e for e in again.events(cut) if e["type"] == "turn_end"]
    assert [(e["turn"], e["status"]) for e in ends] == [(1, "done"), (2, "stopped")]
    last = ends[-1]
    assert "was closed while this turn was running" in last["error"] and last["stats"]["tool_calls"] == 1 and last["stats"]["requests"] == 1
    assert last["seq"] == again.events(cut)[-1]["seq"] == 7                # appended in order, after everything else
    assert len(again.events(done)) == 2                                  # a finished chat is left alone

    third = SessionStore(tmp_path)                                       # and it happens once
    assert len([e for e in third.events(cut) if e["type"] == "turn_end"]) == 2
