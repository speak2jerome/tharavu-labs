"""Folders as workspaces (R-023, Phase A): any folder of the user's can be a workspace, its files are the data, and
Tharavu leaves nothing in it but .tharavu/ (and outputs/ when the analyst makes something). Forgetting it never
deletes a file. The sandbox side (a turn in such a folder, read-only mounts) is in test_runtime.py."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from da_server import config, guides, ui_api, workspaces
from da_server.commands import dispatch
from da_server.engine import close_engine, engine
from da_server.runtime import GENERATED_MARK, Runtime
from da_server.sessions import store


@pytest.fixture()
def folder():
    """A folder of the user's with data in it at several depths, and things that are never data."""
    # resolved: Windows runners' TEMP is a short 8.3 name (C:\Users\RUNNER~1\...), and the Studio keeps full paths
    root = Path(tempfile.mkdtemp(prefix="tharavu_userfolder_")).resolve() / "Branch review"
    (root / "2026" / "q2").mkdir(parents=True)
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "outputs").mkdir()
    (root / "sales.csv").write_text("region,amount\nNorth,10\nSouth,20\n", encoding="utf-8")
    (root / "2026" / "q2" / "targets.csv").write_text("region,target\nNorth,12\nSouth,18\n", encoding="utf-8")
    (root / "node_modules" / "pkg" / "junk.csv").write_text("a\n1\n", encoding="utf-8")
    (root / "outputs" / "old_result.csv").write_text("a\n1\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("# My repository's own instructions\n", encoding="utf-8")
    before = sorted(p.name for p in root.iterdir())
    yield root, before
    w = workspaces.find(root)
    if w:
        close_engine(root)
        workspaces.delete(w["id"])


def test_a_folder_of_the_users_becomes_a_workspace(folder):
    root, _ = folder
    w = workspaces.add_folder(root)
    assert w["layout"] == "folder" and w["name"] == "Branch review" and Path(w["path"]) == root.resolve()
    assert w["id"] == workspaces.folder_id(root) and w["exists"] and not w["read_only"]
    assert workspaces.add_folder(str(root))["id"] == w["id"]                          # the same folder twice: one workspace
    assert [x["id"] for x in workspaces.all_()].count(w["id"]) == 1
    assert workspaces.sub("cache", root) == root.resolve() / ".tharavu" / "cache"
    assert workspaces.sub("data", root) == root.resolve()
    assert workspaces.sub("outputs", root) == root.resolve() / "outputs"
    assert workspaces.sub_rel("notes", root) == ".tharavu/notes" and workspaces.sub_rel("data", root) == "."
    assert workspaces.sub("cache", config.DEFAULT_WORKSPACE) == config.DEFAULT_WORKSPACE / "cache"   # main is unchanged


@pytest.mark.parametrize("bad", ["relative/folder", "__drive__", "__home__", "__state__", "__missing__"])
def test_folders_that_cannot_be_a_workspace(bad, tmp_path):
    where = {"__drive__": Path(Path.cwd().anchor), "__home__": Path.home(), "__state__": config.STATE,
             "__missing__": tmp_path / "nope"}.get(bad, bad)
    with pytest.raises(workspaces.WorkspaceError):
        workspaces.add_folder(where)


def test_the_users_temporary_folder_is_theirs_but_system_folders_are_not():
    """macOS keeps a user's temporary folder under /private/var/folders, inside the system's /var: a folder there
    may be a workspace (the 0.6.0 release failed on macOS for this), /var itself and the rest of it may not."""
    mine = Path(tempfile.mkdtemp(prefix="tharavu_tmpcheck_"))
    try:
        assert workspaces.refused(mine) is None
    finally:
        mine.rmdir()
    if not workspaces.sys.platform == "win32":
        for system in ("/var", "/usr/lib", "/etc"):
            if Path(system).exists():
                assert workspaces.refused(Path(system)) is not None, system


def test_its_files_are_the_data_and_nothing_is_left_in_it(folder):
    root, before = folder
    w = workspaces.add_folder(root)
    with workspaces.use(w["id"]):
        r = dispatch("sql", {"query": "SELECT s.region, s.amount, t.target FROM files.sales s JOIN files.targets t USING (region) "
                                      "ORDER BY 1", "save_as": "attainment"})
        assert r["ok"], r
        assert r["table"]["rows"] == [["North", 10, 12], ["South", 20, 18]]
        names = {o["table"] for o in engine().file_objects()}
        assert names == {"files.sales", "files.targets"}               # not node_modules/, not outputs/
        assert engine().store_path == root.resolve() / ".tharavu" / "cache" / "cache.sqlite"
    after = sorted(p.name for p in root.iterdir())
    assert after == sorted(before + [".tharavu"])                       # only Tharavu's own folder was added


def test_forgetting_a_folder_keeps_every_file(folder):
    root, _ = folder
    w = workspaces.add_folder(root)
    with workspaces.use(w["id"]):
        engine()
    close_engine(root)
    assert workspaces.delete(w["id"]) == {"files_deleted": False}
    assert (root / "sales.csv").is_file() and (root / "2026" / "q2" / "targets.csv").is_file()
    assert workspaces.find(root) is None
    made = workspaces.create("Made here for a test")
    assert workspaces.delete(made["id"]) == {"files_deleted": True} and not Path(made["path"]).exists()


def test_the_guides_name_the_folders_where_they_are(folder):
    root, _ = folder
    w = workspaces.add_folder(root)
    with workspaces.use(w["id"]):
        text = guides.standing(None)
        assert "A folder of the user's (Branch review)" in text
        assert ".tharavu/notes/" in text and "scripts and notes in notes/" not in text
        assert "Do not change, move or delete the user's own files" in text
        assert dispatch("status", {})["text"].count(".tharavu/uploads/") == 1
    text = guides.standing(None)                                         # the main workspace: as before
    assert "A workspace Tharavu made" in text and ".tharavu/" not in text
    workspaces.update(w["id"], read_only=True)
    with workspaces.use(w["id"]):
        assert "opened read-only" in guides.standing(None)
    with pytest.raises(workspaces.WorkspaceError):
        workspaces.update("main", read_only=True)


def test_the_instructions_go_in_the_chats_home_not_the_folder(folder):
    root, _ = folder
    w = workspaces.add_folder(root)
    sid = store().create(workspace=w["id"])["id"]
    old = config.DEFAULT_WORKSPACE / "AGENTS.md"
    old.write_text(GENERATED_MARK + " before every turn -->\n\nold", encoding="utf-8")       # written by an earlier version
    r = Runtime()
    for hid, rel in (("pi", ".pi/agent/AGENTS.md"), ("opencode", ".config/opencode/AGENTS.md"), ("qwen-code", ".qwen/QWEN.md")):
        r.desc = {"harness": {"id": hid, "name": hid}, "profile": {"id": "p", "name": "p"}, "kind": "local"}
        with workspaces.use(w["id"]):
            r.write_agent_files(sid)
        written = (config.SANDBOX_HOME / sid / rel).read_text(encoding="utf-8")
        assert written.startswith(GENERATED_MARK) and "Pick the right tool for the job" in written and "Branch review" in written
    assert (root / "AGENTS.md").read_text(encoding="utf-8") == "# My repository's own instructions\n"     # the user's, untouched
    main_sid = store().create()["id"]
    with workspaces.use("main"):
        r.write_agent_files(main_sid)
    assert not old.exists()                                              # ours from before is taken away


def test_the_default_workspace_is_where_new_chats_start(folder):
    root, _ = folder
    api = TestClient(ui_api.create_app())
    w = api.post("/api/workspaces", json={"path": str(root)}).json()
    try:
        assert w["layout"] == "folder" and not w["default"]
        assert api.put(f"/api/workspaces/{w['id']}", json={"default": True, "pinned": True}).json()["default"]
        chat = api.post("/api/sessions", json={}).json()
        assert chat["workspace"] == w["id"]
        listed = {x["id"]: x for x in api.get("/api/workspaces").json()}
        assert listed[w["id"]]["pinned"] and listed[w["id"]]["default"] and not listed["main"]["default"]
        up = api.post("/api/files/upload", headers={"X-Workspace": w["id"]}, files={"file": ("more.csv", b"x\n1\n")}, data={"dir": "data"})
        assert up.json()["saved"] == ["more.csv"] and (root / "more.csv").is_file()          # "data" is the folder itself
        att = api.post("/api/uploads", headers={"X-Workspace": w["id"]}, files={"file": ("note.txt", b"hello")}).json()
        assert (root / ".tharavu" / "uploads" / "note.txt").is_file(), att
        gone = api.delete(f"/api/workspaces/{w['id']}", params={"chats": "delete"}).json()
        assert gone["files_deleted"] is False and (root / "sales.csv").is_file()
        assert workspaces.default_id() == "main"                         # forgetting the default puts main back
    finally:
        if workspaces.find(root):
            workspaces.delete(workspaces.find(root)["id"])


def test_the_folder_picker_lists_folders_only(folder):
    root, _ = folder
    api = TestClient(ui_api.create_app())
    top = api.get("/api/fs/dirs").json()
    assert top["path"] is None and top["dirs"]
    got = api.get("/api/fs/dirs", params={"path": str(root)}).json()
    assert [d["name"] for d in got["dirs"]] == ["2026", "outputs"]       # no files, no node_modules, no hidden folders
    assert got["refused"] is None and got["workspace"] is None and got["parent"] == str(root.resolve().parent)
    assert api.get("/api/fs/dirs", params={"path": str(Path.home())}).json()["refused"]
    assert api.get("/api/fs/dirs", params={"path": str(root / "sales.csv")}).status_code == 400


def test_a_registry_from_before_is_read_as_it_was(tmp_path):
    f = workspaces._file()
    keep = f.read_text(encoding="utf-8") if f.exists() else None
    old_folder = tmp_path / "old-ws"
    config.ensure_layout(old_folder)
    try:
        f.write_text(json.dumps({"main": {"name": "Home base"}, "workspaces": [
            {"id": "old-ws", "name": "Old one", "description": "", "path": str(old_folder), "created_at": 1.0}]}), encoding="utf-8")
        ws = {w["id"]: w for w in workspaces.all_()}
        assert ws["main"]["name"] == "Home base" and ws["main"]["default"]
        assert ws["old-ws"]["layout"] == "standard" and ws["old-ws"]["exists"]
        assert workspaces.sub("cache", old_folder) == old_folder / "cache"
    finally:
        if keep is None:
            f.unlink(missing_ok=True)
        else:
            f.write_text(keep, encoding="utf-8")
