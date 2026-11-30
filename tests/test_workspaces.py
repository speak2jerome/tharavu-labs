"""Workspaces: a registry, a current one per request and per turn, and nothing shared between two of them
that belongs to one (files, pulled data, what is known about them)."""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from da_server import config, knowledge, ui_api, workspaces
from da_server.commands import dispatch
from da_server.engine import engine
from da_server.sessions import store


@pytest.fixture()
def two():
    """Two extra workspaces, removed afterwards."""
    made = [workspaces.create(f"Alpha {threading.get_ident()}"), workspaces.create(f"Beta {threading.get_ident()}")]
    yield made
    for w in made:
        if workspaces.exists(w["id"]):
            workspaces.delete(w["id"])


def test_main_always_exists_and_cannot_be_deleted():
    assert workspaces.all_()[0]["id"] == "main"
    assert workspaces.path(None) == config.DEFAULT_WORKSPACE
    with pytest.raises(workspaces.WorkspaceError):
        workspaces.delete("main")


def test_a_new_workspace_has_the_layout_and_a_folder_of_its_own(two):
    a, b = two
    pa = workspaces.path(a["id"])
    assert pa != workspaces.path(b["id"]) and config.WORKSPACES_ROOT in pa.parents
    assert all((pa / d).is_dir() for d in config.WORKSPACE_DIRS)
    with pytest.raises(workspaces.WorkspaceError):
        workspaces.create(a["name"])                        # names are unique
    with pytest.raises(workspaces.WorkspaceError):
        workspaces.create("   ")


def test_config_workspace_follows_the_current_one(two):
    a, b = two
    assert config.WORKSPACE == config.DEFAULT_WORKSPACE
    with workspaces.use(a["id"]):
        assert config.WORKSPACE == workspaces.path(a["id"])
        assert config.in_workspace("outputs/x.csv").parent.parent == workspaces.path(a["id"])
        with workspaces.use(b["id"]):
            assert config.WORKSPACE == workspaces.path(b["id"])
        assert config.WORKSPACE == workspaces.path(a["id"])
    assert config.WORKSPACE == config.DEFAULT_WORKSPACE


def test_another_thread_is_not_affected(two):
    a, _ = two
    seen = {}
    with workspaces.use(a["id"]):
        t = threading.Thread(target=lambda: seen.setdefault("ws", config.WORKSPACE))
        t.start()
        t.join()
    assert seen["ws"] == config.DEFAULT_WORKSPACE


def test_paths_cannot_leave_a_workspace(two):
    a, b = two
    with workspaces.use(a["id"]):
        for bad in ("../x.csv", f"../{b['id']}/data/x.csv", "/etc/passwd", "C:/Windows/win.ini"):
            with pytest.raises(PermissionError):
                config.in_workspace(bad)


def test_each_workspace_has_its_own_files_and_cache(two):
    a, b = two
    (workspaces.path(a["id"]) / "data" / "sales.csv").write_text("region,amount\nNorth,10\nSouth,20\n", encoding="utf-8")
    (workspaces.path(b["id"]) / "data" / "sales.csv").write_text("region,amount\nEast,1\n", encoding="utf-8")
    with workspaces.use(a["id"]):
        r = dispatch("sql", {"query": "SELECT sum(amount) AS total FROM files.sales", "save_as": "totals"})
        assert r["ok"] and r["table"]["rows"][0][0] == 30
        ea = engine()
    with workspaces.use(b["id"]):
        r = dispatch("sql", {"query": "SELECT sum(amount) AS total FROM files.sales"})
        assert r["ok"] and r["table"]["rows"][0][0] == 1
        assert engine() is not ea
        assert engine().catalog_entry("totals") is None      # what A saved is not in B's cache
        bad = dispatch("sql", {"query": f"SELECT * FROM '{(workspaces.path(a['id']) / 'data' / 'sales.csv').as_posix()}'"})
        assert not bad["ok"]                                  # B's engine may not open A's files
    with workspaces.use(a["id"]):
        assert engine().catalog_entry("totals") is not None


def test_what_is_known_about_files_is_kept_per_workspace(two):
    a, b = two
    (workspaces.path(a["id"]) / "data" / "people.csv").write_text("name,team\nAsha,Risk\nRavi,Risk\nMeena,Ops\n", encoding="utf-8")
    (workspaces.path(b["id"]) / "data" / "people.csv").write_text("name,grade\nX,1\n", encoding="utf-8")
    with workspaces.use(a["id"]):
        knowledge.learn_files()
        cols = [c["name"] for c in next(o for o in knowledge.objects("files") if o["name"] == "people")["columns"]]
        assert cols == ["name", "team"]
        knowledge.profile("files.people")
        knowledge.add_note("files.people", "team is the cost centre")
        assert any(n["ref"] == "files.people" for n in knowledge.notes())
    with workspaces.use(b["id"]):
        knowledge.learn_files()
        cols = [c["name"] for c in next(o for o in knowledge.objects("files") if o["name"] == "people")["columns"]]
        assert cols == ["name", "grade"]
        assert knowledge.profiled("files.people") is None    # A's profile is not B's
        assert not knowledge.notes("files.people")
        assert "team" not in (knowledge.data_map() or "")
    with workspaces.use(a["id"]):
        assert knowledge.profiled("files.people") is not None
        assert "team" in (knowledge.data_map() or "")
    assert not any(o["name"] == "people" for o in knowledge.objects("files"))      # and neither is the main workspace's


def test_a_chat_belongs_to_a_workspace(two):
    a, _ = two
    chat = store().create("in alpha", workspace=a["id"])
    old = store().create("from before workspaces")
    try:
        assert workspaces.of_session(chat["id"]) == a["id"]
        assert workspaces.of_session(old["id"]) == "main"
        assert workspaces.of_session("s_nope") == "main"
    finally:
        store().delete(chat["id"])
        store().delete(old["id"])


def test_deleting_a_workspace_removes_only_its_folder(two):
    a, b = two
    pa, pb = workspaces.path(a["id"]), workspaces.path(b["id"])
    (pa / "data" / "x.csv").write_text("a\n1\n", encoding="utf-8")
    with workspaces.use(a["id"]):
        engine()                                             # an open cache file must not block the delete
    workspaces.delete(a["id"])
    assert not pa.exists() and pb.is_dir() and config.DEFAULT_WORKSPACE.is_dir()
    assert not workspaces.exists(a["id"])
    with workspaces.use(a["id"]):
        assert config.WORKSPACE == config.DEFAULT_WORKSPACE  # a deleted workspace never yields a path into nowhere


# ---------------------------------------------------------------------------------------------- through the API
@pytest.fixture()
def api():
    return TestClient(ui_api.create_app())


def test_api_new_chat_in_a_new_workspace_and_its_files(api):
    r = api.post("/api/sessions", json={"new_workspace": "Quarter review", "memory": "none", "kb": [], "semantic": {"spaces": ["user"]}})
    assert r.status_code == 200, r.text
    chat = r.json()
    wid = chat["workspace"]
    try:
        assert wid != "main" and chat["kb"] == [] and chat["semantic"] == {"spaces": ["user"], "domains": None}
        listed = {w["id"]: w for w in api.get("/api/workspaces").json()}
        assert listed[wid]["name"] == "Quarter review" and listed[wid]["chats"] == 1 and listed["main"]["main"]
        up = api.post("/api/files/upload", headers={"X-Workspace": wid}, files={"file": ("a.csv", b"x\n1\n")}, data={"dir": "data"})
        assert up.status_code == 200 and up.json()["saved"] == ["data/a.csv"]
        assert [e["name"] for e in api.get("/api/files", params={"path": "data", "ws": wid}).json()["entries"]] == ["a.csv"]
        assert "a.csv" not in [e["name"] for e in api.get("/api/files", params={"path": "data"}).json()["entries"]]
        assert api.get("/api/files/raw", params={"path": "data/a.csv", "ws": wid}).status_code == 200
        assert api.get("/api/files/raw", params={"path": "data/a.csv"}).status_code == 404
        assert api.get("/api/files", headers={"X-Workspace": "nope"}).status_code == 404
        # the same name twice is refused; a chat can be moved
        assert api.post("/api/workspaces", json={"name": "quarter REVIEW"}).status_code == 400
        assert api.patch(f"/api/sessions/{chat['id']}", json={"workspace": "main"}).json()["workspace"] == "main"
        assert api.patch(f"/api/sessions/{chat['id']}", json={"workspace": "nope"}).status_code == 404
        assert api.patch(f"/api/sessions/{chat['id']}", json={"workspace": wid}).json()["workspace"] == wid
        assert api.put(f"/api/workspaces/{wid}", json={"name": "Q3 review", "description": "board pack"}).json()["name"] == "Q3 review"
    finally:
        gone = api.delete(f"/api/workspaces/{wid}", params={"chats": "delete"})
    assert gone.status_code == 200 and gone.json()["chats"] == 1
    assert api.get(f"/api/sessions/{chat['id']}").status_code == 404
    assert api.delete("/api/workspaces/main").status_code == 400


def test_api_deleting_a_workspace_can_keep_its_chats(api):
    chat = api.post("/api/sessions", json={"new_workspace": "Short lived"}).json()
    assert api.delete(f"/api/workspaces/{chat['workspace']}").status_code == 200
    try:
        assert api.get(f"/api/sessions/{chat['id']}").status_code == 200       # still readable
        assert api.patch(f"/api/sessions/{chat['id']}", json={"workspace": "main"}).json()["workspace"] == "main"
    finally:
        api.delete(f"/api/sessions/{chat['id']}")
