"""The UI API against docs/api.md: shapes, connection administration without secret read-back, files, sessions."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from conftest import need
from da_server import config
from da_server.sessions import store
from da_server.ui_api import create_app

PW = "Ui-Test-Passw0rd-551"


@pytest.fixture(scope="module")
def ui():
    return TestClient(create_app())


def test_status_shape(ui):
    s = ui.get("/api/status").json()
    for key in ("ready", "runtime", "runtime_detail", "model", "harness", "services", "gpu", "workspace", "busy_session"):
        assert key in s, key
    assert s["runtime"] in ("stopped", "starting", "running", "stopping", "error")
    assert {x["id"] for x in s["services"]} >= {"docker", "llama", "sandbox", "powerbi"}
    assert all(x["state"] in ("up", "down", "idle", "starting", "error") for x in s["services"])


def test_connection_types_drive_a_form(ui):
    types = {t["type"]: t for t in ui.get("/api/connection-types").json()}
    assert set(types) >= {"postgres", "mysql", "sqlserver", "oracle", "cassandra", "mongodb", "rest", "files", "sqlite"}
    pg = types["postgres"]
    assert pg["label"] == "PostgreSQL" and pg["category"] == "Database"
    fields = {f["key"]: f for f in pg["fields"]}
    assert fields["password"]["kind"] == "password" and fields["password"]["secret"] is True
    assert fields["port"]["kind"] == "number" and fields["port"]["default"] == 5432
    assert fields["sslmode"]["options"] == ["prefer", "require", "verify-full", "disable"]
    assert {t["category"] for t in types.values()} == {"Database", "NoSQL", "File", "API", "Delivery"}
    mail = {f["key"]: f for f in types["smtp"]["fields"]}                  # the e-mail channel schedules send through
    assert mail["password"]["secret"] is True and mail["recipients"]["kind"] == "textarea"


def test_connection_lifecycle_never_returns_the_secret(ui, sources):
    need(sources, "crm")
    body = {"name": "ui_crm", "type": "postgres", "mode": "read",
            "params": {"host": "127.0.0.1", "port": 54321, "database": "crm", "user": "da_reader", "schema": "crm"},
            "secrets": {"password": sources["crm"]["secrets"]["password"]}}
    ui.delete("/api/connections/ui_crm")
    created = ui.post("/api/connections", json=body)
    assert created.status_code == 200, created.text
    rec = created.json()
    assert rec["secrets_set"] == ["password"] and rec["label"] == "PostgreSQL" and rec["mode"] == "read"
    secret = body["secrets"]["password"]
    assert secret not in created.text
    assert secret not in ui.get("/api/connections").text
    assert ui.post("/api/connections", json=body).status_code == 400                      # duplicate

    t = ui.post("/api/connections/ui_crm/test").json()
    assert t["ok"] is True and "PostgreSQL" in t["detail"] and set(t) == {"ok", "latency_ms", "detail", "error"}
    listed = next(c for c in ui.get("/api/connections").json() if c["name"] == "ui_crm")
    assert listed["last_test"]["ok"] is True

    sch = ui.get("/api/connections/ui_crm/schema").json()
    assert sch["ok"] and {"schema": "crm", "name": "customers", "kind": "table", "rows": 5000} in sch["objects"]
    cols = ui.get("/api/connections/ui_crm/schema", params={"object": "crm.customers"}).json()
    assert cols["ok"] and cols["columns"][0]["name"] == "customer_id"

    # edit without re-typing the password: it is kept
    body["params"]["database"] = "crm"
    body["secrets"] = {}
    body["mode"] = "write"
    upd = ui.put("/api/connections/ui_crm", json=body)
    assert upd.status_code == 200 and upd.json()["mode"] == "write" and upd.json()["secrets_set"] == ["password"]
    assert ui.post("/api/connections/ui_crm/test").json()["ok"] is True

    # a wrong password fails the test and is not echoed
    body["secrets"] = {"password": PW}
    ui.put("/api/connections/ui_crm", json=body)
    bad = ui.post("/api/connections/ui_crm/test")
    assert bad.json()["ok"] is False and PW not in bad.text
    assert ui.delete("/api/connections/ui_crm").json() == {"ok": True}
    assert ui.delete("/api/connections/ui_crm").status_code == 404


@pytest.mark.parametrize("patch,needle", [
    ({"name": "Bad Name"}, "name must be"), ({"name": "cache"}, "reserved"), ({"type": "nosuchdb"}, "unknown connection type"),
    ({"params": {"host": "h"}}, "missing required"), ({"mode": "admin"}, "mode must be"),
    ({"params": {"host": "h", "port": "abc", "database": "d", "user": "u"}}, "must be a number"),
])
def test_connection_validation(ui, patch, needle):
    body = {"name": "valid_name", "type": "postgres", "mode": "read",
            "params": {"host": "h", "port": 5432, "database": "d", "user": "u"}, "secrets": {"password": PW}}
    body.update(patch)
    r = ui.post("/api/connections", json=body)
    assert r.status_code == 400 and needle in r.json()["detail"], r.text
    assert PW not in r.text


def test_requests_from_other_origins_are_refused(ui):
    assert ui.get("/api/connections", headers={"origin": "http://evil.example"}).status_code == 403
    assert ui.get("/api/connections", headers={"host": "evil.example"}).status_code == 403
    assert ui.post("/api/connections", json={}, headers={"origin": "https://attacker.test"}).status_code == 403
    assert ui.get("/api/connections", headers={"origin": f"http://127.0.0.1:{config.UI_PORT}", "host": f"127.0.0.1:{config.UI_PORT}"}).status_code == 200


def test_sessions_and_stream_replay(ui):
    s = ui.post("/api/sessions", json={"title": "Fee income"}).json()
    sid = s["id"]
    assert s["status"] == "idle" and s["turns"] == 0 and s["title"] == "Fee income"
    assert ui.get("/api/sessions").json()[0]["id"] == sid
    assert ui.patch(f"/api/sessions/{sid}", json={"title": "Renamed"}).json()["title"] == "Renamed"
    assert ui.post(f"/api/sessions/{sid}/messages", json={"text": "hello"}).status_code == 503      # runtime stopped
    assert ui.post(f"/api/sessions/{sid}/messages", json={"text": "  "}).status_code == 400
    for i in range(3):
        store().append(sid, "notice", level="info", text=f"n{i}")
    got = ui.get(f"/api/sessions/{sid}").json()
    assert [e["seq"] for e in got["events"]] == [1, 2, 3] and got["session"]["title"] == "Renamed"
    with ui.websocket_connect(f"/api/sessions/{sid}/stream?after=1") as ws:
        assert [ws.receive_json()["seq"], ws.receive_json()["seq"]] == [2, 3]
        store().append(sid, "notice", level="info", text="live")
        live = ws.receive_json()
        assert live["seq"] == 4 and live["text"] == "live"
    assert ui.get("/api/sessions/nope").status_code == 404
    assert ui.delete(f"/api/sessions/{sid}").json() == {"ok": True}
    assert ui.get(f"/api/sessions/{sid}").status_code == 404


def test_files_browse_preview_upload_delete(ui):
    root = ui.get("/api/files").json()
    assert root["path"] == "" and {"data", "cache", "outputs", "pbi", "notes"} <= {e["name"] for e in root["entries"]}
    data = {e["name"]: e for e in ui.get("/api/files", params={"path": "data"}).json()["entries"]}
    assert data["branch_master.csv"]["kind"] == "table" and data["branch_operations_memo.pdf"]["kind"] == "pdf"

    csv = ui.get("/api/files/preview", params={"path": "data/regional_plan.csv"}).json()
    assert csv["kind"] == "table" and csv["total_rows"] == 5 and csv["columns"][0] == "region"
    xlsx = ui.get("/api/files/preview", params={"path": "data/product_master.xlsx"}).json()
    assert xlsx["sheets"] == ["Products", "FeeSchedule"] and xlsx["columns"][0] == "Product" and xlsx["total_rows"] == 4
    fees = ui.get("/api/files/preview", params={"path": "data/product_master.xlsx", "sheet": "FeeSchedule"}).json()
    assert fees["columns"][0] == "Channel" and fees["total_rows"] == 5
    nested = ui.get("/api/files/preview", params={"path": "data/customers_nested.json", "limit": 3}).json()
    assert nested["kind"] == "table" and len(nested["rows"]) == 3 and nested["total_rows"] == 5000
    json.dumps(nested)                                                    # nested values are JSON-safe

    up = ui.post("/api/files/upload", files=[("file", ("note.md", b"# Hello\n", "text/markdown")),
                                             ("file", ("t.csv", b"a,b\n1,2\n", "text/csv"))], data={"dir": "notes"})
    assert up.json() == {"ok": True, "saved": ["notes/note.md", "notes/t.csv"]}
    md = ui.get("/api/files/preview", params={"path": "notes/note.md"}).json()
    assert md == {"kind": "text", "text": "# Hello\n", "language": "markdown", "truncated": False}
    raw = ui.get("/api/files/raw", params={"path": "notes/t.csv"})
    assert raw.content == b"a,b\n1,2\n" and "inline" in raw.headers["content-disposition"]
    assert "attachment" in ui.get("/api/files/raw", params={"path": "notes/t.csv", "download": 1}).headers["content-disposition"]
    assert ui.delete("/api/files", params={"path": "notes/t.csv"}).json() == {"ok": True}
    assert ui.delete("/api/files", params={"path": "data"}).status_code == 400


@pytest.mark.parametrize("path", ["../state/vault/connections.json", "..", "C:/Windows/win.ini", "/etc/passwd",
                                  "data/../../state/settings.json", "..\\state"])
def test_file_routes_stay_in_the_workspace(ui, path):
    for route in ("/api/files", "/api/files/raw", "/api/files/preview"):
        assert ui.get(route, params={"path": path}).status_code in (400, 404), (route, path)
    assert ui.delete("/api/files", params={"path": path}).status_code in (400, 404)
    assert ui.post("/api/files/upload", files=[("file", ("x.txt", b"x", "text/plain"))], data={"dir": path}).status_code == 400


def test_catalog(ui, da, sources):
    need(sources, "lending")
    assert da("pull", {"conn": "lending", "query": "SELECT loan_id, principal, disbursed_on FROM loans LIMIT 50",
                       "as_name": "ui_cat", "refresh": True})["ok"]
    rec = next(c for c in ui.get("/api/catalog").json() if c["name"] == "ui_cat")
    assert rec["rows"] == 50 and rec["source"] == "lending" and rec["stale"] is False and rec["expires_at"] > rec["created_at"]
    assert {c["name"]: c["type"] for c in rec["columns"]}["disbursed_on"] == "DATE"
    prev = ui.get("/api/catalog/ui_cat/preview", params={"limit": 5}).json()
    assert prev["columns"] == ["loan_id", "principal", "disbursed_on"] and len(prev["rows"]) == 5 and prev["total_rows"] == 50
    assert ui.delete("/api/catalog/ui_cat").json() == {"ok": True}
    assert ui.get("/api/catalog/ui_cat/preview").status_code == 404


def test_settings(ui):
    s = ui.get("/api/settings").json()
    assert "default_cache_ttl_hours" in s and "theme" in s
    out = ui.put("/api/settings", json={"theme": "dark", "not_a_setting": 1}).json()
    assert out["theme"] == "dark" and "not_a_setting" not in out
    ui.put("/api/settings", json={"theme": "system"})


def test_unknown_api_route_is_404_not_the_spa(ui):
    assert ui.get("/api/nope").status_code == 404
    assert ui.get("/").status_code in (200, 503)
