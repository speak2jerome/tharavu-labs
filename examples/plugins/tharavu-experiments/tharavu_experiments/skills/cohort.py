"""cohort: do they come back? Retention by cohort: the share of each starting group still active in each later period.

usage:
  da skill run cohort --table cache.orders --id customer_id --date order_date [--period month|week|quarter]
  --id    who (customer, account, user)      --date  when they were active      --periods  how many periods to show
"""
from _common import fail, load, need, out_path, parser, plotting, table


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--id", required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--period", default="month", choices=["week", "month", "quarter"])
    p.add_argument("--periods", type=int, default=12)
    a = p.parse_args()
    import pandas as pd
    df = load(a, [a.id, a.date])
    need(df, a.id, a.date)
    df[a.date] = pd.to_datetime(df[a.date], errors="coerce")
    df = df.dropna(subset=[a.id, a.date])
    if df.empty:
        fail(f"no usable dates in {a.date}")
    freq = {"week": "W", "month": "M", "quarter": "Q"}[a.period]
    df["period"] = df[a.date].dt.to_period(freq)
    df["cohort"] = df.groupby(a.id)["period"].transform("min")
    df["age"] = (df["period"] - df["cohort"]).apply(lambda d: d.n)
    counts = df.groupby(["cohort", "age"])[a.id].nunique().unstack(fill_value=0)
    if counts.shape[0] < 2 or counts.shape[1] < 2:
        fail("there is only one cohort or one period: nothing to compare", "use a longer stretch of dates, or a shorter --period")
    counts = counts.loc[:, [c for c in counts.columns if c <= a.periods]]
    sizes = counts[0]
    ret = counts.div(sizes, axis=0)
    last_full = max(1, counts.shape[1] - 1)
    # only cohorts old enough to have had the chance: a cohort that started last month has no month-3 figure, not a zero
    newest = df["period"].max()
    for cohort in ret.index:
        reach = (newest - cohort).n
        ret.loc[cohort, [c for c in ret.columns if c > reach]] = float("nan")
    first = ret[1].dropna() if 1 in ret.columns else None
    headline = (f"{first.mean():.0%} of a cohort is active again in the {a.period} after its first" if first is not None and len(first)
                else "retention by cohort")
    print(f"ok: {headline} ({len(sizes)} cohorts, {int(sizes.sum()):,} {a.id} values)")
    shown = ret.tail(10)
    rows = [[str(c), int(sizes[c])] + [("" if v != v else f"{v:.0%}") for v in shown.loc[c].values[:8]] for c in shown.index]
    print(table(rows, ["cohort", "size"] + [f"+{int(c)}" for c in shown.columns[:8]]))
    if last_full >= 3 and 3 in ret.columns:
        early, late = ret[3].dropna().head(3).mean(), ret[3].dropna().tail(3).mean()
        if early == early and late == late and abs(late - early) >= 0.03:
            print(f"note: {a.period}-3 retention is {late:.0%} in the latest cohorts against {early:.0%} in the earliest: it is "
                  f"{'improving' if late > early else 'getting worse'}")
    csv_full, csv_rel = out_path(a, "cohort_retention", "csv")
    out = ret.copy()
    out.insert(0, "size", sizes)
    out.index = out.index.astype(str)
    out.to_csv(csv_full, index_label="cohort")
    plt, sns = plotting()
    fig, ax = plt.subplots(figsize=(10, max(4.5, 0.42 * len(ret) + 1.5)))
    sns.heatmap(ret.iloc[:, 1:] * 100, annot=True, fmt=".0f", cmap="Blues", cbar=False, ax=ax, annot_kws={"size": 9}, linewidths=0.5, linecolor="white")
    ax.set_title(f"{headline} (%)", fontsize=14)
    ax.set_xlabel(f"{a.period}s since first activity")
    ax.set_ylabel("cohort")
    ax.set_yticklabels([str(c) for c in ret.index], rotation=0, fontsize=9)
    fig.tight_layout()
    full, rel = out_path(a, "cohort_retention")
    fig.savefig(full, dpi=150)
    print(f"saved: {rel}")
    print(f"saved: {csv_rel}")


if __name__ == "__main__":
    main()
