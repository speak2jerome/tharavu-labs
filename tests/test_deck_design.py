"""The look of a deck is the analyst's to choose: themes, a theme of its own, layouts, new slide types, free-form."""
from __future__ import annotations

import copy
import json

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from da_server import config
from da_server.reports import deck, deck_themes


@pytest.fixture(scope="module")
def ws():
    out = config.WORKSPACE / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1500, 825), "#d8e6f0").save(out / "dd_chart.png")
    return config.WORKSPACE


def base(**top) -> dict:
    return {"title": "Review", "author": "Analytics", **top, "slides": [
        {"type": "title", "title": "Review", "subtitle": "H1"},
        {"type": "agenda", "title": "Agenda", "items": ["Numbers", {"title": "Causes", "text": "three of them"}, "Plan"]},
        {"type": "section", "title": "Numbers"},
        {"type": "kpis", "layout": "hero", "title": "Four numbers", "kpis": [{"label": "Fee income", "value": "₹1.80M", "delta": "+6%"},
                                                                              {"label": "East", "value": "-24%", "delta": "-24%", "good": False},
                                                                              {"label": "Customers", "value": "48,210"}]},
        {"type": "kpis", "layout": "strip", "title": "As a strip", "takeaway": "Price, not volume", "kpis": [{"label": "A", "value": "1"}, {"label": "B", "value": "2"}]},
        {"type": "big_number", "title": "Concentration", "value": "43%", "label": "of fee income from 4 of 19 branches", "context": "All in West.",
         "bullets": ["Pune", "Thane"]},
        {"type": "big_number", "value": "₹9M", "label": "the cost of a fee cut"},
        {"type": "chart", "layout": "right", "title": "Trend", "chart": "line", "categories": ["Jan", "Feb"], "series": [{"name": "East", "values": [68, 44]}],
         "bullets": ["Falling."]},
        {"type": "chart", "layout": "full", "title": "By region", "chart": "bar", "categories": ["West", "East"], "series": [{"name": "Fees", "values": [7, 3]}]},
        {"type": "chart_grid", "title": "Small multiples", "charts": [
            {"title": "Cards", "chart": "column", "categories": ["Q1", "Q2"], "series": [{"name": "E", "values": [4, 3]}]},
            {"chart": "pie", "categories": ["a", "b"], "series": [{"name": "s", "values": [6, 4]}]}]},
        {"type": "bullets", "layout": "cards", "title": "Three causes", "bullets": ["Price", {"text": "Closures", "sub": ["two branches"]}, "A rival"]},
        {"type": "bullets", "layout": "numbered", "title": "What customers said", "bullets": ["Too far.", "Not explained."]},
        {"type": "bullets", "layout": "split", "title": "Service, not price", "lead": "Only East lost branches.", "bullets": ["West grew.", "East fell."]},
        {"type": "image", "layout": "bleed", "title": "A picture across the slide", "image": "outputs/dd_chart.png"},
        {"type": "image", "layout": "right", "title": "Picture on the right", "image": "outputs/dd_chart.png", "bullets": ["Note."]},
        {"type": "image_grid", "title": "Two pictures", "images": [{"image": "outputs/dd_chart.png", "caption": "one"}, {"image": "outputs/dd_chart.png"}]},
        {"type": "text", "title": "Narrative", "lead": "The closures explain the fall.", "text": "First paragraph.\n\nSecond paragraph."},
        {"type": "comparison", "layout": "columns", "title": "Options", "columns": [{"heading": "Cut", "bullets": ["x"]}, {"heading": "Fix", "bullets": ["y"]}]},
        {"type": "callout", "layout": "big", "text": "Fix service first."},
        {"type": "callout", "layout": "quote", "text": "Nobody picked up the phone.", "attribution": "A customer"},
        {"type": "process", "title": "Roll-out", "steps": [{"title": "Cash points", "text": "two outlets"}, {"title": "Van"}, {"title": "Review"}]},
        {"type": "timeline", "title": "Ninety days", "events": [{"when": "1 Aug", "title": "Open"}, {"when": "31 Oct", "title": "Review", "text": "decide"}]},
        {"type": "free", "title": "Composed by hand", "elements": [
            {"kind": "number", "value": "+15%", "label": "transactions", "at": [1, 1, 4, 5], "fill": "accent"},
            {"kind": "chart", "chart": "column", "categories": ["Jul", "Aug"], "series": [{"name": "Target", "values": [44, 47]}], "at": [5, 1, 8, 5]},
            {"kind": "kpi", "label": "Complaints", "value": "< 4.0", "at": [1, 6, 4, 3], "fill": "panel"},
            {"kind": "text", "text": "If volume has not turned, price is next.", "at": [5, 6, 5, 3], "color": "muted"},
            {"kind": "shape", "shape": "chevron", "fill": "accent2", "at": [10, 6, 1, 1]},
            {"kind": "line", "at": [10, 8, 3, 1]}]},
        {"type": "free", "background": "dark", "elements": [
            {"kind": "heading", "text": "No title: the whole slide is the canvas", "at": [1, 1, 12, 2]},
            {"kind": "bullets", "bullets": ["one", "two"], "at": [1, 3, 6, 4]},
            {"kind": "image", "image": "outputs/dd_chart.png", "caption": "cap", "at": [7, 3, 6, 5]},
            {"kind": "table", "columns": ["a", "b"], "rows": [[1, 2], [3, 4]], "box": [0.62, 5.6, 5.0, 1.2]}]},
        {"type": "two_column", "background": "panel", "title": "Decide", "left": {"bullets": ["a"]}, "right": {"text": "b"}},
        {"type": "closing", "layout": "split", "title": "Next steps", "bullets": ["Do this."]},
    ]}


def test_the_new_types_and_layouts_are_valid_and_build_in_every_theme(ws):
    spec = base()
    assert deck.validate_spec(spec, ws) == []
    seen = {}
    for name in deck_themes.THEMES:
        res = deck.build_deck({**spec, "theme": name}, ws, ws / "outputs" / f"dd_{name}.pptx")
        assert res["slides"] == len(spec["slides"]) and res["theme"] == name and res["warnings"] == [], (name, res["warnings"])
        prs = Presentation(str(ws / "outputs" / f"dd_{name}.pptx"))
        for i, slide in enumerate(prs.slides, 1):
            for sh in slide.shapes:
                assert sh.left >= -1 and sh.top >= -1, (name, i, sh.name)
                assert sh.left + sh.width <= prs.slide_width + 1 and sh.top + sh.height <= prs.slide_height + 1, (name, i, sh.name)
        cover = prs.slides[0]
        seen[name] = (str(cover.background.fill.fore_color.rgb), len(cover.shapes),
                      next(r.font.name for sh in cover.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs for r in p.runs))
    assert len(set(seen.values())) >= 11                                       # the covers really do differ
    assert len({v[2] for v in seen.values()}) >= 6                             # so do the typefaces


def test_every_theme_is_readable():
    for name, t in deck_themes.THEMES.items():
        c = t["colors"]
        assert deck_themes.contrast(c["fg"], c["bg"]) >= 7, name
        assert deck_themes.contrast(c["muted"], c["bg"]) >= 4, name
        assert deck_themes.contrast(c["on_accent"], c["accent"]) >= 4, name
        assert deck_themes.contrast(c["accent"], c["bg"]) >= 3, name
        assert set(t["style"]) <= set(deck_themes.STYLE) | {"radius"} and len(t["series"]) >= 5 and t["about"]


def test_a_theme_of_ones_own(ws):
    custom = {"base": "paper", "colors": {"bg": "#101820", "accent": "#F2AA4C"}, "fonts": {"heading": "Georgia", "body": "Calibri"},
              "style": {"header": "side", "cover": "frame", "cards": "outline", "radius": 0}}
    t = deck_themes.resolve(custom)
    assert t["colors"]["bg"] == "101820" and deck_themes.contrast(t["colors"]["fg"], "101820") >= 7      # the text followed the ground
    assert deck_themes.contrast(t["colors"]["good"], "101820") >= 3 and t["colors"]["on_accent"] == "111111"
    assert t["style"]["section"] == "fill" and t["fonts"] == {"heading": "Georgia", "body": "Calibri"}   # the rest from the base
    res = deck.build_deck(base(theme=custom), ws, ws / "outputs" / "dd_custom.pptx")
    assert res["theme"] == "custom (paper)" and res["warnings"] == []
    prs = Presentation(str(ws / "outputs" / "dd_custom.pptx"))
    assert str(prs.slides[1].background.fill.fore_color.rgb) == "101820"
    assert str(prs.slides[23].background.fill.fore_color.rgb) == "14171C"       # "background": "dark" on one slide


@pytest.mark.parametrize("theme,needle", [
    ("neon", '"theme" must be one of: light, dark'),
    ({"base": "neon"}, '"theme.base" must be one of'),
    ({"colors": {"accent": "red"}}, '"theme.colors.accent" must be a hex colour'),
    ({"colors": {"brand": "#112233"}}, '"theme.colors" has no "brand"'),
    ({"style": {"header": "wavy"}}, '"theme.style.header" must be one of: bar, underline, band, side, plain'),
    ({"style": {"radius": 3}}, '"theme.style.radius" is a number from 0'),
    ({"colors": {"bg": "#FFFFFF", "fg": "#F0F0F0"}}, "too close to its background"),
    ({"palette": []}, "unknown key(s) ['palette']"),
])
def test_a_bad_theme_is_explained(ws, theme, needle):
    errors = deck.validate_spec(base(theme=theme), ws)
    assert any(needle in e for e in errors), errors


@pytest.mark.parametrize("index,patch,needle", [
    (3, {"layout": "tiles"}, '"layout" must be one of: cards, strip, hero'),
    (1, {"layout": "list"}, 'a agenda slide has one form, so no "layout"'),
    (3, {"background": "sky"}, '"background" is one of accent, accent2, panel, dark, light'),
    (1, {"items": ["only one"]}, '"items" must be a list of 2 to 9 items'),
    (6, {"value": ""}, '"value" (the number, as you want it shown'),
    (21, {"events": [{"when": "1 Aug"}, {"when": "2 Aug", "title": "x"}]}, 'events[0] needs "when" and "title"'),
    (20, {"steps": [{"title": "a"}, {"title": "b", "colour": "red"}]}, "steps[1] has unknown key(s) ['colour']"),
    (15, {"images": [{"image": "outputs/dd_chart.png"}, {"image": "outputs/missing.png"}]}, "images[1]: image not found"),
    (9, {"charts": [{"chart": "column"}, {"chart": "column", "categories": ["a"], "series": [{"name": "s", "values": [1]}]}]}, 'charts[0]: a chart needs "series"'),
    (16, {"text": "", "paragraphs": []}, 'give "text" (paragraphs separated by a blank line)'),
])
def test_bad_slides_are_explained(ws, index, patch, needle):
    spec = base()
    spec["slides"][index].update(patch)
    errors = deck.validate_spec(spec, ws)
    assert any(needle in e for e in errors), errors


@pytest.mark.parametrize("element,needle", [
    ({"kind": "poster", "at": [1, 1, 2, 2]}, 'needs "kind": one of heading, text'),
    ({"kind": "text", "text": "x"}, 'give its place as "at"'),
    ({"kind": "text", "text": "x", "at": [1, 1, 2, 2], "box": [0, 0, 1, 1]}, "one of the two"),
    ({"kind": "text", "text": "x", "at": [10, 1, 4, 2]}, "runs off the 12×8 grid"),
    ({"kind": "text", "text": "x", "at": [0, 1, 4, 2]}, '"at" is four whole numbers from 1'),
    ({"kind": "text", "text": "x", "box": [12, 1, 4, 2]}, "hangs off the slide"),
    ({"kind": "text", "at": [1, 1, 2, 2]}, '"text" is required'),
    ({"kind": "kpi", "label": "a", "at": [1, 1, 2, 2]}, '"value" is required'),
    ({"kind": "image", "image": "../../x.png", "at": [1, 1, 2, 2]}, "is outside the workspace"),
    ({"kind": "shape", "shape": "star", "at": [1, 1, 2, 2]}, '"shape" must be one of: rect, round'),
    ({"kind": "text", "text": "x", "at": [1, 1, 2, 2], "fill": "sunny"}, '"fill" is a theme colour'),
    ({"kind": "text", "text": "x", "at": [1, 1, 2, 2], "align": "justify"}, '"align" is left, center or right'),
    ({"kind": "table", "columns": ["a"], "rows": [[1, 2]], "at": [1, 1, 2, 2]}, "as many cells as columns"),
])
def test_bad_free_form_elements_are_explained(ws, element, needle):
    spec = {"title": "t", "slides": [{"type": "free", "title": "x", "elements": [element]}]}
    errors = deck.validate_spec(spec, ws)
    assert any(needle in e for e in errors), errors


def test_the_grid_places_elements_where_it_says(ws):
    spec = {"title": "t", "slides": [{"type": "free", "elements": [
        {"kind": "shape", "at": [1, 1, 12, 8]}, {"kind": "shape", "at": [1, 1, 6, 4], "fill": "accent2"},
        {"kind": "shape", "at": [7, 5, 6, 4], "fill": "panel"}, {"kind": "shape", "box": [1.0, 2.0, 3.0, 1.5]}]}]}
    deck.build_deck(spec, ws, ws / "outputs" / "dd_grid.pptx")
    shapes = [sh for sh in Presentation(str(ws / "outputs" / "dd_grid.pptx")).slides[0].shapes if sh.shape_type == 1]
    full, a, b, boxed = shapes[:4]
    assert abs(full.left - Inches(deck.MX)) < 20 and abs(full.width - Inches(deck.CW)) < 20
    assert a.left == full.left and a.top == full.top and abs(a.width * 2 + Inches(deck.GUTTER) - full.width) < 40
    assert abs(b.left + b.width - (full.left + full.width)) < 40 and abs(b.top + b.height - (full.top + full.height)) < 40
    assert b.left > a.left + a.width and b.top > a.top + a.height                 # diagonal quarters do not touch
    assert (boxed.left, boxed.top, boxed.width, boxed.height) == (Inches(1.0), Inches(2.0), Inches(3.0), Inches(1.5))


def test_the_build_says_what_did_not_work(ws):
    spec = {"title": "t", "slides": [
        {"type": "free", "title": "Overlap", "elements": [{"kind": "text", "text": "a", "at": [1, 1, 6, 4]}, {"kind": "kpi", "label": "k", "value": "1", "at": [3, 2, 6, 4]},
                                                          {"kind": "shape", "at": [1, 1, 12, 8]}]},
        {"type": "free", "title": "Too much", "elements": [{"kind": "text", "text": "word " * 400, "at": [1, 1, 3, 2]},
                                                           {"kind": "table", "columns": ["a"], "rows": [[i] for i in range(40)], "at": [5, 1, 4, 3]}]},
        {"type": "chart", "layout": "full", "title": "c", "chart": "bar", "categories": ["a"], "series": [{"name": "s", "values": [1]}], "bullets": ["lost"]},
        *[{"type": "bullets", "title": f"Points {i}", "bullets": ["a", "b"]} for i in range(7)],
        {"type": "bullets", "layout": "cards", "title": "Many", "bullets": [str(i) for i in range(9)]},
    ]}
    text = " | ".join(deck.build_deck(spec, ws, ws / "outputs" / "dd_warn.pptx")["warnings"])
    assert "elements 1 (text) and 2 (kpi) lie on top of each other" in text and "shape" not in text.split("lie on top")[0][-40:]
    assert "did not fit its box and was shortened" in text and "shows" in text and "of 40 rows" in text
    assert 'with "layout": "full" the bullets are not shown' in text
    assert "content slides are 'bullets' slides" in text and "9 items is too many for this layout" in text


def test_commands_themes_and_guides(da, ws):
    r = da("deck themes", {})
    assert r["ok"] and len(r["table"]["rows"]) == len(deck_themes.THEMES) and all(row[1] for row in r["table"]["rows"])
    main, free, layouts = da("deck guide", {})["text"], da("deck guide", {"topic": "free"})["text"], da("deck guide", {"topic": "layouts"})["text"]
    assert "da deck themes" in main and "da deck guide free" in main and len(main.splitlines()) <= 60
    assert '"at": [column, row, columns wide, rows high]' in free and "hero" in layouts and not da("deck guide", {"topic": "x"})["ok"]
    for name in ("FREE_GUIDE", "GUIDE"):                                         # the examples in the guides are valid specs
        text = getattr(deck, name)
        start = text.rindex('{"type": "free"') if name == "FREE_GUIDE" else text.index('{"title": "Fee income review')
        example = json.loads(text[start:].strip())
        spec = example if "slides" in example else {"title": "t", "slides": [example]}
        assert deck.validate_spec(spec, None) == [], name
    (ws / "outputs" / "dd_cmd.json").write_text(json.dumps(base(theme="ocean")), encoding="utf-8")
    built = da("deck build", {"spec": "outputs/dd_cmd.json"})
    assert built["ok"] and "theme ocean" in built["summary"] and "da look outputs/dd_cmd.pptx --slide 2" in built["hint"]


def test_plugins_can_add_a_theme(ws):
    deck_themes.register("corporate_x", {"about": "House style.", "colors": {"accent": "#005A9C"}, "fonts": {"heading": "Arial", "body": "Arial"},
                                         "style": {"header": "band"}})
    try:
        assert deck.validate_spec(base(theme="corporate_x"), ws) == []
        assert deck.build_deck(base(theme="corporate_x"), ws, ws / "outputs" / "dd_plugin.pptx")["theme"] == "corporate_x"
        assert "heading_bold" not in deck_themes.THEMES["corporate_x"]["fonts"]
    finally:
        deck_themes.THEMES.pop("corporate_x")


def test_the_old_spec_still_means_the_same(ws):
    old = {"title": "Old", "theme": "dark", "accent": "#0B6E4F", "slides": [
        {"type": "title", "title": "Old"}, {"type": "bullets", "title": "Points", "bullets": ["a"]},
        {"type": "kpis", "title": "K", "kpis": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]}]}
    spec = copy.deepcopy(old)
    assert deck.validate_spec(spec, ws) == [] and spec == old
    res = deck.build_deck(spec, ws, ws / "outputs" / "dd_old.pptx")
    assert res["slides"] == 3 and res["theme"] == "dark"
