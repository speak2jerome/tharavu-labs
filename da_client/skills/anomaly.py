"""anomaly: values far from what is normal for their own group (a branch, a product, a customer), with a chart.

usage:
  da skill run anomaly --table cache.daily --group branch_code --value withdrawals [--date day]
  da skill run anomaly --sql "SELECT branch_code, txn_ts::date AS day FROM cache.w" --group branch_code --date day --count --ratio 10
  --group      what defines "normal" (each group is judged against its own median); omit for one series
  --value      the measure; or --count to count rows per group and date
  --ratio R    flag a value that is at least R times its group's median (a business rule)
  --z Z        or flag by robust z-score (default 3.5; median and MAD, so the outliers do not hide themselves)
"""
from _common import fail, load, need, num, out_path, parser, plotting, table


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--group")
    p.add_argument("--value")
    p.add_argument("--date")
    p.add_argument("--count", action="store_true")
    p.add_argument("--ratio", type=float)
    p.add_argument("--z", type=float, default=3.5)
    p.add_argument("--top", type=int, default=15)
    a = p.parse_args()
    import numpy as np
    import pandas as pd
    if not a.count and not a.value:
        fail("give --value <column>, or --count with --date to count rows per group and date")
    if a.count and not a.date:
        fail("--count needs --date: rows are counted per group and date")
    df = load(a, [c for c in (a.group, a.value, a.date) if c])
    need(df, a.group, a.value, a.date)
    if a.date:
        df[a.date] = pd.to_datetime(df[a.date], errors="coerce").dt.date
        df = df.dropna(subset=[a.date])
    keys = [c for c in (a.group, a.date) if c]
    if a.count:
        d = df.groupby(keys).size().rename("value").reset_index()
    else:
        df["value"] = pd.to_numeric(df[a.value], errors="coerce")
        d = df.dropna(subset=["value"])
        d = d.groupby(keys)["value"].sum().reset_index() if a.date else d[keys + ["value"]]
    if d.empty:
        fail("nothing left to analyse after reading the values")
    g = d.groupby(a.group)["value"] if a.group else None
    med = g.transform("median") if g is not None else pd.Series(d["value"].median(), index=d.index)
    mad = (d["value"] - med).abs()
    mad = mad.groupby(d[a.group]).transform("median") if a.group else pd.Series(mad.median(), index=d.index)
    d["median"] = med
    d["ratio"] = d["value"] / med.replace(0, np.nan)
    d["z"] = 0.6745 * (d["value"] - med) / mad.replace(0, np.nan)
    if a.ratio:
        flagged = d[d["ratio"] >= a.ratio]
        rule = f"at least {a.ratio:g} times the group's median"
    else:
        flagged = d[d["z"].abs() >= a.z]
        rule = f"robust z-score of {a.z:g} or more (far from the group's median, measured in typical deviations)"
    flagged = flagged.sort_values("ratio" if a.ratio else "z", key=lambda s: s.abs(), ascending=False)
    n_groups = d[a.group].nunique() if a.group else 1
    what = f"{'rows' if a.count else a.value}" + (f" per {a.group}" if a.group else "") + (" and day" if a.date else "")
    print(f"ok: {len(flagged)} unusual value(s) among {len(d):,} ({what}; {n_groups} group(s))")
    print(f"rule: {rule}")
    if len(flagged):
        cols = keys + ["value", "median", "ratio", "z"]
        rows = [[r[c] if c in keys else float(r[c]) for c in cols] for _, r in flagged.head(a.top).iterrows()]
        print(table(rows, cols))
        if len(flagged) > a.top:
            print(f"(showing {a.top} of {len(flagged)})")
        full, rel = out_path(a, "anomalies", "csv")
        flagged[cols].to_csv(full, index=False)
        print(f"saved: {rel}")
    else:
        top = d.sort_values("ratio", ascending=False).head(3)
        print("closest to the rule: " + "; ".join(f"{' / '.join(str(r[k]) for k in keys)} = {num(r['value'])} ({r['ratio']:.1f}× median)" for _, r in top.iterrows()))
    if a.date:
        worst = flagged.iloc[0] if len(flagged) else d.sort_values("ratio", ascending=False).iloc[0]
        series = d[d[a.group] == worst[a.group]] if a.group else d
        series = series.sort_values(a.date)
        plt, _ = plotting()
        fig, ax = plt.subplots(figsize=(10, 5.5))
        ax.plot(series[a.date], series["value"], lw=1.6, color="#2a5ad0")
        marks = flagged[flagged[a.group] == worst[a.group]] if a.group and len(flagged) else flagged
        if len(marks):
            ax.scatter(marks[a.date], marks["value"], s=130, color="#d9480f", zorder=5)
            for _, r in marks.head(3).iterrows():
                ax.annotate(f"{r[a.date]}: {num(r['value'])}", (r[a.date], r["value"]), textcoords="offset points", xytext=(8, 6), fontsize=11)
        ax.axhline(float(series["median"].iloc[0]), color="#888", ls="--", lw=1.2)
        who = f"{worst[a.group]}: " if a.group else ""
        ax.set_title(f"{who}{'rows' if a.count else a.value} per day, unusual days marked" if len(marks) else f"{who}{'rows' if a.count else a.value} per day")
        fig.autofmt_xdate()
        fig.tight_layout()
        full, rel = out_path(a, "anomaly_chart")
        fig.savefig(full, dpi=150)
        print(f"saved: {rel}")


if __name__ == "__main__":
    main()
