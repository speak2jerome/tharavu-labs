"""The agent API (127.0.0.1:8791): the only host endpoint the sandbox can reach.

Three routes, all behind a bearer token:
    GET  /agent/health
    GET  /agent/commands        the command registry (the sandbox client builds its CLI from it)
    POST /agent/call            {"command": "sql", "args": {...}} -> the command's result

There is deliberately nothing here that creates, changes or reads a connection's credentials: connection
administration lives in the UI API on another port, which the sandbox has no route to.
"""
from __future__ import annotations

import hmac

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from . import __version__, commands, config, context, redact, workspaces


class Call(BaseModel):
    command: str
    args: dict = {}


def require_token(authorization: str | None = Header(default=None)) -> None:
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not supplied or not hmac.compare_digest(supplied, config.agent_token()):
        raise HTTPException(status_code=401, detail="missing or wrong agent token")


def create_app() -> FastAPI:
    app = FastAPI(title="Tharavu Labs agent API", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/agent/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    @app.get("/agent/commands", dependencies=[Depends(require_token)])
    def list_commands() -> dict:
        commands.load_optional()
        return {"version": __version__, "commands": [c.public() for c in commands.REGISTRY.values()]}

    @app.post("/agent/call", dependencies=[Depends(require_token)])
    def call(body: Call) -> dict:                    # sync: FastAPI runs it in a worker thread
        with workspaces.use(workspaces.of_session(context.session())):     # the workspace of the chat that is working
            return redact.scrub(commands.dispatch(body.command.strip(), body.args, agent=True))

    return app
