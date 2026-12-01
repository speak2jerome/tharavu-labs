"""Package the da_branch_analytics benchmark into LLMDyno's data folder.

    python bench/build_da_benchmark.py [--data <LLMDyno's folder>] [--txns 80000]

Creates <data>/benchmarks/da_branch_analytics with the workspace (generated data), the prompt, the hidden grader
with its ground truth, and the reference solution. Validate afterwards with
    llmdyno benchmark validate da_branch_analytics
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "testdata"))
import meridian  # noqa: E402


def _llmdyno_data() -> Path:
    """LLMDyno's folder as the Studio finds it (da_server.config), on every system."""
    sys.path.insert(0, str(ROOT))
    from da_server import config
    return config.LLMDYNO_DATA

SRC = Path(__file__).resolve().parent / "da_branch_analytics"
BID = "da_branch_analytics"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.environ.get("LLMDYNO_DATA") or str(_llmdyno_data()))
    ap.add_argument("--txns", type=int, default=80_000)
    args = ap.parse_args()

    dest = Path(args.data) / "benchmarks" / BID
    tmp = dest.with_name(BID + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "prompts").mkdir(parents=True)
    (tmp / "grader").mkdir()
    (tmp / "reference").mkdir()

    d = meridian.generate(n_txn=args.txns)
    truth = meridian.truth(d)
    if truth["withdrawal_anomalies"] != truth["planted_anomalies"]:
        raise SystemExit("the anomaly rule does not recover exactly the planted spikes; adjust the generator")
    meridian.write_bench_bundle(d, tmp / "workspace" / "data")

    shutil.copy(SRC / "prompt.md", tmp / "prompts" / "stage1.md")
    shutil.copy(SRC / "grade.py", tmp / "grader" / "grade.py")
    shutil.copy(SRC / "reference_analysis.py", tmp / "reference" / "analysis.py")
    (tmp / "grader" / "truth.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")

    # LLMDyno's validator copies the reference files over the starter workspace and grades that, without running
    # anything first. So the reference carries its outputs: run it here, on a copy of the workspace, and check the
    # answers against the generator's ground truth before packaging.
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as run_dir:
        shutil.copytree(tmp / "workspace", run_dir, dirs_exist_ok=True)
        shutil.copy(SRC / "reference_analysis.py", Path(run_dir) / "analysis.py")
        p = subprocess.run([sys.executable, "analysis.py"], cwd=run_dir, capture_output=True, text=True, timeout=300)
        if p.returncode != 0:
            raise SystemExit("reference solution failed:\n" + p.stderr[-2000:])
        got = json.loads((Path(run_dir) / "output" / "answers.json").read_text(encoding="utf-8"))
        diffs = []
        for k, v in got.items():
            want = truth[k]
            if k == "missed_fee_targets_2026h1":
                want = sorted(want)
            if isinstance(v, dict) and all(isinstance(x, float) for x in v.values()):
                if any(abs(v[x] - want[x]) > max(0.01, 1e-6 * abs(want[x])) for x in want) or set(v) != set(want):
                    diffs.append(k)
            elif v != want:
                diffs.append(k)
        if diffs:
            raise SystemExit(f"reference answers differ from the generator's ground truth for: {diffs}")
        shutil.copytree(Path(run_dir) / "output", tmp / "reference" / "output")

    meta = {
        "id": BID, "version": 1,
        "title": "Branch analytics across three systems",
        "summary": "Reconcile a SQLite core-banking extract, a messy branch master CSV and nested CRM JSON; answer "
                   "nine questions, build a table, a chart and a findings note.",
        "description": "A data-analyst task: clean and join three sources (SQLite, CSV with stale duplicates and "
                       "inconsistent codes, nested JSON), compute regional and branch figures against targets, find "
                       "planted withdrawal spikes and orphan branches, and report. Answers are checked against "
                       "ground truth computed by the data generator; the analysis is re-run from scratch.",
        "category": "Data analysis", "difficulty": "medium", "languages": ["Python", "SQL"],
        "tags": ["sql", "sqlite", "pandas", "data-cleaning", "matplotlib", "reporting"],
        "stages": [{"prompt": "prompts/stage1.md", "timeout_s": 2400}],
        "grade_each_stage": False,
        "grader": {"type": "script", "path": "grader/grade.py", "timeout_s": 600},
        "min_context": 48000, "expected_minutes": {"local": 5, "cloud": 2},
        "workspace": "workspace", "decompress": [], "reference": "reference", "probes": None,
        "quality": {"language": "python"},
        "origin": "Local DA project (2026-11-29), synthetic Meridian Bank data",
    }
    (tmp / "benchmark.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    shutil.rmtree(dest, ignore_errors=True)
    tmp.rename(dest)
    size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    print(json.dumps({"ok": True, "benchmark": BID, "dir": str(dest), "bytes": size,
                      "transactions": truth["n_transactions"], "orphan_codes": truth["orphan_codes"],
                      "anomalies": truth["withdrawal_anomalies"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
