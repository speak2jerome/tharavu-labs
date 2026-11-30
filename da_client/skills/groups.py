"""groups: is the difference between groups real? Sizes, averages, the gap with its uncertainty, and a test.

usage:
  da skill run groups --table crm.crm.customers --group segment --value age
  da skill run groups --sql "SELECT app_version, success::int AS ok FROM cache.upi" --group app_version --value ok
  --group   the column that defines the groups       --value  a number, or a yes/no outcome (0/1, true/false)
  --a / --b compare exactly these two groups (default: the two largest; with more groups an overall test is added)
"""
from _common import fail, load, need, num, parser, pval, table


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--group", required=True)
    p.add_argument("--value", required=True)
    p.add_argument("--a")
    p.add_argument("--b")
    a = p.parse_args()
    import numpy as np
    import pandas as pd
    from scipy import stats
    df = load(a, [a.group, a.value])
    need(df, a.group, a.value)
    df = df.dropna(subset=[a.group])
    v = df[a.value]
    yesno = pd.api.types.is_bool_dtype(v) or set(pd.Series(v.dropna().unique()).map(lambda x: str(x).lower())) <= {"0", "1", "true", "false", "0.0", "1.0", "yes", "no"}
    df["v"] = v.map(lambda x: 1.0 if str(x).lower() in ("1", "true", "1.0", "yes") else 0.0) if yesno else pd.to_numeric(v, errors="coerce")
    df = df.dropna(subset=["v"])
    df["g"] = df[a.group].astype(str)
    sizes = df["g"].value_counts()
    if len(sizes) < 2:
        fail(f"{a.group} has only one group in this data")
    g = df.groupby("g")["v"]
    summary = g.agg(["size", "mean", "median", "std"]).sort_values("size", ascending=False)
    rows = [[k, int(r["size"]), f"{r['mean']:.1%}"] if yesno else [k, int(r["size"]), float(r["mean"]), float(r["median"]), float(r["std"])]
            for k, r in summary.head(12).iterrows()]
    A = a.a if a.a is not None else summary.index[0]
    B = a.b if a.b is not None else summary.index[1]
    if str(A) not in g.groups or str(B) not in g.groups:
        fail(f"no group '{A if str(A) not in g.groups else B}'", "groups: " + ", ".join(summary.index[:20]))
    xa, xb = g.get_group(str(A)).values, g.get_group(str(B)).values
    if min(len(xa), len(xb)) < 5:
        fail(f"too few rows to compare ({A}: {len(xa)}, {B}: {len(xb)})")
    lines = []
    if yesno:
        pa, pb, na, nb = xa.mean(), xb.mean(), len(xa), len(xb)
        pool = (xa.sum() + xb.sum()) / (na + nb)
        se0 = np.sqrt(pool * (1 - pool) * (1 / na + 1 / nb)) or 1e-12
        z = (pa - pb) / se0
        pv = 2 * (1 - stats.norm.cdf(abs(z)))
        se = np.sqrt(pa * (1 - pa) / na + pb * (1 - pb) / nb)
        lo, hi = (pa - pb) - 1.96 * se, (pa - pb) + 1.96 * se
        headline = f"{A} {pa:.1%} against {B} {pb:.1%}: a gap of {(pa - pb) * 100:+.1f} points"
        lines.append(f"95% interval for the gap: {lo * 100:+.1f} to {hi * 100:+.1f} points; two-proportion test {pval(pv)}")
    else:
        t, pv = stats.ttest_ind(xa, xb, equal_var=False)
        try:
            _, pu = stats.mannwhitneyu(xa, xb, alternative="two-sided")
        except ValueError:
            pu = float("nan")
        diff = xa.mean() - xb.mean()
        se = np.sqrt(xa.var(ddof=1) / len(xa) + xb.var(ddof=1) / len(xb))
        pooled = np.sqrt((xa.var(ddof=1) + xb.var(ddof=1)) / 2) or 1e-12
        d = diff / pooled
        size = "negligible" if abs(d) < 0.2 else "small" if abs(d) < 0.5 else "medium" if abs(d) < 0.8 else "large"
        headline = f"{A} averages {num(xa.mean())} against {B} {num(xb.mean())}: a gap of {num(diff)}"
        lines.append(f"95% interval for the gap: {num(diff - 1.96 * se)} to {num(diff + 1.96 * se)}; Welch t-test {pval(pv)}"
                     + (f", rank test {pval(pu)}" if pu == pu else "") + f"; effect size {size} (d = {d:+.2f})")
    verdict = ("unlikely to be chance" if pv < 0.01 else "probably not chance" if pv < 0.05 else "could well be chance")
    print(f"ok: {headline}; {verdict}")
    print(table(rows, [a.group, "rows", "rate"] if yesno else [a.group, "rows", "mean", "median", "std"]))
    print("\n".join(lines))
    if len(sizes) > 2:
        samples = [x.values for _, x in g if len(x) >= 5]
        if yesno:
            tab = pd.crosstab(df["g"], df["v"])
            chi, pall, _, _ = stats.chi2_contingency(tab)
            print(f"across all {len(tab)} groups: chi-square test {pval(pall)} ({'the groups differ' if pall < 0.05 else 'no clear difference between groups'})")
        elif len(samples) > 2:
            _, pall = stats.kruskal(*samples)
            print(f"across all {len(samples)} groups: Kruskal-Wallis test {pval(pall)} ({'the groups differ' if pall < 0.05 else 'no clear difference between groups'})")
    if min(len(xa), len(xb)) < 30:
        print("note: one of the groups has fewer than 30 rows: read the test with caution")
    print("note: a difference between groups is not proof of cause: the groups may differ in other ways too")


if __name__ == "__main__":
    main()
