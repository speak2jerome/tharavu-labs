"""Start Tharavu Labs: the UI API (with the Studio) and the agent API, in one process.

    python -m da_server.main            # http://127.0.0.1:8790 (or `tharavu serve`)
"""
from __future__ import annotations

import argparse
import asyncio
import webbrowser

import uvicorn

from . import agent_api, config, hostos, lan, ui_api
from .runtime import runtime


async def serve(open_browser: bool) -> None:
    config.ensure_dirs()
    ui_host = lan.listen_host()                              # 0.0.0.0 only when LAN access is on (lan.py)
    ui = uvicorn.Server(uvicorn.Config(ui_api.create_app(), host=ui_host, port=config.UI_PORT, log_level="warning"))
    # the agent API listens where the sandbox's proxy can reach it and nobody else: the loopback with Docker Desktop,
    # the Docker bridge's gateway with Docker Engine on Linux (hostos.sandbox_host)
    agent_host = hostos.sandbox_host()
    agent = uvicorn.Server(uvicorn.Config(agent_api.create_app(), host=agent_host, port=config.AGENT_PORT,
                                          log_level="warning"))
    s = config.settings()
    print(f"Tharavu Labs   http://{config.HOST}:{config.UI_PORT}", flush=True)
    for url in lan.status()["urls"]:
        print(f"on the network    {url}  (no login: anyone on this network can use it)", flush=True)
    print(f"agent API         http://{agent_host}:{config.AGENT_PORT}  (reached from the sandbox only)", flush=True)
    print(f"workspace         {config.WORKSPACE}", flush=True)
    if s.get("profile") and s.get("harness"):
        print(f"model / harness   {s['profile']} / {s['harness']}", flush=True)
        if s.get("auto_start_runtime"):
            runtime().start_async()
    else:
        print('model / harness   not chosen yet: open the Studio, Models (or: tharavu use "<model>")', flush=True)
    from . import plugins, schedules
    plugins.load()                                           # what the user enabled: connectors, commands, skills
    STARTERS.append(schedules.start)                         # the clock for scheduled runs
    background()
    if open_browser:
        asyncio.get_running_loop().call_later(1.2, webbrowser.open, f"http://{config.HOST}:{config.UI_PORT}")
    try:
        await asyncio.gather(ui.serve(), agent.serve())
    finally:
        runtime().stop()


def background() -> None:
    """Things that keep the Studio useful without anyone asking: the map of the data sources brought up to date,
    and (registered by their modules when present) memory summaries and the schedule clock."""
    import threading

    def warm():
        import time
        time.sleep(3)
        try:
            from . import commands, knowledge
            commands.load_optional()
            for r in knowledge.refresh_all():
                if not r.get("ok"):
                    print(f"[knowledge] {r.get('conn')}: {r.get('error')}", flush=True)
            if config.settings().get("profile_on_start", True):      # what each table's columns hold, measured once
                r = knowledge.profile_missing()
                if r["profiled"] or r["failed"]:
                    print(f"[knowledge] measured {r['profiled']} table(s) in {r['seconds']} s"
                          + (f"; could not read: {', '.join(r['failed'][:6])}" if r["failed"] else ""), flush=True)
        except Exception as e:
            print(f"[knowledge] warm-up failed: {type(e).__name__}: {e}", flush=True)
        for start in list(STARTERS):
            try:
                start()
            except Exception as e:
                print(f"[main] background service failed to start: {type(e).__name__}: {e}", flush=True)
    threading.Thread(target=warm, daemon=True, name="warm-up").start()


STARTERS: list = []          # callables started once after the server is up (scheduler, memory)


def already_running() -> bool:
    """True when a Studio already answers on the UI port (a second copy could not bind it anyway)."""
    import httpx
    try:
        r = httpx.get(f"http://{config.HOST}:{config.UI_PORT}/api/status", timeout=2)
        return r.status_code == 200 and "runtime" in r.json()
    except (httpx.HTTPError, ValueError):
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description="Tharavu Labs")
    ap.add_argument("--open", action="store_true", help="open the Studio in the browser")
    args = ap.parse_args()
    if already_running():
        print(f"Tharavu Labs is already running: http://{config.HOST}:{config.UI_PORT}", flush=True)
        if args.open:
            webbrowser.open(f"http://{config.HOST}:{config.UI_PORT}")
        return
    try:
        asyncio.run(serve(args.open))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
