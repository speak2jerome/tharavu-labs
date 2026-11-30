"""An analytics plugin as an installable package: experiments (A/B tests) and cohort retention.

    pip install ./examples/plugins/tharavu-experiments        (into the environment Tharavu Labs runs in)
    tharavu plugins enable experiments                        (or: Studio → Settings → Extensions)

It adds
  * `da abtest`              a gateway command: is the difference between two groups real? (runs next to the data)
  * `da skill run cohort`    a sandbox skill: a retention table and heat map by cohort
  * `da guide experiments`   how to use both, and a line in the analyst's routing table
  * the deck theme `lab`

It is the worked example of the plugin API (docs/plugins.md).
"""
from __future__ import annotations

import math
from pathlib import Path

from tharavu_labs.sdk import Arg, fail, ok, rows_table

GUIDE = """\
# Experiments and cohorts

**Is the difference between two groups real?**

    da abtest --table cache.checkout_test --group variant --metric converted
    da abtest --table cache.checkout_test --group variant --metric order_value --control A

`--metric` is a 0/1 column (a rate: two-proportion z-test) or a number (a mean: Welch's t-test); `--kind rate|mean`
overrides the guess. The answer gives each group's size and value, the lift with its 95% interval, the p-value,
and a warning when the split between the groups is itself suspicious (sample-ratio mismatch). Report the interval,
not only "significant": an interval from +0.1% to +9% and one from +4% to +5% are different findings.

**Do customers come back?**

    da skill run cohort --table cache.orders --id customer_id --date order_date --period month

One row per cohort (the period of a customer's first activity), one column per period since. It saves the
retention table and a heat map in outputs/.
"""


def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def register(api):
    @api.command("abtest", "Compare two groups of an experiment: sizes, values, the lift with its interval, the p-value, and "
                           "whether the split between the groups looks right.",
                 [Arg("--table", "the rows: a table (cache.x, files.x) with one row per unit"),
                  Arg("--group", "the column that says which group a row is in"),
                  Arg("--metric", "the outcome: a 0/1 column (a rate) or a number (a mean)"),
                  Arg("--control", "which group is the baseline (default: the first in alphabetical order)", required=False),
                  Arg("--kind", "rate or mean (default: guessed from the values)", required=False),
                  Arg("--alpha", "significance level", "float", False, 0.05)],
                 examples=["da abtest --table cache.checkout_test --group variant --metric converted"])
    def abtest(table: str, group: str, metric: str, control: str | None = None, kind: str | None = None, alpha: float = 0.05):
        g, m = '"' + group.replace('"', '""') + '"', '"' + metric.replace('"', '""') + '"'
        t = api.sql(f"SELECT CAST({g} AS VARCHAR) AS grp, count({m}) AS n, avg(CAST({m} AS DOUBLE)) AS mean, "
                    f"coalesce(var_samp(CAST({m} AS DOUBLE)), 0) AS var, min(CAST({m} AS DOUBLE)) AS lo, max(CAST({m} AS DOUBLE)) AS hi, "
                    f"count(DISTINCT CAST({m} AS DOUBLE)) AS kinds FROM {table} WHERE {g} IS NOT NULL GROUP BY 1 ORDER BY 1")
        rows = t.to_pylist()
        if len(rows) != 2:
            return fail(f"an A/B test compares two groups; '{group}' has {len(rows)} ({', '.join(str(r['grp']) for r in rows[:6])})",
                        "filter to two of them in a query first: da sql \"SELECT … WHERE … IN (…)\" --save-as <name>")
        if control is not None and str(control) not in (rows[0]["grp"], rows[1]["grp"]):
            return fail(f"there is no group '{control}'", f"groups: {rows[0]['grp']}, {rows[1]['grp']}")
        a, b = (rows[0], rows[1]) if control is None or str(control) == rows[0]["grp"] else (rows[1], rows[0])
        if min(a["n"], b["n"]) < 2:
            return fail("a group has fewer than two rows with a value")
        is_rate = (kind or "").lower() == "rate" or (kind is None and all(r["lo"] in (0, 1) and r["hi"] in (0, 1) and r["kinds"] <= 2 for r in rows))
        diff = b["mean"] - a["mean"]
        if is_rate:
            pooled = (a["mean"] * a["n"] + b["mean"] * b["n"]) / (a["n"] + b["n"])
            se_test = math.sqrt(pooled * (1 - pooled) * (1 / a["n"] + 1 / b["n"]))
            se = math.sqrt(a["mean"] * (1 - a["mean"]) / a["n"] + b["mean"] * (1 - b["mean"]) / b["n"])
            z = diff / se_test if se_test else 0.0
            p = 2 * (1 - _norm_cdf(abs(z)))
            crit, test = 1.959964 if abs(alpha - 0.05) < 1e-9 else _z(alpha), "two-proportion z-test"
        else:
            from scipy import stats
            se = math.sqrt(a["var"] / a["n"] + b["var"] / b["n"])
            if se == 0:
                return fail("the metric does not vary inside the groups, so there is nothing to test")
            df = se ** 4 / ((a["var"] / a["n"]) ** 2 / (a["n"] - 1) + (b["var"] / b["n"]) ** 2 / (b["n"] - 1))
            tstat = diff / se
            p = float(2 * stats.t.sf(abs(tstat), df))
            crit, test = float(stats.t.ppf(1 - alpha / 2, df)), "Welch's t-test"
        lo, hi = diff - crit * se, diff + crit * se
        lift = diff / a["mean"] if a["mean"] else float("nan")
        show = (lambda v: f"{v:.2%}") if is_rate else (lambda v: f"{v:,.4g}")
        total = a["n"] + b["n"]
        srm_chi = (a["n"] - total / 2) ** 2 / (total / 2) * 2
        srm_p = 1 - math.erf(math.sqrt(srm_chi / 2))                 # chi-square with one degree of freedom
        notes = [f"{test}; {'rate' if is_rate else 'mean'} of {metric}; control = {a['grp']}"]
        if srm_p < 0.001:
            notes.append(f"warning: the groups are {a['n']:,} and {b['n']:,} rows. If the split was meant to be even, that is very unlikely "
                         f"by chance (p = {srm_p:.2g}): check how units were assigned before trusting the result")
        if min(a["n"], b["n"]) < 100:
            notes.append("small groups: the interval is wide and the result fragile")
        verdict = (f"{b['grp']} is {'higher' if diff > 0 else 'lower'} than {a['grp']} by {show(abs(diff))}"
                   + (f" ({lift:+.1%})" if lift == lift else "") + f", 95% interval {show(lo)} to {show(hi)}, p = {p:.3g}: "
                   + ("a real difference at this level" if p < alpha else "not distinguishable from chance at this level"))
        return ok(verdict, table=rows_table(["group", "rows", "rate" if is_rate else "mean", "std dev"],
                                            [[r["grp"], r["n"], show(r["mean"]), "" if is_rate else f"{math.sqrt(r['var']):,.4g}"] for r in (a, b)]),
                  notes=notes, hint="report the interval and the sizes with the verdict; a difference that is real may still be too small to matter")

    api.skill(Path(__file__).parent / "skills" / "cohort.py")
    api.guide("experiments", GUIDE, route=("Is the gap between two groups of an experiment real; do customers come back",
                                           "`da abtest` · `da skill run cohort` (`da guide experiments`)", "comparing two averages by eye"))
    api.deck_theme("lab", {"about": "Clinical white with a violet accent, outlined cards. Experiments, research readouts.",
                           "colors": {"accent": "#5B3FD6", "accent2": "#12A594", "panel": "#F4F2FB", "line": "#DAD5F0"},
                           "fonts": {"heading": "Calibri", "body": "Calibri"}, "style": {"header": "underline", "cover": "frame", "cards": "outline"}})


def _z(alpha: float) -> float:
    """The normal quantile for a two-sided level, by bisection (no SciPy needed for rates)."""
    lo, hi = 0.0, 10.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if 2 * (1 - _norm_cdf(mid)) > alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2
