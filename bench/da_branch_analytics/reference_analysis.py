"""Reference solution for da_branch_analytics. Written from the prompt alone (it does not import the generator),
so a pass here also confirms that the prompt's rules reproduce the generator's ground truth."""
import json
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

DATA, OUT = Path("data"), Path("output")
OUT.mkdir(exist_ok=True)
H1 = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
DIGITAL = ["NetBanking", "MobileApp", "UPI"]

con = sqlite3.connect(DATA / "core.db")
txn = pd.read_sql("SELECT * FROM transactions WHERE status = 'posted'", con, parse_dates=["txn_ts"])
accounts = pd.read_sql("SELECT * FROM accounts", con)
con.close()

# rule 2: clean the branch master
bm = pd.read_csv(DATA / "branch_master.csv")
bm["branch_code"] = bm["branch_code"].str.strip().str.upper()
bm["region"] = bm["region"].str.strip().str.title()
bm = bm.sort_values("updated_on").drop_duplicates("branch_code", keep="last").set_index("branch_code")

customers = pd.json_normalize(json.loads((DATA / "customers.json").read_text(encoding="utf-8")))
targets = pd.read_csv(DATA / "fee_targets.csv")

txn["branch_code"] = txn["branch_code"].str.strip().str.upper()
txn["month"] = txn["txn_ts"].dt.strftime("%Y-%m")
txn["quarter"] = txn["txn_ts"].dt.year.astype(str) + "Q" + txn["txn_ts"].dt.quarter.astype(str)
txn["region"] = bm["region"].reindex(txn["branch_code"]).values
known = txn[txn["region"].notna()]
orphans = txn[txn["region"].isna()]
h1 = known[known["month"].isin(H1)]

fees = known[known["txn_type"] == "fee"].groupby(["region", "month"])["amount"].sum()
fee_region = h1[h1["txn_type"] == "fee"].groupby("region")["amount"].sum().round(2)

by_branch = h1.pivot_table(index="branch_code", columns="txn_type", values="amount", aggfunc="sum", fill_value=0)
net = (by_branch["deposit"] - by_branch["withdrawal"]).sort_values(ascending=False)

rows = []
for region in sorted(bm["region"].unique()):
    for month in H1:
        actual = float(fees.get((region, month), 0.0))
        target = float(targets[(targets["region"] == region) & (targets["month"] == month)]["target_fee_income"].iloc[0])
        rows.append({"region": region, "month": month, "fee_income": round(actual, 2), "target": target,
                     "variance_pct": round((actual - target) / target * 100, 2)})
rm = pd.DataFrame(rows)
missed = [[r.region, r.month] for r in rm.itertuples() if r.fee_income < r.target]

east = fees["East"]
east_mom = round((east["2026-06"] - east["2026-05"]) / east["2026-05"] * 100, 2)

h1_all = txn[txn["month"].isin(H1)].merge(accounts[["account_id", "customer_id"]], on="account_id") \
    .merge(customers[["customer_id", "segment"]], on="customer_id")
active = h1_all.groupby("segment")["customer_id"].nunique()

wd = txn[txn["txn_type"] == "withdrawal"]
daily = wd.groupby(["branch_code", wd["txn_ts"].dt.strftime("%Y-%m-%d")]).size().rename("n").reset_index()
daily.columns = ["branch_code", "date", "n"]
daily["median"] = daily.groupby("branch_code")["n"].transform("median")
anomalies = sorted([r.branch_code, r.date] for r in daily[daily["n"] >= 10 * daily["median"]].itertuples())

digital = txn.assign(d=txn["channel"].isin(DIGITAL)).groupby("quarter")["d"].mean().round(4)

acc = accounts.merge(customers[["customer_id", "kyc.status"]], on="customer_id")
kyc_expired_active = int(((acc["status"] == "Active") & (acc["kyc.status"] == "Expired")).sum())

answers = {
    "fee_income_by_region_2026h1": {r: float(v) for r, v in fee_region.items()},
    "top5_branches_net_deposits_2026h1": list(net.index[:5]),
    "orphan_transactions": {"count": int(len(orphans)), "total_amount": round(float(orphans["amount"].sum()), 2)},
    "missed_fee_targets_2026h1": sorted(missed),
    "east_fee_income_mom_pct_2026_06": float(east_mom),
    "active_customers_by_segment_2026h1": {s: int(v) for s, v in active.items()},
    "withdrawal_anomalies": anomalies,
    "digital_share_by_quarter": {q: float(v) for q, v in digital.items()},
    "kyc_expired_active_accounts": kyc_expired_active,
}
(OUT / "answers.json").write_text(json.dumps(answers, indent=2), encoding="utf-8")
rm.to_csv(OUT / "region_month_fees.csv", index=False)

fig, axes = plt.subplots(1, 5, figsize=(16, 4.6), sharex=True)
for ax, (region, g) in zip(axes, rm.groupby("region")):
    ax.bar(g["month"].str[5:], g["fee_income"] / 1000, color="#2f6f8f", label="Fee income")
    ax.plot(g["month"].str[5:], g["target"] / 1000, color="#c8553d", marker="o", label="Target")
    ax.set_title(region)
    ax.set_xlabel("Month of 2026")
axes[0].set_ylabel("Fee income (thousands)")
axes[0].legend(frameon=False)
fig.suptitle("Monthly fee income against target by region, 2026 H1")
fig.tight_layout()
fig.savefig(OUT / "fee_income_vs_target.png", dpi=110)

top = fee_region.idxmax()
(OUT / "findings.md").write_text(f"""# Fee income and branch activity, 2026 H1

1. **{top} earns the most fee income**: {fee_region[top]:,.0f} in 2026 H1, against {fee_region.min():,.0f} in the
   weakest region ({fee_region.idxmin()}).
2. **East is declining**: its fee income fell {abs(east_mom):.1f}% from May to June 2026, and activity there has
   been falling since March.
3. **Targets were missed in {len(missed)} of 30 region-months**, and {len(orphans):,} posted transactions
   ({orphans['amount'].sum():,.0f} in value) sit at branches that are missing from the branch master.

Also: {len(anomalies)} branch-days show withdrawal counts at least ten times the branch's normal level, and digital
channels now carry {digital.iloc[-1] * 100:.1f}% of transactions, up from {digital.iloc[0] * 100:.1f}%.

**Recommendation:** review the East region's branches and pricing before the next quarter, and add the missing
branches to the branch master so that their activity is counted in regional reporting.
""", encoding="utf-8")
print("done")
