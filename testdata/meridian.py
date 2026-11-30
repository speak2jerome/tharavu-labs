"""Meridian Bank: one synthetic business, generated deterministically, with ground truth.

The same data feeds
  * the LLMDyno data-analyst benchmark (a small bundle: SQLite + CSV + JSON), and
  * the test sources of the Local DA agent (SQL Server, PostgreSQL, MySQL, Oracle, Cassandra, MongoDB, Excel, CSV,
    JSON, Power BI), so that cross-source answers can be checked against values computed here.

Everything is fictional. Patterns are planted on purpose so analyses have something to find:
  * the East region's activity declines from March 2026;
  * digital channels take share from branches and ATMs over time;
  * a handful of branch-days carry withdrawal spikes (see `anomalies`);
  * the branch master file is messy (case, whitespace, stale duplicates) and misses three branches;
  * loan defaults depend on credit score, debt-to-income, tenure and employment type.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

REGION_CITIES = {
    "North": ["Delhi", "Chandigarh", "Lucknow", "Jaipur"],
    "South": ["Chennai", "Bengaluru", "Hyderabad", "Kochi", "Coimbatore"],
    "East": ["Kolkata", "Bhubaneswar", "Guwahati", "Patna"],
    "West": ["Mumbai", "Pune", "Ahmedabad", "Surat"],
    "Central": ["Bhopal", "Nagpur", "Indore", "Raipur"],
}
REGIONS = list(REGION_CITIES)
REGION_WEIGHT = {"North": 0.21, "South": 0.26, "East": 0.16, "West": 0.25, "Central": 0.12}
TIERS = ["Metro", "Urban", "Semi-Urban", "Rural"]
SEGMENTS = ["Retail", "HNI", "SME", "Corporate"]
SEGMENT_P = [0.72, 0.08, 0.16, 0.04]
SEGMENT_AMOUNT = {"Retail": 1.0, "HNI": 8.0, "SME": 5.0, "Corporate": 20.0}
SEGMENT_ACTIVITY = {"Retail": 1.0, "HNI": 1.6, "SME": 2.6, "Corporate": 4.0}
PRODUCTS = ["Savings", "Current", "Fixed Deposit", "Loan"]
TXN_TYPES = ["deposit", "withdrawal", "transfer_in", "transfer_out", "fee", "loan_repayment", "loan_disbursal"]
TXN_P = [0.30, 0.27, 0.12, 0.12, 0.10, 0.06, 0.03]
TXN_MEDIAN = {"deposit": 18000, "withdrawal": 9000, "transfer_in": 22000, "transfer_out": 21000, "fee": 240,
              "loan_repayment": 14500, "loan_disbursal": 380000}
CHANNELS = ["Branch", "ATM", "NetBanking", "MobileApp", "UPI"]
DIGITAL = {"NetBanking", "MobileApp", "UPI"}
FIRST = ["Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Krishna", "Ishaan", "Rohan", "Ananya",
         "Diya", "Aadhya", "Saanvi", "Kavya", "Meera", "Priya", "Riya", "Sneha", "Nisha", "Karthik", "Rahul",
         "Vikram", "Suresh", "Deepak", "Lakshmi", "Pooja", "Neha", "Divya", "Anjali", "Manoj", "Rajesh", "Sunita",
         "Harish", "Gaurav", "Tanvi", "Farhan", "Zoya", "Joseph", "Maria"]
LAST = ["Sharma", "Verma", "Iyer", "Nair", "Reddy", "Patel", "Shah", "Mehta", "Gupta", "Singh", "Kumar", "Das",
        "Bose", "Chatterjee", "Menon", "Pillai", "Rao", "Naidu", "Joshi", "Kulkarni", "Desai", "Khan", "Fernandes",
        "D'Souza", "Banerjee", "Mukherjee", "Agarwal", "Bhat", "Hegde", "Thomas"]
COMPLAINT_TEXT = {
    "ATM": ["The ATM at the {city} branch swallowed my card and nobody at the counter could help for two days.",
            "Cash was not dispensed but my account was debited at the {city} ATM. Still waiting for the reversal.",
            "ATM out of cash every weekend in {city}. This is the third time this month."],
    "Fees": ["I was charged a non-maintenance fee although my balance was above the minimum all month.",
             "Unexplained SMS alert charges keep appearing on my statement. Please reverse them.",
             "The fee for the cheque book was debited twice from my account."],
    "Mobile App": ["The app logs me out during UPI payments and the money gets stuck for hours.",
                   "After the last update the app crashes when I open the statements page.",
                   "OTP arrives after it has expired, so I cannot log in to the mobile app."],
    "Loans": ["My home loan EMI was debited twice this month and the branch keeps asking me to wait.",
              "Loan closure letter not issued even 40 days after full repayment.",
              "The interest rate on my loan was raised without any notice or explanation."],
    "Service": ["Waited ninety minutes at the {city} branch to update my address. Only one counter was open.",
                "The relationship manager never returns calls. I want my account moved to another branch.",
                "Staff at the {city} branch were rude when I asked about a failed transfer."],
    "Cards": ["My debit card was blocked while I was travelling, with no warning.",
              "A transaction I did not make appears on my card. I reported it and heard nothing back.",
              "The replacement card has not arrived in three weeks."],
}


def _names(rng, n):
    return [f"{FIRST[a]} {LAST[b]}" for a, b in zip(rng.integers(0, len(FIRST), n), rng.integers(0, len(LAST), n))]


def _lognormal(rng, median, sigma, n):
    return np.exp(rng.normal(np.log(median), sigma, n))


def generate(seed: int = 7, n_branches: int = 60, n_customers: int = 5000, n_txn: int = 300_000,
             start: str = "2025-01-01", end: str = "2026-06-30", n_loans: int = 5000, n_events: int = 60_000,
             n_complaints: int = 1500) -> dict:
    """Returns {name: DataFrame} plus 'orphan_codes' and 'anomalies' (the planted spikes)."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")

    # ---------------------------------------------------------------- branches
    region = rng.choice(REGIONS, n_branches, p=[REGION_WEIGHT[r] for r in REGIONS])
    region[:5] = REGIONS                                   # every region has at least one branch
    city = np.array([rng.choice(REGION_CITIES[r]) for r in region])
    branches = pd.DataFrame({
        "branch_code": [f"BR{i:03d}" for i in range(1, n_branches + 1)],
        "branch_name": [f"{c} {s}" for c, s in zip(city, rng.choice(
            ["Main", "Central", "Market Road", "Station Road", "Lake View", "Tech Park", "Old Town", "Ring Road",
             "Civil Lines", "Harbour"], n_branches))],
        "region": region, "city": city,
        "tier": rng.choice(TIERS, n_branches, p=[0.25, 0.35, 0.25, 0.15]),
        "opened_on": pd.to_datetime("2005-01-01") + pd.to_timedelta(rng.integers(0, 7000, n_branches), unit="D"),
        "manager": _names(rng, n_branches),
        "staff_count": rng.integers(6, 48, n_branches),
        "sqft": rng.integers(900, 6500, n_branches),
    })
    branch_scale = pd.Series(rng.lognormal(0, 0.45, n_branches) *
                             branches["tier"].map({"Metro": 1.9, "Urban": 1.2, "Semi-Urban": 0.8, "Rural": 0.5}).values,
                             index=branches["branch_code"])

    # ---------------------------------------------------------------- customers
    seg = rng.choice(SEGMENTS, n_customers, p=SEGMENT_P)
    home = rng.choice(branches["branch_code"], n_customers, p=(branch_scale / branch_scale.sum()).values)
    home_city = branches.set_index("branch_code")["city"].reindex(home).values
    customers = pd.DataFrame({
        "customer_id": [f"C{i:06d}" for i in range(1, n_customers + 1)],
        "full_name": _names(rng, n_customers),
        "segment": seg,
        "kyc_status": rng.choice(["Verified", "Pending", "Expired"], n_customers, p=[0.90, 0.07, 0.03]),
        "risk_rating": rng.choice(["Low", "Medium", "High"], n_customers, p=[0.68, 0.25, 0.07]),
        "home_branch": home, "city": home_city,
        "age": np.clip(rng.normal(41, 13, n_customers).round(), 18, 88).astype(int),
        "joined_on": pd.to_datetime("2019-01-01") + pd.to_timedelta(rng.integers(0, 2640, n_customers), unit="D"),
        "email_opt_in": rng.random(n_customers) < 0.62,
    })

    # ---------------------------------------------------------------- accounts
    n_acc = rng.choice([1, 2, 3], n_customers, p=[0.58, 0.32, 0.10])
    owner = np.repeat(np.arange(n_customers), n_acc)
    n_accounts = len(owner)
    owner_seg = seg[owner]
    prod_p = {"Retail": [0.66, 0.06, 0.14, 0.14], "HNI": [0.40, 0.14, 0.34, 0.12],
              "SME": [0.18, 0.56, 0.08, 0.18], "Corporate": [0.05, 0.70, 0.10, 0.15]}
    product = np.empty(n_accounts, dtype=object)
    for s in SEGMENTS:
        m = owner_seg == s
        product[m] = rng.choice(PRODUCTS, m.sum(), p=prod_p[s])
    acc_branch = np.where(rng.random(n_accounts) < 0.9, home[owner], rng.choice(branches["branch_code"], n_accounts))
    joined = customers["joined_on"].values[owner]
    accounts = pd.DataFrame({
        "account_id": [f"A{i:07d}" for i in range(1, n_accounts + 1)],
        "customer_id": customers["customer_id"].values[owner],
        "branch_code": acc_branch,
        "product": product,
        "opened_on": pd.to_datetime(joined) + pd.to_timedelta(rng.integers(0, 400, n_accounts), unit="D"),
        "status": rng.choice(["Active", "Dormant", "Closed"], n_accounts, p=[0.90, 0.07, 0.03]),
        "balance": (_lognormal(rng, 42000, 1.1, n_accounts) *
                    np.vectorize(SEGMENT_AMOUNT.get)(owner_seg)).round(2),
    })
    accounts.loc[accounts["opened_on"] > days[-1], "opened_on"] = days[-1]

    # ---------------------------------------------------------------- transactions
    acc_region = branches.set_index("branch_code")["region"].reindex(accounts["branch_code"]).values
    w = (np.vectorize(SEGMENT_ACTIVITY.get)(owner_seg) * branch_scale.reindex(accounts["branch_code"]).values *
         np.where(accounts["status"] == "Active", 1.0, 0.05) * rng.lognormal(0, 0.6, n_accounts))
    acc_idx = rng.choice(n_accounts, n_txn, p=w / w.sum())
    t_region = acc_region[acc_idx]

    d = np.arange(len(days))
    trend = 1.0 + 0.35 * d / len(days)
    weekday = np.array([1.05, 1.0, 1.0, 1.02, 1.12, 0.62, 0.30])[days.day_of_week]
    monthend = np.where(days.day >= 26, 1.25, 1.0) * np.where(days.day <= 3, 1.18, 1.0)
    base = trend * weekday * monthend
    east_decline = np.where(days >= "2026-03-01",
                            np.interp(d, [d[days >= "2026-03-01"][0], d[-1]], [0.95, 0.55]), 1.0)
    day_idx = np.empty(n_txn, dtype=int)
    for r in REGIONS:
        m = t_region == r
        p = base * (east_decline if r == "East" else 1.0) * (1.0 + (0.12 * d / len(days) if r == "South" else 0.0))
        day_idx[m] = rng.choice(len(days), m.sum(), p=p / p.sum())

    ttype = rng.choice(TXN_TYPES, n_txn, p=TXN_P)
    med = np.vectorize(TXN_MEDIAN.get)(ttype).astype(float)
    seg_mult = np.vectorize(SEGMENT_AMOUNT.get)(owner_seg[acc_idx])
    amount = _lognormal(rng, 1.0, 0.85, n_txn) * med * np.where(ttype == "fee", np.sqrt(seg_mult), seg_mult)
    digital_p = 0.42 + 0.26 * day_idx / len(days)              # digital share grows from 42% to 68%
    is_digital = rng.random(n_txn) < digital_p
    channel = np.where(is_digital, rng.choice(["NetBanking", "MobileApp", "UPI"], n_txn, p=[0.25, 0.40, 0.35]),
                       rng.choice(["Branch", "ATM"], n_txn, p=[0.55, 0.45]))
    secs = np.clip(rng.normal(13.2 * 3600, 3.4 * 3600, n_txn), 0, 86399).astype(int)
    transactions = pd.DataFrame({
        "account_id": accounts["account_id"].values[acc_idx],
        "branch_code": accounts["branch_code"].values[acc_idx],
        "txn_ts": days.values[day_idx] + pd.to_timedelta(secs, unit="s"),
        "txn_type": ttype, "amount": amount.round(2), "channel": channel,
        "status": rng.choice(["posted", "reversed", "pending"], n_txn, p=[0.955, 0.025, 0.020]),
    })

    # planted withdrawal spikes: (branch, date) pairs with a burst of cash withdrawals. A spike is far outside the
    # branch's normal daily *count* of withdrawals (counts are well behaved; amounts are heavy-tailed, so a rule on
    # amounts would flag ordinary large corporate withdrawals too).
    orphan_codes = sorted(rng.choice(branches["branch_code"].values[10:], 3, replace=False))
    spike_pool = [c for c in branches["branch_code"].values[5:] if c not in orphan_codes]
    spike_branches = rng.choice(spike_pool, 6, replace=False)
    spike_days = pd.to_datetime(["2025-08-14", "2025-11-03", "2026-01-21", "2026-03-18", "2026-04-09", "2026-05-27"])
    extra, anomalies = [], []
    for b, day in zip(spike_branches, spike_days):
        pool = accounts.loc[accounts["branch_code"] == b, "account_id"].values
        if len(pool) == 0:
            continue
        daily_w = transactions.loc[(transactions["branch_code"] == b) & (transactions["txn_type"] == "withdrawal")
                                   & (transactions["status"] == "posted")]
        counts = daily_w.groupby(daily_w["txn_ts"].dt.normalize())["amount"].count()
        typical = daily_w.groupby(daily_w["txn_ts"].dt.normalize())["amount"].sum()
        k = int(max(45, np.ceil(16 * counts.median()))) if len(counts) else 45
        burst_total = float(typical.mean() + 9.0 * typical.std()) if len(typical) > 5 else 5e6
        amts = rng.dirichlet(np.ones(k)) * burst_total
        extra.append(pd.DataFrame({
            "account_id": rng.choice(pool, k), "branch_code": b,
            "txn_ts": day + pd.to_timedelta(rng.integers(9 * 3600, 17 * 3600, k), unit="s"),
            "txn_type": "withdrawal", "amount": amts.round(2), "channel": rng.choice(["Branch", "ATM"], k),
            "status": "posted"}))
        anomalies.append({"branch_code": b, "date": day.strftime("%Y-%m-%d")})
    transactions = pd.concat([transactions, *extra], ignore_index=True)
    transactions = transactions.sort_values("txn_ts", kind="stable").reset_index(drop=True)
    transactions.insert(0, "txn_id", np.arange(1, len(transactions) + 1))

    # ---------------------------------------------------------------- fee-income targets (region x month)
    # Branches missing from the branch master contribute to no region, so targets are set against the fee income an
    # analyst can attribute; a target is never within 3% of the actual, which keeps "missed / met" unambiguous.
    posted_fee = transactions[(transactions["txn_type"] == "fee") & (transactions["status"] == "posted")
                              & ~transactions["branch_code"].isin(orphan_codes)].copy()
    posted_fee["region"] = branches.set_index("branch_code")["region"].reindex(posted_fee["branch_code"]).values
    posted_fee["month"] = posted_fee["txn_ts"].dt.strftime("%Y-%m")
    actual = posted_fee.groupby(["region", "month"])["amount"].sum().reset_index()
    factor = rng.choice([0.90, 0.94, 0.97, 1.04, 1.08, 1.12], len(actual))   # never within 3% of actual: no knife edges
    targets = pd.DataFrame({"region": actual["region"], "month": actual["month"],
                            "target_fee_income": (actual["amount"] * factor / 100).round() * 100})

    # ---------------------------------------------------------------- loans
    lc = rng.integers(0, n_customers, n_loans)
    credit = np.clip(rng.normal(705, 62, n_loans), 420, 890).round()
    dti = np.clip(rng.beta(2.2, 4.0, n_loans) * 0.95, 0.03, 0.9).round(3)
    tenure = rng.choice([12, 24, 36, 48, 60, 84, 120, 180, 240], n_loans, p=[.08, .14, .2, .14, .16, .1, .08, .06, .04])
    emp = rng.choice(["Salaried", "Self-Employed", "Business", "Retired"], n_loans, p=[0.55, 0.22, 0.17, 0.06])
    lprod = rng.choice(["Personal", "Home", "Auto", "Business"], n_loans, p=[0.42, 0.20, 0.23, 0.15])
    principal = (_lognormal(rng, 420000, 0.9, n_loans) * np.vectorize(
        {"Personal": 0.6, "Home": 6.0, "Auto": 1.4, "Business": 3.2}.get)(lprod)).round(-2)
    z = (-2.35 - 0.0125 * (credit - 705) + 4.1 * (dti - 0.33) + 0.0035 * (tenure - 60)
         + np.vectorize({"Salaried": -0.25, "Self-Employed": 0.35, "Business": 0.2, "Retired": 0.05}.get)(emp)
         + np.vectorize({"Personal": 0.3, "Home": -0.5, "Auto": -0.1, "Business": 0.25}.get)(lprod))
    p_default = 1 / (1 + np.exp(-z))
    loans = pd.DataFrame({
        "loan_id": [f"L{i:06d}" for i in range(1, n_loans + 1)],
        "customer_id": customers["customer_id"].values[lc],
        "branch_code": home[lc], "loan_product": lprod, "principal": principal,
        "interest_rate": (8.2 + (760 - credit) * 0.012 + rng.normal(0, 0.4, n_loans)).round(2),
        "tenure_months": tenure,
        "disbursed_on": pd.to_datetime("2022-01-01") + pd.to_timedelta(rng.integers(0, 1500, n_loans), unit="D"),
        "credit_score": credit.astype(int), "debt_to_income": dti, "employment_type": emp,
        "emis_missed": rng.poisson(0.25 + 3.2 * p_default),
        "defaulted": (rng.random(n_loans) < p_default).astype(int),
    })

    # ---------------------------------------------------------------- app events (documents)
    ec = rng.integers(0, n_customers, n_events)
    ev_day = rng.choice(len(days), n_events, p=trend / trend.sum())
    app_events = pd.DataFrame({
        "event_id": [f"E{i:07d}" for i in range(1, n_events + 1)],
        "customer_id": customers["customer_id"].values[ec],
        "ts": days.values[ev_day] + pd.to_timedelta(rng.integers(0, 86400, n_events), unit="s"),
        "event": rng.choice(["login", "balance_check", "upi_payment", "bill_pay", "statement_download",
                             "card_block", "loan_enquiry", "support_chat"], n_events,
                            p=[0.30, 0.22, 0.20, 0.09, 0.06, 0.02, 0.05, 0.06]),
        "device_os": rng.choice(["Android", "iOS", "Web"], n_events, p=[0.62, 0.27, 0.11]),
        "app_version": rng.choice(["5.2.0", "5.3.1", "5.4.0", "6.0.0"], n_events, p=[0.1, 0.25, 0.4, 0.25]),
        "session_seconds": np.clip(rng.gamma(2.0, 95, n_events), 4, 3600).round().astype(int),
        "city": home_city[ec],
        "success": rng.random(n_events) < 0.965,
    })
    app_events.loc[(app_events["app_version"] == "6.0.0") & (app_events["event"] == "upi_payment"), "success"] = \
        rng.random(((app_events["app_version"] == "6.0.0") & (app_events["event"] == "upi_payment")).sum()) < 0.86

    # ---------------------------------------------------------------- branch footfall (time series, 2026 H1, hourly)
    fdays = days[days >= "2026-01-01"]
    hours = np.arange(9, 18)
    grid = pd.MultiIndex.from_product([branches["branch_code"], fdays, hours], names=["branch_code", "day", "hour"])
    ff = grid.to_frame(index=False)
    scale = branch_scale.reindex(ff["branch_code"]).values
    hour_shape = np.array([0.7, 1.0, 1.25, 1.3, 0.9, 0.95, 1.1, 1.0, 0.6])[ff["hour"].values - 9]
    wk = np.array([1.1, 1.0, 1.0, 1.0, 1.15, 0.7, 0.0])[pd.DatetimeIndex(ff["day"]).day_of_week]
    visitors = rng.poisson(np.clip(22 * scale * hour_shape * wk, 0, None))
    footfall = pd.DataFrame({
        "branch_code": ff["branch_code"], "day": ff["day"], "hour": ff["hour"], "visitors": visitors,
        "avg_wait_min": np.where(visitors > 0, np.clip(rng.normal(4 + visitors / 9.0, 2.0), 0.5, 90).round(1), 0.0),
    })
    footfall = footfall[footfall["visitors"] > 0].reset_index(drop=True)

    # ---------------------------------------------------------------- complaints (free text)
    cc = rng.integers(0, n_customers, n_complaints)
    cat = rng.choice(list(COMPLAINT_TEXT), n_complaints, p=[0.17, 0.2, 0.24, 0.12, 0.17, 0.10])
    created = days.values[rng.choice(len(days), n_complaints, p=trend / trend.sum())] + \
        pd.to_timedelta(rng.integers(0, 86400, n_complaints), unit="s")
    res_days = np.clip(rng.gamma(2.0, np.vectorize({"ATM": 2.2, "Fees": 1.6, "Mobile App": 3.4, "Loans": 5.5,
                                                    "Service": 2.0, "Cards": 2.8}.get)(cat)), 0.2, 60)
    unresolved = rng.random(n_complaints) < 0.08
    complaints = pd.DataFrame({
        "complaint_id": [f"CMP{i:05d}" for i in range(1, n_complaints + 1)],
        "customer_id": customers["customer_id"].values[cc], "branch_code": home[cc],
        "created_at": created, "channel": rng.choice(["Phone", "Email", "Branch", "App", "Social"], n_complaints,
                                                     p=[0.3, 0.22, 0.14, 0.26, 0.08]),
        "category": cat,
        "text": [COMPLAINT_TEXT[c][i].format(city=ct) for c, i, ct in
                 zip(cat, rng.integers(0, 3, n_complaints), home_city[cc])],
        "resolved_at": pd.Series(pd.to_datetime(created) + pd.to_timedelta(res_days, unit="D")).dt.floor("s")
        .where(~unresolved),
        "csat": np.where(unresolved, np.nan, np.clip(np.round(4.6 - res_days / 6 + rng.normal(0, 0.8, n_complaints)), 1, 5)),
    })

    # ---------------------------------------------------------------- product master
    products = pd.DataFrame({
        "product": PRODUCTS, "category": ["Deposits", "Deposits", "Deposits", "Lending"],
        "interest_rate_pct": [3.0, 0.0, 6.8, 10.5], "monthly_fee": [0, 350, 0, 0],
        "min_balance": [5000, 25000, 10000, 0],
    })
    fee_schedule = pd.DataFrame({"channel": CHANNELS, "fee_per_txn": [0, 21, 0, 0, 0],
                                 "free_txns_per_month": [None, 5, None, None, None]})

    return {"branches": branches, "customers": customers, "accounts": accounts, "transactions": transactions,
            "targets": targets, "loans": loans, "app_events": app_events, "footfall": footfall,
            "complaints": complaints, "products": products, "fee_schedule": fee_schedule,
            "orphan_codes": [str(c) for c in orphan_codes], "anomalies": anomalies, "seed": seed}


def messy_branch_master(d: dict, seed: int = 11) -> pd.DataFrame:
    """The branch master as an analyst would receive it: codes in mixed case with stray whitespace, stale duplicate
    rows (keep the latest `updated_on`), and three branches missing altogether (`orphan_codes`)."""
    rng = np.random.default_rng(seed)
    b = d["branches"][~d["branches"]["branch_code"].isin(d["orphan_codes"])].copy()
    b["updated_on"] = pd.to_datetime("2026-05-01") + pd.to_timedelta(rng.integers(0, 45, len(b)), unit="D")
    stale = b.sample(9, random_state=3).copy()
    stale["updated_on"] = stale["updated_on"] - pd.to_timedelta(rng.integers(200, 700, len(stale)), unit="D")
    stale["manager"] = _names(rng, len(stale))
    other_region = {"North": "Central", "South": "West", "East": "North", "West": "South", "Central": "East"}
    stale.iloc[:4, stale.columns.get_loc("region")] = stale["region"].iloc[:4].map(other_region).values
    out = pd.concat([b, stale], ignore_index=True).sample(frac=1.0, random_state=5).reset_index(drop=True)
    style = rng.integers(0, 4, len(out))
    code = out["branch_code"].values
    out["branch_code"] = [c if s == 0 else c.lower() if s == 1 else f" {c} " if s == 2 else f"{c.title()}  "
                          for c, s in zip(code, style)]
    out["region"] = [r if s != 1 else r.upper() for r, s in zip(out["region"], rng.integers(0, 3, len(out)))]
    out["opened_on"] = out["opened_on"].dt.strftime("%Y-%m-%d")
    out["updated_on"] = out["updated_on"].dt.strftime("%Y-%m-%d")
    return out


def nested_customers(d: dict) -> list[dict]:
    """Customers as nested JSON documents (kyc and address are sub-objects)."""
    c = d["customers"]
    return [{"customer_id": r.customer_id, "name": r.full_name, "segment": r.segment,
             "kyc": {"status": r.kyc_status, "risk": r.risk_rating},
             "address": {"city": r.city}, "home_branch": r.home_branch, "age": int(r.age),
             "joined": r.joined_on.strftime("%Y-%m-%d"), "preferences": {"email_opt_in": bool(r.email_opt_in)}}
            for r in c.itertuples(index=False)]


# -------------------------------------------------------------------- ground truth
def truth(d: dict) -> dict:
    """Answers computed from the clean frames, with the cleaning rules the tasks state."""
    t, b = d["transactions"], d["branches"]
    master = b[~b["branch_code"].isin(d["orphan_codes"])].set_index("branch_code")
    posted = t[t["status"] == "posted"].copy()
    posted["month"] = posted["txn_ts"].dt.strftime("%Y-%m")
    posted["region"] = master["region"].reindex(posted["branch_code"]).values
    known = posted[posted["region"].notna()]
    h1 = known[(known["month"] >= "2026-01") & (known["month"] <= "2026-06")]

    fee = h1[h1["txn_type"] == "fee"]
    fee_region = fee.groupby("region")["amount"].sum().round(2)
    fee_rm = (known[known["txn_type"] == "fee"].groupby(["region", "month"])["amount"].sum()).round(2)

    dep = h1[h1["txn_type"] == "deposit"].groupby("branch_code")["amount"].sum()
    wd = h1[h1["txn_type"] == "withdrawal"].groupby("branch_code")["amount"].sum()
    net = dep.sub(wd, fill_value=0).sort_values(ascending=False)

    orphans = posted[posted["region"].isna()]

    tg = d["targets"].set_index(["region", "month"])["target_fee_income"]
    rows, missed = [], []
    for r in REGIONS:
        for m in ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]:
            a, g = float(fee_rm.get((r, m), 0.0)), float(tg.get((r, m), 0.0))
            rows.append({"region": r, "month": m, "fee_income": round(a, 2), "target": g,
                         "variance_pct": round((a - g) / g * 100, 2) if g else None})
            if a < g:
                missed.append([r, m])

    east = fee_rm["East"]
    mom_east = round((east["2026-06"] - east["2026-05"]) / east["2026-05"] * 100, 2)

    acc = d["accounts"].merge(d["customers"][["customer_id", "segment", "kyc_status"]], on="customer_id")
    h1_all = posted[(posted["month"] >= "2026-01") & (posted["month"] <= "2026-06")]
    active = h1_all.merge(acc[["account_id", "customer_id", "segment"]], on="account_id")
    active_seg = active.groupby("segment")["customer_id"].nunique()

    # Anomaly rule: a branch-day whose number of posted withdrawals is at least 10 times that branch's median daily
    # number (median over days on which the branch had at least one posted withdrawal). A median-based ratio is
    # used because a z-score includes the spike in its own standard deviation and cannot flag anything at a branch
    # with few active days. `max_natural_ratio` shows how far ordinary days stay below the threshold.
    w = posted[posted["txn_type"] == "withdrawal"]
    daily = w.groupby(["branch_code", w["txn_ts"].dt.strftime("%Y-%m-%d")])["amount"].count().reset_index()
    daily.columns = ["branch_code", "date", "n"]
    daily["ratio"] = daily["n"] / daily.groupby("branch_code")["n"].transform("median")
    anomalies = sorted([[r.branch_code, r.date] for r in daily[daily["ratio"] >= 10].itertuples()])
    planted = {(a["branch_code"], a["date"]) for a in d["anomalies"]}
    natural = daily[[(b, dt) not in planted for b, dt in zip(daily["branch_code"], daily["date"])]]

    posted["quarter"] = posted["txn_ts"].dt.year.astype(str) + "Q" + posted["txn_ts"].dt.quarter.astype(str)
    dig = posted.assign(digital=posted["channel"].isin(DIGITAL)).groupby("quarter")["digital"].mean().round(4)

    kyc_expired_active = int(((acc["kyc_status"] == "Expired") & (acc["status"] == "Active")).sum())

    return {
        "fee_income_by_region_2026h1": {r: float(fee_region.get(r, 0.0)) for r in REGIONS},
        "top5_branches_net_deposits_2026h1": list(net.index[:5]),
        "net_deposits_rank5_vs_rank6_gap_pct": round(float((net.iloc[4] - net.iloc[5]) / abs(net.iloc[5]) * 100), 3),
        "orphan_transactions": {"count": int(len(orphans)), "total_amount": round(float(orphans["amount"].sum()), 2)},
        "missed_fee_targets_2026h1": missed,
        "region_month_fees": rows,
        "east_fee_income_mom_pct_2026_06": float(mom_east),
        "active_customers_by_segment_2026h1": {s: int(active_seg.get(s, 0)) for s in SEGMENTS},
        "withdrawal_anomalies": anomalies,
        "planted_anomalies": sorted([[a["branch_code"], a["date"]] for a in d["anomalies"]]),
        "max_natural_ratio": round(float(natural["ratio"].max()), 2),
        "min_planted_ratio": round(float(daily[daily["ratio"] >= 10]["ratio"].min()), 2) if anomalies else None,
        "digital_share_by_quarter": {q: float(v) for q, v in dig.items()},
        "kyc_expired_active_accounts": kyc_expired_active,
        "n_branches_in_master": int(len(master)),
        "orphan_codes": d["orphan_codes"],
        "n_transactions": int(len(t)), "n_posted": int(len(posted)),
    }


# -------------------------------------------------------------------- writers
def write_sqlite(d: dict, path: Path, tables=("transactions", "accounts")) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    try:
        for name in tables:
            df = d[name].copy()
            for c in df.columns:
                if pd.api.types.is_datetime64_any_dtype(df[c]):
                    df[c] = df[c].dt.strftime("%Y-%m-%d %H:%M:%S" if name in ("transactions", "app_events") else "%Y-%m-%d")
            df.to_sql(name, con, index=False)
        con.execute("CREATE INDEX IF NOT EXISTS ix_txn_account ON transactions(account_id)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_txn_ts ON transactions(txn_ts)")
        con.commit()
    finally:
        con.close()


def write_bench_bundle(d: dict, folder: Path) -> None:
    """The small file bundle used by the LLMDyno benchmark: SQLite + messy CSV + nested JSON + targets CSV."""
    folder.mkdir(parents=True, exist_ok=True)
    write_sqlite(d, folder / "core.db")
    messy_branch_master(d).to_csv(folder / "branch_master.csv", index=False)
    (folder / "customers.json").write_text(json.dumps(nested_customers(d)), encoding="utf-8")
    d["targets"].to_csv(folder / "fee_targets.csv", index=False)


if __name__ == "__main__":
    import sys
    data = generate(n_txn=int(sys.argv[1]) if len(sys.argv) > 1 else 300_000)
    tr = truth(data)
    for k, v in data.items():
        if isinstance(v, pd.DataFrame):
            print(f"{k:<14} {len(v):>8} rows  {list(v.columns)}")
    print(json.dumps({k: v for k, v in tr.items() if k != "region_month_fees"}, indent=1))
