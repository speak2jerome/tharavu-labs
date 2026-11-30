"""Build one deck per theme, each using different layouts, new slide types and a free-form slide.

    .venv\\Scripts\\python.exe examples\\deck\\build_showcase.py <out folder> [theme …] [--images]

Used to look at what the deck builder can produce (ledger T-04x). With --images each deck is also rendered to PNGs
through PowerPoint and tiled into a contact sheet.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from da_server.reports import deck, deck_themes  # noqa: E402

COVERS = {"light": "stripe", "dark": "stripe", "ink": "center", "ocean": "split", "forest": "band", "sunset": "split", "slate": "band",
          "mono": "frame", "paper": "center", "midnight": "split", "berry": "band", "sand": "stripe", "carbon": "frame"}


def picture(path: Path, color: str) -> None:
    im = Image.new("RGB", (1500, 825), "#f4f1ea")
    d = ImageDraw.Draw(im)
    pts = [(100 + i * 130, 650 - int(480 * (0.25 + 0.6 * abs(((i * 37) % 11) / 11 - 0.3)))) for i in range(11)]
    d.line(pts, fill=color, width=9)
    for p in pts:
        d.ellipse((p[0] - 12, p[1] - 12, p[0] + 12, p[1] + 12), fill=color)
    d.line([(100, 700), (1420, 700)], fill="#999999", width=3)
    im.save(path)


def spec(theme) -> dict:
    name = theme if isinstance(theme, str) else "custom"
    return {"title": f"Fee income review, 2026 H1 ({name})", "author": "Analytics", "date": "July 2026", "theme": theme, "slides": [
        {"type": "title", "title": "Fee income review, 2026 H1", "subtitle": "Where we stand against target, and what to do about East"},
        {"type": "agenda", "title": "What this covers", "items": [
            {"title": "The half in numbers", "text": "Fee income against target, by region"},
            {"title": "Why East is slipping", "text": "Three monthly falls, one cause"},
            {"title": "What we recommend", "text": "Service first, then price"},
            "Timeline and owners"]},
        {"type": "section", "title": "The half in numbers", "subtitle": "January to June 2026"},
        {"type": "kpis", "layout": "hero", "title": "West carries the half; East is slipping", "kpis": [
            {"label": "Fee income", "value": "₹1.80M", "delta": "+6.1% vs target", "trend": "up", "note": "posted fees, H1"},
            {"label": "East, June vs May", "value": "-24%", "delta": "third monthly fall", "trend": "down"},
            {"label": "Active customers", "value": "48,210", "delta": "+2.3%", "trend": "up"},
            {"label": "Fee per customer", "value": "₹37.4", "delta": "flat", "trend": "flat"}]},
        {"type": "kpis", "layout": "strip", "title": "Four numbers describe the half", "takeaway": "Growth came from price, not volume", "kpis": [
            {"label": "Fee income", "value": "₹1.80M", "delta": "+6.1%", "trend": "up"},
            {"label": "Transactions", "value": "412k", "delta": "-1.8%", "trend": "down"},
            {"label": "Avg fee", "value": "₹4.37", "delta": "+8.0%", "trend": "up"},
            {"label": "Waivers", "value": "₹62k", "delta": "+11%", "trend": "up", "good": False}],
         "bullets": ["Volume fell in every region except West.", "Waivers grew faster than fees for the second half running."]},
        {"type": "big_number", "title": "A fifth of the branches earn nearly half the fees", "value": "43%", "label": "of fee income from 4 of 19 branches",
         "context": "Losing any one of them costs more than the whole North region earns in a quarter.",
         "bullets": ["Pune Camp, Thane West, Nashik Road, Surat Ring Road", "All four are in West", "None has a named deputy manager"]},
        {"type": "chart", "title": "West earns twice any other region", "chart": "bar", "categories": ["West", "East", "North", "South"],
         "series": [{"name": "Fee income", "values": [768609, 362187, 322167, 347900]}], "number_format": "#,##0",
         "takeaway": "West: 43% of fee income from 21% of the branches", "bullets": ["East is 9% under target.", "North and South are on plan."],
         "source": "Core banking, posted fees"},
        {"type": "chart", "layout": "right", "title": "East has fallen for three months", "chart": "line",
         "categories": ["Jan", "Feb", "Mar", "Apr", "May", "Jun"],
         "series": [{"name": "East", "values": [68, 71, 70, 64, 58, 44]}, {"name": "West", "values": [118, 121, 126, 131, 133, 139]}],
         "bullets": ["The fall starts in April, with the new fee schedule.", "West rose on the same schedule."]},
        {"type": "chart_grid", "title": "The same pattern in every product line", "charts": [
            {"title": "Cards", "chart": "column", "categories": ["Q1", "Q2"], "series": [{"name": "East", "values": [41, 30]}, {"name": "West", "values": [70, 78]}]},
            {"title": "Transfers", "chart": "column", "categories": ["Q1", "Q2"], "series": [{"name": "East", "values": [88, 71]}, {"name": "West", "values": [160, 171]}]},
            {"title": "Share of fees", "chart": "doughnut", "categories": ["West", "East", "North", "South"], "series": [{"name": "s", "values": [43, 20, 18, 19]}]}]},
        {"type": "section", "title": "Why East is slipping"},
        {"type": "bullets", "layout": "cards", "title": "Three things changed in East in April", "bullets": [
            {"text": "The fee schedule", "sub": ["Transfer fee up 15%"]}, {"text": "Two branch closures", "sub": ["Customers moved 6 km"]},
            {"text": "A competitor's zero-fee account", "sub": ["Launched 4 April"]}]},
        {"type": "bullets", "layout": "numbered", "title": "What customers told us", "bullets": [
            "The nearest branch is now too far for cash deposits.", "The new fee was not explained before it was charged.",
            "A rival offers the same transfers without a fee.", "Complaints take more than a week to be answered."]},
        {"type": "bullets", "layout": "split", "title": "Service, not price, is what moved", "lead": "Price rose everywhere. Only East lost volume, and only East lost branches.",
         "bullets": ["West took the same price rise and grew.", "East complaints tripled after the closures.", {"text": "Waivers are highest where service is worst.", "sub": ["Staff are buying back goodwill."]}]},
        {"type": "image", "layout": "left", "title": "Complaints rose before fee income fell", "image": "outputs/showcase_trend.png", "caption": "Complaints per 1,000 customers, East",
         "bullets": ["A two-month lead.", "The same shape in both closed catchments."]},
        {"type": "image_grid", "title": "Both closed catchments show it", "images": [
            {"image": "outputs/showcase_trend.png", "caption": "Kalyan catchment"}, {"image": "outputs/showcase_trend2.png", "caption": "Bhiwandi catchment"}]},
        {"type": "text", "title": "How we read the evidence", "lead": "The price rise explains the level; the closures explain the fall.",
         "paragraphs": ["Every region took the same fee schedule on 1 April. West, North and South held or grew their transaction counts through "
                        "the quarter, which rules out price as the sole cause of what happened in East.",
                        "East lost two branches in the same month. Transactions fell most among customers whose nearest branch closed, and "
                        "their complaints rose two months before their fee income did.",
                        "The competitor's account matters at the margin: it gives a dissatisfied customer somewhere to go."]},
        {"type": "table", "title": "Region by region", "columns": ["Region", "Fee income", "vs target", "Complaints /1k"],
         "rows": [["West", 768609, "108%", 2.1], ["East", 362187, "91%", 7.8], ["North", 322167, "101%", 2.6], ["South", 347900, "100%", 2.4]]},
        {"type": "section", "title": "What we recommend"},
        {"type": "callout", "layout": "big", "text": "Fix service in East before touching price."},
        {"type": "callout", "layout": "quote", "title": "A customer in Kalyan", "text": "I did not leave because of twelve rupees. I left because nobody picked up the phone.", "attribution": "Complaint, 14 May"},
        {"type": "comparison", "layout": "columns", "title": "Three ways to respond", "columns": [
            {"heading": "Cut the fee", "bullets": ["Costs ₹9M a year", "Does not shorten the trip to a branch"]},
            {"heading": "Restore service", "bullets": ["Two cash points, one mobile van", "₹2.4M a year"]},
            {"heading": "Do both", "bullets": ["Fastest recovery", "Hard to tell what worked"]}]},
        {"type": "process", "title": "How the service fix rolls out", "steps": [
            {"title": "Cash points", "text": "Two partner outlets in the closed catchments"}, {"title": "Mobile branch", "text": "Twice a week, market days"},
            {"title": "Call-backs", "text": "Every complaint answered within 48 hours"}, {"title": "Review", "text": "Volume and complaints after 90 days"}]},
        {"type": "timeline", "title": "Ninety days to know whether it worked", "events": [
            {"when": "1 Aug", "title": "Cash points open", "text": "Kalyan, Bhiwandi"}, {"when": "15 Aug", "title": "Van starts", "text": "Tue and Sat"},
            {"when": "1 Sep", "title": "Call-back rule", "text": "All of East"}, {"when": "31 Oct", "title": "Review", "text": "Decide on price"}]},
        {"type": "free", "title": "What success looks like on 31 October", "elements": [
            {"kind": "number", "value": "+15%", "label": "transactions in closed catchments", "at": [1, 1, 4, 5], "fill": "accent"},
            {"kind": "chart", "chart": "column", "categories": ["Jul", "Aug", "Sep", "Oct"],
             "series": [{"name": "Target", "values": [44, 47, 50, 52]}], "at": [5, 1, 8, 5]},
            {"kind": "kpi", "label": "Complaints /1k", "value": "< 4.0", "delta": "from 7.8", "trend": "down", "good": True, "at": [1, 6, 4, 3], "fill": "panel"},
            {"kind": "kpi", "label": "Waivers", "value": "-30%", "note": "vs June", "at": [5, 6, 4, 3], "fill": "panel"},
            {"kind": "text", "text": "If volume has not turned by then, price is the next lever, in East only.", "at": [9, 6, 4, 3], "color": "muted"}]},
        {"type": "two_column", "background": "panel", "title": "What we need from you", "left": {"heading": "Decide", "bullets": ["Approve ₹2.4M for service", "Hold the fee schedule until October"]},
         "right": {"heading": "Note", "text": "The four West branches that carry the half need named deputies whatever happens in East."}},
        {"type": "closing", "title": "Next steps", "subtitle": "Owners and dates", "bullets": ["Cash-point contracts: Retail Ops, 25 July", "Van route: Regional Head East, 8 August", "Review pack: Analytics, 31 October"]},
    ]}


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0] if args else "showcase_out").resolve()
    names = args[1:] or list(deck_themes.THEMES)
    (out / "outputs").mkdir(parents=True, exist_ok=True)
    picture(out / "outputs" / "showcase_trend.png", "#B9571F")
    picture(out / "outputs" / "showcase_trend2.png", "#2C6AA3")
    custom = {"base": "paper", "colors": {"bg": "#101820", "accent": "#F2AA4C"}, "fonts": {"heading": "Georgia", "body": "Calibri"},
              "style": {"header": "side", "cover": "frame", "cards": "outline", "section": "number"}}
    for name in names:
        theme = custom if name == "custom" else name
        s = spec(theme)
        s["slides"][0]["layout"] = COVERS.get(name, "auto")
        res = deck.build_deck(s, out, out / "outputs" / f"showcase_{name}.pptx")
        print(f"{name:9} {res['slides']} slides", "| warnings:", len(res["warnings"]))
        for w in res["warnings"]:
            print("    ", w)
        if "--images" in sys.argv:
            from da_server.reports import pdf
            folder = out / f"slides_{name}"
            files = pdf.pptx_to_images(out / "outputs" / f"showcase_{name}.pptx", folder)
            ims = [Image.open(f).convert("RGB") for f in files]
            cols, tw = 5, 380
            th = int(tw * ims[0].height / ims[0].width)
            rows = -(-len(ims) // cols)
            sheet = Image.new("RGB", (cols * tw + (cols + 1) * 10, rows * th + (rows + 1) * 10), "#7a7a7a")
            for i, im in enumerate(ims):
                sheet.paste(im.resize((tw, th), Image.LANCZOS), (10 + (i % cols) * (tw + 10), 10 + (i // cols) * (th + 10)))
            sheet.save(out / f"sheet_{name}.png")


if __name__ == "__main__":
    main()
