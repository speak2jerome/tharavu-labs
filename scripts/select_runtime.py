"""Choose the model profile and harness from an LLMDyno benchmark plan, and save the choice.

    .venv\\Scripts\\python.exe scripts\\select_runtime.py                      show the table and save the winner
    .venv\\Scripts\\python.exe scripts\\select_runtime.py --dry                show only
    .venv\\Scripts\\python.exe scripts\\select_runtime.py --plan plan_abc123   another plan (default: the newest)
    .venv\\Scripts\\python.exe scripts\\select_runtime.py --profile prof_x --harness pi    set by hand

The rule (ledger/MODEL_SELECTION.md explains why):
  1. a pair (profile, harness) qualifies only if every run it was given finished and it passed at least 90% of the
     hidden tests of the data-analyst benchmark;
  2. qualifying pairs are ranked by LLMDyno's final score (correctness, instruction following, quality, efficiency);
  3. pairs within one point of the best are a tie; the tie goes to the one that passed more hidden tests (a wrong
     number delivered quickly is worth less to an analyst than a right one delivered slowly), and only then to the
     one that finished the data-analyst benchmark faster.
A run that spilled out of VRAM is shown as a warning, not a disqualification: spilling depends on what else was
using the GPU at that moment (here: Power BI Desktop and the test suite), so it says something about the profile's
headroom, not about the harness.

The choice is stored in state/settings.json ("profile", "harness"); the runtime reads it on the next start.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DA_BENCH = "da_branch_analytics"
MIN_DA_CORRECT = 0.90
TIE = 1.0


def llmdyno(*args: str) -> dict:
    exe = shutil.which("llmdyno") or str(Path.home() / ".local" / "bin" / ("llmdyno.exe" if os.name == "nt" else "llmdyno"))
    from da_server import config as _config     # the same folder the Studio uses, on every system
    env = {**os.environ, "LLMDYNO_DATA": str(_config.LLMDYNO_DATA), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([exe, *args, "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if r.returncode != 0:
        raise SystemExit(f"llmdyno {' '.join(args)} failed: {(r.stderr or r.stdout).strip()[-400:]}")
    return json.loads(r.stdout[r.stdout.index("{"):])


def rank(results: dict, expected_runs: int | None = None) -> list[dict]:
    """Leaderboard rows with the fields the rule needs, best first; each has "qualifies" and "why_not"."""
    runs = results.get("runs", [])
    by_pair: dict[tuple, list[dict]] = {}
    for r in runs:
        by_pair.setdefault((r["profile"], r["harness"]), []).append(r)
    expected = expected_runs or max((len(v) for v in by_pair.values()), default=0)
    rows = []
    for lb in results.get("leaderboard", []):
        mine = by_pair.get((lb["profile"], lb["harness"]), [])
        da = [r for r in mine if r.get("benchmark_id") == DA_BENCH]
        da_correct = min((r.get("correctness") or 0.0) for r in da) if da else None
        why = []
        spills = sum(1 for r in mine if r.get("spill"))
        if len(mine) < expected:
            why.append(f"{len(mine)} of {expected} runs")
        if da_correct is None:
            why.append("no data-analyst run")
        elif da_correct < MIN_DA_CORRECT:
            why.append(f"data-analyst tests {da_correct:.0%}")
        rows.append({
            "profile": lb["profile"], "profile_id": lb["profile_id"], "harness": lb["harness"], "harness_id": lb["harness_id"],
            "final": lb["final"], "correctness": lb["correctness"], "quality": lb["quality"], "efficiency": lb["efficiency"],
            "decode_tps": lb.get("decode_tps"), "peak_vram_mib": lb.get("peak_vram_mib"), "wall_s": lb.get("wall_s_total"),
            "da_correct": da_correct, "da_wall_s": max((r.get("wall_s") or 0) for r in da) if da else None,
            "peak_ctx": max((r.get("peak_context_tokens") or 0) for r in mine) if mine else None,
            "runs": len(mine), "spills": spills, "qualifies": not why,
            "why_not": ", ".join(why + ([f"warning: {spills} run(s) spilled out of VRAM"] if spills else [])),
        })
    rows.sort(key=lambda r: -r["final"])
    return rows


def choose(rows: list[dict]) -> dict | None:
    ok = [r for r in rows if r["qualifies"]]
    if not ok:
        return None
    best = ok[0]["final"]
    tied = [r for r in ok if best - r["final"] <= TIE]
    return min(tied, key=lambda r: (-r["correctness"], r["da_wall_s"] or 1e9, -r["final"]))


def table(rows: list[dict], pick: dict | None) -> str:
    head = f"{'':2}{'profile':<46}{'harness':<11}{'final':>6}{'correct':>9}{'DA tests':>9}{'DA time':>9}{'tok/s':>7}{'VRAM':>8}  note"
    out = [head, "-" * len(head)]
    for r in rows:
        mark = "→ " if pick is not None and r is pick else "  "
        da = "-" if r["da_correct"] is None else f"{r['da_correct']:.0%}"
        t = "-" if not r["da_wall_s"] else f"{r['da_wall_s'] / 60:.1f} m"
        vram = "-" if not r["peak_vram_mib"] else f"{r['peak_vram_mib'] / 1024:.1f} G"
        out.append(f"{mark}{r['profile'][:45]:<46}{r['harness']:<11}{r['final']:>6.1f}{r['correctness']:>8.1f}%{da:>9}{t:>9}"
                   f"{(r['decode_tps'] or 0):>7.0f}{vram:>8}  {r['why_not']}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Choose the model profile and harness from an LLMDyno plan.")
    ap.add_argument("--plan")
    ap.add_argument("--dry", action="store_true", help="show the table, change nothing")
    ap.add_argument("--profile", help="set this LLMDyno profile (id or name) by hand")
    ap.add_argument("--harness", help="set this harness id by hand (pi, opencode, qwen-code, crush, …)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    from da_server import config
    if a.profile or a.harness:
        if not (a.profile and a.harness):
            raise SystemExit("give both --profile and --harness")
        saved = config.save_settings({"profile": a.profile, "harness": a.harness})
        print(f"saved: profile={saved['profile']} harness={saved['harness']}")
        return 0

    results = llmdyno("results", *(["--plans", a.plan] if a.plan else []))
    rows = rank(results)
    pick = choose(rows)
    if a.json:
        print(json.dumps({"plans": results.get("plans"), "rows": rows, "choice": pick}, indent=2))
    else:
        print(f"plan(s): {', '.join(results.get('plans') or [])}\n")
        print(table(rows, pick))
    if pick is None:
        print("\nno pair qualifies: nothing saved", file=sys.stderr)
        return 1
    if not a.json:
        print(f"\nchoice: {pick['profile']} + {pick['harness']}")
    if not a.dry:
        config.save_settings({"profile": pick["profile_id"], "harness": pick["harness_id"]})
        if not a.json:
            print(f"saved to {config.STATE / 'settings.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
