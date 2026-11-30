"""Remote access over Tailscale (remote.py): off by default, and narrow when on."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from da_server import config, remote, ui_api

ME = {"ips": ["100.64.0.7", "fd7a:115c:a1e0::7"], "names": ["my-pc", "my-pc.tail1234.ts.net"], "login": "owner@example.com", "running": True}
HOST = f"100.64.0.7:{config.UI_PORT}"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(remote, "tailnet", lambda max_age_s=30.0: ME)
    keep = config.settings().get("remote_access")
    yield TestClient(ui_api.create_app())
    config.save_settings({"remote_access": keep or "off"})


def get(c, host, **headers):
    return c.get("/api/sessions", headers={"host": host, **headers})


def test_off_by_default_nothing_but_localhost_is_answered(client):
    config.save_settings({"remote_access": "off"})
    assert config.DEFAULT_SETTINGS["remote_access"] == "off"
    assert get(client, f"127.0.0.1:{config.UI_PORT}").status_code == 200
    r = get(client, HOST, **{"Tailscale-User-Login": "owner@example.com"})
    assert r.status_code == 403 and "localhost" in r.json()["detail"]
    assert remote.hosts() == set() and remote.status()["urls"] == []


def test_on_only_the_owner_through_tailscale_under_this_machines_names(client):
    config.save_settings({"remote_access": "tailscale"})
    owner = {"Tailscale-User-Login": "Owner@Example.com"}
    assert get(client, HOST, **owner).status_code == 200                                         # the tailnet address
    assert get(client, f"my-pc.tail1234.ts.net:{config.UI_PORT}", **owner).status_code == 200    # and its names
    assert get(client, f"my-pc:{config.UI_PORT}", **owner).status_code == 200

    r = get(client, HOST)                                                    # Tailscale did not say who: refused
    assert r.status_code == 403 and "did not say who" in r.json()["detail"]
    r = get(client, HOST, **{"Tailscale-User-Login": "guest@elsewhere.org"})  # somebody the machine was shared with
    assert r.status_code == 403 and "owner" in r.json()["detail"]
    assert get(client, f"192.168.1.20:{config.UI_PORT}", **owner).status_code == 403             # the LAN address is not a tailnet name
    assert get(client, "evil.example.com", **owner).status_code == 403                          # DNS rebinding is still shut out
    r = client.get("/api/sessions", headers={"host": HOST, "origin": "https://evil.example.com", **owner})
    assert r.status_code == 403 and "cross-origin" in r.json()["detail"]
    ok = client.get("/api/sessions", headers={"host": HOST, "origin": f"http://{HOST}", **owner})
    assert ok.status_code == 200
    assert get(client, f"127.0.0.1:{config.UI_PORT}").status_code == 200                         # this computer needs no header

    st = remote.status()
    assert st["enabled"] and st["tailscale"] == "running"
    assert st["urls"][0] == f"http://my-pc.tail1234.ts.net:{config.UI_PORT}"      # by name: Tailscale's forwarder answers 404 to the bare IP
    assert st["ip"] == "100.64.0.7" and st["port"] == config.UI_PORT and "tailscale serve" in st["serve"]
    with pytest.raises(ValueError):
        config.save_settings({"remote_access": "everyone"})


def test_the_live_stream_follows_the_same_rule(client):
    from starlette.websockets import WebSocketDisconnect
    config.save_settings({"remote_access": "tailscale"})

    def closed_with(**headers) -> int:
        with pytest.raises(WebSocketDisconnect) as e:
            with client.websocket_connect("/api/sessions/s_nope/stream", headers=headers):
                pass
        return e.value.code

    owner = {"Tailscale-User-Login": "owner@example.com"}
    assert closed_with(host=HOST) == 4403                                                   # nobody vouched for it
    assert closed_with(host=HOST, **{"Tailscale-User-Login": "guest@elsewhere.org"}) == 4403
    assert closed_with(host="evil.example.com", **owner) == 4403
    assert closed_with(host=HOST, **owner) == 4404                                          # let in: there is no such chat
    assert closed_with(host=f"127.0.0.1:{config.UI_PORT}") == 4404
    config.save_settings({"remote_access": "off"})
    assert closed_with(host=HOST, **owner) == 4403


def test_tailscale_not_connected_means_no_remote_access(client, monkeypatch):
    config.save_settings({"remote_access": "tailscale"})
    monkeypatch.setattr(remote, "tailnet", lambda max_age_s=30.0: {**ME, "running": False})
    assert get(client, HOST, **{"Tailscale-User-Login": "owner@example.com"}).status_code == 403
    monkeypatch.setattr(remote, "tailnet", lambda max_age_s=30.0: None)                          # not installed at all
    assert get(client, HOST, **{"Tailscale-User-Login": "owner@example.com"}).status_code == 403
    assert remote.status()["tailscale"] == "not installed"
