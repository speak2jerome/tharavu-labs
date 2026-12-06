"""The UI API (127.0.0.1:8790): what the Studio in the browser talks to. Contract: docs/api.md.

This is the only place where connections are created, changed or deleted. Secrets go in and never come out. The
sandbox has no route to this port (tests/test_sandbox.py), and requests from other web origins are refused, so a
page open in the user's browser cannot drive it either.
"""
from __future__ import annotations

import asyncio
import mimetypes
import shutil
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import __version__, config, connectors, redact, workspaces
from .engine import EngineError, engine, jsonable
from .runtime import Busy, RuntimeNotReady, artifact_kind, runtime
from .sessions import store
from .vault import VaultError, vault

TEXT_EXT = {".py": "python", ".sql": "sql", ".md": "markdown", ".txt": "text", ".json": "json", ".jsonl": "json",
            ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".js": "javascript", ".ts": "typescript", ".html": "html",
            ".css": "css", ".sh": "bash", ".log": "text", ".ini": "ini", ".cfg": "ini", ".xml": "xml", ".dax": "text",
            ".tmdl": "text", ".r": "r", ".ipynb": "json", ".csv": "csv", ".tsv": "csv"}
TABLE_EXT = {".csv", ".tsv", ".parquet", ".pq", ".xlsx", ".xlsm", ".json", ".jsonl", ".ndjson", ".sqlite", ".db"}


class ConnectionBody(BaseModel):
    name: str
    type: str
    mode: str = "read"
    params: dict = {}
    secrets: dict = {}


class TitleBody(BaseModel):
    title: str | None = None
    memory: str | None = None                  # "none" | "facts" | "recent": what the chat starts with
    save_memory: bool | None = None            # whether the chat is itself remembered
    continue_from: str | None = None           # an earlier chat to start from
    # --- what the chat carries over, chosen when it starts (R-011.7)
    workspace: str | None = None               # an existing workspace's id; None = the main one
    new_workspace: str | None = None           # … or the name of a workspace to create for this chat
    workspace_description: str | None = None
    copy_data_from: str | None = None          # with new_workspace: start with a copy of that workspace's data/ files
    kb: list[str] | None = None                # knowledge-base collections; [] = none; None = those on by default
    semantic: dict | None = None               # {"spaces": [...], "domains": [...] | None}; None = all
    model: str | None = None                   # the model this chat runs on (a profile's id); None or "" = the default model
    harness: str | None = None                 # the agent harness it runs on (config.CHAT_HARNESSES); None or "" = the default


class MessageBody(BaseModel):
    text: str
    attachments: list[str] = []                # workspace paths under uploads/ sent along with this message


class WorkspaceBody(BaseModel):
    name: str | None = None
    description: str | None = None
    copy_data_from: str | None = None
    path: str | None = None                    # POST: open this folder of the user's as a workspace
    parent: str | None = None                  # POST with name: make the new workspace in this folder
    pinned: bool | None = None
    read_only: bool | None = None              # a folder of the user's: the analyst may only add files
    default: bool | None = None                # PUT true: new chats start in this workspace


class DecisionBody(BaseModel):
    decision: str


class ProviderBody(BaseModel):
    vendor: str | None = None                  # a vendor's id (openai, anthropic, google, deepseek, …, custom), or
    preset: str | None = None                  # … a preset's (azure, bedrock, vertex, ollama, lmstudio) with its
    values: dict = {}                          # fields (resource, region, project, location)
    name: str | None = None
    api_key: str | None = None                 # accepted, handed to LLMDyno's encrypted store, never returned
    base_url: str | None = None
    api_style: str | None = None
    budget_usd: float | None = None
    headers: dict | None = None                # extra request headers that are not secrets (a workspace id, an API version); {} removes them


class ModelBody(BaseModel):
    kind: str | None = None                    # "cloud" | "local"
    name: str | None = None
    notes: str | None = None
    params: dict = {}                          # context window, output limit, reasoning, sampling; for a local model also the GPU settings
    # --- cloud
    provider: str | None = None                # an existing provider's id
    model: str | None = None                   # the provider's name for the model
    pricing: dict | None = None                # {"input", "output", "cached"} per 1M tokens; None = look it up
    # --- local
    model_id: str | None = None                # a model file that is on this computer
    repo: str | None = None                    # … or a Hugging Face repository and
    quant: str | None = None                   # the quantisation to use
    path: str | None = None                    # … or a .gguf file anywhere on this computer
    exact: bool = False                        # check: ask llama.cpp itself (slower, exact) instead of estimating


class DownloadBody(BaseModel):
    repo: str
    quant: str
    params: dict = {}


def _allowed_hosts() -> set[str]:
    return {f"127.0.0.1:{config.UI_PORT}", f"localhost:{config.UI_PORT}", "127.0.0.1:5173", "localhost:5173", "testserver"}


def _request_allowed(headers) -> tuple[bool, str]:
    """Is this request one the Studio answers? On this computer: yes. Under this machine's tailnet name, when the
    user has switched remote access on: only when Tailscale vouches that it is the owner asking (remote.py). Under
    this machine's own network address or name, when the user has switched LAN access on: yes, from that origin
    only (lan.py)."""
    from . import remote
    host = (headers.get("host") or "").lower()
    origin = headers.get("origin")
    origin_host = origin.split("://", 1)[-1].lower() if origin else None
    local = _allowed_hosts()
    if host in local:
        if origin_host and origin_host not in local:
            return False, "cross-origin requests are not allowed"
        return True, ""
    far = remote.hosts()
    if host in far:
        if origin_host and origin_host not in far:
            return False, "cross-origin requests are not allowed"
        return remote.check(headers)
    from . import lan
    near = lan.hosts()                                        # empty unless LAN access is on (lan.py)
    if host in near:
        if origin_host and origin_host != host:
            return False, "cross-origin requests are not allowed"
        return True, ""
    return False, "this API only answers on localhost"


def _public_connection(rec: dict) -> dict:
    cls = connectors.TYPES.get(rec["type"])
    return {**rec, "label": cls.label if cls else rec["type"], "category": cls.category if cls else "Database"}


def _file_entry(p: Path) -> dict:
    st = p.stat()
    return {"name": p.name, "path": config.rel(p), "dir": p.is_dir(), "bytes": 0 if p.is_dir() else st.st_size,
            "modified": st.st_mtime, "kind": "dir" if p.is_dir() else artifact_kind(p)}


def _preview_table(path: Path, limit: int, sheet: str | None) -> dict:
    import duckdb
    from .connectors.files import ALL_TABULAR, FileObject, excel_sheets
    ext = path.suffix.lower()
    con = duckdb.connect(":memory:")
    try:
        sheets = None
        if ext in (".xlsx", ".xlsm"):
            con.execute("LOAD excel")
            found = excel_sheets(path)
            sheets = [s for s, _ in found]
            if not found:
                return {"kind": "table", "columns": [], "rows": [], "total_rows": 0, "sheets": []}
            name, rng = next(((s, r) for s, r in found if s == sheet), found[0])
            src = FileObject("x", path, "excel", name, rng).scan_sql()
        elif ext in (".sqlite", ".db"):
            con.execute("LOAD sqlite")
            p = path.as_posix().replace("'", "''")
            tables = [r[0] for r in con.execute(f"SELECT name FROM sqlite_scan('{p}', 'sqlite_master') WHERE type = 'table' "
                                                f"AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '\\_%' ESCAPE '\\'").fetchall()]
            sheets = tables
            if not tables:
                return {"kind": "table", "columns": [], "rows": [], "total_rows": 0, "sheets": []}
            t = sheet if sheet in tables else tables[0]
            src = f"sqlite_scan('{p}', '{t}')"
        else:
            src = FileObject("x", path, ALL_TABULAR.get(ext, "csv")).scan_sql()
        rel = con.sql(f"SELECT * FROM {src} LIMIT {int(limit)}")
        cols = rel.columns
        rows = [[jsonable(v) for v in r] for r in rel.fetchall()]
        total = con.sql(f"SELECT count(*) FROM {src}").fetchall()[0][0]       # DuckDB 2 relations have no fetchone()
        out = {"kind": "table", "columns": cols, "rows": rows, "total_rows": int(total)}
        if sheets is not None:
            out["sheets"] = sheets
        return out
    finally:
        con.close()


def create_app() -> FastAPI:
    app = FastAPI(title="Tharavu Labs", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        """Refuse requests that a web page elsewhere could make the browser send (DNS rebinding, cross-site forms)."""
        if request.url.path.startswith("/api"):
            ok_, why = _request_allowed(request.headers)
            if not ok_:
                return JSONResponse({"detail": why}, status_code=403)
            # Which workspace the Studio is looking at: a header on its calls, a parameter on plain links (images).
            # Calls about one chat (/api/sessions/<id>/…) need neither: a chat knows its workspace.
            wid = request.headers.get("x-workspace") or request.query_params.get("ws")
            if wid:
                if not workspaces.exists(wid):
                    return JSONResponse({"detail": "no such workspace"}, status_code=404)
                token = workspaces.bind(wid)
                try:
                    return await call_next(request)
                finally:
                    workspaces.unbind(token)
        return await call_next(request)

    # ------------------------------------------------------------------ status and runtime
    @app.get("/api/status")
    def status() -> dict:
        s = runtime().status()
        try:
            from .powerbi import service_status
            s["services"].append(service_status())
        except Exception:
            s["services"].append({"id": "powerbi", "label": "Power BI Desktop", "state": "idle", "detail": "not checked"})
        s["version"] = __version__
        return s

    @app.post("/api/runtime/start")
    def runtime_start() -> dict:
        runtime().start_async()
        return {"ok": True}

    @app.post("/api/runtime/stop")
    def runtime_stop() -> dict:
        runtime().stop()
        return {"ok": True}

    # ------------------------------------------------------------------ sessions
    def _session(sid: str) -> dict:
        try:
            return store().get(sid)
        except KeyError:
            raise HTTPException(404, "no such session") from None

    @app.get("/api/sessions")
    def sessions() -> list[dict]:
        return store().list()

    @app.post("/api/sessions")
    def session_create(body: TitleBody | None = None) -> dict:
        from . import memory
        b = body or TitleBody()
        if b.memory is not None and b.memory not in memory.MODES:
            raise HTTPException(400, f"memory must be one of: {', '.join(memory.MODES)}")
        if b.continue_from:
            _session(b.continue_from)
        wid = b.workspace or workspaces.default_id()
        try:
            if b.new_workspace:
                wid = workspaces.create(b.new_workspace, b.workspace_description or "", b.copy_data_from)["id"]
            elif not workspaces.exists(wid):
                raise HTTPException(404, "no such workspace")
        except workspaces.WorkspaceError as e:
            raise HTTPException(400, str(e)) from None
        except KeyError:
            raise HTTPException(404, "no such workspace to copy from") from None
        return store().create(b.title, memory=b.memory, save_memory=b.save_memory is not False, continue_from=b.continue_from,
                              workspace=wid, kb=_clean_kb(b.kb), semantic=_clean_semantic(b.semantic), model=_clean_model(b.model),
                              harness=_clean_harness(b.harness))

    @app.get("/api/sessions/{sid}")
    def session_get(sid: str) -> dict:
        from . import plans
        return {"session": _session(sid), "events": store().events(sid), "plan": plans.load(sid)}

    @app.patch("/api/sessions/{sid}")
    def session_update(sid: str, body: TitleBody) -> dict:
        """Rename a chat, or change what it remembers (takes effect from its next message)."""
        from . import memory
        _session(sid)
        meta = None
        if body.title is not None:
            meta = store().update(sid, title=body.title.strip() or "Untitled", auto_title=False)
        if body.memory is not None or body.save_memory is not None or body.continue_from is not None:
            try:
                meta = memory.set_mode(sid, body.memory, body.save_memory, body.continue_from)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
        patch = {}
        if body.workspace is not None:                        # move the chat (its files stay where they were made)
            if not workspaces.exists(body.workspace):
                raise HTTPException(404, "no such workspace")
            if runtime().turn is not None and runtime().turn.sid == sid:
                raise HTTPException(409, "wait for the running turn to end before moving this conversation")
            patch["workspace"] = body.workspace
        fields = body.model_fields_set
        if "kb" in fields:
            patch["kb"] = _clean_kb(body.kb)
        if "semantic" in fields:
            patch["semantic"] = _clean_semantic(body.semantic)
        if "model" in fields:                                 # takes effect with the chat's next message
            patch["model"] = _clean_model(body.model)
        if "harness" in fields:                               # likewise; the new harness is handed the conversation so far
            patch["harness"] = _clean_harness(body.harness)
        if patch:
            meta = store().update(sid, **patch)
        return meta or _session(sid)

    def _clean_kb(kb) -> list[str] | None:
        if kb is None:
            return None
        from . import library
        known = {c["id"] for c in library.collections()}
        return [c for c in dict.fromkeys(str(x) for x in kb) if c in known]

    def _clean_model(ref) -> str | None:
        if not ref:
            return None
        from . import models
        p = models.profile(ref)
        if p is None:
            raise HTTPException(400, "no such model: choose one from the list")
        return p["id"]

    def _clean_harness(hid) -> str | None:
        if not hid:
            return None
        if hid not in config.CHAT_HARNESSES:
            raise HTTPException(400, f"no such harness: choose one of {', '.join(config.CHAT_HARNESSES)}")
        return hid

    def _clean_semantic(sem) -> dict | None:
        if sem is None:
            return None
        from . import semantic
        spaces = [s for s in (sem.get("spaces") or []) if s in semantic.SPACES]
        domains = sem.get("domains")
        return {"spaces": spaces, "domains": None if domains is None else [str(d) for d in domains]}

    # ------------------------------------------------------------------ workspaces
    def _workspace_public(w: dict) -> dict:
        chats = [s for s in store().list() if (s.get("workspace") or workspaces.MAIN) == w["id"]]
        return {**{k: w.get(k) for k in ("id", "name", "description", "created_at", "main", "exists", "layout", "pinned",
                                         "read_only", "default")},
                "path": str(w["path"]), "chats": len(chats),
                "last_used": max([s["updated_at"] for s in chats] + [w.get("last_used") or 0]) or None,
                "mounted": runtime().mounted is not None and Path(runtime().mounted) == Path(w["path"])}

    @app.get("/api/workspaces")
    def workspaces_list(usage: bool = False) -> list[dict]:
        out = [_workspace_public(w) for w in workspaces.all_()]
        if usage:
            for w in out:
                w["usage"] = workspaces.usage(w["id"])
        return out

    @app.post("/api/workspaces")
    def workspace_create(body: WorkspaceBody) -> dict:
        """`path`: open a folder of the user's as a workspace (its files stay where they are). Otherwise `name`: make a
        new, empty workspace, in Tharavu's workspaces folder or in `parent`."""
        try:
            if body.path:
                return _workspace_public(workspaces.add_folder(body.path, body.name, bool(body.read_only)))
            return _workspace_public(workspaces.create(body.name or "", body.description or "", body.copy_data_from, body.parent))
        except workspaces.WorkspaceError as e:
            raise HTTPException(400, str(e)) from None
        except KeyError:
            raise HTTPException(404, "no such workspace to copy from") from None

    @app.put("/api/workspaces/{wid}")
    def workspace_update(wid: str, body: WorkspaceBody) -> dict:
        try:
            w = workspaces.update(wid, body.name, body.description, body.pinned, body.read_only)
            if body.default:
                w = workspaces.set_default(wid)
            return _workspace_public(w)
        except KeyError:
            raise HTTPException(404, "no such workspace") from None
        except workspaces.WorkspaceError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/fs/dirs")
    def fs_dirs(path: str | None = None) -> dict:
        """The folders in a folder, for picking a workspace: names only, never a file's contents."""
        try:
            return workspaces.list_dirs(path)
        except workspaces.WorkspaceError as e:
            raise HTTPException(400, str(e)) from None

    @app.delete("/api/workspaces/{wid}")
    def workspace_delete(wid: str, chats: str = "keep") -> dict:
        """Take a workspace off the list. One Tharavu made is deleted with its files; a folder of the user's is only
        forgotten, its files stay. `chats=delete` removes its conversations too; `keep` leaves them readable until
        they are moved to another workspace."""
        from . import memory
        if not workspaces.exists(wid):
            raise HTTPException(404, "no such workspace")
        rt = runtime()
        mine = [s["id"] for s in store().list() if (s.get("workspace") or workspaces.MAIN) == wid]
        if rt.turn is not None and rt.turn.sid in mine:
            raise HTTPException(409, "a turn is running in this workspace: stop it first")
        try:
            if rt.mounted is not None and Path(rt.mounted).resolve() == workspaces.path(wid).resolve() and rt.image:
                rt._mount(config.DEFAULT_WORKSPACE)           # the sandbox lets go of the folder first
            gone = workspaces.delete(wid)
        except workspaces.WorkspaceError as e:
            raise HTTPException(400, str(e)) from None
        for sid in mine:
            rt.cancel_queued(sid=sid)
            if chats == "delete":
                store().delete(sid)
                memory.forget_chat(sid)
        return {"ok": True, "chats": len(mine), "chats_deleted": chats == "delete", "files_deleted": gone["files_deleted"]}

    @app.delete("/api/sessions/{sid}")
    def session_delete(sid: str) -> dict:
        from . import memory
        _session(sid)
        if runtime().turn is not None and runtime().turn.sid == sid:
            raise HTTPException(409, "stop the running turn before deleting this conversation")
        runtime().cancel_queued(sid=sid)
        store().delete(sid)
        memory.forget_chat(sid)                               # a deleted chat is not remembered either
        return {"ok": True}

    # ------------------------------------------------------------------ memory
    @app.get("/api/memory")
    def memory_get() -> dict:
        from . import memory
        return {"facts": memory.facts(), "chats": memory.summaries(100), "default": config.settings().get("memory_default")}

    @app.post("/api/memory/facts")
    def memory_fact_add(body: dict) -> dict:
        from . import memory
        try:
            return {"ok": True, **memory.add_fact(str(body.get("text") or ""), kind=str(body.get("kind") or "context"),
                                                  by="user", pinned=bool(body.get("pinned")))}
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/api/memory/facts/{fact_id}")
    def memory_fact_update(fact_id: int, body: dict) -> dict:
        from . import memory
        if not memory.update_fact(fact_id, body.get("text"), body.get("kind"), body.get("pinned")):
            raise HTTPException(404, "no such fact")
        return {"ok": True}

    @app.delete("/api/memory/facts/{fact_id}")
    def memory_fact_delete(fact_id: int) -> dict:
        from . import memory
        if not memory.delete_fact(fact_id):
            raise HTTPException(404, "no such fact")
        return {"ok": True}

    @app.delete("/api/memory/chats/{sid}")
    def memory_chat_forget(sid: str) -> dict:
        from . import memory
        memory.forget_chat(sid)
        return {"ok": True}

    @app.delete("/api/memory")
    def memory_forget_all() -> dict:
        from . import memory
        memory.forget_everything()
        return {"ok": True}

    @app.post("/api/sessions/{sid}/messages")
    def session_message(sid: str, body: MessageBody) -> dict:
        _session(sid)
        text = body.text.strip()
        if not text and not body.attachments:
            raise HTTPException(400, "the message is empty")
        if not text:
            text = "I attached " + ("this file." if len(body.attachments) == 1 else "these files.") + " Have a look and tell me what is in " + ("it." if len(body.attachments) == 1 else "them.")
        try:                                  # starts now, or waits its turn behind the running one (D-035)
            return {"ok": True, **runtime().submit(sid, text, body.attachments or None)}
        except Busy as e:
            raise HTTPException(409, str(e)) from None
        except RuntimeNotReady as e:
            raise HTTPException(503, str(e)) from None

    @app.delete("/api/queue/{qid}")
    def queue_cancel(qid: str) -> dict:
        """Take a waiting message out of the queue."""
        if not runtime().cancel_queued(qid=qid):
            raise HTTPException(404, "that message is no longer waiting")
        return {"ok": True}

    @app.post("/api/sessions/{sid}/stop")
    def session_stop(sid: str) -> dict:
        _session(sid)
        return {"ok": runtime().stop_turn(sid)}

    @app.websocket("/api/sessions/{sid}/stream")
    async def session_stream(ws: WebSocket, sid: str, after: int = 0):
        if not _request_allowed(ws.headers)[0]:
            await ws.close(code=4403)
            return
        try:
            store().get(sid)
        except KeyError:
            await ws.close(code=4404)
            return
        await ws.accept()
        queue = store().subscribe(sid)                      # subscribe first, then replay: nothing can fall between
        try:
            last = after
            for ev in store().events(sid, after):
                await ws.send_json(ev)
                last = ev["seq"]
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=20)
                except asyncio.TimeoutError:
                    await ws.send_json({"type": "ping", "t": time.time()})
                    continue
                if ev["seq"] > last:
                    await ws.send_json(ev)
                    last = ev["seq"]
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            store().unsubscribe(sid, queue)

    # ------------------------------------------------------------------ connections
    @app.get("/api/connection-types")
    def connection_types() -> list[dict]:
        from . import plugins
        plugins.load()                                        # source types that plugins add
        return connectors.describe_types()

    # ------------------------------------------------------------------ extensions (plugins)
    @app.get("/api/plugins")
    def plugins_list() -> dict:
        from . import plugins
        return {"plugins": plugins.all_(), "folder": str(config.PLUGINS)}

    @app.post("/api/plugins/{pid}/{action}")
    def plugin_action(pid: str, action: str) -> dict:
        """enable | disable: the user's decision. Enabling runs the plugin's code in this application."""
        from . import plugins
        try:
            if action == "enable":
                p = plugins.enable(pid)
                redact.invalidate()
                return {"ok": p["loaded"], "plugin": p}
            if action == "disable":
                plugins.disable(pid)
                return {"ok": True}
        except KeyError:
            raise HTTPException(404, "no such plugin") from None
        raise HTTPException(404, "unknown action")

    @app.post("/api/plugins/reload")
    def plugins_reload() -> dict:
        from . import plugins
        plugins.load(force=True)
        return {"ok": True, "plugins": plugins.all_()}

    @app.get("/api/connections")
    def connections_list() -> list[dict]:
        return [_public_connection(c) for c in vault().list()]

    def _save_connection(body: ConnectionBody, create: bool) -> dict:
        name = body.name.strip().lower()
        try:
            existing = set(vault().get(name)["secrets_set"]) if not create else set()
            params, secrets = connectors.validate(body.type, body.params, body.secrets, existing)
            rec = vault().put(name, body.type, params, secrets, body.mode, create=create)
        except KeyError:
            raise HTTPException(404, "no such connection") from None
        except (VaultError, ValueError) as e:
            raise HTTPException(400, str(e)) from None
        redact.invalidate()
        _relearn(name)                                        # what was known may be about another server now
        return _public_connection(rec)

    def _relearn(name: str | None = None, forget_only: bool = False) -> None:
        """Keep the knowledge of the sources in step with the connections, off the request's thread."""
        import threading

        from . import knowledge

        def work():
            try:
                if name:
                    knowledge.forget(name)
                if not forget_only:
                    knowledge.learn(name) if name else knowledge.refresh_all()
            except Exception as e:
                print(f"[knowledge] refresh failed: {type(e).__name__}: {e}", flush=True)
        threading.Thread(target=work, daemon=True, name="knowledge-refresh").start()

    @app.post("/api/connections")
    def connection_create(body: ConnectionBody) -> dict:
        return _save_connection(body, create=True)

    @app.put("/api/connections/{name}")
    def connection_update(name: str, body: ConnectionBody) -> dict:
        body.name = name
        return _save_connection(body, create=False)

    @app.delete("/api/connections/{name}")
    def connection_delete(name: str) -> dict:
        try:
            vault().delete(name)
        except KeyError:
            raise HTTPException(404, "no such connection") from None
        redact.invalidate()
        _relearn(name, forget_only=True)
        return {"ok": True}

    @app.post("/api/connections/{name}/test")
    def connection_test(name: str) -> dict:
        if not vault().exists(name):
            raise HTTPException(404, "no such connection")
        r = connectors.test_connection(name)
        return {k: r[k] for k in ("ok", "latency_ms", "detail", "error")}

    @app.get("/api/connections/{name}/schema")
    def connection_schema(name: str, object: str | None = None) -> dict:
        if not vault().exists(name):
            raise HTTPException(404, "no such connection")
        try:
            with connectors.open_connector(name) as c:
                if object:
                    schema, _, obj = object.rpartition(".")
                    return {"ok": True, "columns": c.columns(schema or None, obj)}
                return {"ok": True, "objects": [{k: o.get(k) for k in ("schema", "name", "kind", "rows")} for o in c.objects()]}
        except Exception as e:  # the driver's own error, scrubbed, is the useful answer here
            return {"ok": False, "error": redact.scrub_text(connectors.clean_error(e))}

    # ------------------------------------------------------------------ what is known about the sources
    @app.get("/api/knowledge")
    def knowledge_get() -> dict:
        """Tables, columns and notes known per source, with how old each listing and profile is."""
        from . import knowledge
        objs = knowledge.objects()
        for o in objs:
            p = knowledge.profiled(o["ref"] if o["conn"] != "files" else f"files.{o['name']}")
            o["profiled_at"] = p["profiled_at"] if p else None
            if o["conn"] == "files":
                o["rows"] = p["rows"] if p else None
        sources = [{"conn": c, "listed_at": (time.time() - knowledge.listing_age(c)) if knowledge.listing_age(c) is not None else None}
                   for c in sorted({o["conn"] for o in objs} | {c["name"] for c in vault().list()})]
        return {"sources": sources, "objects": objs, "notes": knowledge.notes(), "map": knowledge.data_map() or ""}

    @app.post("/api/knowledge/refresh")
    def knowledge_refresh(body: dict | None = None) -> dict:
        from . import knowledge
        conn = (body or {}).get("conn")
        if conn and conn != "files" and not vault().exists(conn):
            raise HTTPException(404, "no such connection")
        if conn == "files":
            knowledge.learn_files()
            return {"ok": True, "results": [{"conn": "files", "ok": True}]}
        return {"ok": True, "results": [knowledge.learn(conn)] if conn else knowledge.refresh_all(force=True)}

    @app.get("/api/knowledge/profile")
    def knowledge_profile(ref: str, refresh: bool = False) -> dict:
        from . import knowledge
        try:
            return knowledge.profile(ref, refresh=refresh)
        except Exception as e:
            raise HTTPException(400, redact.scrub_text(connectors.clean_error(e))) from None

    @app.post("/api/knowledge/notes")
    def knowledge_note_add(body: dict) -> dict:
        from . import knowledge
        ref, text = str(body.get("ref") or "").strip(), str(body.get("text") or "").strip()
        if not ref or not text:
            raise HTTPException(400, "a note needs a table and a text")
        return {"ok": True, "id": knowledge.add_note(ref, text, by="user", col=body.get("column") or None)}

    @app.delete("/api/knowledge/notes/{note_id}")
    def knowledge_note_delete(note_id: int) -> dict:
        from . import knowledge
        if not knowledge.delete_note(note_id):
            raise HTTPException(404, "no such note")
        return {"ok": True}

    # ------------------------------------------------------------------ catalog
    @app.get("/api/catalog")
    def catalog() -> list[dict]:
        return [{k: c[k] for k in ("name", "source", "kind", "query", "rows", "columns", "bytes", "created_at",
                                   "expires_at", "stale")} for c in engine().catalog()]

    @app.get("/api/catalog/{name}/preview")
    def catalog_preview(name: str, limit: int = Query(100, ge=1, le=1000)) -> dict:
        rec = engine().catalog_entry(name)
        if rec is None:
            raise HTTPException(404, "no such cached table")
        try:
            table, _ = engine().run(f'SELECT * FROM cache."{name}" LIMIT {int(limit)}')
        except EngineError as e:
            raise HTTPException(400, str(e)) from None
        cols = table.column_names
        rows = [[jsonable(v) for v in r] for r in zip(*[c.to_pylist() for c in table.columns])] if cols else []
        return {"columns": cols, "rows": rows, "total_rows": rec["rows"]}

    @app.delete("/api/catalog/{name}")
    def catalog_delete(name: str) -> dict:
        if not engine().drop(name):
            raise HTTPException(404, "no such cached table")
        return {"ok": True}

    # ------------------------------------------------------------------ workspace files
    def _path(rel: str, must_exist: bool = True) -> Path:
        try:
            return config.in_workspace(rel or "", must_exist=must_exist)
        except PermissionError as e:
            raise HTTPException(400, str(e)) from None
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from None

    @app.get("/api/files")
    def files_list(path: str = "") -> dict:
        p = _path(path)
        if not p.is_dir():
            raise HTTPException(400, "not a folder")
        entries = [_file_entry(c) for c in p.iterdir() if not c.name.startswith(".")]
        entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
        return {"path": config.rel(p) if p != config.WORKSPACE else "", "entries": entries}

    @app.get("/api/files/raw")
    def files_raw(path: str, download: int = 0):
        p = _path(path)
        if not p.is_file():
            raise HTTPException(400, "not a file")
        media = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if download:
            return FileResponse(p, media_type=media, filename=p.name)
        return FileResponse(p, media_type=media, headers={"Content-Disposition": f'inline; filename="{p.name}"',
                                                          "Cache-Control": "no-cache"})

    @app.get("/api/files/preview")
    def files_preview(path: str, limit: int = Query(200, ge=1, le=2000), sheet: str | None = None) -> dict:
        p = _path(path)
        if not p.is_file():
            raise HTTPException(400, "not a file")
        ext = p.suffix.lower()
        if ext in TABLE_EXT:
            try:
                return _preview_table(p, limit, sheet)
            except Exception as e:
                if ext not in TEXT_EXT:
                    return {"kind": "binary", "bytes": p.stat().st_size, "error": str(e).splitlines()[0][:300]}
        if ext in TEXT_EXT or p.stat().st_size < 200_000:
            raw = p.read_bytes()[:400_000]
            if b"\x00" not in raw[:4000]:
                return {"kind": "text", "text": raw.decode("utf-8", "replace"), "language": TEXT_EXT.get(ext, "text"),
                        "truncated": p.stat().st_size > 400_000}
        return {"kind": "binary", "bytes": p.stat().st_size}

    @app.post("/api/files/upload")
    async def files_upload(file: list[UploadFile] = File(...), dir: str = Form("data")) -> dict:
        # "data" is the data folder of the workspace: data/ in one Tharavu made, the folder itself in one of the user's
        target = workspaces.ensure("data") if dir in ("data", "data/") else _path(dir, must_exist=False)
        target.mkdir(parents=True, exist_ok=True)
        saved = []
        for f in file:
            name = Path(f.filename or "upload").name
            if not name or name.startswith("."):
                continue
            dest = _path(f"{config.rel(target)}/{name}" if target != config.WORKSPACE else name, must_exist=False)
            with open(dest, "wb") as out:
                shutil.copyfileobj(f.file, out)
            saved.append(config.rel(dest))
        return {"ok": True, "saved": saved}

    @app.delete("/api/files")
    def files_delete(path: str) -> dict:
        p = _path(path)
        if p == config.WORKSPACE or p.parent == config.WORKSPACE and p.name in (*config.WORKSPACE_DIRS, workspaces.HIDDEN):
            raise HTTPException(400, "this folder is part of the workspace layout")
        shutil.rmtree(p) if p.is_dir() else p.unlink()
        return {"ok": True}

    # ------------------------------------------------------------------ attachments (uploads/ of a workspace)
    @app.get("/api/uploads")
    def uploads_list() -> list[dict]:
        from . import uploads
        return [uploads.public(r) | {"at": r.get("at")} for r in uploads.records(workspaces.current_id())]

    @app.post("/api/uploads")
    def uploads_add(file: list[UploadFile] = File(...), session: str | None = Form(None)) -> dict:
        """Attach files: saved into uploads/ of the chat's workspace (or the one the Studio is looking at) and
        examined; a long document is indexed before this returns. Sync on purpose: indexing is CPU work."""
        from . import uploads
        wid = (_session(session).get("workspace") or workspaces.MAIN) if session else workspaces.current_id()
        if not workspaces.exists(wid):
            raise HTTPException(404, "this chat's workspace was deleted")
        saved, errors = [], []
        for f in file:
            try:
                saved.append(uploads.public(uploads.attach(wid, f.filename or "file", f.file)))
            except uploads.UploadError as e:
                errors.append({"name": f.filename, "error": str(e)})
            except Exception as e:
                errors.append({"name": f.filename, "error": redact.scrub_text(f"{type(e).__name__}: {e}")[:300]})
        return {"ok": bool(saved) or not errors, "attached": saved, "errors": errors, "workspace": wid}

    @app.delete("/api/uploads")
    def uploads_delete(path: str, session: str | None = None) -> dict:
        from . import uploads
        wid = (_session(session).get("workspace") or workspaces.MAIN) if session else workspaces.current_id()
        try:
            if not uploads.remove(wid, path):
                raise HTTPException(404, "no such attachment")
        except (uploads.UploadError, PermissionError) as e:
            raise HTTPException(400, str(e)) from None
        return {"ok": True}

    # ------------------------------------------------------------------ the knowledge base
    def _kb(cid: str) -> dict:
        from . import library
        try:
            c = library.collection(cid)
        except KeyError:
            raise HTTPException(404, "no such collection") from None
        if c["kind"] != "kb":
            raise HTTPException(404, "no such collection")
        return c

    @app.get("/api/kb")
    def kb_list() -> dict:
        from . import library, vectors
        return {"collections": library.collections("kb"), "engine": vectors.describe()}

    @app.post("/api/kb")
    def kb_create(body: dict) -> dict:
        from . import library
        try:
            return library.create_collection(str(body.get("name") or ""), str(body.get("description") or ""),
                                             body.get("default_on") is not False)
        except library.LibraryError as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/api/kb/{cid}")
    def kb_update(cid: str, body: dict) -> dict:
        from . import library
        _kb(cid)
        try:
            return library.update_collection(cid, body.get("name"), body.get("description"), body.get("default_on"), body.get("settings"))
        except (library.LibraryError, ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/kb-options")
    def kb_options() -> dict:
        """The ways of cutting and of searching a collection can have, and the part size the embedder in use reads well."""
        from . import ingest, library, vectors
        return {"strategies": ingest.STRATEGIES, "modes": list(library.MODES), "defaults": library.DEFAULT_SETTINGS,
                "size_for_embedder": ingest.size_for(vectors.embedder().name), "embedder": vectors.embedder().name}

    @app.post("/api/kb/{cid}/preview")
    def kb_preview(cid: str, file: UploadFile | None = File(None), document: str | None = Form(None), chunking: str | None = Form(None)) -> dict:
        """How a file (sent, or a document already in a collection) would be cut with these settings; nothing kept."""
        import json as _json
        import tempfile

        from . import library
        _kb(cid)
        how = _json.loads(chunking) if chunking else None
        try:
            if document:
                src = library.file_of(library.document(document))
                if src is None:
                    raise HTTPException(404, "the document's file is gone")
                return library.preview(src, cid, how)
            if file is None:
                raise HTTPException(400, "send a file, or name a document")
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(file.filename or "f").suffix, dir=str(config.STATE / "runtime")) as tmp:
                shutil.copyfileobj(file.file, tmp)
            try:
                return library.preview(Path(tmp.name), cid, how)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        except KeyError:
            raise HTTPException(404, "no such document") from None
        except (library.LibraryError, ValueError) as e:
            raise HTTPException(400, str(e)) from None

    @app.delete("/api/kb/{cid}")
    def kb_delete(cid: str) -> dict:
        from . import library
        _kb(cid)
        library.delete_collection(cid)
        return {"ok": True}

    @app.get("/api/kb/{cid}/documents")
    def kb_documents(cid: str) -> list[dict]:
        from . import library
        _kb(cid)
        return library.documents(cid)

    @app.post("/api/kb/{cid}/documents")
    def kb_add(cid: str, file: list[UploadFile] = File(...), chunking: str | None = Form(None)) -> dict:
        """Add documents to a collection: each is read, cut into parts and indexed before this returns. `chunking`
        (JSON): these documents' own way of being cut; none: the collection's."""
        import json as _json
        import tempfile

        from . import library
        _kb(cid)
        how = _json.loads(chunking) if chunking else None
        added, errors = [], []
        for f in file:
            name = Path(f.filename or "document").name
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(name).suffix, dir=str(config.STATE / "runtime")) as tmp:
                shutil.copyfileobj(f.file, tmp)
            try:
                doc = library.add(cid, Path(tmp.name), name=name, by="user", chunking=how)
                (added if doc["status"] == "ready" else errors).append(doc if doc["status"] == "ready" else
                                                                       {"name": name, "error": doc["error"], "id": doc["id"]})
            except Exception as e:
                errors.append({"name": name, "error": redact.scrub_text(f"{type(e).__name__}: {e}")[:300]})
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return {"ok": bool(added) or not errors, "added": added, "errors": errors}

    @app.post("/api/kb/{cid}/notes")
    def kb_add_note(cid: str, body: dict) -> dict:
        from . import library
        _kb(cid)
        try:
            return library.add_text(cid, str(body.get("name") or "Note"), str(body.get("text") or ""))
        except library.LibraryError as e:
            raise HTTPException(400, str(e)) from None

    @app.delete("/api/kb/documents/{doc_id}")
    def kb_document_delete(doc_id: str) -> dict:
        from . import library
        try:
            _kb(library.document(doc_id)["collection"])
        except KeyError:
            raise HTTPException(404, "no such document") from None
        library.remove(doc_id)
        return {"ok": True}

    @app.get("/api/kb/documents/{doc_id}/text")
    def kb_document_read(doc_id: str, part: int = 0, around: int = 2) -> dict:
        """A stretch of a document's text as it was indexed (the Studio's preview)."""
        from . import library
        try:
            _kb(library.document(doc_id)["collection"])
        except KeyError:
            raise HTTPException(404, "no such document") from None
        r = library.read(doc_id, part=part, around=around, limit_chars=20000)
        return {"text": r["text"], "parts": r["parts"], "of": r["of"], "document": r["document"]}

    @app.get("/api/kb/search")
    def kb_search(q: str, collections: str | None = None, k: int | None = Query(None, ge=1, le=30)) -> dict:
        """Try a search from the Studio, over the named collections (comma-separated ids) or all of them."""
        from . import library
        known = [c["id"] for c in library.collections("kb")]
        cids = [c for c in (collections.split(",") if collections else known) if c in known]
        return library.search(q, cids, k=k)

    @app.post("/api/kb/{cid}/reindex")
    def kb_reindex(cid: str) -> dict:
        from . import library
        _kb(cid)
        return {"ok": True, **library.reindex(cid)}

    # ------------------------------------------------------------------ the semantic layer
    def _sem_error(e) -> HTTPException:
        return HTTPException(400, str(e) + (f" ({e.hint})" if getattr(e, "hint", None) else ""))

    @app.get("/api/semantic")
    def semantic_list() -> dict:
        from . import semantic
        items = [semantic.public(d) for d in semantic.heads() if d["status"] != "deleted"]
        user_names = {d["name"] for d in items if d["space"] == "user" and d["status"] == "active"}
        for d in items:
            d["shadowed"] = d["space"] == "model" and d["name"] in user_names
        return {"definitions": items, "domains": semantic.domains(), "kinds": list(semantic.KINDS), "spaces": list(semantic.SPACES),
                "fields": {k: sorted(v) for k, v in semantic.FIELDS.items()}, "formats": list(semantic.FORMATS)}

    @app.get("/api/semantic/export")
    def semantic_export(space: str | None = None) -> dict:
        from . import semantic
        return semantic.export((space,) if space in semantic.SPACES else semantic.SPACES)

    @app.post("/api/semantic/import")
    def semantic_import(body: dict) -> dict:
        from . import semantic
        space = body.get("space") if body.get("space") in semantic.SPACES else "user"
        try:
            return {"ok": True, **semantic.import_(body.get("data") or body, space, "user")}
        except semantic.SemanticError as e:
            raise _sem_error(e) from None

    @app.post("/api/semantic/query")
    def semantic_query(body: dict) -> dict:
        """Try a metric from the Studio: the rows and the query that produced them."""
        from . import semantic
        sc = semantic.Scope(body.get("spaces") or semantic.SPACES, body.get("domains"))
        try:
            table, plan = semantic.run_query(sc, list(body.get("metrics") or []), list(body.get("by") or []), body.get("where") or None,
                                             body.get("grain") or None, body.get("from") or None, body.get("to") or None,
                                             body.get("order") or None, int(body.get("limit") or 200))
        except (semantic.SemanticError, EngineError) as e:
            raise _sem_error(e) from None
        except Exception as e:
            raise HTTPException(400, redact.scrub_text(connectors.clean_error(e))) from None
        cols = table.column_names
        rows = [[jsonable(v) for v in r] for r in zip(*[c.to_pylist() for c in table.columns])] if cols else []
        return {"columns": cols, "rows": rows[:500], "total_rows": table.num_rows, "sql": plan.get("sql"), "dax": plan.get("dax"),
                "notes": plan["notes"], "by": plan["by"]}

    @app.post("/api/semantic/import-pbi")
    def semantic_import_pbi(body: dict) -> dict:
        """Import a Power BI model: a .pbix / .pbip in the current workspace (`path`), or the report that is open."""
        from . import pbi_files, semantic
        space = body.get("space") if body.get("space") in semantic.SPACES else "user"
        file = None
        try:
            if body.get("path"):
                f = _path(str(body["path"]))
                model = pbi_files.read_model(f)
                file = config.rel(f) if f.suffix.lower() in (".pbix", ".pbit") else None
            else:
                from . import powerbi
                powerbi.need_open()
                m = powerbi._model()
                import re as _re
                model = {"name": (powerbi.current() or {}).get("name") or "report", "format": "open", "data": False, "tables": m["tables"],
                         "measures": [(t, n, dax, "", "") for t, n, dax in m["measures"]],
                         "relationships": [tuple(_re.split(r"\[|\] -> |\]", r)[i] for i in (0, 1, 2, 3)) for r in m["relationships"]]}
        except pbi_files.PbiFileError as e:
            raise HTTPException(400, str(e)) from None
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(400, f"no Power BI report could be read: {redact.scrub_text(str(e))[:300]}") from None
        return {"ok": True, **semantic.import_powerbi(model, space, "user", domain=body.get("domain") or None, file=file)}

    @app.get("/api/semantic/{space}/{name}")
    def semantic_get(space: str, name: str) -> dict:
        from . import semantic
        d = semantic.head(space, name) if space in semantic.SPACES else None
        if d is None or d["status"] == "deleted":
            raise HTTPException(404, "no such definition")
        hist = semantic.history(space, name)
        for i, h in enumerate(hist):
            h["changes"] = semantic.diff(hist[i + 1]["body"] if i + 1 < len(hist) else {}, h["body"])
        out = {"definition": semantic.public(d), "history": hist, "sql": None, "problems": []}
        sc = semantic.Scope()
        if sc.get(name) and sc.get(name)["space"] == space:
            out["problems"] = semantic.check(sc, d)
            if d["kind"] == "metric" and (d["body"].get("expr") or d["body"].get("formula")):
                try:
                    out["sql"] = semantic.compile_query(sc, [name])["sql"]
                except semantic.SemanticError:
                    pass
        return out

    @app.put("/api/semantic/{space}/{name}")
    def semantic_put(space: str, name: str, body: dict) -> dict:
        """Create a definition or a new version of it. The user may write in both spaces."""
        from . import semantic
        try:
            r = semantic.define(space, str(body.get("kind") or ""), name.strip().lower(), dict(body.get("body") or {}), "user",
                                note=str(body.get("note") or ""), domain=body.get("domain"),
                                status=body.get("status") if body.get("status") in ("active", "deprecated") else "active")
        except semantic.SemanticError as e:
            raise _sem_error(e) from None
        sc = semantic.Scope()
        d = r["definition"]
        return {"ok": True, "definition": semantic.public(d), "created": r["created"], "changed": r["changed"],
                "problems": semantic.check(sc, d) if sc.get(d["name"]) and sc.get(d["name"])["space"] == space else []}

    @app.delete("/api/semantic/{space}/{name}")
    def semantic_delete(space: str, name: str) -> dict:
        from . import semantic
        try:
            semantic.set_status(space, name, "deleted", "user", "deleted in the Studio")
        except KeyError:
            raise HTTPException(404, "no such definition") from None
        return {"ok": True}

    @app.post("/api/semantic/{space}/{name}/revert")
    def semantic_revert(space: str, name: str, body: dict) -> dict:
        from . import semantic
        try:
            return {"ok": True, "definition": semantic.public(semantic.revert(space, name, int(body.get("version") or 0), "user")["definition"])}
        except (KeyError, ValueError):
            raise HTTPException(404, "no such version") from None
        except semantic.SemanticError as e:
            raise _sem_error(e) from None

    @app.post("/api/semantic/model/{name}/promote")
    def semantic_promote(name: str, body: dict | None = None) -> dict:
        """Adopt a definition the model made into the user's space."""
        from . import semantic
        try:
            return {"ok": True, "definition": semantic.public(semantic.promote(name, keep=bool((body or {}).get("keep")))["definition"])}
        except KeyError:
            raise HTTPException(404, "no such definition") from None
        except semantic.SemanticError as e:
            raise _sem_error(e) from None

    # ------------------------------------------------------------------ approvals and settings
    @app.get("/api/approvals")
    def approvals_list(all: bool = False) -> list[dict]:
        from .approvals import approvals
        return approvals().list(pending_only=not all)

    @app.post("/api/approvals/{aid}")
    def approval_decide(aid: str, body: DecisionBody) -> dict:
        from .approvals import approvals
        try:
            rec = approvals().decide(aid, body.decision)
        except KeyError:
            raise HTTPException(404, "no such approval") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {"ok": True, "state": rec["state"]}

    @app.get("/api/grants")
    def grants_list() -> list[dict]:
        """What the user has allowed and can take back."""
        from .approvals import approvals
        return approvals().grants()

    @app.delete("/api/grants")
    def grant_revoke(kind: str = Query(...), key: str = Query(...)) -> dict:
        from .approvals import approvals
        approvals().revoke(kind, key)
        return {"ok": True}

    # ------------------------------------------------------------------ schedules
    def _schedule_public(s: dict) -> dict:
        from . import schedules
        return {**{k: s.get(k) for k in ("id", "name", "prompt", "at", "days", "channel", "to", "attach", "memory", "state", "enabled",
                                         "created_by", "created_at", "next_run", "last_run")},
                "when": schedules.describe_when(s), "runs": (s.get("runs") or [])[:10]}

    @app.get("/api/schedules")
    def schedules_list() -> dict:
        from . import schedules
        return {"schedules": [_schedule_public(s) for s in schedules.all_()], "channels": schedules.channels()}

    @app.post("/api/schedules")
    def schedule_create(body: dict) -> dict:
        from . import schedules
        try:
            rec = schedules.create(str(body.get("name") or ""), str(body.get("prompt") or ""), str(body.get("at") or ""),
                                   body.get("days") or "daily", channel=body.get("channel") or None, to=body.get("to") or None,
                                   by="user", memory=body.get("memory") or "facts", attach=body.get("attach") or None)
        except schedules.ScheduleError as e:
            raise HTTPException(400, str(e) + (f" ({e.hint})" if e.hint else "")) from None
        return _schedule_public(rec)

    @app.put("/api/schedules/{sid}")
    def schedule_update(sid: str, body: dict) -> dict:
        from . import schedules
        try:
            return _schedule_public(schedules.update(sid, **{k: body.get(k) for k in ("name", "prompt", "at", "days", "channel", "to",
                                                                                      "attach", "memory", "enabled")}))
        except KeyError:
            raise HTTPException(404, "no such schedule") from None
        except schedules.ScheduleError as e:
            raise HTTPException(400, str(e)) from None

    @app.delete("/api/schedules/{sid}")
    def schedule_delete(sid: str) -> dict:
        from . import schedules
        if not schedules.delete(sid):
            raise HTTPException(404, "no such schedule")
        return {"ok": True}

    @app.post("/api/schedules/{sid}/run")
    def schedule_run(sid: str) -> dict:
        """Run it now (in the background); the run shows up as a chat and in the schedule's history."""
        import threading

        from . import schedules
        if schedules.get(sid) is None:
            raise HTTPException(404, "no such schedule")
        threading.Thread(target=schedules.run, args=(sid, "run now"), kwargs={"wait_s": 600}, daemon=True, name=f"schedule-{sid}").start()
        return {"ok": True}

    # ------------------------------------------------------------------ decisions
    @app.get("/api/decisions")
    def decisions_list() -> list[dict]:
        from . import decisions
        out = []
        for n in decisions.names():
            s = decisions.status(n)
            d = s["decision"]
            out.append({"name": n, "mode": d["mode"], "question": d["question"]["instructions"], "answers": decisions._labels(d["question"]),
                        "teacher": d["teacher"], "recorded": s["examples"], "counts": d["counts"], "model": d.get("model"),
                        "shadow_agreement": s["shadow_agreement"], "blockers": s["blockers"], "ready": s["ready"],
                        "gates": d["gates"], "demoted": d.get("demoted")})
        return out

    @app.get("/api/decisions/{name}/report")
    def decision_report(name: str) -> dict:
        from . import decisions
        p = decisions._dir(name) / "report.md"
        if not decisions.NAME.match(name) or not p.exists():
            raise HTTPException(404, "no report yet: the decision has not been trained")
        return {"markdown": p.read_text(encoding="utf-8")}

    @app.post("/api/decisions/{name}/{action}")
    def decision_action(name: str, action: str) -> dict:
        """train | live | shadow | record: the user's own switches (no approval step: this is the user)."""
        from . import decisions
        try:
            if action == "train":
                return {"ok": True, "model": decisions.train(name)}
            if action == "live":
                s = decisions.status(name)
                if not s["ready"] and s["decision"]["mode"] != "live":
                    raise HTTPException(400, "not ready: " + "; ".join(s["blockers"] or ["it is not in shadow mode"]))
                d = s["decision"]
                d["mode"] = "live"
                decisions.save(d)
                return {"ok": True, "mode": "live"}
            if action in ("shadow", "record"):
                return {"ok": True, "mode": decisions.demote(name, action)["mode"]}
        except decisions.DecisionError as e:
            raise HTTPException(400, str(e)) from None
        raise HTTPException(404, "unknown action")

    @app.get("/api/sessions/{sid}/plan")
    def session_plan(sid: str) -> dict:
        from . import plans
        _session(sid)
        return plans.load(sid) or {"goal": None, "steps": []}

    @app.post("/api/processes/{pgid}/stop")
    def process_stop(pgid: int) -> dict:
        """End one running command of the current turn (the turn itself goes on)."""
        return {"ok": runtime().kill_process(pgid)}

    @app.get("/api/remote")
    def remote_status() -> dict:
        """Whether the Studio can be opened from another device, and at which address."""
        from . import lan, remote
        return {**remote.status(), "lan": lan.status()}

    @app.get("/api/settings")
    def settings_get() -> dict:
        return config.settings()

    @app.put("/api/settings")
    def settings_put(patch: dict) -> dict:
        try:
            return config.save_settings(patch)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    # ------------------------------------------------------------------ models (R-012): cloud providers, local models
    def _models(fn, *a, **kw):
        """Run a models call; whatever LLMDyno says is passed on as a readable 400, with every secret scrubbed."""
        from . import models
        try:
            return fn(*a, **kw)
        except KeyError:
            raise HTTPException(404, "not found") from None
        except (ValueError, models.LLMDynoError) as e:
            raise HTTPException(400, redact.scrub_text(str(e))[:600]) from None
        except Exception as e:                               # a helper that timed out, a file that is locked
            raise HTTPException(502, redact.scrub_text(f"{type(e).__name__}: {e}")[:400]) from None

    @app.get("/api/models")
    def models_overview(fresh: bool = False) -> dict:
        """Everything the Models panel shows: the models, the providers (never their keys), what is on disk, limits, spend."""
        from . import models
        ok_, why = models.available()
        if not ok_:
            return {"ok": False, "error": why, "profiles": [], "providers": [], "vendors": [], "presets": models.PRESETS, "models": [],
                    "harnesses": [], "downloads": [], "limits": {}, "spend": {"today_usd": 0, "daily_limit_usd": 0, "providers": []}}
        out = _models(models.overview, fresh)
        rt = runtime()
        out["in_use"] = ((rt.desc or {}).get("profile") or {}).get("id") if rt.state == "running" else None
        return out

    @app.get("/api/models/choices")
    def models_choices() -> list[dict]:
        """The models a chat can run on, for the drop-down."""
        from . import models
        return models.choices()

    # ------------------------------------------------------------------ Ollama (ollama.py)
    def _ollama(fn, *a, **kw):
        from . import ollama
        try:
            return fn(*a, **kw)
        except ollama.OllamaError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/ollama")
    def ollama_state() -> dict:
        """Is Ollama here, what it has, what is being pulled, and which of its models the Studio can run."""
        from . import models, ollama
        st = ollama.status()
        out = {**st, "models": [], "loaded": [], "pulls": ollama.pulls()}
        if st["running"]:
            try:
                profiles = [p for p in models.overview()["profiles"] if ollama.base_of(p)]
            except Exception:  # noqa: BLE001
                profiles = []
            out["models"] = [{**m, "profiles": [{"id": p["id"], "name": p["name"]} for p in profiles if ollama.base_of(p) == m["name"]]}
                             for m in _ollama(ollama.models)]
            out["loaded"] = ollama.loaded()
        return out

    @app.get("/api/ollama/search")
    def ollama_search(q: str = "") -> dict:
        from . import ollama
        return _ollama(ollama.search, q)

    @app.get("/api/ollama/tags")
    def ollama_tags(model: str) -> dict:
        from . import ollama
        return _ollama(ollama.tags, model)

    @app.get("/api/ollama/fit")
    def ollama_fit(name: str, ctx: int = 65536) -> dict:
        from . import ollama
        return _ollama(ollama.fit, name, ctx)

    @app.post("/api/ollama/pull")
    def ollama_pull(body: dict) -> dict:
        from . import ollama
        return _ollama(ollama.pull, str(body.get("name") or ""))

    @app.delete("/api/ollama/pull")
    def ollama_pull_cancel(name: str) -> dict:
        from . import ollama
        return {"ok": ollama.cancel_pull(name)}

    @app.post("/api/ollama/add")
    def ollama_add(body: dict) -> dict:
        """Make an Ollama model one the Studio can run (with a context fit for an analyst): returns the profile."""
        from . import ollama
        return _ollama(ollama.add, str(body.get("name") or ""), int(body.get("ctx") or 65536), body.get("profile_name"))

    @app.delete("/api/ollama/models")
    def ollama_delete(name: str) -> dict:
        """Delete a model from Ollama. Refused while a profile of the Studio still runs on it."""
        from . import models, ollama
        used = [p["name"] for p in models.overview(fresh=True)["profiles"] if ollama.base_of(p) == name or p.get("model") == name]
        if used:
            raise HTTPException(409, f"the Studio still runs on it ({', '.join(used)}): remove that model under Models first")
        _ollama(ollama.remove, name)
        return {"ok": True}

    # ------------------------------------------------------------------ the first run (onboarding.py)
    @app.get("/api/onboarding")
    def onboarding_state() -> dict:
        from . import onboarding
        return onboarding.state()

    @app.put("/api/onboarding")
    def onboarding_save(body: dict) -> dict:
        from . import onboarding
        return onboarding.save(body)

    @app.get("/api/onboarding/checks")
    def onboarding_checks() -> dict:
        """This computer and what the Studio needs, each with what to do when it is missing."""
        from . import onboarding
        return onboarding.checks()

    @app.post("/api/onboarding/recommend")
    def onboarding_recommend(body: dict | None = None) -> dict:
        """The quick fit (model headers only, a minute or two) and the model and harness to start with."""
        from . import bench, onboarding
        fit = _models(bench.quick_fit, int((body or {}).get("ctx") or 65536), int((body or {}).get("limit") or 6))
        return {"fit": fit, **onboarding.recommend(fit)}

    # ------------------------------------------------------------------ benchmarks (bench.py)
    @app.get("/api/bench")
    def bench_state() -> dict:
        from . import bench
        return {"job": bench.status(), "benchmarks": list(bench.BENCHMARKS)}

    @app.post("/api/bench/quick-fit")
    def bench_quick_fit(body: dict | None = None) -> dict:
        """What fits this machine before anything is downloaded (model headers only; a minute or two)."""
        from . import bench
        b = body or {}
        return _models(bench.quick_fit, int(b.get("ctx") or 65536), int(b.get("limit") or 6), b.get("free_gpu", True) is not False)

    @app.post("/api/bench")
    def bench_start(body: dict) -> dict:
        """Start a full benchmark: models × harnesses × the analyst's benchmarks. The Studio's runtime is stopped while
        it runs (one model on the card) and started again after."""
        from . import bench
        try:
            return bench.start(list(body.get("profiles") or []), body.get("harnesses"), body.get("benchmarks"),
                               int(body.get("iterations") or 1), body.get("name"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/bench/cancel")
    def bench_cancel() -> dict:
        from . import bench
        return {"ok": bench.cancel()}

    @app.get("/api/harnesses/choices")
    def harnesses_choices() -> list[dict]:
        """The agent harnesses a chat can run on, for the drop-down."""
        from . import models
        return models.harness_choices()

    @app.get("/api/models/machine")
    def models_machine() -> dict:
        from . import models
        return _models(models.specs)

    @app.post("/api/models/providers")
    def provider_create(body: ProviderBody) -> dict:
        from . import models
        extra = _models(models.clean_headers, body.headers)          # refused before anything is stored
        if body.preset:
            p = _models(models.add_preset, body.preset, body.values, body.api_key, body.name, body.budget_usd)
        elif not body.vendor:
            raise HTTPException(400, "choose the provider")
        else:
            p = _models(models.add_provider, body.vendor, body.api_key or None, body.name, body.base_url, body.api_style, body.budget_usd)
        if extra:
            p["headers"] = _models(models.set_headers, p["id"], extra)
        return p

    @app.put("/api/models/providers/{pid}")
    def provider_update(pid: str, body: ProviderBody) -> dict:
        """Rename, change the budget or the address; `api_key` replaces the key ("" removes it)."""
        from . import models
        fields = body.model_fields_set
        out = None
        patch = {k: getattr(body, k) for k in ("name", "budget_usd", "api_style", "base_url") if k in fields and getattr(body, k) not in (None, "")}
        if patch:
            out = _models(models.update_provider, pid, **patch)
        if "api_key" in fields:
            out = _models(models.set_key, pid, body.api_key or None)
        if "headers" in fields:
            extra = _models(models.set_headers, pid, body.headers or {})
            out = out or next((p for p in _models(models.overview, True)["providers"] if p["id"] == pid), None)
            if out is None:
                raise HTTPException(404, "no such provider")
            out["headers"] = extra
        if out is None:
            raise HTTPException(400, "nothing to change")
        out.setdefault("headers", models.headers_of(pid))
        return out

    @app.delete("/api/models/providers/{pid}")
    def provider_delete(pid: str) -> dict:
        """Removes the provider, its key and its models; chats that ran on one of them go back to the default model."""
        from . import models
        gone = set(_models(models.delete_provider, pid))
        for s in store().list():
            if s.get("model") in gone:
                store().update(s["id"], model=None)
        return {"ok": True, "models_removed": len(gone)}

    @app.post("/api/models/providers/{pid}/test")
    def provider_test(pid: str) -> dict:
        """Ask the provider for its list of models with the saved key: proves the key and the address."""
        from . import models
        return _models(models.test_provider, pid)

    @app.post("/api/models/providers/{pid}/reset-spend")
    def provider_reset(pid: str) -> dict:
        from . import models
        return _models(models.reset_spend, pid)

    @app.get("/api/models/price")
    def models_price(vendor: str, model: str) -> dict:
        from . import models
        return {"match": _models(models.price, vendor, model)}

    @app.get("/api/models/local-servers")
    def models_local_servers() -> list[dict]:
        """Model servers already answering on this computer (Ollama, LM Studio, vLLM, llama.cpp)."""
        from . import models
        return _models(models.local_servers)

    @app.post("/api/models/profiles")
    def model_create(body: ModelBody) -> dict:
        from . import models
        if body.kind == "cloud":
            return _models(models.add_cloud, body.model or "", provider=body.provider, name=body.name, pricing=body.pricing, params=body.params)
        if body.kind == "local":
            if not (body.model_id or body.path or body.repo):
                raise HTTPException(400, "choose the model file")
            return _models(models.add_local, body.model_id, body.repo, body.quant, body.path, body.name, body.params)
        raise HTTPException(400, "kind must be cloud or local")

    @app.post("/api/models/profiles/check")
    def model_check(body: ModelBody) -> dict:
        """Will a local model fit this machine with these settings? (`provider` here carries a profile's id.)"""
        from . import models
        if not (body.provider or body.model_id):
            raise HTTPException(400, "which model?")
        return _models(models.check, body.provider, body.model_id, body.params, body.exact)

    @app.get("/api/models/defaults")
    def model_defaults(kind: str = "local", model_id: str | None = None) -> dict:
        from . import models
        return _models(models.defaults, kind, model_id)

    @app.put("/api/models/profiles/{pid}")
    def model_update(pid: str, body: ModelBody) -> dict:
        from . import models
        p = models.profile(pid)
        if p is None:
            raise HTTPException(404, "no such model")
        fields = body.model_fields_set
        return _models(models.update_profile, p["id"], p["kind"], name=body.name if "name" in fields else None,
                       pricing=body.pricing if "pricing" in fields else None, model=body.model if "model" in fields else None,
                       params=body.params if "params" in fields else None, notes=body.notes if "notes" in fields else None)

    @app.delete("/api/models/profiles/{pid}")
    def model_delete(pid: str, files: bool = False) -> dict:
        """Remove a model from the Studio. `files`: also delete what it runs on from this computer: the model file of a
        local one (when no other model uses it), or the model in Ollama. A cloud model has nothing on this computer."""
        from . import models, ollama
        p = models.profile(pid)
        if p is None:
            raise HTTPException(404, "no such model")
        rt = runtime()
        if rt.turn is not None and ((rt.desc or {}).get("profile") or {}).get("id") == p["id"]:
            raise HTTPException(409, "a turn is running on this model: wait for it to end, or stop it")
        freed = []
        if ollama.base_of(p):
            freed = _ollama(ollama.forget, p, files)["removed"]
        else:
            model_id = p.get("model_id")
            _models(models.delete_profile, p["id"])
            if files and p["kind"] == "local" and model_id:
                others = [x for x in models.overview(fresh=True)["profiles"] if x.get("model_id") == model_id]
                if others:
                    raise HTTPException(409, f"the model was removed; its file is kept because {others[0]['name']} uses it too")
                _models(models.delete_model, model_id, True)
                freed.append(model_id)
        for s in store().list():                              # chats that ran on it go back to the default model
            if s.get("model") == p["id"]:
                store().update(s["id"], model=None)
        return {"ok": True, "removed": freed}

    @app.post("/api/models/profiles/{pid}/use")
    def model_use(pid: str) -> dict:
        """Make this the model new chats run on. A running analyst switches to it with its next message; when nothing
        is running, the switch starts now (a local model takes a moment to load)."""
        import threading

        from . import models
        p = _models(models.use, pid)
        rt = runtime()
        if rt.state == "running" and rt.turn is None:
            def switch():
                try:
                    rt.ensure_model(None)
                except Exception as e:                        # shown when the next message is sent
                    print(f"[models] switching to {p['name']} failed: {type(e).__name__}: {redact.scrub_text(str(e))[:300]}", flush=True)
            threading.Thread(target=switch, daemon=True, name="model-switch").start()
        return {"ok": True, "profile": p}

    @app.get("/api/models/hub/search")
    def hub_search(q: str = "", sort: str = "downloads", limit: int = 25) -> list[dict]:
        from . import models
        return _models(models.hub_search, q, sort, max(1, min(int(limit), 50)))

    @app.get("/api/models/hub/recommended")
    def hub_recommended() -> list[dict]:
        from . import models
        return _models(models.recommended)

    @app.get("/api/models/hub/repo")
    def hub_repo(repo: str) -> dict:
        """The files of one repository, with what each would need on this machine."""
        from . import models
        return _models(models.hub_repo, repo)

    @app.post("/api/models/hub/estimate")
    def hub_estimate(body: DownloadBody) -> dict:
        from . import models
        return _models(models.hub_estimate, body.repo, body.quant, body.params)

    @app.post("/api/models/hub/download")
    def hub_download(body: DownloadBody) -> dict:
        """Start a download (gigabytes; it goes on in the background and resumes when interrupted)."""
        from . import models
        return _models(models.download, body.repo, body.quant)

    @app.get("/api/models/files")
    def models_files() -> dict:
        """Model files on this computer, with download progress."""
        from . import models
        return {"models": _models(models.models_on_disk), "downloads": models.downloads()}

    @app.delete("/api/models/files/{mid}")
    def models_file_delete(mid: str, files: bool = True) -> dict:
        from . import models
        return {"ok": True, "removed": _models(models.delete_model, mid, files)}

    # ------------------------------------------------------------------ the built UI
    dist = config.STUDIO_DIST

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404, "not found")
        if dist.is_dir():
            f = (dist / full_path).resolve()
            if full_path and f.is_file() and dist in f.parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
        return JSONResponse({"detail": "the Studio's pages are missing: from a checkout run `npm --prefix ui install` and "
                                       "`npm --prefix ui run build`; an installed package should be installed again"}, status_code=503)

    return app
