"""forecast: the next periods of a measure, with a check of how well the method would have done on the recent past.

usage:
  da skill run forecast --table cache.monthly --date month --value fee_income [--horizon 6] [--freq M] [--agg sum]
  The last periods are held back, forecast, and compared with what happened; the error is reported next to that of
  the naive forecast ("same as a season ago"). If the method does not beat the naive one, the output says so.
"""
from _common import fail, load, need, num, out_path, parser, plotting, table

SEASON = {"D": 7, "W": 52, "M": 12, "Q": 4}
FREQ = {"D": "D", "W": "W-MON", "M": "MS", "Q": "QS"}
WORD = {"D": "day", "W": "week", "M": "month", "Q": "quarter"}


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--date", required=True)
    p.add_argument("--value")
    p.add_argument("--freq", choices=list(FREQ))
    p.add_argument("--agg", default="sum", choices=["sum", "mean", "count"])
    p.add_argument("--horizon", type=int)
    a = p.parse_args()
    import numpy as np
    import pandas as pd
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    if a.agg != "count" and not a.value:
        fail("give --value <column>, or use --agg count")
    df = load(a, [c for c in (a.date, a.value) if c])
    need(df, a.date, a.value)
    df[a.date] = pd.to_datetime(df[a.date], errors="coerce")
    df = df.dropna(subset=[a.date])
    span = (df[a.date].max() - df[a.date].min()).days
    freq = a.freq or ("D" if span <= 120 else "W" if span <= 500 else "M" if span <= 3650 else "Q")
    col = df.set_index(a.date)[a.value] if a.value else df.set_index(a.date).iloc[:, 0]
    s = (pd.to_numeric(col, errors="coerce") if a.agg != "count" else col).resample(FREQ[freq]).agg(a.agg if a.agg != "count" else "size").astype(float)
    s = s.fillna(0.0) if a.agg in ("sum", "count") else s.interpolate()
    n, period = len(s), SEASON[freq]
    if n < 8:
        fail(f"only {n} {WORD[freq]}s of history: too little to forecast", "use a finer --freq or more history")
    seasonal = n >= 2 * period + 2
    horizon = a.horizon or (period if seasonal and period <= 12 else min(6, max(2, n // 4)))
    test = min(max(2, horizon), max(2, n // 5))

    def fit(series):
        kw = {"trend": "add", "damped_trend": True, "initialization_method": "estimated"}
        if seasonal:
            kw.update(seasonal="add", seasonal_periods=period)
        return ExponentialSmoothing(series, **kw).fit()
    train, actual = s.iloc[:-test], s.iloc[-test:]
    try:
        back = fit(train).forecast(test)
        model = fit(s)
        future = model.forecast(horizon)
    except Exception as e:
        fail(f"the model could not be fitted ({type(e).__name__}: {e})", "try another --freq, or da skill run trend for a description instead")
    naive = train.iloc[-period:].values[:test] if seasonal and len(train) >= period else np.full(test, train.iloc[-1])
    if len(naive) < test:
        naive = np.resize(naive, test)
    denom = np.where(actual.values == 0, np.nan, np.abs(actual.values))
    mape = float(np.nanmean(np.abs(actual.values - back.values) / denom) * 100)
    mape_naive = float(np.nanmean(np.abs(actual.values - naive) / denom) * 100)
    resid = float(np.std(model.resid))
    label = lambda t: t.strftime({"D": "%Y-%m-%d", "W": "%Y-%m-%d", "M": "%Y-%m", "Q": "%Y-%m"}[freq])       # noqa: E731
    better = mape < mape_naive
    print(f"ok: next {horizon} {WORD[freq]}s forecast; on the last {test} it was off by {mape:.1f}% on average"
          + (f" ({'better' if better else 'NOT better'} than the naive forecast at {mape_naive:.1f}%)" if mape_naive == mape_naive else ""))
    print(f"history: {n} {WORD[freq]}s to {label(s.index[-1])}; method: Holt-Winters, damped trend" + (f", season of {period}" if seasonal else ", no seasonality (too little history)"))
    rows = [[label(t), float(v), float(v - 1.96 * resid), float(v + 1.96 * resid)] for t, v in future.items()]
    print(table(rows, [WORD[freq], "forecast", "low", "high"]))
    if not better:
        print("note: the method did not beat 'same as last season' on the recent past: prefer the naive forecast, or treat these numbers as rough")
    print("note: the range is the usual size of past errors (±1.96 standard deviations), not a guarantee")
    full, rel = out_path(a, f"forecast_{a.value or 'rows'}", "csv")
    pd.DataFrame(rows, columns=[WORD[freq], "forecast", "low", "high"]).to_csv(full, index=False)
    print(f"saved: {rel}")
    plt, _ = plotting()
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.plot(s.index, s.values, lw=2.2, color="#2a5ad0", label="actual")
    ax.plot(future.index, future.values, lw=2.2, ls="--", color="#d9480f", label="forecast")
    ax.fill_between(future.index, future.values - 1.96 * resid, future.values + 1.96 * resid, color="#d9480f", alpha=0.15)
    ax.set_title(f"{a.value or 'Rows'}: forecast for the next {horizon} {WORD[freq]}s")
    ax.legend(frameon=False, fontsize=11)
    fig.autofmt_xdate()
    fig.tight_layout()
    full, rel = out_path(a, f"forecast_{a.value or 'rows'}")
    fig.savefig(full, dpi=150)
    print(f"saved: {rel}")


if __name__ == "__main__":
    main()
