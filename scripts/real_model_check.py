"""One real turn with a real model, checked against figures computed here: does the whole chain work on this computer?

    python scripts/real_model_check.py [--port 8790] [--wait 1500] [--timeout 2400] [--save result.json]

The Studio must be running with a model chosen (`tharavu use "<model>"`); its runtime starts by itself. This writes
a small table of orders into the workspace (`data/check_orders.csv`, the same every time), asks the analyst for the
number of orders and the total per region, and checks the answer against the table: the model has to start, the
harness has to run in the sandbox, the analyst has to read the file and compute, and the answer has to come back.

Made for GitHub's machines (no GPU: a small model on the CPU, ledger D-065), and useful on any computer after an
installation. Exit 0 when the answer is right.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

REGIONS = ("North", "South", "East", "West")
PRODUCTS = ("Savings", "Loan", "Card", "Insurance", "Deposit")
FILE = "check_orders.csv"


def table() -> list[dict]:
    """48 orders, the same every time: amounts from a fixed sequence, so the totals are known and not round."""
    rows, x = [], 7
    for i in range(48):
        x = (x * 37 + 11) % 997
        rows.append({"order_id": f"O-{1001 + i}", "region": REGIONS[(i * 7 + x) % 4], "product": PRODUCTS[x % 5],
                     "amount": 120 + x * 3})
    return rows


def expected(rows: list[dict]) -> dict:
    totals = {r: 0 for r in REGIONS}
    for row in rows:
        totals[row["region"]] += row["amount"]
    return {"orders": len(rows), "totals": totals}


def numbers_in(text: str) -> set[int]:
    """Every whole number written in the answer: 12,345 and 12 345 and 12345 alike."""
    out = set()
    for m in re.finditer(r"\d[\d,   ]*\d|\d", text):
        digits = re.sub(r"[,   ]", "", m.group(0))
        if digits.isdigit():
            out.add(int(digits))
    return out


def judge(answer: str, want: dict) -> list[tuple[str, bool]]:
    found = numbers_in(answer)
    checks = [(f"the number of orders ({want['orders']})", want["orders"] in found)]
    checks += [(f"{r}: {t:,}", t in found) for r, t in want["totals"].items()]
    return checks


def wait_running(port: int, seconds: int) -> dict:
    t0, last = time.time(), ""
    while time.time() - t0 < seconds:
        try:
            st = httpx.get(f"http://127.0.0.1:{port}/api/status", timeout=10).json()
        except (httpx.HTTPError, ValueError):
            st = {}
        state, detail = st.get("runtime"), st.get("runtime_detail") or ""
        line = f"{state}: {detail}"
        if line != last:
            print(f"[{time.time() - t0:5.0f} s] runtime {line}", flush=True)
            last = line
        if state == "running":
            return st
        if state == "error":
            raise SystemExit(f"the runtime did not start: {detail}")
        time.sleep(5)
    raise SystemExit(f"the runtime was not running after {seconds} s (last: {last})")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--wait", type=int, default=1500, help="seconds to wait for the runtime to start")
    ap.add_argument("--timeout", type=int, default=2400, help="seconds the turn may take")
    ap.add_argument("--save", help="write the turn's record and the verdict here (JSON)")
    a = ap.parse_args()

    from da_server import config
    from run_usecase import run_turn

    rows = table()
    data = config.DEFAULT_WORKSPACE / "data"
    data.mkdir(parents=True, exist_ok=True)
    with open(data / FILE, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    want = expected(rows)

    st = wait_running(a.port, a.wait)
    print(f"model {st['model'].get('profile')} · harness {st['harness'].get('name')}\n", flush=True)
    # The question asks for code in so many words. This checks the chain (model, harness, sandbox, the answer coming
    # back), not the model's judgement: a 4B model left to itself read the file and added 48 amounts in its head,
    # and all four totals were wrong (first run, 2026-12-01). The judgement is what UC-1 … UC-27 test, on the large
    # model.
    prompt = (f"Use the file data/{FILE}. How many orders are in it, and what is the total amount for each region? "
              "Work the figures out by running Python on the file in your sandbox (pandas is there); do not add them "
              "up by reading. Give the four totals as whole numbers.")
    t0 = time.time()
    rec = run_turn(prompt, title="Real model check", timeout=a.timeout, port=a.port,
                   say=lambda s: print(s, flush=True))
    answer = rec.get("final_text") or ""
    checks = judge(answer, want)
    ran = [s for s in rec["steps"] if s.get("tool")]
    executed = [s for s in ran if (s.get("tool") or "").lower() == "bash" and not s.get("is_error")]
    checks.append(("the analyst ran a command in the sandbox", bool(executed)))
    checks.append(("the turn finished", rec.get("status") == "done"))
    ok = all(c[1] for c in checks)
    print(f"\n{'PASS' if ok else 'FAIL'} in {time.time() - t0:.0f} s, {len(ran)} tool call(s), "
          f"decode {sum(rec['decode_tps']) / max(len(rec['decode_tps']), 1):.1f} tok/s")
    for what, good in checks:
        print(f"  {'ok  ' if good else 'MISS'} {what}")
    if a.save:
        Path(a.save).write_text(json.dumps({"pass": ok, "checks": checks, "expected": want, "record": rec}, indent=1,
                                           ensure_ascii=False), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
