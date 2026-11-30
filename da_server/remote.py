"""Reaching the Studio from another device of the user's, over their Tailscale network (ledger D-040).

The Studio has no login of its own: it answers on this computer only (127.0.0.1) and refuses any other host name,
which is what keeps a web page elsewhere from talking to it. Remote use is therefore opt-in (`remote_access` in the
settings) and narrow:

- nothing new listens on the network: `tailscale serve` (Tailscale's own proxy, inside the user's private tailnet)
  forwards to 127.0.0.1, so there is no open port on the LAN or the internet and no firewall rule;
- the API accepts the extra host names only when they are this machine's own tailnet address or name;
- and only when Tailscale says who is asking (its `Tailscale-User-Login` header) and that is the owner of this
  machine's Tailscale profile. A device shared in from another account, or a tagged device, is refused.

The agent API (the sandbox's door) is not touched: it stays on localhost.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from . import config

_cache: tuple[float, dict | None] = (0.0, None)


def _cli() -> str | None:
    for p in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe", Path("/usr/bin/tailscale"),
              Path("/usr/local/bin/tailscale"), Path("/opt/homebrew/bin/tailscale"),
              Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")):
        if p.exists():
            return str(p)
    return None


def tailnet(max_age_s: float = 30.0) -> dict | None:
    """This machine on its tailnet: {"ips", "names", "login", "running"}; None when Tailscale is not installed."""
    global _cache
    now = time.time()
    if now - _cache[0] < max_age_s:
        return _cache[1]
    info = None
    exe = _cli()
    if exe:
        try:
            r = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=8,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            j = json.loads(r.stdout or "{}")
            me = j.get("Self") or {}
            users = j.get("User") or {}
            login = next((u.get("LoginName") for u in users.values() if u.get("ID") == me.get("UserID")), None)
            dns = (me.get("DNSName") or "").rstrip(".")
            names = [n for n in (dns, dns.split(".")[0] if dns else "", (me.get("HostName") or "")) if n]
            info = {"ips": list(me.get("TailscaleIPs") or []), "names": sorted({n.lower() for n in names}),
                    "login": (login or "").lower() or None, "running": j.get("BackendState") == "Running"}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            info = None
    _cache = (now, info)
    return info


def enabled() -> bool:
    return config.settings().get("remote_access") == "tailscale"


def hosts() -> set[str]:
    """Host headers that name this machine on the tailnet, with and without the Studio's port."""
    t = tailnet() if enabled() else None
    if not t or not t["running"]:
        return set()
    out = set()
    for h in [*t["names"], *[ip if ":" not in ip else f"[{ip}]" for ip in t["ips"]]]:
        out.add(f"{h}:{config.UI_PORT}")
        out.add(h)                                   # port 80 / 443, when served there
    return out


def check(headers) -> tuple[bool, str]:
    """May a request that came in under a tailnet host name be answered? (ok, why not)."""
    t = tailnet()
    if not enabled() or not t or not t["running"]:
        return False, "this API only answers on localhost"
    who = (headers.get("tailscale-user-login") or "").strip().lower()
    if not who:
        return False, "remote access is only through Tailscale, which did not say who is asking"
    if not t["login"] or who != t["login"]:
        return False, "remote access is for the owner of this computer's Tailscale account only"
    return True, ""


def status() -> dict:
    """For the Studio's Settings: where the Studio can be opened from another device, if at all."""
    t = tailnet(max_age_s=5.0)
    on = enabled()
    # By name, not by address: `tailscale serve` routes HTTP by host name and answers 404 to the bare IP.
    names = sorted((t["names"] if t else []), key=lambda n: ("." not in n, n))
    urls = [f"http://{n}:{config.UI_PORT}" for n in names]
    return {"enabled": on, "tailscale": "not installed" if t is None else ("running" if t["running"] else "not connected"),
            "urls": urls if on and t and t["running"] else [], "account": t["login"] if t else None,
            "ip": next((ip for ip in (t["ips"] if t else []) if ":" not in ip), None), "port": config.UI_PORT,
            "serve": f"tailscale serve --bg --http={config.UI_PORT} http://127.0.0.1:{config.UI_PORT}"}
