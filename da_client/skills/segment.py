"""segment: natural groups in the data (clusters), how many there are, and what sets each one apart.

usage:
  da skill run segment --table cache.customer_features --features "age,balance,txn_count" [--k 4] [--id customer_id]
  --features  numeric columns to group by (they are standardised)      --k  number of groups (default: chosen 2–8)
  --id        a key column: the group of every row is then saved as cache.<name> for joining back
"""
from _common import da, fail, load, need, num, out_path, parser, plotting, table


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--features", required=True)
    p.add_argument("--k", type=int)
    p.add_argument("--id")
    a = p.parse_args()
    import numpy as np
    import pandas as pd
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA
    from sklearn.metrics import silhouette_score
    from sklearn.preprocessing import StandardScaler
    feats = [f.strip() for f in a.features.split(",") if f.strip()]
    df = load(a, feats + ([a.id] if a.id else []))
    need(df, *feats, a.id)
    X = df[feats].apply(pd.to_numeric, errors="coerce")
    keep = X.notna().all(axis=1)
    dropped = int((~keep).sum())
    X, df = X[keep], df[keep]
    if len(X) < 30:
        fail(f"{len(X)} complete rows are too few to find groups in")
    Z = StandardScaler().fit_transform(X)
    rng = np.random.default_rng(7)
    sample = rng.choice(len(Z), size=min(len(Z), 4000), replace=False)
    scores = {}
    for k in ([a.k] if a.k else range(2, min(8, len(X) // 10) + 1)):
        km = KMeans(n_clusters=k, n_init=10, random_state=7).fit(Z)
        scores[k] = (silhouette_score(Z[sample], km.labels_[sample]) if k > 1 else 0.0, km)
    k = max(scores, key=lambda x: scores[x][0])
    sil, km = scores[k]
    df = df.assign(segment=km.labels_ + 1)
    overall = X.mean()
    spread = X.std().replace(0, 1)
    rows = []
    for seg, part in X.groupby(df["segment"]):
        zs = ((part.mean() - overall) / spread).sort_values(key=abs, ascending=False)
        marks = ", ".join(f"{'high' if v > 0 else 'low'} {f} ({num(part[f].mean())})" for f, v in zs.head(3).items() if abs(v) >= 0.3) or "close to average on everything"
        rows.append([f"segment {seg}", len(part), f"{len(part) / len(X):.0%}", marks])
    quality = "clearly separated" if sil > 0.5 else "reasonably separated" if sil > 0.25 else "overlapping: the groups are a convenience, not a discovery"
    print(f"ok: {k} segments in {len(X):,} rows, {quality} (silhouette {sil:.2f})")
    print(table(rows, ["segment", "rows", "share", "what sets it apart (segment average)"]))
    if not a.k and len(scores) > 1:
        print("separation by number of segments: " + ", ".join(f"{kk}: {v[0]:.2f}" for kk, v in sorted(scores.items())))
    if dropped:
        print(f"note: {dropped} row(s) with a missing value were left out")
    if a.id:
        name = (a.name or "segments").replace(" ", "_").lower()
        print(f"table: {da.save(df[[a.id, 'segment']], name)}")
    plt, sns = plotting()
    pts = PCA(n_components=2, random_state=7).fit_transform(Z) if Z.shape[1] > 2 else (Z if Z.shape[1] == 2 else np.column_stack([Z[:, 0], np.zeros(len(Z))]))
    fig, ax = plt.subplots(figsize=(10, 5.5))
    show = sample[:2500]
    sns.scatterplot(x=pts[show, 0], y=pts[show, 1], hue=(km.labels_[show] + 1).astype(str), palette="deep", s=28, alpha=0.75, ax=ax, linewidth=0)
    ax.set_title(f"{k} segments ({quality.split(':')[0]})")
    ax.set_xlabel(feats[0] + " (standardised)" if Z.shape[1] <= 2 else "main direction of variation")
    ax.set_ylabel(feats[1] + " (standardised)" if Z.shape[1] == 2 else "second direction" if Z.shape[1] > 2 else "")
    ax.legend(title="segment", frameon=False, fontsize=11)
    fig.tight_layout()
    full, rel = out_path(a, "segments")
    fig.savefig(full, dpi=150)
    print(f"saved: {rel}")


if __name__ == "__main__":
    main()
