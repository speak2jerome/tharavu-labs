"""A small client for a running Studio, for scripts and notebooks on the same computer.

    from tharavu_labs.client import Studio

    studio = Studio()                                  # http://127.0.0.1:8790
    chat = studio.new_chat("Fee income", workspace="main", model=None)
    answer = studio.ask(chat["id"], "What was fee income by region in June?")
    print(answer.text)
    for f in answer.files: print(f["path"])

It talks to the Studio's own API (docs/api.md), which answers on this computer only. It holds no credentials and
can do nothing the Studio's pages cannot: a source's secrets and a provider's key can be set through it, never read.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx


class StudioError(RuntimeError):
    pass


@dataclass
class Answer:
    text: str
    status: str                                   # done | stopped | error
    error: str | None = None
    files: list[dict] = field(default_factory=list)      # what the turn made: [{"path", "kind", "bytes"}]
    stats: dict = field(default_factory=dict)            # requests, tool calls, tokens, cost_usd
    events: list[dict] = field(default_factory=list)


class Studio:
    def __init__(self, url: str = "http://127.0.0.1:8790", timeout: float = 60):
        self.url = url.rstrip("/")
        self.http = httpx.Client(base_url=self.url, timeout=timeout)

    # ------------------------------------------------------------------ plumbing
    def call(self, method: str, path: str, **kw):
        try:
            r = self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise StudioError(f"the Studio did not answer at {self.url} ({type(e).__name__}): is it running? (tharavu start)") from None
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text[:300]
            raise StudioError(f"{r.status_code}: {detail}")
        return r.json() if r.content else None

    def get(self, path: str, **params):
        return self.call("GET", path, params={k: v for k, v in params.items() if v is not None})

    def post(self, path: str, body: dict | None = None):
        return self.call("POST", path, json=body or {})

    # ------------------------------------------------------------------ what there is
    def status(self) -> dict:
        return self.get("/api/status")

    def start_runtime(self, wait: bool = True, timeout: float = 900) -> dict:
        """Start the analyst (the sandbox and the model) and wait until it is ready."""
        self.post("/api/runtime/start")
        t0 = time.time()
        while wait and time.time() - t0 < timeout:
            s = self.status()
            if s.get("runtime") == "running":
                return s
            if s.get("runtime") == "error":
                raise StudioError(f"the analyst did not start: {s.get('detail')}")
            time.sleep(2)
        return self.status()

    def chats(self) -> list[dict]:
        return self.get("/api/sessions")

    def workspaces(self) -> list[dict]:
        return self.get("/api/workspaces")

    def models(self) -> list[dict]:
        """The models a chat can run on."""
        return self.get("/api/models/choices")

    def connections(self) -> list[dict]:
        return self.get("/api/connections")

    # ------------------------------------------------------------------ chats
    def new_chat(self, title: str | None = None, workspace: str | None = None, new_workspace: str | None = None, model: str | None = None,
                 memory: str | None = None, kb: list[str] | None = None, semantic: dict | None = None) -> dict:
        """Start a chat. `workspace`: an existing one's id; `new_workspace`: the name of one to create for it.
        `model`: a model's id or name (None: the default). `memory`: "none" | "facts" | "recent". `kb`: knowledge-base
        collections ([] for none). `semantic`: {"spaces": ["user", "model"], "domains": [...] | None}."""
        body = {k: v for k, v in {"title": title, "workspace": workspace, "new_workspace": new_workspace, "model": model, "memory": memory,
                                  "kb": kb, "semantic": semantic}.items() if v is not None}
        return self.post("/api/sessions", body)

    def upload(self, chat_id: str, path: str) -> dict:
        """Attach a file to a chat (it lands in the chat's workspace under uploads/). Returns the attachment record."""
        with open(path, "rb") as f:
            name = str(path).replace("\\", "/").split("/")[-1]
            return self.call("POST", "/api/uploads", data={"session": chat_id}, files={"file": (name, f)})

    def send(self, chat_id: str, text: str, attachments: list[str] | None = None) -> dict:
        return self.post(f"/api/sessions/{chat_id}/messages", {"text": text, "attachments": attachments or []})

    def events(self, chat_id: str) -> list[dict]:
        return self.get(f"/api/sessions/{chat_id}")["events"]

    def ask(self, chat_id: str, text: str, attachments: list[str] | None = None, timeout: float = 3600, poll: float = 1.0) -> Answer:
        """Send a message and wait for the analyst to finish. The answer is the last text it wrote in the turn."""
        before = sum(1 for e in self.events(chat_id) if e["type"] == "turn_end")
        self.send(chat_id, text, attachments)
        t0 = time.time()
        while time.time() - t0 < timeout:
            evs = self.events(chat_id)
            ends = [i for i, e in enumerate(evs) if e["type"] == "turn_end"]
            if len(ends) > before:
                start = max((i for i, e in enumerate(evs) if e["type"] == "turn_start"), default=0)
                turn = evs[start:]
                return _answer(turn)
            time.sleep(poll)
        raise StudioError(f"the analyst was still working after {int(timeout)} s (stop it with Studio.stop)")

    def stop(self, chat_id: str) -> bool:
        return bool(self.post(f"/api/sessions/{chat_id}/stop").get("ok"))

    # ------------------------------------------------------------------ the semantic layer and the knowledge base
    def metric(self, metrics: list[str] | str, by: list[str] | str | None = None, where: str | None = None, limit: int | None = None) -> dict:
        """Compute metrics from the semantic layer: {"columns", "rows", "sql", "notes"}."""
        as_list = lambda v: [x.strip() for x in v.split(",")] if isinstance(v, str) else list(v or [])       # noqa: E731
        return self.post("/api/semantic/query", {k: v for k, v in {"metrics": as_list(metrics), "by": as_list(by), "where": where,
                                                                   "limit": limit}.items() if v not in (None, [])})

    def search(self, query: str, collections: list[str] | None = None, k: int = 8) -> dict:
        """Search the knowledge base (all collections, or the ones named by id)."""
        return self.get("/api/kb/search", q=query, collections=",".join(collections) if collections else None, k=k)


def _answer(turn: list[dict]) -> Answer:
    end = next(e for e in reversed(turn) if e["type"] == "turn_end")
    main = {e["msg"] for e in turn if e["type"] == "message_start" and not e.get("aux")}
    kinds = {(e["msg"], e["index"]): e.get("kind") for e in turn if e["type"] == "block_start"}
    texts: dict[str, str] = {}
    for e in turn:
        if e["type"] == "block_delta" and e["msg"] in main and kinds.get((e["msg"], e["index"])) == "text":
            texts[e["msg"]] = texts.get(e["msg"], "") + e["text"]
    last = next((texts[m] for m in reversed([e["msg"] for e in turn if e["type"] == "message_start"]) if texts.get(m, "").strip()), "")
    files = [{k: e.get(k) for k in ("path", "kind", "bytes")} for e in turn if e["type"] == "artifact"]
    return Answer(text=last.strip(), status=end["status"], error=end.get("error"), files=files, stats=end.get("stats") or {}, events=turn)
