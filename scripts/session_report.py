"""A compact timeline of a stored chat, for diagnosing what the analyst did: every model response with its
thinking (shortened), each tool call with the head of its result, timings, context growth, repeated calls.

    .venv\\Scripts\\python.exe scripts\\session_report.py s_ab12cd34            the timeline
    .venv\\Scripts\\python.exe scripts\\session_report.py s_ab12cd34 --stats    numbers only
    .venv\\Scripts\\python.exe scripts\\session_report.py --all --stats         every chat, one line each
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load(sid: str) -> tuple[dict, list[dict]]:
    from da_server import config
    folder = config.STATE / "sessions" / sid
    meta = {}
    for name in ("meta.json", "session.json"):
        if (folder / name).exists():
            meta = json.loads((folder / name).read_text(encoding="utf-8"))
            break
    events = []
    for name in ("events.jsonl",):
        p = folder / name
        if p.exists():
            events = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return meta, events


def short(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n] + f" …[+{len(s) - n}]"


def command_of(name: str, args: str) -> str:
    try:
        a = json.loads(args or "{}")
    except ValueError:
        return f"{name} {args}"
    if isinstance(a, dict):
        for k in ("command", "cmd", "script"):
            if isinstance(a.get(k), str):
                return a[k]
        if "path" in a or "file_path" in a:
            return f"{name} {a.get('path') or a.get('file_path')}"
    return f"{name} {json.dumps(a)[:400]}"


CATEGORIES = [
    ("orient", r"\bda (status|guide|conn list|conn test|files|tables|--help)\b|\bda\s*$|\bda \w+( \w+)? --help"),
    ("explore source", r"\bda (schema|sample|describe|profile|know|find)\b"),
    ("pull", r"\bda pull\b"),
    ("sql", r"\bda sql\b"),
    ("power bi", r"\bda (pbi|model)\b"),
    ("deck", r"\bda deck\b"),
    ("python", r"\bpython3?\b|\.py\b"),
    ("files", r"^(read|write|edit|ls|cat|find|grep|unzip|cp|mv|rm|mkdir|head|tail|sed|file)\b|\b(ls|cat|find|unzip|grep) "),
]


def category(command: str) -> str:
    import re
    c = command.strip()
    c = re.sub(r"^(cd \S+ *(&&|;) *)+", "", c)
    for name, rx in CATEGORIES:
        if re.search(rx, c):
            return name
    return "other shell"


def mix(r: dict) -> dict:
    """Where the calls and the time went: by category of tool call, and generation against tool time."""
    cats, tool_s = collections.Counter(), collections.Counter()
    for s in r["steps"]:
        if s["kind"] == "tool":
            k = category(s["command"])
            cats[k] += 1
            if s.get("t_done"):
                tool_s[k] += s["t_done"] - s["t"]
    return {"calls": dict(cats), "tool_s": {k: round(v) for k, v in tool_s.items()}}


def analyse(events: list[dict]) -> dict:
    """Steps in order plus statistics: {"steps": [...], "stats": {...}}."""
    blocks, order, steps, calls = {}, {}, [], {}
    aux = set()
    turn_t0, stats = None, collections.Counter()
    ctx_peak, tps, repeats = 0, [], collections.Counter()
    gaps = []
    last_t = None
    for ev in events:
        typ, t = ev["type"], ev.get("t")
        if typ == "turn_start":
            turn_t0 = t
            steps.append({"kind": "user", "t": t, "turn": ev["turn"], "text": ev.get("text", "")})
            stats["turns"] += 1
        elif typ == "message_start":
            if ev.get("aux"):
                aux.add(ev["msg"])
            order[ev["msg"]] = []
        elif typ == "block_start":
            b = {"kind": ev["kind"], "name": ev.get("name"), "id": ev.get("id"), "text": ""}
            blocks[(ev["msg"], ev["index"])] = b
            order.setdefault(ev["msg"], []).append(b)
        elif typ == "block_meta":
            blocks[(ev["msg"], ev["index"])]["name"] = ev.get("name")
        elif typ == "block_delta":
            if (ev["msg"], ev["index"]) in blocks:
                blocks[(ev["msg"], ev["index"])]["text"] += ev.get("text", "")
        elif typ == "message_end":
            if ev["msg"] in aux:
                continue
            u, sp = ev.get("usage") or {}, ev.get("speed") or {}
            ctx = int(u.get("input") or 0) + int(u.get("output") or 0)
            ctx_peak = max(ctx_peak, ctx)
            if sp.get("decode_tps"):
                tps.append(sp["decode_tps"])
            stats["responses"] += 1
            stats["output_tokens"] += int(u.get("output") or 0)
            for b in order.get(ev["msg"], []):
                if b["kind"] == "thinking" and b["text"].strip():
                    steps.append({"kind": "think", "t": t, "text": b["text"], "ctx": ctx})
                    stats["thinking_chars"] += len(b["text"])
                elif b["kind"] == "text" and b["text"].strip():
                    steps.append({"kind": "say", "t": t, "text": b["text"], "ctx": ctx})
                elif b["kind"] == "tool_call":
                    cmd = command_of(b["name"] or "tool", b["text"])
                    step = {"kind": "tool", "t": t, "tool": b["name"], "command": cmd, "result": None, "is_error": None,
                            "t_done": None, "ctx": ctx}
                    calls[b["id"]] = step
                    steps.append(step)
                    stats["tool_calls"] += 1
                    repeats[" ".join(cmd.split())[:300]] += 1
            if ev.get("error"):
                steps.append({"kind": "notice", "t": t, "text": f"model error: {ev['error']}"})
                stats["model_errors"] += 1
        elif typ == "tool_result":
            step = calls.get(ev.get("id"))
            if step is not None:
                step["result"], step["is_error"], step["t_done"] = ev.get("text", ""), bool(ev.get("is_error")), t
                text = ev.get("text") or ""
                if ev.get("is_error") or text.startswith("error:") or "\nerror:" in text or "Command exited with code" in text:
                    stats["tool_errors"] += 1
        elif typ == "notice":
            steps.append({"kind": "notice", "t": t, "text": f"({ev.get('level')}) {ev.get('text')}"})
        elif typ == "artifact":
            stats["artifacts"] += 1
        elif typ == "turn_end":
            steps.append({"kind": "end", "t": t, "status": ev.get("status"), "wall_s": ev.get("wall_s"), "error": ev.get("error"),
                          "stats": ev.get("stats")})
            stats["wall_s"] += float(ev.get("wall_s") or 0)
            stats[f"turns_{ev.get('status')}"] += 1
        if last_t is not None and t is not None and t - last_t > 30:
            gaps.append((round(t - last_t), typ))
        last_t = t if t is not None else last_t
    rep = {k: v for k, v in repeats.items() if v >= 3}
    return {"steps": steps, "stats": dict(stats), "ctx_peak": ctx_peak, "tps": (sum(tps) / len(tps)) if tps else 0,
            "repeats": rep, "gaps": gaps}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("session", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--think", type=int, default=260, help="characters of thinking to show")
    ap.add_argument("--result", type=int, default=260, help="characters of each tool result to show")
    ap.add_argument("--from", dest="start", type=int, default=0, help="first step to print")
    ap.add_argument("--to", dest="stop", type=int, default=10 ** 9)
    a = ap.parse_args()
    from da_server import config
    ids = [p.name for p in sorted((config.STATE / "sessions").iterdir(), key=lambda p: p.stat().st_mtime) if p.is_dir()] if a.all else [a.session]
    for sid in ids:
        meta, events = load(sid)
        r = analyse(events)
        st = r["stats"]
        print(f"{sid} · {meta.get('title', '')[:60]} · {st.get('turns', 0)} turn(s) · {st.get('wall_s', 0) / 60:.1f} min · "
              f"{st.get('responses', 0)} responses · {st.get('tool_calls', 0)} tool calls ({st.get('tool_errors', 0)} errors) · "
              f"peak ctx {r['ctx_peak']} · {r['tps']:.0f} tok/s · out {st.get('output_tokens', 0)} tok · "
              f"thinking {st.get('thinking_chars', 0) // 4} tok · ended " +
              ", ".join(f"{k[6:]}×{v}" for k, v in st.items() if k.startswith("turns_")))
        if r["repeats"]:
            print("  repeated ≥3×: " + " | ".join(f"{v}× {short(k, 90)}" for k, v in sorted(r["repeats"].items(), key=lambda x: -x[1])[:8]))
        if r["gaps"]:
            print("  silences >30 s: " + ", ".join(f"{g}s before {t}" for g, t in r["gaps"][:12]))
        m = mix(r)
        total_tool = sum(m["tool_s"].values())
        print("  calls: " + ", ".join(f"{k} {v}" for k, v in sorted(m["calls"].items(), key=lambda x: -x[1])) +
              f" · tools ran {total_tool} s, the model generated for about {max(0, round(st.get('wall_s', 0) - total_tool))} s")
        if a.stats:
            continue
        t0 = r["steps"][0]["t"] if r["steps"] else 0
        for i, s in enumerate(r["steps"]):
            if not (a.start <= i < a.stop):
                continue
            at = f"{(s['t'] or t0) - t0:7.0f}s"
            if s["kind"] == "user":
                print(f"\n{i:4} {at} USER (turn {s['turn']}): {short(s['text'], 600)}")
            elif s["kind"] == "think":
                print(f"{i:4} {at}   ~ {short(s['text'], a.think)}")
            elif s["kind"] == "say":
                print(f"{i:4} {at}   SAY [{s['ctx']} ctx]: {short(s['text'], 500)}")
            elif s["kind"] == "tool":
                took = f"{s['t_done'] - s['t']:.0f}s" if s.get("t_done") else "no result"
                print(f"{i:4} {at}   $ {short(s['command'], 330)}   [{took}]")
                if s.get("result") is not None:
                    print(f"                 {'!!' if s['is_error'] else '=>'} {short(s['result'], a.result)}")
            elif s["kind"] == "notice":
                print(f"{i:4} {at}   NOTICE {short(s['text'], 300)}")
            elif s["kind"] == "end":
                print(f"{i:4} {at}   END {s['status']} after {s['wall_s']}s {s.get('error') or ''} {json.dumps(s.get('stats'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
