"""Render the example deck (every slide type) in both themes, export PDF and per-slide images.

    .venv\\Scripts\\python.exe examples\\deck\\build_example.py

Output goes to examples/deck/out/. The charts on the image slides are generated here with seaborn, the way the
analyst produces them in its sandbox.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402

from da_server.reports import deck, pdf  # noqa: E402

WS = HERE / "out" / "workspace"
(WS / "outputs").mkdir(parents=True, exist_ok=True)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun"]
EAST = [71.2, 69.8, 66.1, 59.4, 54.6, 41.2]
WEST = [118.4, 121.0, 126.3, 131.9, 133.2, 137.8]


def charts() -> None:
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.plot(MONTHS, WEST, marker="o", color="#9A948A", linewidth=2.5, label="West")
    ax.plot(MONTHS, EAST, marker="o", color="#B9571F", linewidth=3.5, label="East")
    ax.annotate("-24% in June", (5, EAST[-1]), xytext=(3.6, 30), color="#B9571F", fontsize=15,
                arrowprops={"arrowstyle": "->", "color": "#B9571F"})
    ax.set_ylabel("Fee income (thousands)")
    ax.set_xlabel("2026")
    ax.set_ylim(0, 150)
    ax.legend(frameon=False, loc="upper left")
    sns.despine()
    fig.tight_layout()
    fig.savefig(WS / "outputs" / "east_trend.png", dpi=150)
    plt.close(fig)

    df = pd.DataFrame({"region": ["West", "East", "North", "South", "Central"], "fee_income": [768609, 362187, 322167, 287144, 59288],
                       "target": [712000, 398000, 351000, 276000, 64000]})
    df["attainment"] = (df.fee_income / df.target * 100).round(1)
    df.to_csv(WS / "outputs" / "region_fees.csv", index=False)


SPEC = {
    "title": "Fee income review, 2026 H1", "subtitle": "Meridian Bank · where each region stands against target",
    "author": "Analytics", "date": "July 2026", "footer": "Meridian Bank · Fee income review · Synthetic data",
    "slides": [
        {"type": "title", "title": "Fee income review, 2026 H1", "subtitle": "Where each region stands against target, and what to do about East"},
        {"type": "kpis", "title": "The half closed 0.1% under target: West carries it, East is slipping",
         "kpis": [{"label": "Fee income", "value": "1.80M", "delta": "-0.1% vs target", "trend": "down", "note": "target 1.80M"},
                  {"label": "West attainment", "value": "108%", "delta": "+8 pts", "trend": "up", "note": "768.6K of 712.0K"},
                  {"label": "East, June vs May", "value": "-24.5%", "delta": "third monthly fall", "trend": "down"},
                  {"label": "Targets missed", "value": "16 of 30", "delta": "region-months", "trend": "flat"}],
         "bullets": ["West alone earns 43% of all fee income.", "East has fallen every month since March."],
         "source": "Core banking, posted fee transactions, January to June 2026",
         "notes": "Open with the headline: the total is on target only because West is over."},
        {"type": "section", "title": "Where the money comes from", "subtitle": "Regional fee income against target"},
        {"type": "chart", "title": "West earns more than twice any other region", "chart": "bar",
         "data": {"file": "outputs/region_fees.csv", "category": "region", "series": ["fee_income", "target"]},
         "number_format": "#,##0", "bullets": ["West is 57K over target.", "East is 36K short, North 29K short.", "Central is small: 6 branches."],
         "source": "Core banking and finance targets"},
        {"type": "image", "title": "East has declined every month since March", "image": "outputs/east_trend.png",
         "caption": "Monthly fee income, thousands", "bullets": ["June is 42% below January.", "West grew 16% over the same period.",
                                                                 "The fall is in volume, not price: fee rates did not change."]},
        {"type": "table", "title": "Three regions missed their half-year target",
         "data": {"file": "outputs/region_fees.csv", "columns": ["region", "fee_income", "target", "attainment"]},
         "formats": {"attainment": "0.0"}, "source": "Attainment = fee income / target × 100"},
        {"type": "chart", "title": "Digital channels now carry two thirds of transactions", "chart": "line",
         "categories": ["2025 Q1", "2025 Q2", "2025 Q3", "2025 Q4", "2026 Q1", "2026 Q2"],
         "series": [{"name": "Digital share", "values": [0.442, 0.485, 0.525, 0.571, 0.613, 0.658]}], "number_format": "0%", "y_title": "Share of transactions"},
        {"type": "two_column", "title": "What explains East, and what does not",
         "left": {"heading": "Supported by the data", "bullets": ["Transaction counts fell 31% from March to June.", "The fall is across all 13 branches.",
                                                                 {"text": "Complaints rose in the same months.", "sub": ["Service and ATM categories lead."]}]},
         "right": {"heading": "Not supported", "bullets": ["A price change: fee schedules are unchanged.", "A one-off: the decline is steady, month after month.",
                                                         "A data problem: counts reconcile to the source."]}},
        {"type": "comparison", "title": "Three ways to respond", "columns": [
            {"heading": "Hold", "bullets": ["Monitor for one more quarter.", "No cost now.", "Risk: another 20 to 30K lost per month."]},
            {"heading": "Fix service", "bullets": ["Staff the six weakest branches.", "ATM uptime programme.", "Earliest effect: two months."]},
            {"heading": "Reprice", "bullets": ["Waive fees for three months.", "Buys volume, costs income.", "Does not address the cause."]}]},
        {"type": "callout", "text": "East is losing customers' activity, not just fee income: fix service before touching price.",
         "attribution": "Recommendation"},
        {"type": "closing", "title": "Next steps", "subtitle": "Proposed for the regional review on 31 July",
         "bullets": ["Regional head to report causes for East by 31 July.", "Service programme for the six weakest East branches.",
                     "Add the three missing branches to the branch master.", "Re-run this review with July data."]},
    ],
}


def main() -> int:
    charts()
    (WS / "outputs" / "fee_review.json").write_text(json.dumps(SPEC, indent=1), encoding="utf-8")
    results = {}
    for theme in ("light", "dark"):
        spec = {**SPEC, "theme": theme}
        out = WS / "outputs" / f"fee_review_{theme}.pptx"
        res = deck.build_deck(spec, WS, out)
        img_dir = HERE / "out" / f"slides_{theme}"
        shutil.rmtree(img_dir, ignore_errors=True)
        images = pdf.pptx_to_images(out, img_dir)
        results[theme] = {**res, "images": len(images)}
        if theme == "light":
            results["pdf"] = pdf.pptx_to_pdf(out, out.with_suffix(".pdf"))
    print(json.dumps(results, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
