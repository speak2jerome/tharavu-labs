"""The deck generator: validation that tells the model what to fix, and decks that open and hold together."""
from __future__ import annotations

import copy
import json

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from da_server import config
from da_server.reports import deck, pdf


@pytest.fixture(scope="module")
def ws():
    out = config.WORKSPACE / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1500, 825), "#d8e6f0").save(out / "deck_chart.png")
    Image.new("RGB", (400, 1400), "#f0d8d8").save(out / "deck_tall.png")
    (out / "deck_regions.csv").write_text("region,fee_income,target\nWest,768609,712000\nEast,362187,398000\nNorth,322167,351000\n", encoding="utf-8")
    return config.WORKSPACE


def good() -> dict:
    return {"title": "Fee income review", "author": "Analytics", "date": "July 2026", "slides": [
        {"type": "title", "title": "Fee income review", "subtitle": "2026 H1"},
        {"type": "section", "title": "Where the money comes from"},
        {"type": "bullets", "title": "Three things to know", "bullets": ["West leads.", {"text": "East is falling.", "sub": ["Since March."]}], "notes": "say this"},
        {"type": "kpis", "title": "The half in four numbers", "kpis": [{"label": "Fee income", "value": "1.80M", "delta": "+6%", "trend": "up"},
                                                                        {"label": "East", "value": "-24%", "delta": "-24%", "good": False}]},
        {"type": "chart", "title": "West earns the most", "chart": "column", "categories": ["West", "East", "North"],
         "series": [{"name": "Fee income", "values": [768609, "362,187", 322167.4]}, {"name": "Target", "values": [712000, 398000, 351000]}],
         "y_title": "Fee income", "bullets": ["West is over target."]},
        {"type": "chart", "title": "From a file", "chart": "bar", "data": {"file": "outputs/deck_regions.csv", "category": "region", "series": ["fee_income"]}},
        {"type": "chart", "title": "Share", "chart": "pie", "categories": ["A", "B"], "series": [{"name": "s", "values": ["60%", "40%"]}]},
        {"type": "chart", "title": "Scatter", "chart": "scatter", "series": [{"name": "branches", "points": [[1, 2], [2, 3.5], [3, 5]]}]},
        {"type": "image", "title": "The trend", "image": "outputs/deck_chart.png", "caption": "monthly", "bullets": ["Falling."]},
        {"type": "image", "title": "A tall picture is fitted, not stretched", "image": "outputs/deck_tall.png"},
        {"type": "table", "title": "By region", "columns": ["Region", "Fee income", "Attainment"], "rows": [["West", 768609, "108%"], ["East", 362187, "91%"]]},
        {"type": "table", "title": "From a file", "data": {"file": "outputs/deck_regions.csv"}, "source": "core banking"},
        {"type": "two_column", "title": "Two sides", "left": {"heading": "For", "bullets": ["a", "b"]}, "right": {"image": "outputs/deck_chart.png"}},
        {"type": "comparison", "title": "Options", "columns": [{"heading": "Hold", "bullets": ["x"]}, {"heading": "Act", "bullets": ["y"]}]},
        {"type": "callout", "text": "Fix service before touching price.", "attribution": "Recommendation"},
        {"type": "closing", "title": "Next steps", "bullets": ["Do this.", "Then that."]},
    ]}


def test_a_good_spec_is_valid(ws):
    assert deck.validate_spec(good(), ws) == []


@pytest.mark.parametrize("mutate,needle", [
    (lambda s: s.pop("title"), '"title" (the deck title) is required'),
    (lambda s: s.update(slides=[]), '"slides" must be a non-empty list'),
    (lambda s: s.update(theme="neon"), '"theme" must be one of: light, dark'),
    (lambda s: s.update(colour="red"), "unknown top-level key(s) ['colour']"),
    (lambda s: s["slides"].__setitem__(0, {"type": "hero", "title": "x"}), "slides[0]: unknown \"type\" 'hero'; use one of: title, section"),
    (lambda s: s["slides"][2].pop("title"), 'slides[2] (bullets): "title" is required'),
    (lambda s: s["slides"][2].update(bullets="one, two"), 'slides[2] (bullets): "bullets" must be a non-empty list of strings'),
    (lambda s: s["slides"][2].update(points=["x"]), "slides[2] (bullets): unknown key(s) ['points']; allowed:"),
    (lambda s: s["slides"][3].update(kpis=[{"label": "a", "value": 1}]), '"kpis" must be a list of 2 to 5 items'),
    (lambda s: s["slides"][4]["series"][1]["values"].pop(), '"categories" has 3 items but series "Target" has 2 values'),
    (lambda s: s["slides"][4]["series"][0]["values"].__setitem__(0, "lots"), "has values that are not numbers: ['lots']"),
    (lambda s: s["slides"][4].update(chart="waterfall"), "unknown \"chart\" 'waterfall'; use one of: column, stacked_column, bar"),
    (lambda s: s["slides"][5]["data"].update(series=["revenue"]), "column(s) ['revenue'] not in outputs/deck_regions.csv; it has: region, fee_income, target"),
    (lambda s: s["slides"][6]["series"].append({"name": "t", "values": [1, 2]}), "a pie chart takes exactly one series"),
    (lambda s: s["slides"][8].update(image="outputs/missing.png"), "image not found: outputs/missing.png (save the chart first"),
    (lambda s: s["slides"][8].update(image="../state/vault/master.key"), '"image" must be a PNG or JPG path in the workspace'),
    (lambda s: s["slides"][8].update(image="C:/Windows/x.png"), "must be a path inside the workspace"),
    (lambda s: s["slides"][8].update(image="../../outside.png"), "is outside the workspace"),
    (lambda s: s["slides"][10]["rows"].append(["only one"]), "row(s) [2] do not have 3 cells like the header"),
    (lambda s: s["slides"][11]["data"].update(file="/etc/passwd"), "must be a path inside the workspace"),
    (lambda s: s["slides"][12].update(left={"words": "x"}), '"left" must be an object with "bullets", "image" or "text"'),
    (lambda s: s["slides"][13].update(columns=[{"heading": "one", "bullets": ["x"]}]), '"columns" must be 2 or 3 items'),
    (lambda s: s["slides"][14].pop("text"), 'slides[14] (callout): "text" (the one message) is required'),
])
def test_bad_specs_get_messages_that_say_what_to_fix(ws, mutate, needle):
    spec = copy.deepcopy(good())
    mutate(spec)
    errors = deck.validate_spec(spec, ws)
    assert any(needle in e for e in errors), errors
    with pytest.raises(deck.DeckSpecError):
        deck.build_deck(spec, ws, ws / "outputs" / "never.pptx")
    assert not (ws / "outputs" / "never.pptx").exists()


def test_every_problem_is_reported_at_once(ws):
    spec = good()
    spec["slides"][2].pop("title")
    spec["slides"][4]["series"][1]["values"].pop()
    spec["slides"][8]["image"] = "outputs/missing.png"
    assert len(deck.validate_spec(spec, ws)) == 3


def test_number_coercion():
    assert [deck.num(v) for v in (12, "1,234.5", "12%", "₹ 4.2", "(300)", "−7", None, "n/a", True)] == [12.0, 1234.5, 12.0, 4.2, -300.0, -7.0, None, None, None]


def test_text_fitting_shrinks_then_cuts():
    assert deck.fit_size("Short title", 12, 2, (28, 24, 20)) == (28, "Short title", False)
    size, text, cut = deck.fit_size("word " * 60, 12, 2, (28, 24, 20))
    assert size == 20 and cut and text.endswith("…") and len(text) < 300
    assert deck.fit_size("x" * 130, 12, 2, (28, 24, 20))[:1] == (24,)           # one step down is enough


def test_the_deck_builds_and_holds_together(ws):
    out = ws / "outputs" / "deck_test.pptx"
    res = deck.build_deck(good(), ws, out)
    assert res["ok"] and res["path"] == "outputs/deck_test.pptx" and res["slides"] == 16 and res["warnings"] == []
    prs = Presentation(str(out))
    assert len(prs.slides) == 16 and prs.slide_width == Inches(deck.W)
    # nothing hangs off a slide
    for i, slide in enumerate(prs.slides, 1):
        for sh in slide.shapes:
            assert sh.left >= 0 and sh.top >= 0, (i, sh.shape_type, sh.left, sh.top)
            assert sh.left + sh.width <= prs.slide_width + 1 and sh.top + sh.height <= prs.slide_height + 1, (i, sh.name)
    # charts are native and carry the data that was given (strings coerced to numbers)
    charts = [(i, sh.chart) for i, slide in enumerate(prs.slides, 1) for sh in slide.shapes if sh.has_chart]
    assert [i for i, _ in charts] == [5, 6, 7, 8]
    col = charts[0][1]
    assert list(col.plots[0].categories) == ["West", "East", "North"]
    assert [s.name for s in col.plots[0].series] == ["Fee income", "Target"]
    assert list(col.plots[0].series[0].values) == [768609.0, 362187.0, 322167.4]
    bar = charts[1][1]
    assert list(bar.plots[0].categories) == ["North", "East", "West"]          # reversed, so West is drawn on top
    assert [s.name for s in bar.plots[0].series] == ["Fee income"]              # column name made into a label
    assert not col.has_title
    # pictures keep their proportions
    tall = next(sh for sh in prs.slides[9].shapes if sh.shape_type == 13)
    assert abs(tall.width / tall.height - 400 / 1400) < 0.01
    assert prs.slides[2].notes_slide.notes_text_frame.text == "say this"
    tables = [sh.table for sh in prs.slides[10].shapes if sh.has_table]
    assert tables[0].cell(0, 1).text == "Fee income" and tables[0].cell(1, 1).text == "768,609"
    assert prs.core_properties.title == "Fee income review"


def test_overflow_is_handled_with_warnings(ws):
    spec = {"title": "t", "slides": [
        {"type": "bullets", "title": "A title that goes on and on " * 12, "bullets": [f"bullet number {i} " * 6 for i in range(14)]},
        {"type": "table", "title": "Long", "columns": ["a", "b"], "rows": [[i, i * 2] for i in range(50)]},
    ]}
    res = deck.build_deck(spec, ws, ws / "outputs" / "deck_overflow.pptx")
    assert res["slides"] == 4                                                    # the table spread over three slides
    text = " ".join(res["warnings"])
    assert "title was too long" in text and "bullet lines is a lot" in text and "only the first 36 are shown" in text
    prs = Presentation(str(ws / "outputs" / "deck_overflow.pptx"))
    for slide in prs.slides:
        for sh in slide.shapes:
            assert sh.top + sh.height <= prs.slide_height + 1


def test_themes_and_accent(ws):
    for theme, accent in (("dark", None), ("light", "#0B6E4F")):
        spec = {**good(), "theme": theme, **({"accent": accent} if accent else {})}
        assert deck.build_deck(spec, ws, ws / "outputs" / f"deck_{theme}.pptx")["slides"] == 16


def test_commands_build_check_and_guide(da, ws):
    (ws / "outputs" / "deck_cmd.json").write_text(json.dumps(good()), encoding="utf-8")
    assert da("deck check", {"spec": "outputs/deck_cmd.json"})["summary"] == "the spec is valid: 16 slide(s)"
    r = da("deck build", {"spec": "outputs/deck_cmd.json"})
    assert r["ok"] and r["saved"] == ["outputs/deck_cmd.pptx"], r
    bad = good()
    bad["slides"][4]["series"][1]["values"].pop()
    (ws / "outputs" / "deck_bad.json").write_text(json.dumps(bad), encoding="utf-8")
    r = da("deck build", {"spec": "outputs/deck_bad.json"})
    assert not r["ok"] and "1 problem" in r["error"] and 'series "Target" has 2 values' in r["text"]
    (ws / "outputs" / "deck_broken.json").write_text('{"title": "x", "slides": [', encoding="utf-8")
    assert "not valid JSON" in da("deck build", {"spec": "outputs/deck_broken.json"})["error"]
    assert not da("deck build", {"spec": "../state/settings.json"})["ok"]
    assert not da("deck build", {"spec": "outputs/deck_cmd.json", "out": "../escape.pptx"})["ok"]
    guide = da("deck guide", {})["text"]
    assert len(guide.splitlines()) <= 60 and "one message per slide" in guide.lower()
    assert da("guide", {"topic": "deck"})["text"] == guide
    assert set(deck.deck_schema()["properties"]["slides"]["items"]["properties"]["type"]["enum"]) == set(deck.SLIDE_TYPES)


@pytest.mark.office
def test_pdf_and_images_through_powerpoint(da, ws):
    import psutil

    from da_server import config
    from da_server.reports import convert
    config.save_settings({"office": "auto"})               # the tests run with office programs switched off; this one is about them
    try:
        if not (convert.available()["powerpoint"] or convert.available()["libreoffice"]):
            pytest.skip("needs PowerPoint or LibreOffice")
        before = {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").upper() == "POWERPNT.EXE"}
        (ws / "outputs" / "deck_pdf.json").write_text(json.dumps(good()), encoding="utf-8")
        r = da("deck build", {"spec": "outputs/deck_pdf.json", "pdf_": True})
        assert r["ok"] and r["saved"] == ["outputs/deck_pdf.pptx", "outputs/deck_pdf.pdf"], r
        from pypdf import PdfReader
        assert len(PdfReader(str(ws / "outputs" / "deck_pdf.pdf")).pages) == 16
        images = pdf.pptx_to_images(ws / "outputs" / "deck_pdf.pptx", ws / "outputs" / "deck_slides", width_px=800)
        assert len(images) == 16 and all(p.stat().st_size > 1000 for p in images)     # a flat-colour slide compresses small
        with Image.open(images[0]) as im:
            assert im.size[0] == 800 and abs(im.size[1] - 450) <= 1
        after = {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").upper() == "POWERPNT.EXE"}
        assert after <= before, "a PowerPoint process started by the export was left running"
    finally:
        config.save_settings({"office": "none"})


def test_without_an_office_program_the_deck_is_still_built_and_says_what_is_missing(da, ws):
    """macOS or Linux without LibreOffice, a Windows machine without Office: the .pptx is the deliverable."""
    (ws / "outputs" / "deck_plain.json").write_text(json.dumps(good()), encoding="utf-8")
    r = da("deck build", {"spec": "outputs/deck_plain.json", "pdf_": True})        # office is "none" in the tests
    assert r["ok"] and r["saved"] == ["outputs/deck_plain.pptx"], r
    assert any("the PDF was not created" in n and "PowerPoint or LibreOffice" in n for n in r["notes"]), r["notes"]
    with pytest.raises(RuntimeError, match="PowerPoint or LibreOffice"):
        pdf.pptx_to_images(ws / "outputs" / "deck_plain.pptx", ws / "outputs" / "deck_plain_slides")
