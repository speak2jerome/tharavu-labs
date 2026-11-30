"""What would two chats at the same time cost? Measured, not assumed (ledger D-035, R-007 item 1).

    .venv\\Scripts\\python.exe scripts\\measure_parallel.py            (the Studio's runtime must be stopped: it needs the GPU)

Starts llama-server by hand in three configurations and measures video memory and decode speed for one request
alone and for two at once:

  A  --parallel 1, 64k context            what the Studio runs
  B  --parallel 2, 64k context in total   two chats at once, 32k each
  C  --parallel 2, 128k context in total  two chats at once, 64k each

Writes docs/evidence/parallel.json and prints a table.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
PORT = 18755                       # not the Studio's port (18180) and not the tests' stand-in model (18181)
PROMPT = ("You are a data analyst. Explain, in about 250 words, how to check a join between a transactions table and "
          "a branch master file before trusting the totals. Cover duplicates, missing keys and case differences.")
PROMPT_2 = ("You are a data analyst. Explain, in about 250 words, how to tell a real trend from seasonality in "
            "monthly fee income, and what to check before reporting growth.")


def gpu() -> tuple[int, int]:
    r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, timeout=10)
    used, total = [int(float(x)) for x in r.stdout.strip().splitlines()[0].split(",")]
    return used, total


def shared_gpu_mib(pid: int) -> float | None:
    """Shared (system RAM) GPU memory of the process, from Windows' own counters. Above a few hundred MiB means the
    model has spilled out of video memory."""
    ps = (f"(Get-Counter '\\GPU Process Memory(pid_{pid}_*)\\Shared Usage' -ErrorAction SilentlyContinue).CounterSamples "
          "| Measure-Object -Property CookedValue -Sum | Select-Object -ExpandProperty Sum")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
        return round(float(r.stdout.strip()) / 1048576, 1) if r.stdout.strip() else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def ask(prompt: str, out: dict, key: str, max_tokens: int = 300) -> None:
    t0 = time.time()
    try:
        r = httpx.post(f"http://127.0.0.1:{PORT}/v1/chat/completions", timeout=900, json={
            "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens, "temperature": 0.7,
            "chat_template_kwargs": {"enable_thinking": False}})
        j = r.json()
        t = j.get("timings") or {}
        out[key] = {"tokens": t.get("predicted_n"), "decode_tps": round(t.get("predicted_per_second") or 0, 1),
                    "prompt_tps": round(t.get("prompt_per_second") or 0, 1), "wall_s": round(time.time() - t0, 1)}
    except Exception as e:  # a configuration that cannot serve is a result, not a crash
        out[key] = {"error": f"{type(e).__name__}: {e}"[:200], "wall_s": round(time.time() - t0, 1)}


def run(label: str, base: list[str], parallel: int, ctx: int, load_timeout: int = 420) -> dict:
    args = []
    skip = False
    for a in base:
        if skip:
            skip = False
            continue
        if a in ("--port", "-c", "--parallel"):
            skip = True
            continue
        args.append(a)
    args += ["--port", str(PORT), "-c", str(ctx), "--parallel", str(parallel)]
    before, total = gpu()
    try:                                                 # something already answering here would be measured instead
        httpx.get(f"http://127.0.0.1:{PORT}/health", timeout=2)
        return {"label": label, "error": f"port {PORT} is already in use"}
    except httpx.HTTPError:
        pass
    log = open(ROOT / "state" / "logs" / f"measure_parallel_{label}.log", "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    res: dict = {"label": label, "parallel": parallel, "ctx_total": ctx, "ctx_per_chat": ctx // parallel, "vram_before_mib": before,
                 "vram_total_mib": total}
    try:
        t0 = time.time()
        while time.time() - t0 < load_timeout:
            if proc.poll() is not None:
                res["error"] = f"llama-server exited with code {proc.returncode} while loading (see state/logs/measure_parallel_{label}.log)"
                return res
            try:
                if httpx.get(f"http://127.0.0.1:{PORT}/health", timeout=3).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(2)
        else:
            res["error"] = f"not ready after {load_timeout} s"
            return res
        res["load_s"] = round(time.time() - t0, 1)
        res["vram_loaded_mib"] = gpu()[0]
        res["shared_loaded_mib"] = shared_gpu_mib(proc.pid)
        out: dict = {}
        ask(PROMPT, out, "warmup", 40)
        ask(PROMPT, out, "alone")
        res["alone"] = out["alone"]
        if parallel > 1:
            th = [threading.Thread(target=ask, args=(PROMPT, out, "a")), threading.Thread(target=ask, args=(PROMPT_2, out, "b"))]
            t1 = time.time()
            [t.start() for t in th]
            time.sleep(4)
            res["vram_two_running_mib"] = gpu()[0]
            res["shared_two_running_mib"] = shared_gpu_mib(proc.pid)
            [t.join() for t in th]
            res["two_at_once"] = [out.get("a"), out.get("b")]
            res["two_at_once_wall_s"] = round(time.time() - t1, 1)
        else:                                            # one slot: the second chat waits for the first
            th = [threading.Thread(target=ask, args=(PROMPT, out, "a")), threading.Thread(target=ask, args=(PROMPT_2, out, "b"))]
            t1 = time.time()
            [t.start() for t in th]
            [t.join() for t in th]
            res["two_queued"] = [out.get("a"), out.get("b")]
            res["two_queued_wall_s"] = round(time.time() - t1, 1)
        res["vram_after_mib"] = gpu()[0]
        return res
    finally:
        proc.terminate()
        try:
            proc.wait(40)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        time.sleep(4)


def main() -> int:
    try:
        st = httpx.get("http://127.0.0.1:8790/api/status", timeout=5).json()
        if st.get("runtime") != "stopped":
            print("Stop the Studio's runtime first (Stop runtime in the status bar): this needs the GPU.", file=sys.stderr)
            return 2
    except httpx.HTTPError:
        pass
    base = json.loads((ROOT / "state" / "runtime" / "llama_args.json").read_text(encoding="utf-8")) if (ROOT / "state" / "runtime" / "llama_args.json").exists() else None
    if len(sys.argv) > 1:
        base = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if not base:
        print("Pass a JSON file with the llama-server command line (a list of arguments).", file=sys.stderr)
        return 2
    results = [run("A_one_slot_64k", base, 1, 65536), run("B_two_slots_32k_each", base, 2, 65536),
               run("C_two_slots_64k_each", base, 2, 131072)]
    out = ROOT / "docs" / "evidence" / "parallel.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), "results": results}, indent=1), encoding="utf-8")
    for r in results:
        print(json.dumps(r))
    print(f"saved: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
