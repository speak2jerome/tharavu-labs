"""Send one message to the analyst through the Studio's own API and follow the turn as it happens.

    python scripts/run_usecase.py "What data sources do I have?"
    python scripts/run_usecase.py --session s_ab12cd "And by segment?"
    python scripts/run_usecase.py --title "UC-2" --file prompt.txt --save docs/evidence/uc2.json

Prints each step (thinking shortened, commands in full, results shortened) and a summary. The chat is an ordinary
session: open the Studio to see it rendered. `run_turn` is also what scripts/run_usecases.py drives.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class NotRunning(RuntimeError):
    pass


def short(s: str, n: int) -> str:
    s = s.strip()
    return s if len(s) <= n else s[:n].rstrip() + f" … [+{len(s) - n} chars]"


def command_of(name: str, args_json: str) -> str:
    """A tool call as one readable string: the shell command, or `write path` + content, or name + arguments."""
    try:
        a = json.loads(args_json or "{}")
    except ValueError:
        return f"{name} {args_json}"
    if isinstance(a, dict):
        for k in ("command", "cmd", "script"):
            if isinstance(a.get(k), str):
                return a[k]
        if "path" in a or "file_path" in a:
            p = a.get("path") or a.get("file_path")
            body = a.get("content") or a.get("new_string") or a.get("newText") or ""
            return f"{name} {p}" + (f"\n{body}" if body else "")
    return f"{name} {json.dumps(a)[:2000]}"


def run_turn(prompt: str, session: str | None = None, title: str | None = None, timeout: int = 2400,
             port: int = 8790, say=print, memory: str | None = None, init: dict | None = None,
             files: list | None = None) -> dict:
    """Run one turn and return its record: steps (thinking / text / tool calls with results), artifacts, the last
    text, status, duration and token statistics.

    `init`: what a new chat starts with besides its title and memory (workspace, new_workspace, kb, semantic, model).
    `files`: files on this computer to attach to the message, as the paper-clip in the Studio does."""
    base, ws_base = f"http://127.0.0.1:{port}", f"ws://127.0.0.1:{port}"
    with httpx.Client(base_url=base, timeout=60) as http:
        st = http.get("/api/status").json()
        if st.get("runtime") != "running":
            raise NotRunning(f"the runtime is {st.get('runtime')}: {st.get('runtime_detail')}")
        if session:
            sid = session
            after = max((e["seq"] for e in http.get(f"/api/sessions/{sid}").json()["events"]), default=0)
        else:
            body = {**({"title": title} if title else {}), **({"memory": memory} if memory else {}), **(init or {})}   # what a new chat starts with
            made = http.post("/api/sessions", json=body)
            if made.status_code != 200:
                raise NotRunning(f"could not start the chat: {made.status_code} {made.text}")
            sid, after = made.json()["id"], 0
        attached = []
        for f in files or []:
            with open(f, "rb") as fh:
                up = http.post("/api/uploads", data={"session": sid}, files={"file": (Path(f).name, fh)}, timeout=600)
            if up.status_code != 200 or up.json().get("errors"):
                raise NotRunning(f"could not attach {Path(f).name}: {up.status_code} {up.text[:300]}")
            attached += up.json()["attached"]
            say(f"attached {Path(f).name}: {attached[-1]['mode']} ({attached[-1].get('detail') or ''})")
        r = http.post(f"/api/sessions/{sid}/messages", json={"text": prompt, "attachments": [a["path"] for a in attached]})
        if r.status_code != 200:
            raise NotRunning(f"could not start the turn: {r.status_code} {r.text}")
        say(f"session {sid} · turn {r.json().get('turn')} · {st['model'].get('profile')} / {st['harness'].get('name')}\n")

        blocks: dict[tuple, dict] = {}
        order: dict[str, list] = {}
        rec = {"session": sid, "prompt": prompt, "model": st.get("model"), "harness": st.get("harness"), "steps": [],
               "artifacts": [], "final_text": "", "status": None, "wall_s": None, "stats": None, "error": None,
               "notices": [], "peak_context": 0, "decode_tps": [], "attached": attached, "answered_by": None, "cost_usd": 0.0}
        calls: dict[str, dict] = {}
        aux: set[str] = set()
        side: set[str] = set()
        t0, end, deadline = time.time(), None, timeout
        with connect(f"{ws_base}/api/sessions/{sid}/stream?after={after}", open_timeout=20, max_size=None) as ws:
            while end is None:
                left = deadline - (time.time() - t0)
                if left <= 0:
                    http.post(f"/api/sessions/{sid}/stop")
                    say("\n!! timeout: stop requested")
                    rec["notices"].append(f"stopped by the driver after {timeout} s")
                    deadline += 90
                    continue
                try:
                    ev = json.loads(ws.recv(timeout=min(left, 30)))
                except TimeoutError:
                    continue
                typ = ev["type"]
                if typ == "message_start":
                    if ev.get("aux"):
                        aux.add(ev["msg"])
                    elif ev.get("main") is False:
                        side.add(ev["msg"])        # a conversation the harness runs beside the analyst's (Qwen Code's memory helper)
                    order[ev["msg"]] = []
                elif typ == "block_start":
                    b = {"kind": ev["kind"], "name": ev.get("name"), "id": ev.get("id"), "text": ""}
                    blocks[(ev["msg"], ev["index"])] = b
                    order.setdefault(ev["msg"], []).append(b)
                elif typ == "block_meta":
                    blocks[(ev["msg"], ev["index"])]["name"] = ev.get("name")
                elif typ == "block_delta":
                    blocks[(ev["msg"], ev["index"])]["text"] += ev.get("text", "")
                elif typ == "message_end":
                    rec["cost_usd"] = round(rec["cost_usd"] + float(ev.get("cost_usd") or 0), 6)     # side requests cost too
                    if ev["msg"] in aux:
                        continue
                    u, sp = ev.get("usage") or {}, ev.get("speed") or {}
                    rec["peak_context"] = max(rec["peak_context"], int(u.get("input") or 0) + int(u.get("output") or 0))
                    if sp.get("decode_tps"):
                        rec["decode_tps"].append(sp["decode_tps"])
                    for b in order.get(ev["msg"], []):
                        if b["kind"] == "thinking" and b["text"].strip():
                            say("  ~ " + short(" ".join(b["text"].split()), 420))
                            rec["steps"].append({"thinking": b["text"]})
                        elif b["kind"] == "text" and b["text"].strip():
                            say("\n" + b["text"].strip() + "\n")
                            if ev["msg"] in side:                   # not the analyst's answer: kept as a step of its own
                                rec["steps"].append({"side_text": b["text"]})
                                continue
                            rec["final_text"] = b["text"].strip()
                            rec["steps"].append({"text": b["text"]})
                        elif b["kind"] == "tool_call":
                            cmd = command_of(b["name"] or "tool", b["text"])
                            say("\n$ " + short(cmd, 3000))
                            step = {"tool": b["name"], "command": cmd, "result": None, "is_error": None}
                            calls[b["id"]] = step
                            rec["steps"].append(step)
                    if ev.get("error"):
                        say(f"  !! model error: {ev['error']}")
                        rec["notices"].append(f"model error: {ev['error']}")
                    say(f"  [{u.get('input', 0)} ctx · {u.get('output', 0)} out · {sp.get('decode_tps') or 0:.0f} tok/s · "
                        f"{sp.get('wall_s') or 0:.1f} s · {ev.get('finish')}]")
                elif typ == "tool_result":
                    step = calls.get(ev.get("id"))
                    if step is not None:
                        step["result"], step["is_error"] = ev.get("text", ""), bool(ev.get("is_error"))
                    lines = (ev.get("text") or "").rstrip().splitlines()
                    shown = lines[:14] + ([f"… [+{len(lines) - 14} lines]"] if len(lines) > 14 else [])
                    say("\n".join("  | " + short(ln, 230) for ln in shown))
                elif typ == "model":
                    rec["answered_by"] = {"name": ev.get("name"), "kind": ev.get("kind"), "provider": ev.get("provider"),
                                          "harness": ev.get("harness")}
                elif typ == "artifact":
                    rec["artifacts"].append({"path": ev["path"], "kind": ev.get("kind"), "bytes": ev.get("bytes")})
                elif typ == "notice":
                    rec["notices"].append(ev.get("text"))
                    say(f"  ({ev.get('level')}) {ev.get('text')}")
                elif typ == "turn_end":
                    end = ev
        rec.update(status=end["status"], wall_s=end.get("wall_s"), stats=end.get("stats"), error=end.get("error"))
    return rec


def summary(rec: dict) -> str:
    tools = [s for s in rec["steps"] if "command" in s]
    tps = rec.get("decode_tps") or []
    lines = [f"status {rec['status']} · {rec['wall_s'] or 0:.0f} s · {len(tools)} tool calls "
             f"({sum(1 for s in tools if s['is_error'])} errors) · peak context {rec.get('peak_context')} · "
             + (f"{sum(tps) / len(tps):.0f} tok/s" if tps else "a hosted model")                # a provider reports no decoding speed
             + (f" · ${rec['cost_usd']:.5f}" if rec.get("cost_usd") else "")]
    if rec.get("error"):
        lines.append("error: " + str(rec["error"]))
    if rec["artifacts"]:
        lines.append("files: " + ", ".join(x["path"] for x in rec["artifacts"]))
    lines.append(f"session: {rec['session']}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Run one analyst turn through the Studio API.")
    ap.add_argument("prompt", nargs="?")
    ap.add_argument("--file", help="read the prompt from this file")
    ap.add_argument("--session", help="continue this session instead of starting a new one")
    ap.add_argument("--title")
    ap.add_argument("--save", help="write a JSON record of the turn here")
    ap.add_argument("--timeout", type=int, default=2400, help="seconds before the turn is stopped")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--quiet", action="store_true", help="summary only")
    a = ap.parse_args()
    prompt = Path(a.file).read_text(encoding="utf-8").strip() if a.file else (a.prompt or "").strip()
    if not prompt:
        ap.error("give a prompt or --file")
    say = (lambda *x: None) if a.quiet else (lambda *x: print(*x, flush=True))
    try:
        rec = run_turn(prompt, a.session, a.title, a.timeout, a.port, say)
    except NotRunning as e:
        print(str(e), file=sys.stderr)
        return 2
    print("\n" + "=" * 100 + "\n" + summary(rec))
    if a.save:
        out = Path(a.save)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"saved: {out}")
    return 0 if rec["status"] == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())
