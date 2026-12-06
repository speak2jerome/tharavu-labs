"""The runtime: the model server, the sandbox, and conversation turns.

Start-up asks LLMDyno how to launch the selected profile and harness (llmdyno_bridge), starts llama-server with
exactly those arguments, brings up the sandbox, and tails the transcript that LLMDyno's proxy writes. A turn is one
`docker exec` of the harness's command in the agent container; what the model does during it arrives through the
transcript and is turned into the UI's events (docs/api.md §3).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path

import httpx

from . import config, context, guides, hostos, llmdyno_bridge, redact, sandbox
from .sessions import store
from .watchdog import Watch

SID = "__SID__"
ARTIFACT_KINDS = {
    "image": {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"},
    "table": {".csv", ".tsv", ".parquet", ".xlsx", ".xlsm", ".json", ".jsonl"},
    "deck": {".pptx"}, "pdf": {".pdf"}, "report": {".md", ".html", ".docx", ".txt"}, "notebook": {".ipynb"},
}
SKIP_DIRS = {"cache", ".git", "__pycache__", ".ipynb_checkpoints", "node_modules"}
MAX_QUEUE = 20                 # messages that may wait for the running turn
ALIAS_FILES = {"qwen-code": "QWEN.md", "crush": "CRUSH.md"}
# Settings laid over a harness's own (LLMDyno's) settings file in the chat's home. Qwen Code keeps a memory of its
# own: after every turn a helper conversation writes notes (GPU time; 210 s for one chart turn in UC-28), and a
# reminder of them follows every tool result. The Studio has its memory already (memory.py), so it is off.
HARNESS_SETTINGS = {"qwen-code": (".qwen/settings.json", {"memory": {"enableManagedAutoMemory": False, "enableManagedAutoDream": False}})}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def artifact_kind(path: Path) -> str:
    ext = path.suffix.lower()
    return next((k for k, exts in ARTIFACT_KINDS.items() if ext in exts), "file")


class RuntimeNotReady(RuntimeError):
    pass


class Busy(RuntimeError):
    pass


class Turn:
    """One user message and everything the agent does in response."""

    def __init__(self, rt: "Runtime", sid: str, number: int, text: str, prompt: str | None = None):
        # `text` is what the user typed; `prompt` is what the harness is given: the text plus, when files were
        # attached, what each one is and how to read it (uploads.prompt_block)
        self.rt, self.sid, self.number, self.text = rt, sid, number, text
        self.prompt = prompt or text
        self.started = time.time()
        self.stop_requested = threading.Event()
        self.main_conv: str | None = None
        self.msgs: dict[int, str] = {}
        self.msg_conv: dict[int, str] = {}
        self.results_seen: set[str] = set()
        self.calls_seen: set[str] = set()
        self.call_names: dict[str, str] = {}
        self.block_ids: dict[tuple, str] = {}
        self.stats = {"requests": 0, "tool_calls": 0, "output_tokens": 0, "context_tokens": 0,
                      "context_limit": rt.context_limit(), "cost_usd": 0.0}
        self.last_text = ""
        self.proc: subprocess.Popen | None = None
        self.call_args: dict[str, str] = {}             # tool call id -> its arguments as streamed
        self.watch = Watch(config.settings(), config.SANDBOX_HOME / sid / ".turn" / "pid")
        self.stop_reason: str | None = None
        self.answered = 0                               # responses of the analyst's own conversation that came back
        self._busy_asked = 0.0                          # when the model server was last asked whether it is working
        self.model_error: str | None = None             # what the model's server said to the last one it refused

    def emit(self, type_: str, **fields) -> None:
        store().append(self.sid, type_, **fields)

    # ------------------------------------------------------------------ transcript -> events
    def on_transcript(self, rec: dict) -> None:
        ev, seq = rec.get("ev"), rec.get("seq")
        self.watch.activity()
        if ev == "request":
            conv = rec.get("conv") or "?"
            info = self.rt.conv_info.get(conv)
            if info is None or rec.get("new_conv"):
                info = {"aux": not rec.get("tools"), "sys": hashlib.sha1((rec.get("system") or "").encode()).hexdigest()[:12]}
                self.rt.conv_info[conv] = info
            if not info["aux"]:
                if self.main_conv is None:
                    self.main_conv = conv
                elif conv != self.main_conv and info["sys"] == self.rt.conv_info.get(self.main_conv, {}).get("sys"):
                    # same system prompt under a new conversation key: the harness rewrote its history (compaction)
                    self.main_conv = conv
                    self.emit("notice", turn=self.number, level="info",
                              text="The harness compacted the conversation to free up context.")
            # The history sent differs from the last request's. Condensed: most of it was replaced. Not condensed: only
            # its last message or two changed (Qwen Code takes its memory reminder off the end and adds it again after
            # every tool result; T-067 found the notice on all 459 requests of one turn).
            if rec.get("reset") and not info["aux"] and int(info.get("n") or 0) - int(rec.get("kept") or 0) > 2:
                self.emit("notice", turn=self.number, level="info", text="Earlier messages were condensed to free up context.")
            info["n"] = int(rec.get("n_messages") or 0)
            for m in rec.get("new") or []:
                for b in m.get("blocks") or []:
                    if b.get("type") == "tool_result" and b.get("id") and b["id"] not in self.results_seen \
                            and b["id"] in self.calls_seen:
                        self.results_seen.add(b["id"])
                        text = b.get("text") or ""
                        self.emit("tool_result", turn=self.number, id=b["id"], name=b.get("name") or self.call_names.get(b["id"]),
                                  text=redact.scrub_text(text), is_error=bool(b.get("is_error")))
                        self.watch.on_tool_result(b["id"], text, bool(b.get("is_error")))
            msg = f"t{self.number}m{seq}"
            self.msgs[seq], self.msg_conv[seq] = msg, conv
            if not info["aux"]:
                self.stats["requests"] += 1
            self.emit("message_start", turn=self.number, msg=msg, conv=conv, aux=info["aux"],
                      main=(conv == self.main_conv))
            return
        msg = self.msgs.get(seq)
        if msg is None:
            if ev == "error" and "budget of $" in str(rec.get("text")):
                self.emit("notice", turn=self.number, level="error",
                          text="A spending limit for cloud models has been reached (" + str(rec.get("text")).replace("benchmark ", "")
                               + "). Raise the limit under Models, or switch this chat to a model on this computer.")
            return
        if ev == "block_start":
            if rec.get("type") == "tool_call":
                if rec.get("id"):
                    self.calls_seen.add(rec["id"])
                    self.block_ids[(seq, str(rec.get("index")))] = rec["id"]
                    if rec.get("name"):
                        self.call_names[rec["id"]] = rec["name"]
                if not self.rt.conv_info.get(self.msg_conv.get(seq, ""), {}).get("aux"):
                    self.stats["tool_calls"] += 1
            self.emit("block_start", msg=msg, index=str(rec.get("index")), kind=rec.get("type"),
                      **{k: rec[k] for k in ("name", "id") if rec.get(k)})
        elif ev == "block_meta":
            call_id = self.block_ids.get((seq, str(rec.get("index"))))
            if call_id and rec.get("name"):
                self.call_names[call_id] = rec["name"]
            self.emit("block_meta", msg=msg, index=str(rec.get("index")), name=rec.get("name"))
        elif ev == "delta":
            call_id = self.block_ids.get((seq, str(rec.get("index"))))
            if call_id:
                self.call_args[call_id] = self.call_args.get(call_id, "") + (rec.get("text") or "")
            self.emit("block_delta", msg=msg, index=str(rec.get("index")), text=rec.get("text") or "")
        elif ev == "response":
            usage, timings = rec.get("usage") or {}, rec.get("timings") or {}
            conv = self.msg_conv.get(seq)
            is_aux = self.rt.conv_info.get(conv or "", {}).get("aux")
            for b in rec.get("blocks") or []:                 # ids can arrive only with the complete block
                if b.get("type") == "tool_call" and b.get("id"):
                    self.calls_seen.add(b["id"])
                    if b.get("name"):
                        self.call_names[b["id"]] = b["name"]
                    if not is_aux:
                        raw = self.call_args.pop(b["id"], "") or b.get("text") or \
                            (json.dumps(b["input"]) if isinstance(b.get("input"), (dict, list)) else "")
                        self.watch.on_tool_call(b["id"], self.call_names.get(b["id"]) or "tool", command_text(raw))
            if not self.rt.conv_info.get(conv or "", {}).get("aux"):
                self.stats["output_tokens"] += int(usage.get("output") or 0)
            cost = rec.get("cost_usd")
            if cost:                                           # a cloud model: every response is priced by the proxy
                self.stats["cost_usd"] = round(self.stats["cost_usd"] + float(cost), 6)
            self.watch.spend(cost, int(usage.get("output") or 0))
            if conv == self.main_conv and usage:
                self.stats["context_tokens"] = int(usage.get("input") or 0) + int(usage.get("output") or 0)
                text = "".join(b.get("text", "") for b in rec.get("blocks") or [] if b.get("type") == "text").strip()
                if text:
                    self.last_text = text
            speed = {"decode_tps": _round(timings.get("predicted_per_second")),
                     "prompt_tps": _round(timings.get("prompt_per_second")),
                     "ttft_s": rec.get("ttft_s"), "wall_s": rec.get("wall_s")}
            if speed["decode_tps"]:
                self.rt.last_decode_tps = speed["decode_tps"]
            fields = {"msg": msg, "finish": rec.get("finish"), "speed": speed,
                      "usage": {k: int(usage.get(k) or 0) for k in ("input", "cached", "output")}}
            if cost:
                fields["cost_usd"] = round(float(cost), 6)
            if (rec.get("status") or 200) >= 400:
                fields["error"] = redact.scrub_text(str(rec.get("error") or f"model server answered HTTP {rec.get('status')}"))[:600]
                if not is_aux:
                    self.model_error = fields["error"]
            elif not is_aux:
                self.answered += 1
            self.emit("message_end", **fields)
        elif ev == "error":
            text = str(rec.get("text"))
            if "budget of $" in text:                          # the proxy refused: a ledger is used up
                text = ("A spending limit for cloud models has been reached (" + text.replace("benchmark ", "") + "). Raise the limit "
                        "under Models, or switch this chat to a model on this computer.")
            self.emit("notice", turn=self.number, level="error", text=redact.scrub_text(text)[:600])


def refusal_text(said: str, desc: dict | None) -> str:
    """What the model's server said when it refused every request of a turn, as a sentence for the user."""
    try:
        body = json.loads(said)
        msg = (body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else body.get("error") or body.get("message")
    except (ValueError, AttributeError):
        msg = None
    prof = (desc or {}).get("profile") or {}
    who = (prof.get("provider") or {}).get("name") if isinstance(prof.get("provider"), dict) else None
    return f"{who or 'The model server'} refused the request for {prof.get('name') or 'this model'}: {str(msg or said).strip()[:500]}"


HANDOVER_MAX_CHARS = 14000     # the earlier exchanges handed to a harness that joins a chat part-way
HANDOVER_ANSWER_CHARS = 2500


def exchanges(sid: str) -> dict[int, dict]:
    """Each turn of a chat as {"asked": what the user typed, "answer": the analyst's last words in it}, by turn number."""
    out: dict[int, dict] = {}
    main: dict[str, int] = {}
    texts: dict[str, str] = {}
    for ev in store().events(sid):
        t = ev["type"]
        if t == "turn_start":
            out[ev["turn"]] = {"asked": str(ev.get("text") or "").strip(), "answer": ""}
        elif t == "message_start" and not ev.get("aux"):
            main[ev["msg"]] = ev.get("turn")
        elif t == "block_start" and ev.get("kind") == "text" and ev.get("msg") in main:
            texts[ev["msg"] + "/" + str(ev["index"])] = ""
        elif t == "block_delta":
            key = ev["msg"] + "/" + str(ev["index"])
            if key in texts:
                texts[key] += ev.get("text", "")
        elif t == "message_end" and ev.get("msg") in main:
            said = "\n".join(v.strip() for k, v in texts.items() if k.startswith(ev["msg"] + "/") and v.strip())
            n = main[ev["msg"]]
            if said and n in out:
                out[n]["answer"] = said
    return out


def handover_text(sid: str, turns: list[int], harness_name: str) -> str:
    """These turns of a chat, for a harness that does not have them in its own history because the chat ran on
    another harness then. The newest are kept when they do not all fit."""
    ex = exchanges(sid)
    turns = [n for n in sorted(turns) if n in ex]
    if not turns:
        return ""
    parts: list[str] = []
    used = 0
    for n in reversed(turns):
        e = ex[n]
        answer = e["answer"] or "(no answer: the turn was stopped or failed)"
        if len(answer) > HANDOVER_ANSWER_CHARS:
            answer = answer[:HANDOVER_ANSWER_CHARS] + " …"
        part = f"### Turn {n}\n\nThe user:\n{e['asked'][:1500]}\n\nThe analyst's answer:\n{answer}"
        if parts and used + len(part) > HANDOVER_MAX_CHARS:
            break
        parts.insert(0, part)
        used += len(part)
    left = len(turns) - len(parts)
    head = (f"[Earlier in this conversation. It ran on another agent harness then, so these exchanges are not in your own "
            f"history; you now run on {harness_name}. Only what was said is here, not the commands and their output: the "
            "files made then are in the workspace. Carry on from them as the same analyst.]")
    if left:
        head += f"\n\n({left} earlier turn{'s' if left != 1 else ''} left out for length.)"
    return head + "\n\n" + "\n\n".join(parts) + "\n\n[The user's new message:]\n\n"


def command_text(args_json: str) -> str:
    """A tool call's arguments as the command a person would recognise: the shell command, else the file path,
    else the raw arguments."""
    try:
        a = json.loads(args_json or "{}")
    except ValueError:
        return args_json or ""
    if isinstance(a, dict):
        for k in ("command", "cmd", "script"):
            if isinstance(a.get(k), str):
                return a[k]
        for k in ("path", "file_path", "filePath"):
            if isinstance(a.get(k), str):
                return a[k]
    return json.dumps(a, ensure_ascii=False)[:600]


def _round(v, n: int = 1):
    try:
        return round(float(v), n)
    except (TypeError, ValueError):
        return None


class Runtime:
    def __init__(self):
        self.state, self.detail = "stopped", ""
        self.desc: dict | None = None
        self.llama: subprocess.Popen | None = None
        self._llama_job = None                 # keeps the model server tied to this process (hostos.popen_tied)
        self.after_turn: list = []             # callables (sid, turn number, status), run when a turn has ended
        self.vision = False                    # the model server was started with its vision projector
        self.llama_external = False
        self.turn: Turn | None = None
        self.proxy_sig: tuple | None = None    # what the logging proxy was started with (upstream, key, prices, budgets)
        self.model_stamp: tuple | None = None  # see _model_stamp
        self.described_at = 0.0                # when LLMDyno was last asked how to run the model
        self.llama_args: list[str] | None = None   # the command line the model server was started with
        self._model_lock = threading.RLock()
        self.image: str | None = None          # the sandbox image in use
        self.mounted: Path | None = None       # the workspace the sandbox is running on
        self.queue: list[dict] = []            # messages waiting for the running turn to end (D-035), oldest first
        self.conv_info: dict[str, dict] = {}
        self.last_decode_tps: float | None = None
        self._lock = threading.RLock()
        self._tail_stop = threading.Event()
        self._tailer: threading.Thread | None = None
        self._gpu: tuple[float, dict | None] = (0.0, None)

    # ------------------------------------------------------------------ helpers
    def _set(self, state: str, detail: str = "") -> None:
        self.state, self.detail = state, detail

    def llama_host(self) -> str:
        """Where the model server listens: the loopback, or with Docker Engine on Linux the Docker bridge's gateway."""
        return ((self.desc or {}).get("server") or {}).get("host") or "127.0.0.1"

    def context_limit(self) -> int:
        return int(((self.desc or {}).get("profile") or {}).get("ctx") or 0)

    @property
    def proxy_logs(self) -> Path:
        return config.STATE / "runtime" / "proxy"

    def llm_upstream(self) -> str:
        """Where the LLM proxy forwards to. Tests point this at a scripted stand-in for the model."""
        override = config.env("LLM_UPSTREAM")
        if override:
            return override
        return self.desc.get("upstream") or f"http://host.docker.internal:{self.desc['server']['port']}"

    # ------------------------------------------------------------------ the model in use
    def _describe(self, profile: str, harness: str | None = None) -> dict:
        """How to run a profile with a harness (None: the default one), from LLMDyno. A cloud profile's answer carries
        the provider's key: it goes to the proxy and is scrubbed from everything else."""
        s = config.settings()
        try:                                             # a Vertex AI token is renewed just before it is used
            from . import models
            p = models.profile(profile)
            if p and p.get("kind") == "cloud" and p.get("provider"):
                models.renew_token(p["provider"])
        except Exception as e:
            print(f"[runtime] token renewal skipped: {type(e).__name__}: {e}", flush=True)
        try:
            from . import models
            extra = models.all_headers()
        except Exception:
            extra = {}
        try:
            from . import models
            keys = models.provider_keys()               # macOS, Linux: kept in the vault here, handed over in memory (models.py)
        except Exception as e:
            print(f"[runtime] the providers' keys could not be read from the vault: {type(e).__name__}: {e}", flush=True)
            keys = {}
        desc = llmdyno_bridge.ask("describe", {"profile": profile, "harness": harness or s["harness"], "session_id": SID, "proxy": sandbox.LLM_PROXY,
                                               "provider_headers": extra, **({"_keys": keys} if keys else {})})
        desc.setdefault("kind", "local")
        if desc.get("key"):
            redact.add_secret(desc["key"])
        return desc

    def _cloud(self) -> bool:
        return bool(self.desc) and self.desc.get("kind") == "cloud" and not config.env("LLM_UPSTREAM")

    def _proxy_signature(self) -> tuple:
        """What the logging proxy is started with. When any of it changes, the proxy is started again."""
        from . import models
        d = self.desc or {}
        if not self._cloud():
            return ("local", self.llm_upstream() if d else None)
        key = hashlib.sha256((d.get("key") or "").encode("utf-8")).hexdigest()[:16]
        return ("cloud", d.get("upstream"), d.get("api_style"), key, json.dumps(d.get("prices") or {}, sort_keys=True),
                json.dumps(models.ledgers_for_turn(d), sort_keys=True), json.dumps(d.get("extra_headers") or {}, sort_keys=True))

    def _start_llm_proxy(self) -> None:
        from . import models
        d = self.desc
        proxy_dir = llmdyno_bridge.paths()["proxy_dir"]
        cloud = self._cloud()
        sandbox.start_proxy(sandbox.LLM_PROXY, self.llm_upstream(), self.proxy_logs, proxy_dir, transcript=True,
                            api_style=(d.get("api_style") or "openai-chat") if cloud else "openai-chat",
                            key=d.get("key") if cloud else None, prices=d.get("prices") if cloud else None,
                            ledgers=models.ledgers_for_turn(d) if cloud else None, ledger_dir=d.get("ledger_dir") if cloud else None,
                            extra_headers=d.get("extra_headers") if cloud else None, local=not cloud,
                            publish=config.MODEL_PORT if cloud else None)
        self.proxy_sig = self._proxy_signature()

    def _model_stamp(self) -> tuple:
        """Everything outside the profile's name that decides how the model runs: when it differs from the stamp of
        the last look, LLMDyno is asked again (a key was replaced, a price or a setting changed, a new day began)."""
        from . import models
        s = config.settings()
        return (models.generation(), models.day_ledger(), s.get("daily_max_cost_usd"), s.get("thinking_budget_tokens"), s.get("vision"),
                s.get("harness"))

    def _llama_ours(self) -> bool:
        return self.llama is not None and self.llama.poll() is None

    def ensure_model(self, profile: str | None, say=None, harness: str | None = None) -> None:
        """Make `profile` (None: the default) the model that answers, as it is set now, with `harness` (None: the
        default) as the harness that runs the turn: load a local model, or point the proxy at a cloud one. Does
        nothing when that is already so. `say(text)` reports what takes time. Another harness alone does not reload
        the model; the sandbox image that goes with it is put in place by _ensure_image and _mount.

        A local model stays loaded while a chat runs on a cloud model: going back to it costs nothing."""
        from . import models
        ref = profile or config.settings().get("profile")
        if not ref:
            raise RuntimeNotReady("no model is chosen yet: choose one in the Studio under Models")
        hid = harness or config.settings().get("harness") or "pi"
        if config.env("LLM_UPSTREAM"):                  # tests: one scripted model stands in for all of them
            with self._model_lock:
                if self.desc and (self.desc.get("harness") or {}).get("id") != hid:
                    self.desc = self._describe(self.desc["profile"]["id"], hid)
            return
        with self._model_lock:
            cur = (self.desc or {}).get("profile") or {}
            cur_h = ((self.desc or {}).get("harness") or {}).get("id")
            stamp = self._model_stamp()
            cloud_now = self._cloud()
            fresh = time.time() - self.described_at < (1500 if cloud_now else 7 * 86400)     # a cloud key may be a token that expires
            up = True if cloud_now else (self._llama_ours() or (self.llama_external and self._llama_health()))
            if ref in (cur.get("id"), cur.get("name")) and cur_h == hid and self.model_stamp == stamp and fresh and up:
                return
            new = self._describe(ref, hid)
            why = models.blocked_reason(new)
            if why:
                raise RuntimeNotReady(why)
            changed = new["profile"]["id"] != cur.get("id")
            self.desc = new
            if new["kind"] == "local":
                serving = self._llama_ours() and self.llama_args == self._server_args()
                if not serving and not (self.llama_external and self._llama_health() and self._llama_model() == Path(new["profile"]["model_path"]).name):
                    if say and (changed or self._llama_ours()):
                        say(f"Loading {new['profile']['name']}" + (" (the model that was loaded is put away first)" if self._llama_ours() else "")
                            + ". This takes a moment.")
                    self._stop_llama()
                    self._start_llama()
            else:
                self.vision = True                      # a hosted model is asked; one that cannot read images says so
                if say and changed:
                    where = (new["profile"].get("provider") or {}).get("name") or "its provider"
                    if models.is_local_url(new.get("upstream") or ""):
                        say(f"This chat runs on {new['profile']['name']}, served by {where} on this computer.")
                    else:
                        say(f"This chat runs on {new['profile']['name']} at {where}: the conversation and what the analyst reads "
                            "are sent to that provider.")
            if self.proxy_sig != self._proxy_signature():
                self._start_llm_proxy()
            self.model_stamp, self.described_at = stamp, time.time()

    def _llama_model(self) -> str:
        try:
            return Path(httpx.get(f"http://{self.llama_host()}:{self.desc['server']['port']}/props", timeout=5).json().get("model_path", "")).name
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return ""

    def _stop_llama(self) -> None:
        proc, self.llama = self.llama, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(10)
            time.sleep(1.0)                             # the port and the video memory are given back a moment later
        self.llama_external = False
        self.llama_args = None

    # ------------------------------------------------------------------ lifecycle
    def start_async(self) -> None:
        with self._lock:
            if self.state in ("starting", "running", "stopping"):
                return
            self._set("starting", "preparing")
        threading.Thread(target=self._start, daemon=True, name="runtime-start").start()

    def _start(self) -> None:
        try:
            s = config.settings()
            if not s.get("profile") or not s.get("harness"):
                raise RuntimeNotReady("no model is chosen yet: choose one under Models, or `tharavu use \"<model>\"`")
            self._set("starting", "reading the launch settings from LLMDyno")
            self.desc = self._describe(s["profile"])
            if not sandbox.docker_version():
                raise RuntimeNotReady("Docker is not running: start Docker (Docker Desktop, or the docker service on "
                                      "Linux), then start the runtime again")
            image = self._ensure_image()
            if not config.env("LLM_UPSTREAM") and self.desc["kind"] == "local":
                self._start_llama()
            elif self.desc["kind"] == "cloud":
                self.vision = True
            self.model_stamp, self.described_at = self._model_stamp(), time.time()
            self._set("starting", "starting the sandbox")
            sandbox.remove_legacy()
            sandbox.ensure_network()
            proxy_dir = llmdyno_bridge.paths()["proxy_dir"]
            self._start_llm_proxy()
            sandbox.start_proxy(sandbox.EDGE, f"http://host.docker.internal:{config.AGENT_PORT}", self.proxy_logs,
                                proxy_dir, transcript=False)
            self.image = image
            sandbox.start_agent(image, workspace=config.DEFAULT_WORKSPACE)
            self.mounted = config.DEFAULT_WORKSPACE
            self.write_agent_files()
            self._start_tailer()
            self._set("running", "")
        except Exception as e:  # start-up has many moving parts; whatever fails is shown in the UI
            self._set("error", redact.scrub_text(f"{type(e).__name__}: {e}")[:800])

    def _ensure_image(self, say=None) -> str:
        """The sandbox image for the harness in use, built from LLMDyno's harness image the first time (a few
        minutes). At start-up that is the runtime's state; for a chat that switches harness, `say(text)` tells it."""
        h = self.desc["harness"]
        tag = f"tharavu-agent:{h['id']}-{h['version']}"
        if sandbox.image_exists(tag):
            return tag
        legacy = f"localda-agent:{h['id']}-{h['version']}"       # the same image, built before 0.5 under the old name
        if sandbox.image_exists(legacy) and sandbox.sh(["docker", "tag", legacy, tag], timeout=60).returncode == 0:
            sandbox.sh(["docker", "rmi", legacy], timeout=60)      # only the old name goes: the image keeps the new one
            return tag
        if not sandbox.image_exists(h["image"]):
            raise RuntimeNotReady(f"LLMDyno's harness image {h['image']} is missing: run `llmdyno setup`")
        if say:
            say(f"Preparing the sandbox for {h['name']}: this is done once, and takes a few minutes.")
        else:
            self._set("starting", f"building the sandbox image for {h['name']} (a few minutes, once)")
        r = sandbox.build_agent_image(tag, h["image"])
        if r.returncode != 0:
            raise RuntimeNotReady("building the sandbox image failed: " + (r.stderr or r.stdout).strip()[-500:])
        return tag

    def _llama_health(self) -> bool:
        try:
            r = httpx.get(f"http://{self.llama_host()}:{self.desc['server']['port']}/health", timeout=3)
            return r.status_code == 200 and r.json().get("status") == "ok"
        except (httpx.HTTPError, ValueError):
            return False

    def projector(self) -> Path | None:
        """The vision projector that belongs to the selected model, when it has been downloaded next to it
        (`tharavu vision`, da_server/vision.py)."""
        try:
            folder = Path(self.desc["profile"]["model_path"]).parent
        except (KeyError, TypeError):
            return None
        return next((folder / n for n in ("mmproj-F16.gguf", "mmproj-BF16.gguf") if (folder / n).exists()), None)

    def _server_args(self) -> list[str]:
        """LLMDyno's launch arguments for the profile, plus what this application adds on top (D-024, D-029):
        a ceiling on thinking per response, and the model's own vision projector kept on the CPU so that reading
        an image costs no VRAM."""
        args = list(self.desc["server"]["args"])
        s = config.settings()
        try:
            budget = int(s.get("thinking_budget_tokens"))
        except (TypeError, ValueError):
            budget = -1
        if budget >= 0 and "--reasoning-budget" not in args:
            args += ["--reasoning-budget", str(budget), "--reasoning-budget-message",
                     "Thinking budget used up. Decide now and act."]
        proj = self.projector() if s.get("vision") != "off" else None
        self.vision = proj is not None
        if proj is not None:
            args = [a for a in args if a != "--no-mmproj"] + ["--mmproj", str(proj), "--no-mmproj-offload"]
        return args

    def _start_llama(self) -> None:
        srv, port = self.desc["server"], self.desc["server"]["port"]
        want = Path(self.desc["profile"]["model_path"]).name
        if self._llama_health():
            try:
                loaded = Path(httpx.get(f"http://{self.llama_host()}:{port}/props", timeout=5).json().get("model_path", "")).name
            except (httpx.HTTPError, ValueError):
                loaded = ""
            if loaded == want:
                self.llama_external = True                    # already serving the right model: use it, do not own it
                return
            raise RuntimeNotReady(f"another model server is already running on port {port} "
                                  f"({loaded or 'unknown model'}): is an LLMDyno benchmark in progress?")
        log = config.STATE / "logs" / "llama-server.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        logf = open(log, "a", encoding="utf-8", errors="replace")
        args = self._server_args()
        logf.write(f"\n==== {time.ctime()} {' '.join(args)}\n")
        logf.flush()
        # tied to this process: a server that is killed must not leave the model on the GPU (hostos.popen_tied)
        self.llama, self._llama_job = hostos.popen_tied(args, stdout=logf, stderr=subprocess.STDOUT)
        self.llama_external = False
        self.llama_args = args
        t0 = time.time()
        try:
            while time.time() - t0 < 900:
                if self.llama.poll() is not None:
                    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
                    raise RuntimeNotReady("the model server exited while loading: " + " | ".join(tail)[-600:])
                if self._llama_health():
                    return
                # while the runtime starts this is its state; when a chat switches models it is only a remark
                self.detail = f"loading the model ({int(time.time() - t0)} s)"
                time.sleep(1.0)
            raise RuntimeNotReady("the model server did not become ready within 15 minutes")
        finally:
            if self.state == "running":
                self.detail = ""

    def stop(self) -> None:
        with self._lock:
            if self.state == "stopped":
                return
            self._set("stopping", "")
            self.queue.clear()                 # nothing waits for a runtime that is going away
        if self.turn is not None:
            self.stop_turn(self.turn.sid)
        self._tail_stop.set()
        try:
            sandbox.stop_all()
        finally:
            self.mounted = None
            self.proxy_sig = self.model_stamp = self.llama_args = None
            proc, self.llama = self.llama, None
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(30)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self._set("stopped", "")

    def signs_its_reasoning(self) -> bool:
        """Does the model in use sign its reasoning and want the conversation back unchanged (thinking.py)?"""
        return bool(self.desc) and self.desc.get("kind") == "cloud" and (self.desc.get("profile") or {}).get("thinking") == "adaptive"

    def write_agent_files(self, sid: str | None = None) -> str | None:
        """The agent's standing instructions. Harnesses read AGENTS.md from the working directory on every turn.
        Besides the routing guide it carries what makes a chat start informed: the user's standing notes, the map
        of the data sources, and whatever this chat is set to remember (guides.standing).

        For a model that signs its reasoning the chat keeps the instructions it began with, and what has changed since
        is returned as a note to go with the user's message (thinking.py says why)."""
        text = ("<!-- Generated by Tharavu Labs before every turn from da_server/guides.py. Edits here are overwritten; "
                "put your own standing notes in notes/README.md. -->\n\n" + guides.standing(sid))
        note = None
        if sid and self.signs_its_reasoning():
            from . import thinking
            text, note = thinking.standing_for(config.SANDBOX_HOME / sid / ".turn", text)
        names = ["AGENTS.md"] + ([ALIAS_FILES[self.desc["harness"]["id"]]] if self.desc and self.desc["harness"]["id"] in ALIAS_FILES else [])
        for name in names:
            target = config.WORKSPACE / name
            try:
                same = target.read_bytes() == text.encode("utf-8")
            except OSError:
                same = False
            if not same:              # unchanged text is left alone: rewriting it would only cost the prompt cache
                target.write_text(text, encoding="utf-8", newline="\n")
        return note

    # ------------------------------------------------------------------ transcript tailer
    def _start_tailer(self) -> None:
        self._tail_stop = threading.Event()
        self._tailer = threading.Thread(target=self._tail, args=(self._tail_stop,), daemon=True, name="transcript-tail")
        self._tailer.start()

    def _tail(self, stop: threading.Event) -> None:
        path = self.proxy_logs / "llm_transcript.jsonl"
        pos = path.stat().st_size if path.exists() else 0
        buf = b""
        while not stop.is_set():
            try:
                size = path.stat().st_size if path.exists() else 0
                if size < pos:
                    pos, buf = 0, b""
                if size > pos:
                    with open(path, "rb") as f:
                        f.seek(pos)
                        chunk = f.read()
                    pos += len(chunk)
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for line in lines:
                        if not line.strip():
                            continue
                        try:
                            rec = json.loads(line)
                        except ValueError:
                            continue
                        turn = self.turn
                        if turn is not None:
                            try:
                                turn.on_transcript(rec)
                            except Exception as e:  # a malformed record must not stop the stream
                                print(f"[runtime] transcript record skipped: {type(e).__name__}: {e}", flush=True)
                else:
                    time.sleep(0.04)
            except OSError:
                time.sleep(0.2)

    # ------------------------------------------------------------------ turns
    def send(self, sid: str, text: str, attachments: list[str] | None = None) -> int:
        with self._lock:
            if self.state != "running":
                raise RuntimeNotReady("the runtime is not running")
            if self.turn is not None:
                raise Busy("a turn is already running")
            meta = store().get(sid)
            number = int(meta["turns"]) + 1
            block, shown = "", []
            if attachments:
                from . import uploads
                try:
                    block, found = uploads.prompt_block(meta.get("workspace") or "main", attachments)
                    shown = [uploads.public(r) for r in found]
                except Exception as e:                        # an attachment that cannot be described is not sent along
                    print(f"[runtime] attachments skipped: {type(e).__name__}: {e}", flush=True)
            turn = Turn(self, sid, number, text, prompt=text + block)
            self.turn = turn
        patch = {"status": "running", "turns": number}
        if meta.get("auto_title") and number == 1:
            first = " ".join(text.split())
            patch.update(title=first[:64] + ("…" if len(first) > 64 else ""), auto_title=False)
        store().update(sid, **patch)
        turn.emit("turn_start", turn=number, text=text, **({"attachments": shown} if shown else {}))
        threading.Thread(target=self._run_turn, args=(turn,), daemon=True, name=f"turn-{sid}-{number}").start()
        return number

    # One model on one GPU answers one chat at a time (D-035: a second simultaneous chat would either halve each
    # chat's context or push the model out of video memory). So a message sent while a turn is running waits.
    def submit(self, sid: str, text: str, attachments: list[str] | None = None) -> dict:
        """Start the turn now, or queue the message. Returns {"turn": n} or {"queued": id, "position": k}."""
        with self._lock:
            if self.state != "running":
                raise RuntimeNotReady("the runtime is not running")
            if self.turn is None and not self.queue:
                return {"turn": self.send(sid, text, attachments)}
            if len(self.queue) >= MAX_QUEUE:
                raise Busy(f"{MAX_QUEUE} messages are already waiting; let some finish first")
            store().get(sid)
            item = {"id": "q_" + secrets.token_hex(4), "session": sid, "text": text, "at": time.time(),
                    "attachments": list(attachments or [])}
            self.queue.append(item)
            return {"queued": item["id"], "position": len(self.queue)}

    def cancel_queued(self, qid: str | None = None, sid: str | None = None) -> int:
        """Take one waiting message out of the queue, or all of a chat's. Returns how many were removed."""
        with self._lock:
            keep = [q for q in self.queue if not ((qid and q["id"] == qid) or (sid and q["session"] == sid))]
            removed = len(self.queue) - len(keep)
            self.queue = keep
        return removed

    def _start_next(self) -> None:
        """Called when a turn has ended: start the oldest waiting message whose chat still exists."""
        while True:
            with self._lock:
                if self.turn is not None or not self.queue or self.state != "running":
                    return
                item = self.queue.pop(0)
                try:
                    self.send(item["session"], item["text"], item.get("attachments"))
                    return
                except KeyError:                              # its chat was deleted while it waited
                    continue
                except (Busy, RuntimeNotReady):               # something else got in first: keep its place
                    self.queue.insert(0, item)
                    return

    @staticmethod
    def harness_turns(sid: str, number: int) -> dict[int, str]:
        """Which harness ran each earlier turn of a chat that reached the model: {turn: harness id}. Each harness keeps
        its own history of the chat in the chat's home, so this says what a harness has seen. A chat from before
        harnesses per chat ran every turn on the default harness."""
        turn_dir = config.SANDBOX_HOME / sid / ".turn"
        try:
            rec = json.loads((turn_dir / "harnesses.json").read_text(encoding="utf-8"))
            return {int(k): str(v) for k, v in (rec.get("by_turn") or {}).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        if (turn_dir / "started").exists():
            default = config.settings().get("harness") or "pi"
            return {n: default for n in range(1, number)}
        return {}

    @staticmethod
    def _record_harness(sid: str, number: int, hid: str) -> None:
        turn_dir = config.SANDBOX_HOME / sid / ".turn"
        by_turn = Runtime.harness_turns(sid, number)
        by_turn[number] = hid
        (turn_dir / "harnesses.json").write_text(json.dumps({"by_turn": {str(k): v for k, v in sorted(by_turn.items())}}),
                                                 encoding="utf-8")
        (turn_dir / "started").write_text(str(time.time()), encoding="utf-8")

    def _catch_up(self, sid: str, number: int) -> tuple[bool, list[int]]:
        """For the harness in use: is this its first turn in the chat, and which earlier turns did another harness
        run since its last one (they are not in its history, and are handed to it with the message)?"""
        hid = self.desc["harness"]["id"]
        by_turn = self.harness_turns(sid, number)
        mine = [n for n, h in by_turn.items() if h == hid]
        last = max(mine, default=0)
        return not mine, sorted(n for n, h in by_turn.items() if h != hid and last < n < number)

    def _prepare_home(self, sid: str, text: str, first: bool | None = None) -> tuple[str, dict]:
        h = self.desc["harness"]
        home_in = f"/sessions/{sid}"
        host = config.SANDBOX_HOME / sid

        def fit(s: str) -> str:
            return s.replace(h["home"], home_in).replace(SID, sid)

        files = dict(h["files"])
        if h["id"] in HARNESS_SETTINGS:
            rel, over = HARNESS_SETTINGS[h["id"]]
            try:
                files[rel] = json.dumps(_merge(json.loads(files.get(rel) or "{}"), over), indent=2)
            except ValueError:                        # not JSON after all: LLMDyno's file as it is
                pass
        for rel, content in files.items():
            f = host / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(fit(content), encoding="utf-8", newline="\n")
        turn_dir = host / ".turn"
        turn_dir.mkdir(parents=True, exist_ok=True)
        (turn_dir / "prompt.txt").write_text(text, encoding="utf-8", newline="\n")
        if first is None:
            first = not (turn_dir / "started").exists()
        cmd = fit(h["command_first"] if first else h["command_continue"])
        script = ("#!/bin/bash\n"
                  'export PROMPT="$(cat "$HOME/.turn/prompt.txt")"\n'
                  "cd /workspace\n"
                  'echo $$ > "$HOME/.turn/pid"\n'
                  f"exec {cmd}\n")
        (turn_dir / "run.sh").write_text(script, encoding="utf-8", newline="\n")
        env = {"HOME": home_in, **{k: fit(str(v)) for k, v in (h.get("env") or {}).items()}}
        return home_in, env

    def _mount(self, workspace: Path, image: str | None = None) -> None:
        """Put the sandbox on this workspace, from this image (None: the one in use). The container is started again
        when the chat's workspace or harness is not the one it is running on (a second or two; the harnesses' own
        histories live in /sessions and are untouched)."""
        workspace = Path(workspace).resolve()
        image = image or self.image
        if self.mounted is not None and Path(self.mounted).resolve() == workspace and image == self.image:
            return
        if not image:
            raise RuntimeNotReady("the sandbox image is not known yet")
        config.ensure_layout(workspace)
        sandbox.start_agent(image, workspace=workspace)
        self.image, self.mounted = image, workspace

    def _run_turn(self, turn: Turn) -> None:
        from . import workspaces
        with workspaces.use(workspaces.of_session(turn.sid)):      # everything this turn touches is its chat's workspace
            self._run_turn_in(turn)

    def _run_turn_in(self, turn: Turn) -> None:
        sid, status, error = turn.sid, "done", None
        out_dir = store().folder / sid
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path, err_path = out_dir / f"turn_{turn.number}.out.log", out_dir / f"turn_{turn.number}.err.log"
        try:
            context.begin(sid, turn.number, turn.watch)
            from . import plans, workspaces
            wid = workspaces.of_session(sid)
            if not workspaces.exists(wid):
                raise RuntimeNotReady("this chat's workspace was deleted: choose another workspace for the chat "
                                      "(the chat's menu in the Studio), then send the message again")
            # the chat's model and harness, or the defaults: loaded or switched to before the harness starts, and the
            # sandbox put on the chat's workspace with the harness's image
            meta = store().get(sid)
            say = lambda text: turn.emit("notice", turn=turn.number, level="info", text=text)  # noqa: E731
            self.ensure_model(meta.get("model"), say=say, harness=meta.get("harness"))
            self._mount(workspaces.path(wid), self._ensure_image(say))
            turn.watch.t0 = turn.watch.last_activity = time.time()        # loading a model is not the analyst's time
            turn.stats["context_limit"] = self.context_limit()
            h = self.desc["harness"]
            turn.emit("model", turn=turn.number, name=self.desc["profile"]["name"], kind=self.desc["kind"],
                      provider=((self.desc["profile"].get("provider") or {}).get("name") if self.desc["kind"] == "cloud" else None),
                      harness=h.get("name") or h["id"])
            plans.clear_if_finished(sid)
            self._size(turn)
            note = self.write_agent_files(sid)       # picks up edits to notes/README.md and restores a deleted AGENTS.md
            if note:                                  # the instructions changed mid-chat on a model that signs its reasoning
                turn.emit("notice", turn=turn.number, level="info", text="The analyst's standing instructions have changed since this conversation "
                          "began (a definition, something remembered, the data map or your notes). On this model they are passed on with your message "
                          "instead of being rewritten, so that its earlier reasoning stays valid.")
            first, missed = self._catch_up(sid, turn.number)
            earlier = handover_text(sid, missed, h.get("name") or h["id"]) if missed else ""
            if earlier:
                turn.emit("notice", turn=turn.number, level="info", text=f"This chat now runs on {h.get('name') or h['id']}, which keeps a "
                          f"history of its own: what was asked and answered in the {len(missed)} turn{'s' if len(missed) != 1 else ''} it "
                          "was not part of was handed to it with your message (not the commands and their output; the files are in the workspace).")
            home_in, env = self._prepare_home(sid, earlier + turn.prompt + ("\n\n" + note if note else ""), first)
            for attempt in (1, 2):
                with open(out_path, "ab" if attempt > 1 else "wb") as out, open(err_path, "ab" if attempt > 1 else "wb") as err:
                    # setsid gives the harness its own process group, so Stop can signal the whole tree. --wait is
                    # essential: without it setsid forks and returns at once, and `docker exec` would report the turn
                    # finished while the harness is still working.
                    turn.proc = sandbox.popen_in_agent(["setsid", "--wait", "bash", f"{home_in}/.turn/run.sh"], env, out, err)
                    last_tick = 0.0
                    while turn.proc.poll() is None:
                        if time.time() - last_tick >= 1.0:        # the brakes: limits, loops, stuck tools (watchdog.py)
                            last_tick = time.time()
                            self._watch(turn)
                        if turn.stop_requested.is_set():
                            self._kill_turn(home_in)
                            try:
                                turn.proc.wait(15)
                            except subprocess.TimeoutExpired:
                                self._kill_turn(home_in, hard=True)
                                turn.proc.wait(10)
                            break
                        time.sleep(0.15)
                code = turn.proc.returncode
                time.sleep(0.6)                                   # let the tailer drain the last transcript lines
                # What the brakes told the user in the turn's last second. They are read once a second while the
                # harness runs; a turn that ended sooner after a limit was reached (the analyst wrapped up at once)
                # stopped without its reason ever being shown (found on a fast Linux machine, CI, 2026-12-01).
                for level, text in turn.watch.take_notices():
                    turn.emit("notice", turn=turn.number, level=level, text=text)
                # The provider would not take back the model's earlier reasoning (thinking.py): set those notes aside
                # in the harness's history and send the message once more. What was said and done is all still there.
                from . import thinking
                if attempt == 1 and not turn.stop_requested.is_set() and not turn.answered and thinking.refused_for_its_notes(turn.model_error):
                    n = thinking.forget(config.SANDBOX_HOME / sid, (self.desc.get("harness") or {}).get("id") or "")
                    if n:
                        turn.model_error = None
                        turn.emit("notice", turn=turn.number, level="info", text="The model would not take back its own reasoning notes from earlier in "
                                  "this conversation (something they were written under has changed since). They were set aside and your message was "
                                  "sent again: everything that was said and done is still there.")
                        continue
                break
            if turn.stop_requested.is_set():
                status = "stopped"
                if turn.stop_reason:
                    error = f"Stopped by the watchdog: {turn.stop_reason}."
            elif turn.stats["requests"] == 0:
                status, error = "error", self._failure_text(out_path, err_path, code) or \
                    "the agent exited without contacting the model"
            elif turn.model_error and not turn.answered:      # every request was refused: that is not an answer
                status, error = "error", refusal_text(turn.model_error, self.desc)
            elif code not in (0, None) and not turn.last_text:
                status, error = "error", self._failure_text(out_path, err_path, code)
            elif not turn.answered and not turn.last_text:
                # Requests went out and nothing came back, and the harness still ended "well" (CI on Linux,
                # 2026-12-01: the model server had died, the turn showed as done with an empty answer).
                down = (self.desc or {}).get("kind") == "local" and not config.env("LLM_UPSTREAM") and not self._llama_health()
                status, error = "error", (f"the model did not answer any of the {turn.stats['requests']} request(s)"
                                          + ("; its server is not running: Stop runtime, then Start" if down else ""))
            if turn.stats["requests"]:
                self._record_harness(sid, turn.number, h["id"])
        except RuntimeNotReady as e:                           # it may not start: a limit reached, no model chosen
            status, error = "error", str(e)[:1].upper() + str(e)[1:]
        except Exception as e:
            status, error = "error", f"{type(e).__name__}: {e}"
        finally:
            for a in self._artifacts(turn.started):
                turn.emit("artifact", turn=turn.number, **a)
            fields = {"turn": turn.number, "status": status, "wall_s": round(time.time() - turn.started, 1),
                      "stats": turn.stats}
            if error:
                fields["error"] = redact.scrub_text(error)[:1200]
            turn.emit("turn_end", **fields)
            before = store().get(sid)
            store().update(sid, status="error" if status == "error" else "idle",
                           last_text=(turn.last_text or before.get("last_text") or "")[:240],
                           cost_usd=round(float(before.get("cost_usd") or 0) + float(turn.stats.get("cost_usd") or 0), 6))
            context.end()
            self.turn = None
            for hook in list(self.after_turn):                # memory summaries and the like; never fatal
                try:
                    hook(sid, turn.number, status)
                except Exception as e:
                    print(f"[runtime] after-turn hook failed: {type(e).__name__}: {e}", flush=True)
            self._start_next()                                # whoever has been waiting goes next

    def _size(self, turn: Turn) -> None:
        """Size the request before work starts (one token from the model, or a small trained model once that
        decision has gone live) and fit the turn's soft limits to it."""
        if not config.settings().get("size_requests", True):
            return
        try:
            from . import decisions
            s = decisions.size_request(turn.text)
        except Exception as e:
            print(f"[runtime] request sizing failed: {type(e).__name__}: {e}", flush=True)
            return
        if s:
            turn.watch.resize(s["size"], s["confidence"])
            turn.emit("sized", turn=turn.number, size=s["size"], confidence=s["confidence"], by=s["by"])

    def _model_busy(self) -> bool:
        """Is the local model server working on a request right now? On a computer without a GPU reading a turn's
        first request can take minutes with nothing streamed back (5 minutes for 3,800 tokens on a 4-core machine,
        found by the CPU run in CI, 2026-12-01), and the stall rule took that for a model that had stopped answering."""
        d = self.desc or {}
        if d.get("kind") != "local" or config.env("LLM_UPSTREAM"):
            return False
        try:
            r = httpx.get(f"http://{self.llama_host()}:{d['server']['port']}/slots", timeout=3)
            slots = r.json() if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False
        return any(isinstance(s, dict) and (s.get("is_processing") or s.get("state") == 1) for s in slots)

    def _watch(self, turn: Turn) -> None:
        """One tick of the turn's brakes: pass on what the watchdog decided."""
        w = turn.watch
        now = time.time()
        if now - turn._busy_asked >= 10:                 # a model still reading or writing is not a stall
            turn._busy_asked = now
            if self._model_busy():
                w.activity()
        try:
            reason = w.tick(sandbox.processes)
        except Exception as e:                                # the brakes must never be what breaks a turn
            print(f"[runtime] watchdog tick failed: {type(e).__name__}: {e}", flush=True)
            return
        for level, text in w.take_notices():
            turn.emit("notice", turn=turn.number, level=level, text=text)
        for t in w.take_kills():
            sandbox.kill_group(t["pgid"])
        if reason and not turn.stop_requested.is_set():
            turn.stop_reason = reason
            turn.emit("notice", turn=turn.number, level="error", text=f"The turn is being stopped: {reason}.")
            turn.stop_requested.set()

    def kill_process(self, pgid: int) -> bool:
        """End one running tool call (the Studio's stop button next to a process)."""
        turn = self.turn
        if turn is None or not any(p["pgid"] == pgid for p in turn.watch.procs):
            return False
        turn.emit("notice", turn=turn.number, level="warn", text="A running command was ended from the Studio.")
        return sandbox.kill_group(pgid)

    def _kill_turn(self, home_in: str, hard: bool = False) -> None:
        """Stop everything the turn started. Harnesses run tools in process groups of their own, so signalling the
        harness's group is not enough. The container runs one turn at a time and its PID 1 is just `sleep
        infinity`, so `kill -- -1` (every process except PID 1 and the caller) is exactly the turn."""
        sig = "KILL" if hard else "TERM"
        sandbox.exec_in_agent(["bash", "-c", f"kill -s {sig} -- -1 2>/dev/null; sleep 1.5; kill -s KILL -- -1 2>/dev/null; true"],
                              timeout=20)

    @staticmethod
    def _failure_text(out_path: Path, err_path: Path, code) -> str:
        tail = ""
        for p in (err_path, out_path):
            try:
                lines = [ln for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            except OSError:
                lines = []
            if lines:
                tail = " | ".join(lines[-6:])[-900:]
                break
        return f"the agent exited with code {code}" + (f": {tail}" if tail else "")

    def stop_turn(self, sid: str) -> bool:
        turn = self.turn
        if turn is None or turn.sid != sid:
            return False
        turn.stop_requested.set()
        return True

    def _artifacts(self, since: float) -> list[dict]:
        found = []
        for root, dirs, files in os.walk(config.WORKSPACE):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for name in files:
                p = Path(root) / name
                if name.startswith(".") or name in ("AGENTS.md", "QWEN.md", "CRUSH.md"):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_mtime >= since - 1 and st.st_size > 0:
                    found.append((st.st_mtime, {"path": config.rel(p), "kind": artifact_kind(p), "bytes": st.st_size}))
        found.sort(key=lambda x: x[0])
        return [a for _, a in found[-40:]]

    # ------------------------------------------------------------------ status
    def gpu(self) -> dict | None:
        now = time.time()
        if now - self._gpu[0] < 2.5:
            return self._gpu[1]
        info = None
        try:
            r = sandbox.sh(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                            "--format=csv,noheader,nounits"], timeout=5)
            if r.returncode == 0 and r.stdout.strip():
                name, used, total, util = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
                info = {"name": name, "vram_used_mib": int(float(used)), "vram_total_mib": int(float(total)),
                        "util_pct": int(float(util))}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            info = None
        self._gpu = (now, info)
        return info

    def status(self) -> dict:
        s = config.settings()
        d = self.desc or {}
        prof, harness = d.get("profile") or {}, d.get("harness") or {}
        cloud = d.get("kind") == "cloud"
        llama_up = bool(d) and (bool(config.env("LLM_UPSTREAM")) or cloud or self._llama_health()) \
            if self.state == "running" else False
        box = sandbox.status() if self.state in ("running", "starting", "error") else {}
        docker = sandbox.docker_version() if self.state != "running" else "running"
        services = [
            {"id": "docker", "label": "Docker", "state": "up" if docker else "down", "detail": docker or "not running"},
            {"id": "llama", "label": "Model" if cloud else "Model server",
             "state": "up" if llama_up else ("starting" if self.state == "starting" else "down"),
             "detail": ((prof.get("provider") or {}).get("name") or "cloud") + " (cloud)" if cloud
             else (f"{self.llama_host()}:{(d.get('server') or {}).get('port', '')}" if d else "")},
            {"id": "sandbox", "label": "Agent sandbox",
             "state": "up" if box.get(sandbox.AGENT) == "running" else ("starting" if self.state == "starting" else "down"),
             "detail": "offline network, workspace only" if box.get(sandbox.AGENT) == "running" else ""},
        ]
        return {
            "ready": self.state == "running", "runtime": self.state, "runtime_detail": self.detail,
            "model": {"name": f"{prof.get('model', '')}".strip() or None, "profile": prof.get("name") or s.get("profile"),
                      "profile_id": prof.get("id"), "kind": d.get("kind") or "local",
                      "provider": (prof.get("provider") or {}).get("name") if cloud else None,
                      "ctx": prof.get("ctx"), "loaded": llama_up, "decode_tps": self.last_decode_tps},
            "harness": {"id": harness.get("id") or s.get("harness"), "name": harness.get("name"),
                        "version": harness.get("version")},
            "services": services, "gpu": self.gpu(), "workspace": config.WORKSPACE.as_posix(),
            "busy_session": self.turn.sid if self.turn else None,
            # messages waiting their turn, oldest first
            "queue": [{"id": q["id"], "session": q["session"], "text": q["text"][:400], "at": q["at"],
                       "attachments": len(q.get("attachments") or [])} for q in list(self.queue)],
            # the running turn's clock, its tool processes and whether the watchdog is winding it down
            "turn": self.turn.watch.snapshot() if self.turn else None,
            "vision": self.vision,
        }


_runtime: Runtime | None = None


def runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = Runtime()
        try:                                             # a finished turn is remembered (memory.py)
            from . import memory
            _runtime.after_turn.append(memory.on_turn_end)
        except Exception as e:
            print(f"[runtime] memory is not available: {type(e).__name__}: {e}", flush=True)
    return _runtime
