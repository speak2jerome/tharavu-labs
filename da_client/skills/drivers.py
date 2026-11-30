"""drivers: what explains an outcome: a model with a hold-out, a baseline to beat, and the main drivers.

usage:
  da skill run drivers --table lending.lending.loans --target defaulted [--features "a,b,c"] [--exclude "id,notes"]
  --target    the outcome: yes/no (0/1, true/false, two labels) or a number
  The data is split 75/25. A gradient-boosting model is compared with the simplest possible guess; drivers are
  ranked by how much shuffling each one hurts the model on the hold-out (permutation importance).
"""
from _common import fail, load, need, num, out_path, parser, plotting, table


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--target", required=True)
    p.add_argument("--features")
    p.add_argument("--exclude", default="")
    p.add_argument("--test-size", type=float, default=0.25)
    a = p.parse_args()
    import numpy as np
    import pandas as pd
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from sklearn.inspection import permutation_importance
    from sklearn.metrics import accuracy_score, mean_absolute_error, r2_score, roc_auc_score
    from sklearn.model_selection import train_test_split
    df = load(a)
    need(df, a.target)
    df = df.dropna(subset=[a.target])
    y_raw = df[a.target]
    classes = y_raw.nunique()
    if classes < 2:
        fail(f"{a.target} has a single value: there is nothing to explain")
    binary = classes == 2
    numeric_target = pd.api.types.is_numeric_dtype(y_raw) and not pd.api.types.is_bool_dtype(y_raw)
    if not binary and not numeric_target:
        fail(f"{a.target} has {classes} labels: this skill explains a yes/no outcome or a number",
             "reduce it to two classes in --sql (CASE WHEN … THEN 1 ELSE 0 END), or pick a numeric target")
    regression = numeric_target and not binary
    if binary:
        labels = sorted(y_raw.unique(), key=str)
        positive = next((v for v in labels if str(v).lower() in ("1", "true", "yes", "y", "default", "defaulted", "churned")), labels[-1])
        y = (y_raw == positive).astype(int)
    else:
        y = pd.to_numeric(y_raw, errors="coerce")
    skip = {c.strip() for c in a.exclude.split(",") if c.strip()} | {a.target}
    wanted = [c.strip() for c in a.features.split(",")] if a.features else [c for c in df.columns if c not in skip]
    need(df, *wanted)
    X, dropped, groups = pd.DataFrame(index=df.index), [], {}
    for c in wanted:
        s = df[c]
        if pd.api.types.is_datetime64_any_dtype(s) or (s.dtype == object and "date" in c.lower()):
            d = pd.to_datetime(s, errors="coerce")
            X[f"{c}__year"], X[f"{c}__month"] = d.dt.year, d.dt.month
            groups[c] = [f"{c}__year", f"{c}__month"]
        elif pd.api.types.is_bool_dtype(s):
            X[c] = s.astype(float)
            groups[c] = [c]
        elif pd.api.types.is_numeric_dtype(s):
            if s.nunique() == len(s) and len(s) > 50:
                dropped.append(f"{c} (an identifier)")
                continue
            X[c] = s.astype(float)
            groups[c] = [c]
        else:
            n = s.nunique()
            if n > 40 or n > 0.5 * len(s):
                dropped.append(f"{c} ({n} different values)")
                continue
            dummies = pd.get_dummies(s.fillna("(missing)").astype(str), prefix=c, prefix_sep="__").astype(float)
            X = pd.concat([X, dummies], axis=1)
            groups[c] = list(dummies.columns)
    if X.shape[1] == 0:
        fail("no usable features are left", "name them with --features; identifiers and free text are left out")
    if len(X) < 80:
        fail(f"{len(X)} rows are too few to hold some out", "use more data, or describe the groups with da sql instead")
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=a.test_size, random_state=7, stratify=y if binary else None)
    model = (HistGradientBoostingRegressor if regression else HistGradientBoostingClassifier)(max_depth=4, learning_rate=0.08, max_iter=250, random_state=7)
    model.fit(Xtr, ytr)
    lines = [f"{len(X):,} rows, {len(groups)} features; trained on {len(Xtr):,}, tested on {len(Xte):,} held out"]
    if regression:
        pred = model.predict(Xte)
        r2, mae, base = r2_score(yte, pred), mean_absolute_error(yte, pred), mean_absolute_error(yte, np.full(len(yte), ytr.mean()))
        headline = f"the features explain {max(r2, 0):.0%} of the variation in {a.target} (R² {r2:.2f} on the hold-out)"
        lines.append(f"typical error {num(mae)} against {num(base)} when always guessing the average ({(1 - mae / base):.0%} better)" if base else "")
        scoring, good = "r2", r2 > 0.1
    else:
        proba = model.predict_proba(Xte)[:, 1]
        auc, acc, base = roc_auc_score(yte, proba), accuracy_score(yte, proba >= 0.5), max(yte.mean(), 1 - yte.mean())
        rate = y.mean()
        headline = f"AUC {auc:.3f} on the hold-out for {a.target} = {positive} (0.5 is chance, 1.0 is perfect)"
        lines.append(f"{rate:.1%} of rows are {positive}; accuracy {acc:.1%} against {base:.1%} for always guessing the common outcome")
        lines.append("the model separates the outcomes " + ("well" if auc >= 0.8 else "moderately" if auc >= 0.65 else "only weakly: treat the drivers below as hints, not explanations"))
        scoring, good = "roc_auc", auc >= 0.6
    imp = permutation_importance(model, Xte, yte, n_repeats=6, random_state=7, scoring=scoring)
    by_col = dict(zip(X.columns, imp.importances_mean))
    ranked = sorted(((f, sum(by_col[c] for c in cols)) for f, cols in groups.items()), key=lambda x: -x[1])
    rows = []
    for f, score in ranked[:10]:
        if score <= 0:
            continue
        s = df[f]
        if f in X.columns and pd.api.types.is_numeric_dtype(X[f]) and X[f].nunique() > 2:
            rho = pd.Series(X[f]).corr(pd.Series(y, index=X.index), method="spearman")
            how = f"higher {f} goes with {'higher' if rho > 0 else 'lower'} {a.target if regression else 'chance of ' + str(positive)} (ρ {rho:+.2f})"
        else:
            means = pd.Series(y, index=df.index).groupby(s.fillna("(missing)").astype(str)).agg(["mean", "size"])
            means = means[means["size"] >= max(5, 0.01 * len(df))].sort_values("mean")
            if len(means) >= 2:
                lo, hi = means.index[0], means.index[-1]
                fmt = (lambda v: num(v)) if regression else (lambda v: f"{v:.1%}")
                how = f"highest for {hi} ({fmt(means['mean'].iloc[-1])}), lowest for {lo} ({fmt(means['mean'].iloc[0])})"
            else:
                how = ""
        rows.append([f, round(float(score), 4), how])
    print(f"ok: {headline}")
    print("\n".join(x for x in lines if x))
    if rows:
        print("main drivers (how much the model loses when the feature is shuffled):")
        print(table(rows, ["feature", "importance", "direction"]))
    else:
        print("no feature improved on guessing: the outcome is not explained by this data")
    if dropped:
        print("note: left out: " + ", ".join(dropped[:8]))
    if not good:
        print("note: the model barely beats a guess, so the ranking above is weak evidence")
    print("note: drivers are associations in this data, not proven causes")
    if rows:
        plt, _ = plotting()
        fig, ax = plt.subplots(figsize=(10, 5.5))
        names, vals = [r[0] for r in rows][::-1], [r[1] for r in rows][::-1]
        ax.barh(names, vals, color="#2a5ad0")
        ax.set_title(f"What drives {a.target}: {rows[0][0]} matters most")
        ax.set_xlabel("loss in " + ("R²" if regression else "AUC") + " when shuffled")
        fig.tight_layout()
        full, rel = out_path(a, f"drivers_{a.target}")
        fig.savefig(full, dpi=150)
        print(f"saved: {rel}")


if __name__ == "__main__":
    main()
