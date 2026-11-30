"""What the analyst asked the gateway for, and how it went: per command the number of calls, failures and time,
then every distinct failure. Reads state/logs/agent_calls.jsonl (written by commands.dispatch).

    .venv\\Scripts\\python.exe scripts\\calls_report.py [--since-hours 24]
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since-hours", type=float, default=0)
    a = ap.parse_args()
    from da_server import config
    path = config.STATE / "logs" / "agent_calls.jsonl"
    if not path.exists():
        print("no calls logged yet")
        return 0
    recs = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if a.since_hours:
        recs = [r for r in recs if r["t"] >= time.time() - a.since_hours * 3600]
    by = collections.defaultdict(lambda: {"n": 0, "bad": 0, "ms": 0, "max": 0})
    errors = collections.Counter()
    for r in recs:
        b = by[r["command"]]
        b["n"] += 1
        b["ms"] += r.get("ms") or 0
        b["max"] = max(b["max"], r.get("ms") or 0)
        if not r.get("ok"):
            b["bad"] += 1
            errors[(r["command"], " ".join(str(r.get("summary") or "").split())[:150])] += 1
    total, bad = len(recs), sum(b["bad"] for b in by.values())
    print(f"{total} calls, {bad} failed ({bad / max(total, 1):.0%})\n")
    print(f"{'command':<18}{'calls':>6}{'failed':>8}{'avg ms':>9}{'max ms':>9}")
    for name, b in sorted(by.items(), key=lambda kv: -kv[1]["n"]):
        print(f"{name:<18}{b['n']:>6}{b['bad']:>8}{b['ms'] // max(b['n'], 1):>9}{b['max']:>9}")
    print("\nfailures:")
    for (cmd, msg), n in errors.most_common(60):
        print(f"  {n:>2}× {cmd:<16} {msg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
