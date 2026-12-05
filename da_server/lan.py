"""Reaching the Studio from devices on this computer's own network: the home Wi-Fi or LAN (R-020).

Off by default (`lan_access` in the settings): the Studio answers on 127.0.0.1 only. When it is on:

- the server listens on every address (0.0.0.0) instead of 127.0.0.1. The agent API is not touched: it stays
  where only the sandbox reaches it;
- a request is answered when it names this machine by one of its network addresses or names (`192.168.1.20:8790`,
  `my-pc:8790`, `my-pc.local:8790`). There is no login: **any device on the network can use the Studio**, its
  data sources and files included, which is why it is meant for a network the user trusts (home, not office or
  public Wi-Fi) and why it is off by default;
- any other host name is still refused, which keeps DNS rebinding out: a web page on another site that resolves its
  own name to this computer still sends its own host name, and a page cannot change that;
- a request from another origin is refused, as on localhost.

Requests on 127.0.0.1 and through Tailscale are unchanged.
"""
from __future__ import annotations

import socket
import time

from . import config

_cache: tuple[float, tuple[list[str], list[str]]] = (0.0, ([], []))


def enabled() -> bool:
    return config.settings().get("lan_access") == "on"


def _addresses(max_age_s: float = 30.0) -> tuple[list[str], list[str]]:
    """(this machine's IPv4 addresses other than the loopback, its names), refreshed when the network changes."""
    global _cache
    now = time.time()
    if now - _cache[0] < max_age_s:
        return _cache[1]
    name = socket.gethostname()
    ips: set[str] = set()
    try:
        ips.update(socket.gethostbyname_ex(name)[2])
    except OSError:
        pass
    routed = None
    try:                                                     # the address used to reach the network: the Wi-Fi's
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))                      # TEST-NET-1: nothing is sent, the route is only looked up
            routed = s.getsockname()[0]
            ips.add(routed)
    except OSError:
        pass
    ips = {ip for ip in ips if not ip.startswith(("127.", "169.254.", "0."))}
    names = sorted({name.lower(), f"{name.lower()}.local"})
    # that one first; virtual adapters (WSL, Docker, Hyper-V) after it
    out = (sorted(ips, key=lambda ip: (ip != routed, not ip.startswith(("192.168.", "10.", "172.")), ip)), names)
    _cache = (now, out)
    return out


def hosts() -> set[str]:
    """Host headers that name this machine on its network, with the Studio's port. Empty when access is off."""
    if not enabled():
        return set()
    ips, names = _addresses()
    return {f"{h}:{config.UI_PORT}" for h in [*ips, *names]}


def listen_host() -> str:
    """Where the Studio's server listens: every address when access is on, else the loopback only."""
    return "0.0.0.0" if enabled() else config.HOST


def status() -> dict:
    """For the Studio's Settings and `tharavu lan`: the addresses a device on this network opens."""
    on = enabled()
    ips, names = _addresses(max_age_s=5.0)
    return {"enabled": on, "port": config.UI_PORT, "addresses": ips,
            "urls": [f"http://{h}:{config.UI_PORT}" for h in [*ips, *names]] if on else []}
