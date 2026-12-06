# Output quality, plan_d63bc0fc39 (graded by reading each run's deliverables)

Rubric, 1–5 each.

Branch analytics (all answers are prescribed, so quality is in the note, the chart and the code):
- **Insight**: beyond restating the answers: trend context, root cause (East: fee *volume* fell 110 → 67 fee
  transactions Jan → Jun while the average fee held at 590–710; nobody yet), cross-checks.
- **Accuracy**: every number in the note checked against the raw data (verify_branch.py).
- **Action**: is the recommendation specific, owned, tied to a finding.
- **Communication**: fit for a head of retail banking, ≤300 words, structure, units (INR, not $).
- **Chart**: readable at 1200 px, title/labels/legend, no overlaps, comparability.

Churn pipeline:
- **Method**: features engineered, model choice and comparison, CV done properly (pipeline inside CV), leakage.
- **Hidden test AUC** (LLMDyno's grade_extra; reference 0.8708).
- **Drivers**: univariate means vs model-based (coefficients, odds ratios, importances), quantified.
- **Report**: for a business audience, explains anomalies, caveats. The truth about June: events run to
  2026-06-30 (not a partial month); active customers fell 2,639 (Apr) → 2,254 (May) → 856 (Jun) and purchases
  1,226 → 848 → 283: activity collapses as churners leave. A February purchase spike (2,624 vs ~1,200 raw events)
  is also there. A strong report notices the June collapse and ties it to churn.
- **Data correctness**: failed hidden tests.

## Runs

### Q4-IQ4 + Pi, branch (15/15, 98 s)
- Insight 2: three findings that restate answers (West top, East −24.4% MoM, digital 60.7→66.0%). No trend
  context for East, no root cause.
- Accuracy 5: all numbers right.
- Action 2: "review the June fee changes at the declining branches" assumes a fee change nobody showed.
- Communication 3: 175 words, clear; uses $ for an Indian bank (UPI, INR).
- Chart 2: legend sits on the title; tiny "01/26" ticks; no x label; per-region scales.

### Q4-IQ4 + OpenCode, branch (15/15, 347 s)
- Insight 3: names the three orphan branch codes, quantifies the KYC and anomaly flags with an example
  (BR014 2026-04-09, 45 vs median 1), notes West missed 4 targets → target calibration.
- Accuracy 4: one error: "the slide has been steady since April" (East rose in May, 47.9k → 55.9k).
- Action 5: three concrete actions (reconcile master with the three codes, block new business on 212 KYC-expired
  accounts, East pricing/channel review) plus target calibration.
- Communication 4: 248 words, dense but clear; no currency unit.
- Chart 4: clean, shared y-axis (Central flat but regions comparable), proper legend and labels.

### Q4-IQ4 + Qwen Code, branch (15/15, 472 s)
- Insight 4: West = 42.6% of a ₹1.72M pool; 17 of 30 region-months missed; Central missed 5 of 6; East −43.5%
  since January ("sustained erosion, not a one-off"); digital share up while fee income flat → channel-mix
  insight. Still no volume-vs-price split.
- Accuracy 5: every figure verified.
- Action 4: East diagnostic before Q3 close, re-baseline targets on channel mix, digital-to-fee conversion offer.
- Communication 5: 261 words, headed sections, ₹, period stated.
- Chart 3: richest (H1 total in each panel title, own scales, stated in a subtitle) but the y label overlaps
  the tick labels and the x label collides with the legend.

### Q4-IQ4 + Pi, churn (21/22, 104 s; test AUC 0.866, reference 0.871, CV 0.858)
- Method 3: sensible features (engagement, revenue, recency, tickets, tenure, signup month, plan, country),
  one-hot + scaling in a Pipeline, stratified 5-fold CV. Logistic regression only: imports
  HistGradientBoosting and never compares it.
- Data correctness 4: failed `days_since_last_event` (counted from the last event's timestamp, not its date).
- Drivers 3: univariate means (events 25.5 vs 46.2, recency 130 vs 48 days, tickets 1.44 vs 0.70, plan and
  country churn rates); no coefficients or effect sizes from the model.
- Report 3: clear and complete; the June revenue collapse (7.3k vs ~30k) is in the table without a word in
  the report (the final chat message guessed "partial month" without checking).

### Q4-IQ4 + OpenCode, churn (22/22, 635 s; test AUC 0.867, CV 0.860)
- Method 3: logistic regression with stronger regularisation (C=0.01), login and page-view counts and tenure
  added; stratified 5-fold CV in a Pipeline. Still one model family, no comparison.
- Data correctness 5: every hidden test passed.
- Drivers 5: recency banded into churn rates (6% at 0-7 days → 78% at 91-180 → 91% past 180) and the jump at
  ~90 days named; the model's coefficient signs reported and agreeing with the univariate view.
- Report 5: explains June correctly ("a real trend in the data, not missing records"); three recommendations,
  the first a concrete trigger (outreach at ~90 days without an event).

### Q4-IQ4 + Qwen Code, churn (22/22, 942 s; test AUC 0.868, CV 0.860)
- Method 4: engineered rate and window features (events per month, events in the last 30/90 days, tickets per
  100 events, plan as an ordinal), L2 logistic regression, out-of-fold predictions for the CV AUC, an
  in-sample check for overfitting (+0.006), permutation importance (recency 0.225 ≫ tickets 0.033). Still one
  model family; the importances are computed on the training data it was fitted on.
- Data correctness 5: every hidden test passed.
- Drivers 5: banded churn rates for recency, plan, country, tickets, purchases, spend quartiles and tenure; a
  negative finding stated (tenure is not a driver, 34–36% across bands; age weak and not monotonic).
- Report 5+: found the trap nobody else mentioned: cleaning removes 73k of revenue, almost all in February, where
  1,555 purchase rows of 1,447 unknown customers make the raw month look like a 3.3× spike ("do not quote revenue
  from the raw export"). Explains June with daily evidence (≈120 events/day falling to 18, all 30 days present).
  Recommendation tied to the scores (315 customers above 0.5).

### Q4-IQ3 + Pi, branch (15/15, 108 s)
- Insight 2: restates the answers; adds 17 of 30 region-months missed (3 East). No trend context for East.
- Accuracy 5.
- Action 3: three actions (East campaign, fix the branch-master feed, KYC refresh), the first generic.
- Communication 3: 156 words, plain; numbers without a unit.
- Chart 2: grouped bars per region are clear, but a legend of ten duplicated entries covers the North panel's
  title and a sixth, empty panel is left on the figure.

### Q4-IQ3 + OpenCode, branch (15/15, 475 s)
- Insight 4: East = 20.9% of the pool and the steepest decline (−43.5% Jan → Jun); "June still beat its target
  by 6.5%, so the risk is momentum, not a breach yet"; 17 of 30 missed, Central 5; orphan codes named.
- Accuracy 5: every figure verified.
- Action 4: 90-day East recovery plan plus a data-hygiene sprint, both before Q3 targets are set ("no new
  waivers" is an assumption).
- Communication 5: memo header (to, period, basis), INR, 247 words.
- Chart 4: clean small multiples, own scales, one legend; the axis says "INR thousands" while the ticks already
  read "80k" (thousand thousands).

### Q4-IQ3 + Qwen Code, branch (15/15, 439 s)
- Insight 5: the best branch note: every region against its half-year target (West −2.69% of ₹755,600, East
  −0.57%, bank −1.37%), East's decline compared with the next steepest (North −7.9%), and **East's June "beat"
  explained: its June target was cut from ₹60,400 to ₹39,700**. Ends on "East needs volume recovery rather than a
  lower target": the right diagnosis, though not shown with the fee-count split.
- Accuracy 5: every figure verified, the targets included.
- Action 4: reconcile the orphan codes before the next cycle, East on a monthly fee-recovery plan.
- Communication 5: 239 words, ₹, three numbered findings.
- Chart 3: one grouped panel, all regions and dashed targets: comparable but busy; the legend brushes the West line.

### Q4-IQ3 + Pi, churn (20/22, 105 s; test AUC 0.840, reference 0.871, CV 0.833)
- Method 3: the only run so far to use gradient boosting (HistGradientBoosting) with permutation importance, and
  it scores below every logistic regression (0.840 on the hidden labels): no comparison was made, so it did not
  find out.
- Data correctness 3: failed `days_since_last_event` and the tighter AUC test.
- Drivers 3: univariate means plus permutation importance (recency 0.254 ≫ the rest).
- Report 3: complete and short; June not explained.

### Q4-IQ3 + OpenCode, churn (21/22, 880 s; test AUC 0.864, CV 0.862)
- Method 4: 29 numeric features plus one-hot, L2 logistic regression (C=0.1), stratified CV, refit on all
  labelled customers.
- Data correctness 3: `top_countries_by_revenue` written as objects with revenue, not the three codes asked for.
- Drivers 1: **the report has no churn-drivers section at all**, which the task asks for (LLMDyno's loose check
  passed it).
- Report 2: written for an engineer (pipeline steps, data-quality bullet list), not a business audience; June not
  explained.

### Q4-IQ3 + Qwen Code, churn (22/22, 894 s; test AUC **0.870**, reference 0.871, CV 0.860)
- Method 5: **the only run to compare model families** (gradient boosting, random forest, extra trees, histogram
  boosting against logistic regression, same 5-fold protocol; the transcript shows the comparisons) and keep the
  simplest that won; log-transformed counts, events per day; permutation importance measured **out of fold**,
  averaged over the five folds. Best hidden-test AUC of all runs, within 0.001 of the reference.
- Data correctness 5: every hidden test passed.
- Drivers 4: means and churn rates by plan and country, model-based importances; tenure shown flat in the table
  but not called out as a non-driver.
- Report 5: adds the caveat a careful analyst would: the features describe the window in which churn was
  observed, so a production early-warning model needs a snapshot taken before it. Charts embedded. June's
  collapse is in the table but not explained.

### Q38-27B + Pi, branch (15/15, 341 s) — baseline
- Insight 3: 17 of 30 missed; Central's targets possibly unrealistic; adds deposit concentration (BR006 at
  INR 131.8M, far ahead of the rest), which no Qwen 4 note mentioned; East only as a month-on-month drop, no
  January-to-June trend.
- Accuracy 4: "total fee income INR 1,822,873" silently includes the 97,877 of fee income at the three orphan
  branches, which rule 3 leaves out of regional figures, so the shares (West 40.3%, East 19.8%) are of a mixed
  base (of the regional total they are 42.6% and 20.9%).
- Action 4: East pricing and product audit in the three missed months, reconcile the branch master.
- Communication 4: memo form, INR, 230 words.
- Chart 4: one panel per region, values printed on every point, clear legends; the y-axes do not start at zero,
  which exaggerates the swings.

### Q38-27B + OpenCode, branch (15/15, 503 s) — baseline
- Insight 3: West 42.6% of the total; 13 of 30 met; East's June drop the steepest of any region (checked: North
  −17.7%, the others rose); BR006 deposit lead; no January-to-June trend for East.
- Accuracy 5.
- Action 4: reset H2 targets with East first, a branch-by-branch look at June, the branch master, a KYC sweep.
- Communication 4: 214 words, INR, plain.
- Chart 1: 30 region-month pairs on one axis, the tick labels overlap into an unreadable band; region and month
  cannot be told apart at 1200 px.

### Q38-27B + Qwen Code, branch (15/15, 1,147 s) — baseline
- Insight 5: West 42.6%; which regions missed their half-year target (all but South, checked); East −43.5%
  January to June, 2,084 short of its H1 target and "targets were already cut in Q2, but the decline is
  structural"; the six withdrawal spikes quantified and read as possible ATM/cash-out runs. On a par with
  Q4-IQ3 + Qwen Code.
- Accuracy 5: all checked; "against a daily median of one" is true for five of the six (BR039's is two).
- Action 5: re-attribute the three orphan codes before Q3 planning, an East fee schedule and channel-mix review
  before resetting its target, anomalies and KYC routed to compliance.
- Communication 4: 218 words; amounts without a unit.
- Chart 4: one panel, solid actual and dashed target per region, readable at 1200 px; Central is squashed at the
  bottom and the ten-entry legend is long. Took 19 minutes, the slowest run so far.

### Q38-27B + Pi, churn (22/22, 1,535 s; test AUC 0.857, CV 0.853) — baseline
- Method 3: random forest (500 trees, min leaf 5) on the required features only, no engineered ones, no
  comparison; per-fold AUCs reported, which is good practice.
- Data correctness 5: every hidden test passed.
- Drivers 3: clear means and plan churn rates, ratios in words (55% of the events, 54% of the purchases); the
  model's view is impurity importance, which flatters continuous features: age gets 0.052 while the same report
  shows it has no effect (37.3 vs 37.9).
- Report 3: complete; June not explained; $ for an unspecified currency. Took 25½ minutes, 15× the Qwen 4 + Pi run.

### Q38-27B + OpenCode, churn (21/22, 335 s; test AUC 0.849, CV 0.843) — baseline
- Method 2: default random forest (300 trees, no tuning) on the required features; no comparison.
- Data correctness 4: failed the tighter AUC test (0.849, more than 0.015 below the reference).
- Drivers 1: a list of five impurity importances, age fourth at 9.4% although it has no effect; no rates, no
  direction (does more of a feature mean more or less churn?), nothing for a business reader.
- Report 1: bare: key numbers, the revenue table, the five importances, the AUC. No explanation, no caveat, no
  June, no recommendation.

### Q38-27B + Qwen Code, churn (21/22, 477 s; test AUC 0.838, CV 0.832) — baseline
- Method 3: histogram gradient boosting with set parameters, no comparison; the lowest hidden-test AUC of all
  18 runs, failing the tighter AUC test.
- Data correctness 4.
- Drivers 4: recency banded (13% in the last 30 days → 91% past 180), tickets and purchases as churn rates; a
  "100%" bucket of two customers shown without a word about its size.
- Report 3: clear, ends on who to target; June not explained.
