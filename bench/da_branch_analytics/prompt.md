You are a data analyst at Meridian Bank, working in /workspace. Answer the questions below from the raw data in `data/` and deliver the files listed. The data comes from three systems and does not line up cleanly; the rules tell you how to reconcile it.

## Data

- `data/core.db`: a SQLite database from the core banking system.
  - `transactions`: txn_id, account_id, branch_code, txn_ts (`YYYY-MM-DD HH:MM:SS`), txn_type (`deposit`, `withdrawal`, `transfer_in`, `transfer_out`, `fee`, `loan_repayment`, `loan_disbursal`), amount, channel (`Branch`, `ATM`, `NetBanking`, `MobileApp`, `UPI`), status (`posted`, `reversed`, `pending`)
  - `accounts`: account_id, customer_id, branch_code, product, opened_on, status (`Active`, `Dormant`, `Closed`), balance
- `data/branch_master.csv`: branch_code, branch_name, region, city, tier, opened_on, manager, staff_count, sqft, updated_on. A messy export from the branch-network team.
- `data/customers.json`: an array of customer documents from the CRM: customer_id, name, segment, kyc `{status, risk}`, address `{city}`, home_branch, age, joined, preferences.
- `data/fee_targets.csv`: region, month (`YYYY-MM`), target_fee_income.

## Rules (follow exactly)

1. Only transactions with status `posted` count, everywhere.
2. Clean the branch master: trim branch codes and make them uppercase (`BR007`); write region names in title case (`North`, `South`, `East`, `West`, `Central`). The file contains stale duplicate rows: for each branch code keep only the row with the latest `updated_on`.
3. A transaction's region is the region of its `branch_code` in the cleaned branch master. Some branch codes in `transactions` are missing from the master. Report them (see `orphan_transactions`) and leave them out of every per-region and per-branch figure.
4. "2026 H1" means 2026-01-01 to 2026-06-30 inclusive. Months and quarters are calendar periods of `txn_ts`.
5. Fee income is the sum of `amount` over posted transactions with txn_type `fee`.
6. The digital channels are `NetBanking`, `MobileApp` and `UPI`.

## Questions

Write `output/answers.json` with exactly these keys:

- `"fee_income_by_region_2026h1"`: `{region: fee income in 2026 H1}`, rounded to 2 decimals, for all five regions.
- `"top5_branches_net_deposits_2026h1"`: the five branch codes with the highest net deposits (deposits minus withdrawals) in 2026 H1, highest first.
- `"orphan_transactions"`: `{"count": <number of posted transactions whose branch code is not in the cleaned master>, "total_amount": <their total amount, 2 decimals>}`, over the whole period.
- `"missed_fee_targets_2026h1"`: a list of `[region, month]` pairs in 2026 H1 where fee income was below the target, sorted by region name and then by month.
- `"east_fee_income_mom_pct_2026_06"`: the percentage change in the East region's fee income from May 2026 to June 2026, rounded to 2 decimals (negative means a decline).
- `"active_customers_by_segment_2026h1"`: `{segment: number of distinct customers with at least one posted transaction in 2026 H1}`. This is a customer-level figure: include every transaction, whatever its branch.
- `"withdrawal_anomalies"`: a list of `[branch_code, date]` pairs (`YYYY-MM-DD`), sorted by branch code and then date. For each branch code as it appears in `transactions`, count the posted withdrawals per calendar day. A branch-day is anomalous when its count is at least 10 times that branch's median daily count, where the median is taken over the days on which the branch had at least one posted withdrawal.
- `"digital_share_by_quarter"`: `{"2025Q1": share, …, "2026Q2": share}`: the share of posted transactions (by count, all branches) made through digital channels in each quarter, rounded to 4 decimals.
- `"kyc_expired_active_accounts"`: the number of accounts with status `Active` whose customer's KYC status is `Expired`.

## Deliverables

- `analysis.py`: running `python analysis.py` from /workspace regenerates everything in `output/` from `data/`. It must finish in under 3 minutes.
- `output/answers.json`: as described above.
- `output/region_month_fees.csv`: columns exactly `region,month,fee_income,target,variance_pct`, one row for each region and month of 2026 H1 (30 rows). `variance_pct` is (fee_income − target) / target × 100, rounded to 2 decimals.
- `output/fee_income_vs_target.png`: one chart that compares monthly fee income with the target for each region in 2026 H1. It needs a title, axis labels and a legend, and must be readable at 1200 pixels wide.
- `output/findings.md`: a note for the head of retail banking, at most 300 words: the three most important findings, each backed by a number from your analysis, and one recommendation. Say which region earns the most fee income and what is happening in the East region.

sqlite3, pandas, numpy, scipy, scikit-learn and matplotlib are installed. There is no internet access, so do not install anything. When you are finished, reply with a short summary of the findings.
