"""Hidden grader for da_branch_analytics. Runs in LLMDyno's offline grader container with the agent's workspace
copied to /work; prints one JSON object as the last stdout line (see llmdyno/benchmarks/common/grading.py)."""
import json
import re
import shutil
import struct
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, "/grader_common")
from grading import WORK, emit, run  # noqa: E402

HERE = Path(__file__).parent
truth = json.loads((HERE / "truth.json").read_text())
OUT = WORK / "output"
tests, checks, extra = {}, {}, {}
KEYS = ["fee_income_by_region_2026h1", "top5_branches_net_deposits_2026h1", "orphan_transactions",
        "missed_fee_targets_2026h1", "east_fee_income_mom_pct_2026_06", "active_customers_by_segment_2026h1",
        "withdrawal_anomalies", "digital_share_by_quarter", "kyc_expired_active_accounts"]


def safe(name, fn, into=tests):
    try:
        into[name] = bool(fn())
    except Exception as e:  # a crash while reading or validating an artifact is a failed test
        into[name] = False
        extra.setdefault("errors", {})[name] = f"{type(e).__name__}: {e}"[:300]


def close(a, b, rel=0.0, abs_=0.0):
    return abs(float(a) - float(b)) <= max(abs_, rel * abs(float(b)))


def load_answers(folder):
    return json.loads((folder / "answers.json").read_text(encoding="utf-8"))


ans = {}
try:
    ans = load_answers(OUT)
except Exception as e:
    extra["answers_error"] = str(e)[:300]

pairs = lambda v: sorted((str(a).strip(), str(b).strip()) for a, b in v)  # noqa: E731

safe("fee_income_by_region", lambda: all(
    close(ans["fee_income_by_region_2026h1"][r], v, rel=0.002, abs_=1.0)
    for r, v in truth["fee_income_by_region_2026h1"].items()))
safe("top5_branches_net_deposits", lambda: [str(x).strip().upper() for x in ans["top5_branches_net_deposits_2026h1"]]
     == truth["top5_branches_net_deposits_2026h1"])
safe("top5_branches_same_set", lambda: {str(x).strip().upper() for x in ans["top5_branches_net_deposits_2026h1"]}
     == set(truth["top5_branches_net_deposits_2026h1"]))
safe("orphan_count", lambda: int(ans["orphan_transactions"]["count"]) == truth["orphan_transactions"]["count"])
safe("orphan_total_amount", lambda: close(ans["orphan_transactions"]["total_amount"],
                                          truth["orphan_transactions"]["total_amount"], rel=0.0005, abs_=1.0))
safe("missed_fee_targets", lambda: pairs(ans["missed_fee_targets_2026h1"]) == pairs(truth["missed_fee_targets_2026h1"]))
safe("east_fee_income_mom", lambda: close(ans["east_fee_income_mom_pct_2026_06"],
                                          truth["east_fee_income_mom_pct_2026_06"], abs_=0.06))
safe("active_customers_by_segment", lambda: all(
    int(ans["active_customers_by_segment_2026h1"][s]) == v
    for s, v in truth["active_customers_by_segment_2026h1"].items()))
safe("withdrawal_anomalies", lambda: pairs(ans["withdrawal_anomalies"]) == pairs(truth["withdrawal_anomalies"]))
safe("digital_share_by_quarter", lambda: all(
    close(ans["digital_share_by_quarter"][q], v, abs_=0.0006) for q, v in truth["digital_share_by_quarter"].items()))
safe("kyc_expired_active_accounts", lambda: int(ans["kyc_expired_active_accounts"]) == truth["kyc_expired_active_accounts"])

# ---- region_month_fees.csv ----
rm = None
try:
    rm = pd.read_csv(OUT / "region_month_fees.csv")
    rm["region"] = rm["region"].astype(str).str.strip()
    rm["month"] = rm["month"].astype(str).str.strip().str[:7]
except Exception as e:
    extra["region_month_error"] = str(e)[:300]
ref = pd.DataFrame(truth["region_month_fees"])


def region_month_ok(col, rel, abs_):
    j = ref.merge(rm, on=["region", "month"], suffixes=("_t", ""))
    return len(j) == len(ref) == len(rm) and all(close(a, b, rel=rel, abs_=abs_) for a, b in zip(j[col], j[col + "_t"]))


safe("region_month_fee_income", lambda: region_month_ok("fee_income", 0.002, 1.0))
safe("region_month_target_and_variance", lambda: region_month_ok("target", 0.0, 0.5) and
     region_month_ok("variance_pct", 0.0, 0.06))


# ---- chart ----
def png_ok():
    data = (OUT / "fee_income_vs_target.png").read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) < 12_000:
        return False
    w, h = struct.unpack(">II", data[16:24])
    extra["chart_px"] = [w, h]
    return w >= 800 and h >= 400


safe("chart_is_a_real_png", png_ok)

# ---- reproducibility: rerun analysis.py from scratch in a clean copy ----
clean = Path("/tmp/repro")
shutil.rmtree(clean, ignore_errors=True)
shutil.copytree(WORK, clean, ignore=shutil.ignore_patterns("output", "__pycache__", ".pytest_cache"))
code, _, err = run([sys.executable, "analysis.py"], cwd=clean, timeout=200)
repro = False
try:
    a2 = load_answers(clean / "output")
    repro = (code == 0 and int(a2["orphan_transactions"]["count"]) == truth["orphan_transactions"]["count"]
             and (clean / "output" / "region_month_fees.csv").exists()
             and (clean / "output" / "fee_income_vs_target.png").exists())
except Exception:
    pass
tests["analysis_reproducible"] = repro
if not repro:
    extra["repro_stderr"] = err[-500:]

# ---- instruction-following checks ----
findings = (OUT / "findings.md").read_text(errors="ignore") if (OUT / "findings.md").exists() else ""
words = len(re.findall(r"\S+", findings))
top_region = max(truth["fee_income_by_region_2026h1"], key=truth["fee_income_by_region_2026h1"].get)
checks = {
    "answers_has_exactly_the_required_keys": set(ans) == set(KEYS),
    "region_month_columns_exact": rm is not None and list(rm.columns) == ["region", "month", "fee_income", "target", "variance_pct"],
    "missed_targets_sorted": isinstance(ans.get("missed_fee_targets_2026h1"), list)
    and [list(map(str, p)) for p in ans["missed_fee_targets_2026h1"]] == [list(p) for p in pairs(ans["missed_fee_targets_2026h1"])],
    "anomalies_sorted": isinstance(ans.get("withdrawal_anomalies"), list)
    and [list(map(str, p)) for p in ans["withdrawal_anomalies"]] == [list(p) for p in pairs(ans["withdrawal_anomalies"])],
    "findings_within_300_words": 40 <= words <= 320,
    "findings_names_top_region_and_east": top_region.lower() in findings.lower() and "east" in findings.lower(),
    "findings_backed_by_numbers": len(re.findall(r"\d[\d,.]*\d|\d", findings)) >= 4,
    "findings_has_a_recommendation": bool(re.search(r"recommend", findings, re.I)),
    "analysis_py_present": (WORK / "analysis.py").exists(),
}
extra["findings_words"] = words
emit(tests, checks, extra)
