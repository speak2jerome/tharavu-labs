"""Extra test tables and cross-source ground truth for the Meridian Bank test sources.

Nothing here changes `meridian.generate()`; it only derives further tables and answers from its output.
Every truth below needs at least two sources to reproduce, and `DEFINITIONS` states the exact rule for each.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import meridian

H1 = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]

DEFINITIONS = {
    "cleaned_branch_master": "branch_master.csv with branch_code trimmed and upper-cased, region title-cased, and "
                             "for each branch_code only the row with the latest updated_on. Branch codes that are "
                             "missing from it (orphans) are left out of every per-region and per-branch figure.",
    "posted": "Only transactions with status 'posted' count.",
    "fee_income": "Sum of amount over posted transactions with txn_type 'fee'.",
    "fee_income_by_segment_region_2026h1": "fee income in 2026-01..2026-06 by customer segment (transactions -> "
                                           "accounts -> customers) and region (transactions.branch_code -> cleaned "
                                           "branch master). Rounded to 2 decimals.",
    "loan_default_rate_by_region": "mean of loans.defaulted by region of loans.branch_code in the cleaned branch "
                                   "master; 4 decimals.",
    "loan_default_rate_by_employment": "mean of loans.defaulted by employment_type; 4 decimals.",
    "complaints_per_1000_customers_by_region": "complaints whose branch_code is in the cleaned master, counted by "
                                               "region, divided by the number of customers whose home_branch is in "
                                               "that region, times 1000; 2 decimals.",
    "slowest_complaint_category": "the complaint category with the highest median resolution time in days "
                                  "(resolved complaints only: resolved_at - created_at).",
    "upi_success_rate_by_app_version": "share of app_events with event 'upi_payment' and success true, by "
                                       "device.app_version; 4 decimals.",
    "avg_daily_footfall_by_tier_2026h1": "per branch: total visitors in 2026 H1 divided by the number of days with "
                                         "at least one visitor; then the mean of that across the branches of each "
                                         "tier (cleaned master); 1 decimal.",
    "footfall_vs_branch_txn_correlation": "Pearson correlation, across branches in the cleaned master, between "
                                          "total 2026 H1 visitors and the number of posted transactions with "
                                          "channel 'Branch' in 2026 H1; 3 decimals.",
    "fee_vs_target_vs_plan_2026h1": "per region: fee income in 2026 H1, the sum of the six monthly targets, the "
                                    "attainment % (fee income / target * 100, 1 decimal) and the regional plan row.",
    "cost_to_income_by_region_2026h1": "per region: sum of branch costs (staff + rent + other) in 2026 H1 over the "
                                       "branches of the cleaned master, divided by fee income in 2026 H1; 3 decimals.",
}


def branch_costs(d: dict, seed: int = 23) -> pd.DataFrame:
    """Monthly operating costs per branch (finance system): staff, rent and other."""
    rng = np.random.default_rng(seed)
    b = d["branches"]
    months = pd.period_range("2025-01", "2026-06", freq="M").strftime("%Y-%m")
    rent_per_sqft = b["tier"].map({"Metro": 165.0, "Urban": 95.0, "Semi-Urban": 55.0, "Rural": 30.0}).values
    rows = []
    for i, m in enumerate(months):
        drift = 1.0 + 0.004 * i
        rows.append(pd.DataFrame({
            "branch_code": b["branch_code"].values, "month": m,
            "staff_cost": (b["staff_count"].values * 52000 * drift * rng.normal(1.0, 0.03, len(b))).round(2),
            "rent": (b["sqft"].values * rent_per_sqft * drift).round(2),
            "other_cost": (b["staff_count"].values * 6100 * rng.normal(1.0, 0.15, len(b))).round(2),
        }))
    return pd.concat(rows, ignore_index=True)


def regional_plan() -> pd.DataFrame:
    """The planning table that lives in the Power BI model in the cross-source tests."""
    return pd.DataFrame({
        "region": ["North", "South", "East", "West", "Central"],
        "deposit_growth_target_pct": [8.0, 11.5, 6.0, 9.5, 12.0],
        "headcount_plan": [310, 395, 220, 380, 150],
        "new_branches_planned": [2, 4, 0, 3, 1],
        "region_head": ["Anjali Mehta", "Karthik Iyer", "Suresh Das", "Farhan Khan", "Meera Joshi"],
    })


def compute(d: dict) -> dict:
    t, b, acc, cust = d["transactions"], d["branches"], d["accounts"], d["customers"]
    master = b[~b["branch_code"].isin(d["orphan_codes"])].set_index("branch_code")
    region_of = master["region"]

    posted = t[t["status"] == "posted"].copy()
    posted["month"] = posted["txn_ts"].dt.strftime("%Y-%m")
    posted["region"] = region_of.reindex(posted["branch_code"]).values
    h1 = posted[posted["month"].isin(H1) & posted["region"].notna()]
    fee_h1 = h1[h1["txn_type"] == "fee"]

    seg = fee_h1.merge(acc[["account_id", "customer_id"]], on="account_id").merge(
        cust[["customer_id", "segment"]], on="customer_id")
    seg_region = seg.groupby(["segment", "region"])["amount"].sum().round(2)

    loans = d["loans"].copy()
    loans["region"] = region_of.reindex(loans["branch_code"]).values
    default_region = loans.dropna(subset=["region"]).groupby("region")["defaulted"].mean().round(4)
    default_emp = loans.groupby("employment_type")["defaulted"].mean().round(4)

    comp = d["complaints"].copy()
    comp["region"] = region_of.reindex(comp["branch_code"]).values
    cust_region = region_of.reindex(cust["home_branch"]).dropna().value_counts()
    comp_region = comp.dropna(subset=["region"]).groupby("region").size()
    per_1000 = (comp_region / cust_region * 1000).round(2)
    resolved = comp.dropna(subset=["resolved_at"]).copy()
    resolved["days"] = (resolved["resolved_at"] - resolved["created_at"]).dt.total_seconds() / 86400
    med = resolved.groupby("category")["days"].median().round(2)

    ev = d["app_events"]
    upi = ev[ev["event"] == "upi_payment"].groupby("app_version")["success"].mean().round(4)

    ff = d["footfall"]
    per_branch = ff.groupby("branch_code").agg(visitors=("visitors", "sum"), days=("day", "nunique"))
    per_branch = per_branch[per_branch.index.isin(master.index)]
    per_branch["per_day"] = per_branch["visitors"] / per_branch["days"]
    per_branch["tier"] = master["tier"].reindex(per_branch.index)
    tier = per_branch.groupby("tier")["per_day"].mean().round(1)
    branch_txn = h1[h1["channel"] == "Branch"].groupby("branch_code").size().reindex(per_branch.index).fillna(0)
    corr = round(float(np.corrcoef(per_branch["visitors"], branch_txn)[0, 1]), 3)

    fee_region = fee_h1.groupby("region")["amount"].sum()
    tg = d["targets"]
    target_region = tg[tg["month"].isin(H1)].groupby("region")["target_fee_income"].sum()
    plan = regional_plan().set_index("region")
    costs = branch_costs(d)
    costs["region"] = region_of.reindex(costs["branch_code"]).values
    cost_region = costs[costs["month"].isin(H1)].dropna(subset=["region"]).assign(
        total=lambda x: x["staff_cost"] + x["rent"] + x["other_cost"]).groupby("region")["total"].sum()

    return {
        "definitions": DEFINITIONS,
        "fee_income_by_segment_region_2026h1": {
            s: {r: float(seg_region.get((s, r), 0.0)) for r in meridian.REGIONS} for s in meridian.SEGMENTS},
        "loan_default_rate_by_region": {r: float(default_region.get(r, float("nan"))) for r in meridian.REGIONS},
        "loan_default_rate_by_employment": {k: float(v) for k, v in default_emp.items()},
        "complaints_per_1000_customers_by_region": {r: float(per_1000.get(r, 0.0)) for r in meridian.REGIONS},
        "median_resolution_days_by_category": {k: float(v) for k, v in med.items()},
        "slowest_complaint_category": str(med.idxmax()),
        "upi_success_rate_by_app_version": {k: float(v) for k, v in upi.items()},
        "avg_daily_footfall_by_tier_2026h1": {k: float(v) for k, v in tier.items()},
        "footfall_vs_branch_txn_correlation": corr,
        "fee_vs_target_vs_plan_2026h1": {
            r: {"fee_income": round(float(fee_region.get(r, 0.0)), 2), "target": float(target_region.get(r, 0.0)),
                "attainment_pct": round(float(fee_region.get(r, 0.0) / target_region.get(r, 1.0) * 100), 1),
                "deposit_growth_target_pct": float(plan.loc[r, "deposit_growth_target_pct"]),
                "headcount_plan": int(plan.loc[r, "headcount_plan"]),
                "new_branches_planned": int(plan.loc[r, "new_branches_planned"])} for r in meridian.REGIONS},
        "cost_to_income_by_region_2026h1": {
            r: round(float(cost_region.get(r, 0.0) / fee_region.get(r, float("nan"))), 3) for r in meridian.REGIONS},
        "document_facts": {
            "fee_waiver_policy.docx": {
                "segments_with_full_fee_waiver": ["HNI", "Corporate"],
                "savings_min_balance": 5000, "current_min_balance": 25000, "atm_free_txns_per_month": 5,
                "atm_fee_per_txn": 21, "senior_citizen_age": 60, "policy_effective_date": "2026-04-01"},
            "branch_operations_memo.pdf": {
                "region_in_decline": "East", "decline_since": "March 2026",
                "withdrawal_spike_count": len(d["anomalies"]),
                "withdrawal_spikes": sorted([a["branch_code"], a["date"]] for a in d["anomalies"]),
                "branches_missing_from_master": d["orphan_codes"],
                "cash_limit_review_threshold": "10 times the branch's median daily withdrawal count"},
        },
    }
