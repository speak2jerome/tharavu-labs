"""trend: how a measure moves over time: growth, trend, seasonality, unusual periods, with a chart.

usage:
  da skill run trend --table cache.fees --date txn_date --value amount [--freq M] [--agg sum]
  --date   the date or timestamp column          --value  the measure (omit with --agg count)
  --freq   D, W, M or Q (default: chosen from the span)      --agg  sum | mean | count | median
"""
from _common import fail, load, need, num, out_path, parser, plotting, pval

SEASON = {"D": 7, "W": 52, "M": 12, "Q": 4}
FREQ = {"D": "D", "W": "W-MON", "M": "MS", "Q": "QS"}
WORD = {"D": "day", "W": "week", "M": "month", "Q": "quarter"}


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--date", required=True)
    p.add_argument("--value")
    p.add_argument("--freq", choices=list(FREQ))
    p.add_argument("--agg", default="sum", choices=["sum", "mean", "count", "median"])
    a = p.parse_args()
    import numpy as np
    import pandas as pd
    from scipy import stats
    if a.agg != "count" and not a.value:
        fail("give --value <column>, or use --agg count")
    df = load(a, [c for c in (a.date, a.value) if c])
    need(df, a.date, a.value)
    df[a.date] = pd.to_datetime(df[a.date], errors="coerce")
    bad = int(df[a.date].isna().sum())
    df = df.dropna(subset=[a.date])
    if df.empty:
        fail(f"{a.date} holds no readable dates")
    span = (df[a.date].max() - df[a.date].min()).days
    freq = a.freq or ("D" if span <= 62 else "W" if span <= 400 else "M" if span <= 3650 else "Q")
    s = df.set_index(a.date)[a.value] if a.value else pd.Series(1, index=pd.DatetimeIndex(df[a.date]))     # count: one per row
    s = (pd.to_numeric(s, errors="coerce") if a.agg != "count" else s).resample(FREQ[freq]).agg(a.agg if a.agg != "count" else "size")
    s = s.astype(float)
    if a.agg in ("sum", "count"):
        s = s.fillna(0.0)
    s = s.dropna()
    n = len(s)
    if n < 4:
        fail(f"only {n} {WORD[freq]}(s) of data: not enough for a trend", "use a finer --freq, or look at the numbers directly")
    x = np.arange(n)
    lr = stats.linregress(x, s.values)
    first, last = s.iloc[0], s.iloc[-1]
    change = (last / first - 1) * 100 if first else float("nan")
    steps = s.pct_change().replace([np.inf, -np.inf], np.nan).dropna() * 100
    direction = "rising" if lr.slope > 0 else "falling"
    sig = lr.pvalue < 0.05
    label = lambda t: t.strftime({"D": "%Y-%m-%d", "W": "%Y-%m-%d", "M": "%Y-%m", "Q": "%Y-%m"}[freq])    # noqa: E731
    lines = [f"{n} {WORD[freq]}s from {label(s.index[0])} to {label(s.index[-1])}; {a.agg} of {a.value or 'rows'} per {WORD[freq]}",
             f"first {num(first)}, last {num(last)}" + (f" ({change:+.1f}%)" if change == change else "") +
             f"; highest {num(s.max())} in {label(s.idxmax())}, lowest {num(s.min())} in {label(s.idxmin())}",
             f"average change from one {WORD[freq]} to the next: {steps.mean():+.1f}% (median {steps.median():+.1f}%)" if len(steps) else "",
             f"trend: {direction} by {num(abs(lr.slope))} per {WORD[freq]} ({pval(lr.pvalue)}; "
             + ("a real trend" if sig else "not distinguishable from no trend") + f", R² {lr.rvalue ** 2:.2f})"]
    resid = s - (lr.intercept + lr.slope * x)
    period = SEASON[freq]
    seasonal = None
    if n >= 2 * period:
        try:
            from statsmodels.tsa.seasonal import STL
            res = STL(s, period=period, robust=True).fit()
            strength = max(0.0, 1 - res.resid.var() / (res.resid + res.seasonal).var())
            seasonal, resid = res.seasonal, res.resid
            by = seasonal.groupby(seasonal.index.month if freq in ("M", "Q") else seasonal.index.dayofweek if freq == "D" else seasonal.index.isocalendar().week).mean()
            names = {"M": "month", "Q": "month", "D": "weekday (0 = Monday)", "W": "week of the year"}[freq]
            lines.append(f"seasonality: {'strong' if strength > 0.6 else 'moderate' if strength > 0.3 else 'weak'} (strength {strength:.2f}); "
                         f"highest in {names} {by.idxmax()}, lowest in {by.idxmin()}")
        except Exception as e:
            lines.append(f"seasonality: could not be estimated ({type(e).__name__})")
    else:
        lines.append(f"seasonality: not assessed (needs at least {2 * period} {WORD[freq]}s, there are {n})")
    mad = float(np.median(np.abs(resid - np.median(resid)))) or float(resid.std()) or 1.0
    z = 0.6745 * (resid - np.median(resid)) / mad
    odd = z[np.abs(z) > 3.5].sort_values(key=np.abs, ascending=False)[:6]
    if len(odd):
        lines.append("unusual periods (far from the pattern): " + ", ".join(f"{label(t)} = {num(s[t])} ({'above' if v > 0 else 'below'})" for t, v in odd.items()))
    else:
        lines.append("unusual periods: none stand out")
    plt, _ = plotting()
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.plot(s.index, s.values, lw=2.4, color="#2a5ad0", label=a.value or "rows")
    ax.plot(s.index, lr.intercept + lr.slope * x, lw=1.6, ls="--", color="#888", label="trend")
    if len(odd):
        ax.scatter(odd.index, s[odd.index], s=110, color="#d9480f", zorder=5, label="unusual")
    ax.set_title(f"{a.value or 'Rows'} per {WORD[freq]}: {direction}" + (f", {change:+.0f}% first to last" if change == change else ""))
    ax.legend(frameon=False, fontsize=11)
    fig.autofmt_xdate()
    fig.tight_layout()
    full, rel = out_path(a, f"trend_{a.value or 'rows'}")
    fig.savefig(full, dpi=150)
    print(f"ok: {a.value or 'rows'} is {direction}" + (f" ({change:+.1f}% from first to last {WORD[freq]})" if change == change else "")
          + ("" if sig else "; the trend is not statistically clear"))
    print("\n".join(x for x in lines if x))
    if bad:
        print(f"note: {bad} row(s) had no readable date and were left out")
    print(f"saved: {rel}")


if __name__ == "__main__":
    main()
