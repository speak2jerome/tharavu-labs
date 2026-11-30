"""The `tharavu` command.

    tharavu start               start the Studio in the background and open it (keeps running; `tharavu stop` ends it)
    tharavu serve               run it in this terminal instead (Ctrl+C stops it)
    tharavu stop                stop it and keep it stopped
    tharavu status              is it running, on which model, where its files are
    tharavu open                open the Studio in the browser
    tharavu doctor              check what it needs on this computer and say what is missing
    tharavu use <model>         choose the model new chats run on (and the harness)
    tharavu autostart install | remove | status      start at sign-in
    tharavu plugins [list | enable <id> | disable <id> | new <id>]
    tharavu where               the folders it uses
    tharavu version
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path


def _url() -> str:
    from da_server import config
    return f"http://{config.HOST}:{config.UI_PORT}"


def _api(path: str, timeout: float = 4):
    import httpx
    r = httpx.get(_url() + path, timeout=timeout)
    r.raise_for_status()
    return r.json()


def running() -> bool:
    try:
        return "runtime" in _api("/api/status", 2)
    except Exception:  # noqa: BLE001
        return False


def _wait(up: bool, seconds: int) -> bool:
    t0 = time.time()
    while time.time() - t0 < seconds:
        if running() == up:
            return True
        time.sleep(1.5)
    return running() == up


# ---------------------------------------------------------------------------------------------- start, stop, status
def cmd_start(args) -> int:
    from da_server import autostart, config, hostos, keeper
    config.ensure_dirs()
    if running():
        print(f"Tharavu Labs is already running: {_url()}")
        if not args.no_open:
            webbrowser.open(_url())
        return 0
    keeper.OFF.unlink(missing_ok=True)
    if autostart.installed() and autostart.trigger():
        print(f"Starting Tharavu Labs in the background (its {autostart.status()['kind']} keeps it running; stop it with: tharavu stop)")
    else:
        py = Path(sys.executable)
        if hostos.IS_WIN and (py.parent / "pythonw.exe").exists():
            py = py.parent / "pythonw.exe"
        kw: dict = {"cwd": str(config.ROOT if config.SOURCE else config.HOME), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL}
        if hostos.IS_WIN:
            kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | hostos.NOWIN
        else:
            kw["start_new_session"] = True
        subprocess.Popen([str(py), "-m", "da_server.keeper"], **kw)
        print("Starting Tharavu Labs in the background (stop it with: tharavu stop; start at sign-in with: tharavu autostart install)")
    if not _wait(True, 180):
        print(f"It did not answer within three minutes. See {config.STATE / 'logs' / 'keeper.log'} and {config.STATE / 'logs' / 'server.log'}")
        return 1
    print(f"Running: {_url()}")
    if not args.no_open:
        webbrowser.open(_url())
    return 0


def cmd_serve(args) -> int:
    from da_server import main
    sys.argv = [sys.argv[0]] + (["--open"] if args.open else [])
    main.main()
    return 0


def cmd_stop(_args) -> int:
    from da_server import keeper
    keeper.STATE.mkdir(parents=True, exist_ok=True)
    keeper.OFF.write_text(f"stopped with tharavu stop at {time.ctime()}\n", encoding="utf-8")
    if not running():
        print("Tharavu Labs is not running. It stays stopped until: tharavu start")
        return 0
    print("Stopping Tharavu Labs…")
    if _wait(False, 60):
        print("Stopped. Start it again with: tharavu start")
        return 0
    print("It still answers. If it was started with `tharavu serve` in a terminal, press Ctrl+C there.")
    return 1


def cmd_status(args) -> int:
    from da_server import autostart, config
    out: dict = {"running": running(), "url": _url(), "home": str(config.HOME), "autostart": autostart.status()}
    if out["running"]:
        try:
            s = _api("/api/status")
            out.update(runtime=s.get("runtime"), detail=s.get("detail"), model=(s.get("model") or {}).get("profile"),
                       kind=(s.get("model") or {}).get("kind"), harness=(s.get("harness") or {}).get("name"), version=s.get("version"),
                       services={x["id"]: x["state"] for x in s.get("services") or []})
        except Exception as e:  # noqa: BLE001
            out["error"] = f"{type(e).__name__}: {e}"
    if args.json:
        print(json.dumps(out, indent=1))
        return 0
    print(f"Tharavu Labs    {'running at ' + out['url'] if out['running'] else 'not running'}")
    if out.get("runtime"):
        print(f"analyst         {out['runtime']}" + (f" ({out['detail']})" if out.get("detail") else "")
              + (f", on {out['model']}" + (" (cloud)" if out.get("kind") == "cloud" else "") if out.get("model") else ""))
        print("services        " + ", ".join(f"{k}: {v}" for k, v in (out.get("services") or {}).items()))
    a = out["autostart"]
    print(f"at sign-in      {'yes, by a ' + a['kind'] if a['installed'] else 'no (tharavu autostart install)'}"
          + (" · stopped on purpose (tharavu start)" if a["stopped_on_purpose"] else ""))
    print(f"home            {out['home']}")
    return 0


def cmd_open(_args) -> int:
    if not running():
        print("Tharavu Labs is not running: tharavu start")
        return 1
    webbrowser.open(_url())
    return 0


def cmd_where(_args) -> int:
    from da_server import config
    rows = [("home", config.HOME), ("workspace", config.DEFAULT_WORKSPACE), ("more workspaces", config.WORKSPACES_ROOT), ("state (vault, chats, logs)", config.STATE),
            ("plugins", config.PLUGINS), ("models (LLMDyno)", config.LLMDYNO_DATA), ("the code", config.ROOT)]
    for name, path in rows:
        print(f"{name:28}{path}")
    return 0


def cmd_version(_args) -> int:
    import da_server
    print(da_server.__version__)
    return 0


# ---------------------------------------------------------------------------------------------- doctor
def checks() -> list[dict]:
    """[{"what", "ok", "detail", "fix", "needed": must it be there for the analyst to work at all}]."""
    import shutil

    from da_server import config, hostos, llmdyno_bridge, sandbox
    out: list[dict] = []

    def add(what, ok_, detail="", fix="", needed=True):
        out.append({"what": what, "ok": bool(ok_), "detail": detail, "fix": "" if ok_ else fix, "needed": needed})

    add("Python 3.12 or newer", sys.version_info >= (3, 12), sys.version.split()[0], "install Python 3.12+")
    try:
        config.ensure_dirs()
        probe = config.STATE / ".write_test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        add("Home folder", True, str(config.HOME))
    except OSError as e:
        add("Home folder", False, f"{config.HOME}: {e}", "set THARAVU_HOME to a folder you can write to")
    add("The Studio's pages", (config.STUDIO_DIST / "index.html").exists(), str(config.STUDIO_DIST),
        "from a checkout: npm --prefix ui install && npm --prefix ui run build; an installed package: install it again")

    docker = sandbox.docker_version() if shutil.which("docker") else None
    add("Docker", docker, f"version {docker}" if docker else ("installed, not running" if shutil.which("docker") else "not installed"),
        "start Docker Desktop (or the Docker service)" if shutil.which("docker") else "install Docker Desktop (Windows, macOS) or Docker Engine (Linux)")
    if docker and hostos.IS_LINUX:
        add("Sandbox reaches this computer", bool(hostos.sandbox_host()), f"services listen on {hostos.sandbox_host()}",
            "set THARAVU_SANDBOX_HOST to the address containers reach this computer at", needed=True)

    dyno = None
    try:
        dyno = llmdyno_bridge.paths()
        add("LLMDyno (runs the models)", True, f"version {dyno.get('version')}, data in {dyno.get('data')}")
    except Exception as e:  # noqa: BLE001
        add("LLMDyno (runs the models)", False, str(e)[:200], "uv tool install llmdyno   (or: pipx install llmdyno), then: llmdyno setup")
    s = config.settings()
    if dyno:
        llama = dyno.get("llama") or {}
        add("llama.cpp (for models on this computer)", bool(llama.get("dir") or llama.get("installed")), str(llama.get("dir") or "not installed"),
            "llmdyno setup   (only needed for local models; a cloud model works without)", needed=False)
        if docker:
            add("Sandbox base image", sandbox.image_exists(sandbox.PROXY_IMAGE), sandbox.PROXY_IMAGE, "llmdyno setup   (builds the sandbox images)")
            hid = s.get("harness") or "pi"
            h = next((x for x in dyno.get("harnesses") or [] if x["id"] == hid), None)
            if h:
                add(f"Harness image ({h['name']})", sandbox.image_exists(h["image"]), h["image"], "llmdyno setup")
    try:
        from da_server import models
        o = models.overview()
        prof = next((p for p in o["profiles"] if p["active"]), None)
        add("A model is chosen", prof is not None, (f"{prof['name']} ({prof['kind']})" if prof else f"{len(o['profiles'])} model(s) known, none chosen"),
            "open the Studio → Models, or: tharavu use \"<model>\"")
    except Exception as e:  # noqa: BLE001
        add("A model is chosen", False, str(e)[:160], "open the Studio → Models")

    try:
        from da_server.vault import vault
        p = vault().protection()
        add("Source credentials are encrypted", True, p["text"], needed=True)
        if p["weak"]:
            add("A system keyring for the vault's key", False, "none found: the key is a file only you can read", "install and unlock a keyring "
                "(GNOME Keyring or KWallet) and remove state/vault to start a new vault", needed=False)
    except Exception as e:  # noqa: BLE001
        add("Source credentials are encrypted", False, str(e)[:200], "see the message")

    from da_server import pbi_offline
    from da_server.reports import convert
    office = convert.available()
    have = [n for n, k in (("Word", "word"), ("Excel", "excel"), ("PowerPoint", "powerpoint"), ("LibreOffice", "libreoffice")) if office[k]]
    add("An office program (PDFs of documents and decks, recalculated workbooks)", bool(have), ", ".join(have) or "none",
        "install LibreOffice (free); without one, .docx .pptx .xlsx are still written", needed=False)
    why = pbi_offline.reason(fresh=True)
    add("Power BI Desktop (build and drive reports)", why is None, why or str(hostos.powerbi_desktop()),
        "Windows only; without it, reports are read from their files and dashboards are built as workbooks", needed=False)
    try:
        import importlib.util
        add("Knowledge base search (vector store)", importlib.util.find_spec("chromadb") is not None,
            "Chroma" if importlib.util.find_spec("chromadb") else "the built-in store is used", "pip install chromadb", needed=False)
    except Exception:  # noqa: BLE001
        pass
    return out


def cmd_doctor(args) -> int:
    from da_server import hostos
    rows = checks()
    if args.json:
        print(json.dumps({"system": hostos.describe(), "checks": rows}, indent=1))
    else:
        print(f"Tharavu Labs on {hostos.NAME}\n")
        for r in rows:
            mark = "ok  " if r["ok"] else ("MISSING" if r["needed"] else "-   ")
            print(f"  {mark:8}{r['what']}" + (f": {r['detail']}" if r["detail"] else ""))
            if r["fix"]:
                print(f"          → {r['fix']}")
        bad = [r for r in rows if not r["ok"] and r["needed"]]
        print("\n" + ("Everything the analyst needs is here." if not bad else f"{len(bad)} thing(s) the analyst needs are missing (marked MISSING)."))
    return 1 if any(not r["ok"] and r["needed"] for r in rows) else 0


# ---------------------------------------------------------------------------------------------- model, autostart, plugins
def cmd_use(args) -> int:
    from da_server import config, models
    if not args.model:
        rows = models.choices()
        if not rows:
            print("No model is known yet. Open the Studio → Models to add a cloud model or download one for this computer.")
            return 1
        for c in rows:
            print(("* " if c["default"] else "  ") + f"{c['name']}   [{c['kind']}" + (f", {c['provider']}" if c.get("provider") else "") + "]")
        print("\ntharavu use \"<name>\" chooses one.")
        return 0
    try:
        p = models.use(args.model)
    except KeyError:
        print(f"There is no model '{args.model}'. `tharavu use` lists them.")
        return 1
    except ValueError as e:
        print(str(e))
        return 1
    if args.harness:
        config.save_settings({"harness": args.harness})
    elif not config.settings().get("harness"):
        config.save_settings({"harness": "pi"})
    print(f"New chats run on {p['name']} with the {config.settings()['harness']} harness."
          + (" The running Studio switches with its next message." if running() else ""))
    return 0


def cmd_autostart(args) -> int:
    from da_server import autostart
    if args.action == "install":
        done, text = autostart.install()
        print(text)
        return 0 if done else 1
    if args.action == "remove":
        done, text = autostart.remove()
        print(text)
        return 0 if done else 1
    s = autostart.status()
    print(f"{s['kind']}: {'installed' if s['installed'] else 'not installed'}" + (f" ({s['detail']})" if s["detail"] else ""))
    print("stopped on purpose (tharavu start starts it again)" if s["stopped_on_purpose"] else "not stopped on purpose")
    return 0


PLUGIN_TEMPLATE = '''"""{id}: a Tharavu Labs plugin.

Nothing here runs until you enable it in the Studio (Settings → Extensions) or with `tharavu plugins enable {id}`.
The guide: docs/plugins.md. Check a connector with tharavu_labs.testing.check_connector.
"""
from tharavu_labs.sdk import Arg, ok


def register(api):
    @api.command("{id} hello", "Say hello from the {id} plugin.", [Arg("name", "who to greet", required=False, default="analyst")])
    def hello(name: str = "analyst") -> dict:
        return ok(f"hello, {{name}}")

    api.guide("{id}", "# {id}\\n\\n`da {id} hello` greets you. Replace this with what the analyst should know.",
              route=("Something only the {id} plugin can do", "`da {id} hello`", "guessing"))
'''


def cmd_plugins(args) -> int:
    from da_server import config, plugins
    action = args.action or "list"
    if action == "new":
        if not args.id or not args.id.replace("_", "").isalnum() or not args.id[0].isalpha():
            print("give an id: letters, digits and _ (for example: tharavu plugins new fees_tools)")
            return 1
        folder = config.PLUGINS / args.id.lower()
        if folder.exists():
            print(f"{folder} already exists")
            return 1
        folder.mkdir(parents=True)
        (folder / "plugin.py").write_text(PLUGIN_TEMPLATE.format(id=args.id.lower()), encoding="utf-8")
        (folder / "plugin.toml").write_text(f'name = "{args.id}"\nversion = "0.1.0"\ndescription = "What this plugin adds."\n', encoding="utf-8")
        print(f"Created {folder}\nEdit plugin.py, then: tharavu plugins enable {args.id.lower()}")
        return 0
    if action in ("enable", "disable"):
        if not args.id:
            print(f"which plugin? tharavu plugins {action} <id>")
            return 1
        try:
            if action == "enable":
                p = plugins.enable(args.id)
                print(f"{p['id']}: enabled" + ("" if p.get("loaded") else f", but it did not load: {p.get('error')}"))
            else:
                plugins.disable(args.id)
                print(f"{args.id}: disabled")
        except KeyError:
            print(f"there is no plugin '{args.id}' (tharavu plugins lists them)")
            return 1
        if running():
            print("The running Studio picks it up after: Settings → Extensions → Reload (or a restart).")
        return 0
    rows = plugins.all_()
    if not rows:
        print(f"No plugins. Put one in {config.PLUGINS}, or start one with: tharavu plugins new <id>")
        return 0
    for p in rows:
        state = "enabled" if p.get("enabled") else ("changed since you enabled it" if p.get("changed") else "off")
        print(f"{p['id']:24}{state:30}{p.get('description') or ''}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tharavu", description="Tharavu Labs: a local AI data analyst.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("start", help="start the Studio in the background and open it")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.set_defaults(fn=cmd_start)
    p = sub.add_parser("serve", help="run the Studio in this terminal (Ctrl+C stops it)")
    p.add_argument("--open", action="store_true", help="open the browser")
    p.set_defaults(fn=cmd_serve)
    sub.add_parser("stop", help="stop the Studio and keep it stopped").set_defaults(fn=cmd_stop)
    p = sub.add_parser("status", help="is it running, on which model, where its files are")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_status)
    sub.add_parser("open", help="open the Studio in the browser").set_defaults(fn=cmd_open)
    p = sub.add_parser("doctor", help="check what it needs on this computer and say what is missing")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("use", help="choose the model new chats run on (no argument: list them)")
    p.add_argument("model", nargs="?")
    p.add_argument("--harness", help="the agent harness (default: pi)")
    p.set_defaults(fn=cmd_use)
    p = sub.add_parser("autostart", help="start at sign-in: install | remove | status")
    p.add_argument("action", nargs="?", choices=["install", "remove", "status"], default="status")
    p.set_defaults(fn=cmd_autostart)
    p = sub.add_parser("plugins", help="list | enable <id> | disable <id> | new <id>")
    p.add_argument("action", nargs="?", choices=["list", "enable", "disable", "new"])
    p.add_argument("id", nargs="?")
    p.set_defaults(fn=cmd_plugins)
    sub.add_parser("where", help="the folders it uses").set_defaults(fn=cmd_where)
    sub.add_parser("version", help="the version").set_defaults(fn=cmd_version)
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        ap.print_help()
        return 0
    try:
        return int(args.fn(args) or 0)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
