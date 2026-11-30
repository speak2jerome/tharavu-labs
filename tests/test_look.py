"""`da look`: facts and text without the model, the model's eyes when they are needed, answers remembered.
The last test needs the real model server with its vision projector (marked `model`; skipped otherwise)."""
from __future__ import annotations

import os

import pytest
from PIL import Image, ImageDraw

from da_server import config, llm, look


@pytest.fixture()
def cache(monkeypatch, tmp_path):
    monkeypatch.setattr(look, "_cache_dir", lambda: tmp_path)
    return tmp_path


def picture(name: str, blank: bool = False, size=(1600, 900)) -> str:
    out = config.WORKSPACE / "outputs" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, "white")
    if not blank:
        d = ImageDraw.Draw(im)
        for i, h in enumerate((300, 520, 410)):
            d.rectangle([200 + i * 400, 800 - h, 480 + i * 400, 800], fill=(40, 90, 200))
        d.line([100, 800, 1500, 800], fill="black", width=4)
    im.save(out)
    return f"outputs/{name}"


def test_facts_need_no_model(cache):
    blank = look.image_facts(config.WORKSPACE / picture("look_blank.png", blank=True))
    assert blank["width"] == 1600 and "blank" in blank["warning"]
    drawn = look.image_facts(config.WORKSPACE / picture("look_bars.png"))
    assert "warning" not in drawn and drawn["contrast"] > 10 and drawn["top_colours"][0]["rgb"] == "#ffffff"
    pdf = look.pdf_facts(config.WORKSPACE / "data" / "branch_operations_memo.pdf")
    assert pdf["pages"] >= 1 and pdf["text_layer"] >= 1 and pdf["chars_per_page"] > 100


def test_an_image_is_scaled_and_cropped_before_it_is_sent(cache):
    src = config.WORKSPACE / picture("look_bars.png")
    sent, info = look.prepare(src, 1280, None)
    assert info == {"original": [1600, 900], "sent": [1280, 720]} and Image.open(sent).size == (1280, 720)
    sent, info = look.prepare(src, 1280, "0.5,0,0.5,1")                          # the right half
    assert info["region"] == [800, 0, 1600, 900] and info["sent"] == [800, 900]
    sent, info = look.prepare(src, 768, "100,100,400,300")                        # pixels
    assert info["region"] == [100, 100, 500, 400] and info["sent"] == [400, 300]
    for bad in ("1,2,3", "a,b,c,d", "0.99,0.99,0.001,0.001"):
        with pytest.raises(look.CannotLook):
            look.prepare(src, 768, bad)


def test_a_pdf_with_text_is_read_without_the_model(cache, da, monkeypatch):
    monkeypatch.setattr(look, "vision_ready", lambda: False)
    r = da("look", {"path": "data/branch_operations_memo.pdf"})
    assert r["ok"] and r["text"].startswith("[page 1]") and "East" in r["text"], r
    assert any("text layer" in n for n in r["notes"])
    assert da("look", {"path": "data/branch_operations_memo.pdf", "text_only": True, "page": 1})["ok"]
    page = look.render_pdf_page(config.WORKSPACE / "data" / "branch_operations_memo.pdf", 1, 768)
    assert max(Image.open(page).size) == 768
    with pytest.raises(look.CannotLook):
        look.render_pdf_page(config.WORKSPACE / "data" / "branch_operations_memo.pdf", 99, 768)


def test_without_eyes_it_still_says_what_it_can(cache, da, monkeypatch):
    monkeypatch.setattr(look, "vision_ready", lambda: False)
    r = da("look", {"path": picture("look_blank.png", blank=True)})
    assert r["ok"] and "could not be looked at" in r["summary"] and "1600×900" in r["summary"] and "blank" in r["summary"]
    assert "vision is not loaded" in r["notes"][0] and "da pbi read" in r["hint"]
    assert not da("look", {"path": "data/branch_master.csv"})["ok"]
    assert not da("look", {"path": "../state/settings.json"})["ok"]
    assert not da("look", {"path": picture("look_bars.png"), "detail": "enormous"})["ok"]


def test_an_answer_is_remembered_for_the_same_picture_and_question(cache, da, monkeypatch):
    calls = []

    def fake(system, user, **kw):
        calls.append((user, [p.name for p in kw["images"]]))
        return {"text": "A column chart with three blue bars; the middle one is tallest.", "seconds": 7.0, "finish": "stop"}
    monkeypatch.setattr(look, "vision_ready", lambda: True)
    monkeypatch.setattr(llm, "complete", fake)
    path = picture("look_bars.png")
    first = da("look", {"path": path})
    assert first["ok"] and "three blue bars" in first["text"] and any("sent as 1280×720" in n for n in first["notes"])
    assert "WHAT" in calls[0][0] and len(calls) == 1
    again = da("look", {"path": path})
    assert "remembered from an earlier look" in again["notes"][-1] and len(calls) == 1
    asked = da("look", {"path": path, "question": "Which bar is tallest?"})
    assert asked["ok"] and calls[1][0] == "Which bar is tallest?" and len(calls) == 2            # another question: another look
    da("look", {"path": path, "question": "Which bar is tallest?", "region": "0,0,0.5,1"})
    assert len(calls) == 3
    da("look", {"path": path, "refresh": True})
    assert len(calls) == 4
    picture("look_bars.png", size=(1000, 600))                                                    # the file changed: look again
    da("look", {"path": path})
    assert len(calls) == 5

    monkeypatch.setattr(llm, "complete", lambda *a, **k: {"text": "cut off mid", "seconds": 9, "finish": "length"})
    cut = da("look", {"path": path, "question": "Describe everything in great detail"})
    assert "cut at its length limit" in cut["text"]


@pytest.mark.model
def test_the_model_reads_a_real_chart(da, monkeypatch, tmp_path):
    import httpx
    url = os.environ.get("LOCALDA_TEST_LLM", "http://127.0.0.1:18180")
    try:
        props = httpx.get(url + "/props", timeout=4).json()
    except Exception:
        pytest.skip("the model server is not running")
    if not (props.get("modalities") or {}).get("vision"):
        pytest.skip("the model server was started without its vision projector")
    monkeypatch.setenv("LOCALDA_LLM_UPSTREAM", url)
    monkeypatch.setattr(look, "_cache_dir", lambda: tmp_path)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 5.5))
    bars = ax.bar(["North", "South", "East", "West", "Central"], [1570, 945, 1041, 2591, 188], color="#2a5ad0")
    ax.bar_label(bars)
    ax.set_title("Fee income by region, H1 2026 (thousands)")
    out = config.WORKSPACE / "outputs" / "look_live.png"
    fig.savefig(out, dpi=120)
    plt.close(fig)
    r = da("look", {"path": "outputs/look_live.png"})
    assert r["ok"], r
    text = r["text"]
    assert "Fee income by region" in text and "2591" in text.replace(",", "") and "West" in text, text
    assert len(text.split()) < 260
    q = da("look", {"path": "outputs/look_live.png", "question": "Which region has the lowest bar and what is its value? One line."})
    assert "Central" in q["text"] and "188" in q["text"], q["text"]
    blank = da("look", {"path": picture("look_blank.png", blank=True), "question": "What does this image show?"})
    assert blank["ok"] and any("blank" in n for n in blank["notes"])


def test_pages_asked_for_at_the_same_moment_are_drawn_one_at_a_time(cache, monkeypatch):
    """UC-20: the analyst asked to look at page 6 and page 8 of its report in one go. PDFium is not thread-safe: both
    calls died with an access violation, and so did every look at a PDF after that until the Studio was restarted."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    import pypdfium2

    path = config.WORKSPACE / "outputs" / "many_pages.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    pages = [Image.new("RGB", (420, 594), (255 - 20 * i, 250, 240)) for i in range(6)]
    for i, im in enumerate(pages):
        ImageDraw.Draw(im).text((40, 40), f"Page {i + 1}", fill=(0, 0, 0))
    pages[0].save(path, save_all=True, append_images=pages[1:])

    real, inside, most, guard = pypdfium2.PdfDocument, [0], [0], threading.Lock()

    class Watched(real):                              # counts how many documents are open at the same moment
        def __init__(self, *a, **kw):
            with guard:
                inside[0] += 1
                most[0] = max(most[0], inside[0])
            time.sleep(0.02)
            super().__init__(*a, **kw)

        def close(self):
            super().close()
            with guard:
                inside[0] -= 1

    monkeypatch.setattr(pypdfium2, "PdfDocument", Watched)
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda n: look.render_pdf_page(path, n % 6 + 1, 400 + 8 * n), range(24)))
    assert most[0] == 1, f"{most[0]} documents were open in PDFium at the same time"
    assert all(p.is_file() and Image.open(p).size[1] > 300 for p in made) and len(set(made)) == 24
    # the reader that makes a document searchable goes through the same door
    from da_server import ingest
    memo = config.WORKSPACE / "data" / "branch_operations_memo.pdf"          # this one has text to read
    with ThreadPoolExecutor(4) as pool:
        both = list(pool.map(lambda n: (look.render_pdf_page(memo, 1, 300 + n) if n % 2 else ingest._pdf(memo)), range(8)))
    assert most[0] == 1 and len(both) == 8 and all(b for b in both)

