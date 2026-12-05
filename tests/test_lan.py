"""LAN access (lan.py, R-020): off by default; when on, devices on this computer's network, by its own names only."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from da_server import config, lan, ui_api

ADDRS = (["192.168.1.20"], ["my-pc", "my-pc.local"])
LAN = f"192.168.1.20:{config.UI_PORT}"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(lan, "_addresses", lambda max_age_s=30.0: ADDRS)
    keep = config.settings().get("lan_access")
    yield TestClient(ui_api.create_app())
    config.save_settings({"lan_access": keep or "off"})


def get(c, host, **headers):
    return c.get("/api/sessions", headers={"host": host, **headers})


def test_off_by_default_the_network_is_refused(client):
    config.save_settings({"lan_access": "off"})
    assert config.DEFAULT_SETTINGS["lan_access"] == "off"
    r = get(client, LAN)
    assert r.status_code == 403 and "localhost" in r.json()["detail"]
    assert lan.hosts() == set() and lan.status()["urls"] == [] and lan.listen_host() == "127.0.0.1"
    assert get(client, f"127.0.0.1:{config.UI_PORT}").status_code == 200


def test_on_the_network_is_answered_by_this_machines_names_only(client):
    config.save_settings({"lan_access": "on"})
    assert lan.listen_host() == "0.0.0.0"
    for host in (LAN, f"my-pc:{config.UI_PORT}", f"my-pc.local:{config.UI_PORT}"):
        assert get(client, host).status_code == 200, host                      # no login, by design
    assert get(client, "evil.example.com").status_code == 403                    # DNS rebinding still shut out
    assert get(client, f"evil.example.com:{config.UI_PORT}").status_code == 403
    assert get(client, f"192.168.1.99:{config.UI_PORT}").status_code == 403    # not one of this machine's addresses
    r = client.get("/api/sessions", headers={"host": LAN, "origin": "https://evil.example.com"})
    assert r.status_code == 403 and "cross-origin" in r.json()["detail"]        # a page on another site
    assert client.get("/api/sessions", headers={"host": LAN, "origin": f"http://{LAN}"}).status_code == 200
    st = lan.status()
    assert st["enabled"] and st["urls"][0] == f"http://192.168.1.20:{config.UI_PORT}"
    assert client.get("/api/remote", headers={"host": LAN}).json()["lan"]["enabled"] is True
    with pytest.raises(ValueError):
        config.save_settings({"lan_access": "everyone"})


def test_the_live_stream_follows_the_same_rule(client):
    from starlette.websockets import WebSocketDisconnect
    config.save_settings({"lan_access": "on"})

    def closed_with(**headers) -> int:
        with pytest.raises(WebSocketDisconnect) as e:
            with client.websocket_connect("/api/sessions/s_nope/stream", headers=headers):
                pass
        return e.value.code

    assert closed_with(host=LAN) == 4404                                         # let in: there is no such chat
    assert closed_with(host="evil.example.com") == 4403
    assert closed_with(host=LAN, origin="https://evil.example.com") == 4403
    config.save_settings({"lan_access": "off"})
    assert closed_with(host=LAN) == 4403


def test_the_agent_api_never_listens_on_the_network(monkeypatch):
    """Only the Studio's port opens to the network; the sandbox's door stays where it was."""
    import inspect

    from da_server import main
    src = inspect.getsource(main.serve)
    assert "host=ui_host" in src and "host=agent_host" in src and "lan" not in src.split("agent_host =")[1].split("\n")[0]
