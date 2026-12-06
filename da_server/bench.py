"""Benchmarks from the Studio (R-023): a quick fit before anything is downloaded, and a full benchmark of models ×
harnesses on the analyst's own benchmarks, run by LLMDyno.

* **Quick fit** (`quick_fit`): this machine's specs and, for LLMDyno's recommended models, the largest quantisation
  that fits the graphics card at the context asked for, with the speed LLMDyno projects. Reads model headers only.
  The estimate counts the video memory that is free: the Studio's own model is put away first, or it would be
  measured against what is left.
* **Full benchmark** (`start`): an LLMDyno plan of the chosen models × harnesses × benchmarks. It runs its own model
  server and sandboxes, so the Studio's runtime is stopped first (one model on the card) and started again when the
  plan ends, if it was running. One benchmark at a time. Progress and the leaderboard come from the plan.

The benchmarks default to the two that decided the Studio's model (ledger/MODEL_SELECTION): `da_branch_analytics`
(several sources, SQL and Python, a chart and findings, hidden tests) and `t4_data_ml` (a churn model).
"""
from __future__ import annotations

import json
import threading
import time

from . import config, llmdyno_bridge

BENCHMARKS = ("da_branch_analytics", "t4_data_ml")
_lock = threading.RLock()
_job: dict | None = None


def _file():
    return config.STATE / "bench.json"


def _save(job: dict) -> None:
    keep = {k: v for k, v in job.items() if k != "proc"}
    _file().write_text(json.dumps(keep, indent=1), encoding="utf-8")


def _load() -> dict | None:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------- quick fit
def quick_fit(ctx: int = 65536, limit: int = 6, free_gpu: bool = True) -> dict:
    """What fits this machine (see the module text). `free_gpu`: put the Studio's model away first, so that the
    whole card is counted."""
    from .runtime import runtime
    rt = runtime()
    note = None
    if free_gpu and rt.state == "running" and rt.turn is None and rt._llama_ours():
        rt._stop_llama()
        note = "The Studio's model was put away to measure the whole card; it loads again with the next message."
    elif rt._llama_ours():
        note = "The Studio's model is loaded, so the fit is measured against the memory it leaves free."
    out = llmdyno_bridge.ask("quick_fit", {"ctx": ctx, "limit": limit}, timeout=600)
    out["note"] = note
    out["ctx"] = ctx
    return out


# ---------------------------------------------------------------------------------------------- full benchmark
def start(profiles: list[str], harnesses: list[str] | None = None, benchmarks: list[str] | None = None, iterations: int = 1,
          name: str | None = None) -> dict:
    """Start a full benchmark. Refused while one runs, while a chat's turn runs, or with nothing to run."""
    global _job
    from .runtime import runtime
    if not profiles:
        raise ValueError("choose at least one model")
    harnesses = list(harnesses or ["pi"])
    unknown = [h for h in harnesses if h not in config.CHAT_HARNESSES]
    if unknown:
        raise ValueError(f"no such harness: {', '.join(unknown)}")
    with _lock:
        cur = status()
        if cur and cur["state"] == "running":
            raise ValueError("a benchmark is already running: wait for it, or cancel it")
        rt = runtime()
        if rt.turn is not None:
            raise ValueError("a conversation is working: start the benchmark when it has finished")
        was_running = rt.state == "running"
        if was_running:
            rt.stop()                                   # the plan runs its own model server on the same card
        log = config.STATE / "logs" / f"bench_{int(time.time())}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        req = {"profiles": profiles, "harnesses": harnesses, "benchmarks": list(benchmarks or BENCHMARKS),
               "iterations": int(iterations), "name": name or f"Tharavu Labs · {time.strftime('%d %b %H:%M')}"}
        proc = llmdyno_bridge.start("bench", req, log)
        _job = {"state": "running", "started": time.time(), "log": str(log), "request": req, "restart_runtime": was_running,
                "plan_id": None, "pid": proc.pid, "proc": proc}
        _save(_job)
    threading.Thread(target=_follow, args=(_job,), daemon=True, name="bench-follow").start()
    return public(_job)


def _plan_id_from(log: str) -> str | None:
    try:
        for line in open(log, encoding="utf-8", errors="replace"):
            if line.startswith('{"plan_id"'):
                return json.loads(line)["plan_id"]
    except OSError:
        pass
    return None


def _follow(job: dict) -> None:
    """Wait for the plan's process; then start the Studio's runtime again if the benchmark stopped it."""
    proc = job["proc"]
    while proc.poll() is None:
        if not job.get("plan_id"):
            job["plan_id"] = _plan_id_from(job["log"])
            if job["plan_id"]:
                _save(job)
        time.sleep(2)
    job["plan_id"] = job.get("plan_id") or _plan_id_from(job["log"])
    try:
        last = [ln for ln in open(job["log"], encoding="utf-8", errors="replace") if ln.startswith("{")][-1]
        res = json.loads(last)
    except (OSError, IndexError, ValueError):
        res = {}
    if job.get("restart_runtime"):          # before the job says it ended, so whoever sees "done" finds it starting
        from .runtime import runtime
        runtime().start_async()
    job["error"] = None if res.get("ok") else (res.get("error") or "the benchmark ended without results; see its log")
    job["ended"] = time.time()
    job["state"] = "done" if res.get("ok") else ("cancelled" if job.get("cancelled") else "failed")
    _save(job)


def public(job: dict) -> dict:
    return {k: job.get(k) for k in ("state", "started", "ended", "plan_id", "request", "error", "restart_runtime")}


def status() -> dict | None:
    """The benchmark that runs or ran last: its state, and the plan's progress and leaderboard when there is a plan."""
    with _lock:
        job = _job or _load()
    if not job:
        return None
    out = public(job)
    if job.get("state") == "running" and _job is None:          # the Studio was restarted while a plan ran
        out["state"] = "unknown"
    pid = job.get("plan_id") or _plan_id_from(job.get("log") or "")
    if pid:
        try:
            out["plan"] = llmdyno_bridge.ask("plan_status", {"plan_id": pid}, timeout=120)
        except llmdyno_bridge.LLMDynoError as e:
            out["plan_error"] = str(e)
    return out


def cancel() -> bool:
    with _lock:
        job = _job
    if not job or job.get("state") != "running":
        return False
    job["cancelled"] = True
    if job.get("plan_id"):
        try:
            llmdyno_bridge.ask("plan_cancel", {"plan_id": job["plan_id"]}, timeout=120)
            return True
        except llmdyno_bridge.LLMDynoError:
            pass
    proc = job.get("proc")
    if proc and proc.poll() is None:
        proc.terminate()
    return True
