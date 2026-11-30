"""pareto: who or what makes up the total: the biggest contributors, their cumulative share, and how concentrated it is.

usage:
  da skill run pareto --table cache.fees --group branch_code --value fee_income [--agg sum]
  --group  what to rank (branches, products, customers)     --value  the measure (omit with --agg count)
"""
from _common import fail, load, need, num, out_path, parser, plotting, table


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--group", required=True)
    p.add_argument("--value")
    p.add_argument("--agg", default="sum", choices=["sum", "count", "mean"])
    p.add_argument("--top", type=int, default=10)
    a = p.parse_args()
    import pandas as pd
    if a.agg != "count" and not a.value:
        fail("give --value <column>, or use --agg count")
    df = load(a, [c for c in (a.group, a.value) if c])
    need(df, a.group, a.value)
    g = df.groupby(df[a.group].astype(str))
    s = (g.size() if a.agg == "count" else g[a.value].agg(a.agg)).astype(float).sort_values(ascending=False)
    s = s[s.notna()]
    total = float(s.sum())
    if not len(s) or total <= 0:
        fail("the total is zero or negative: shares make no sense here")
    share = s / total
    cum = share.cumsum()
    n80 = int((cum < 0.8).sum()) + 1
    top_share = float(share.iloc[0])
    hhi = float((share ** 2).sum())
    print(f"ok: {n80} of {len(s)} {a.group} values make up 80% of {a.value or 'rows'}; the largest, {s.index[0]}, is {top_share:.1%}")
    rows = [[k, float(v), f"{share[k]:.1%}", f"{cum[k]:.1%}"] for k, v in s.head(a.top).items()]
    print(table(rows, [a.group, a.agg if a.value is None else f"{a.agg}({a.value})", "share", "cumulative"]))
    if len(s) > a.top:
        rest = s.iloc[a.top:]
        print(f"the other {len(rest)}: {num(rest.sum())} together ({rest.sum() / total:.1%}), {num(rest.mean())} each on average")
    print(f"concentration: {'high' if hhi > 0.25 else 'moderate' if hhi > 0.15 else 'low'} (the top 3 hold {float(share.head(3).sum()):.1%}; total {num(total)})")
    plt, _ = plotting()
    k = min(len(s), 20)
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.bar(range(k), s.head(k).values, color="#2a5ad0")
    ax.set_xticks(range(k))
    ax.set_xticklabels(s.head(k).index, rotation=60, ha="right", fontsize=10)
    ax2 = ax.twinx()
    ax2.plot(range(k), cum.head(k).values * 100, color="#d9480f", lw=2.2, marker="o", ms=4)
    ax2.axhline(80, color="#888", ls="--", lw=1)
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("cumulative %")
    ax2.grid(False)
    ax.set_title(f"{n80} of {len(s)} {a.group} values make up 80% of {a.value or 'rows'}")
    fig.tight_layout()
    full, rel = out_path(a, f"pareto_{a.group}")
    fig.savefig(full, dpi=150)
    print(f"saved: {rel}")


if __name__ == "__main__":
    main()
