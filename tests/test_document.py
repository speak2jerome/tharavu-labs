"""Long documents: an outline, a file per section, one built document."""
from __future__ import annotations

import json
import re

import docx
import pytest
from PIL import Image

from da_server import config
from da_server.reports import convert, document


@pytest.fixture()
def ws():
    out = config.WORKSPACE / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1400, 700), "#d8e6f0").save(out / "doc_trend.png")
    (out / "doc_regions.csv").write_text("region,fee_income,share\nWest,768609,0.427\nEast,362187,0.201\nNorth,322167,0.179\n", encoding="utf-8")
    yield config.WORKSPACE
    import shutil
    shutil.rmtree(config.WORKSPACE / "documents", ignore_errors=True)


OUTLINE = ("Executive summary: the answer in a page (~200 words) | Background | Findings > Fee income by region | "
           "Findings > Why East fell: causes, in order | Recommendations | Appendix: Data sources")


def project(ws, da, name="review", **kw):
    r = da("document new", {"name": name, "title": "Fee income review", "outline": OUTLINE, **kw})
    assert r["ok"], r
    return ws / "documents" / name, r


def write(folder, n_id, text):
    f = next((folder / "sections").glob(f"*-{n_id}.md"))
    f.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------------------------- the Markdown it reads
def test_inline_markup():
    runs = document.inlines("Net **fee income** rose *sharply* per `core.txns` [source](https://x.test/a) as @fig:trend shows.[^1] 2*3*4")
    kinds = [("b" if r.get("b") else "i" if r.get("i") else "code" if r.get("code") else "href" if r.get("href") else "ref" if r.get("ref")
              else "note" if r.get("note") else "t") for r in runs]
    assert kinds == ["t", "b", "t", "i", "t", "code", "t", "href", "t", "ref", "t", "note", "t"]
    assert runs[7]["href"] == "https://x.test/a" and runs[9]["ref"] == "fig:trend" and runs[-1]["text"] == " 2*3*4"     # arithmetic is not italics


def test_blocks():
    md = """# Sources {#src}

A paragraph
over two lines.

- one
  - nested
- two

1. first
2. second

| Region | Fees |
|---|---:|
| West | 7 |

Table: Fees by region {#tbl:fees}

![The trend](outputs/doc_trend.png){#fig:trend width=60%}

> **Warning:** Careful.

> Just a quote.

::: kpis
Fee income | ₹1.8M | +6%
East | -24%
:::

::: table outputs/doc_regions.csv
caption: By region
columns: region, fee_income
formats: fee_income=#,##0
:::

```sql
SELECT 1
```

\\pagebreak
---
[^1]: A note.
<!-- a comment that is dropped -->
"""
    notes: dict = {}
    b = document.parse(md, notes)
    assert [x["t"] for x in b] == ["h", "p", "list", "list", "table", "fig", "callout", "quote", "kpis", "datatable", "code", "pagebreak", "rule"]
    assert b[0]["id"] == "src" and b[1]["runs"][0]["text"] == "A paragraph over two lines."
    assert [(i["level"], i["ordered"]) for i in b[2]["items"]] == [(0, False), (1, False), (0, False)] and b[3]["ordered"]
    assert b[4]["caption"] == "Fees by region" and b[4]["id"] == "fees" and b[4]["aligns"] == ["left", "right"]
    assert b[5]["id"] == "trend" and b[5]["width"] == 60 and b[6]["kind"] == "warning"
    assert b[8]["items"][1] == {"label": "East", "value": "-24%", "delta": ""}
    assert b[9]["source"] == "outputs/doc_regions.csv" and b[9]["columns"] == ["region", "fee_income"] and b[9]["formats"] == {"fee_income": "#,##0"}
    assert b[10]["text"] == "SELECT 1" and notes == {"1": "A note."}


def test_number_formats():
    f = document.fmt_value
    assert [f(1234567.891, "#,##0"), f(1234.5, "#,##0.0"), f(0.4271, "0.0%"), f(12, None), f(12.345, None), f(None, "0"), f(True, None), f("x", "0")] == \
           ["1,234,568", "1,234.5", "42.7%", "12", "12.35", "", "Yes", "x"]


def test_outline_parsing():
    s = document.parse_outline(OUTLINE)
    assert [(x["id"], x["level"]) for x in s] == [("executive-summary", 1), ("background", 1), ("findings", 1), ("fee-income-by-region", 2),
                                                 ("why-east-fell", 2), ("recommendations", 1), ("data-sources", 1)]
    assert s[0]["words"] == 200 and s[0]["brief"] == "the answer in a page" and s[4]["brief"] == "causes, in order" and s[-1]["appendix"]
    assert [x["id"] for x in document.parse_outline("Intro | Intro | A > Intro")] == ["intro", "intro-2", "a", "intro-3"]


# ---------------------------------------------------------------------------------------------- a project
def test_a_project_is_written_section_by_section_and_built(ws, da):
    folder, r = project(ws, da, theme="ocean", subtitle="H1 2026", author="Analytics")
    assert len(r["table"]["rows"]) == 7 and "documents/review/sections/01-executive-summary.md" in r["table"]["rows"][0][2]
    assert "Aim for about 200 words" in (folder / "sections" / "01-executive-summary.md").read_text(encoding="utf-8")
    st = da("document status", {"name": "review"})
    assert "0 of 6" in st["summary"] and st["table"]["rows"][2][-1] == "heading only" and "01-executive-summary.md" in st["hint"]
    assert not da("document new", {"name": "review", "title": "again", "outline": OUTLINE})["ok"]
    assert not da("document new", {"name": "x", "title": "t", "outline": "One section"})["ok"]

    meta = json.loads((folder / "document.json").read_text(encoding="utf-8"))
    meta["data"] = {"fee_income": 1800863, "nested": {"share": 0.427}}
    (folder / "document.json").write_text(json.dumps(meta), encoding="utf-8")
    write(folder, "executive-summary", "::: kpis\nFee income | ₹{{fee_income|#,##0}} | +6.1%\n:::\n\nWest earned {{nested.share|0.0%}}. "
          "As @fig:trend shows, East fell.[^1] See @tbl:regions and @sec:why-east-fell and @sec:data-sources.\n\n"
          "> **Key point:** Fix service first.\n\n[^1]: Core banking.\n" + "Filler sentence here. " * 40)
    write(folder, "background", "# History {#history}\n\nSome history, see @sec:history.\n\n- a\n  - b\n\n1. one\n2. two\n" + "More words. " * 30)
    write(folder, "fee-income-by-region", "::: table outputs/doc_regions.csv\ncaption: Fee income by region\nid: regions\nformats: fee_income=#,##0; share=0.0%\n:::\n\n"
          "::: table files.sem_none\ncaption: Not there\n:::\n" + "Words. " * 30)
    write(folder, "why-east-fell", "![East by month](outputs/doc_trend.png){#fig:trend width=80%}\n\n![Missing](outputs/nope.png)\n\n@fig:ghost and {{nothing}}\n" + "Words. " * 30)
    write(folder, "recommendations", "Do this. " * 30 + "\n\n```\ncode\n```\n")
    st = da("document status", {"name": "review"})
    assert "5 of 6 section(s) written" in st["summary"], st["summary"]

    chk = da("document check", {"name": "review"})
    assert not chk["ok"] and "5 thing(s) to fix" in chk["error"], chk
    for needle in ("picture not found: outputs/nope.png", "table files.sem_none", "@fig:ghost points at nothing", "{{nothing}} is not in the document's data",
                   "“Data sources” is not written yet"):
        assert needle in chk["text"], needle
    assert "Findings" not in chk["text"]                                       # a heading over sub-sections is not "unwritten"
    # ... and the analyst is shown them. UC-20's first run: "2 thing(s) to fix before building" and not a word about
    # which two, because the sandbox's `da` printed a failure's first line and its hint only. Half an hour of guessing.
    import sys
    sys.path.insert(0, str(config.CLIENT_DIR))
    import da as client
    seen = client.render(chk).splitlines()
    assert seen[0].startswith("error: 5 thing(s) to fix") and seen[-1].startswith("hint: ")
    assert sum(1 for ln in seen if ln.startswith("- ")) == 5 and any("picture not found: outputs/nope.png" in ln for ln in seen), seen

    built = da("document build", {"name": "review", "md": True})
    assert built["ok"] and built["saved"] == ["outputs/review.docx", "outputs/review.html", "outputs/review.md"], built
    assert any("@fig:ghost" in n for n in built["notes"])
    d = docx.Document(str(ws / "outputs" / "review.docx"))
    heads = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    assert heads == ["1  Executive summary", "2  Background", "2.1  History", "3  Findings", "3.1  Fee income by region", "3.2  Why East fell",
                     "4  Recommendations", "Appendix A: Data sources", "Notes"]
    text = "\n".join(p.text for p in d.paragraphs)
    assert "West earned 42.7%. As Figure 1 shows, East fell.1 See Table 1 and Section 3.2 and Appendix A." in text
    assert "see Section 2.1" in text and "Table 1: Fee income by region" in text and "Figure 1: East by month" in text
    assert "[fig:ghost?]" in text and "{{nothing}}" in text and "1.\tCore banking." in text
    cells = [[c.text for c in row.cells] for t in d.tables for row in t.rows]
    assert ["FEE INCOME\n₹1,800,863\n+6.1%"] in cells and ["Region", "Fee income", "Share"] in cells and ["West", "768,609", "42.7%"] in cells
    assert ["Key point. Fix service first."] in cells
    assert len(d.inline_shapes) == 1 and d.core_properties.title == "Fee income review"
    xml = d.element.xml
    assert 'TOC \\o "1-3"' in xml and xml.count("w:bookmarkStart") >= 11 and 'w:anchor="sec-6"' in xml and "NUMPAGES" in d.sections[0].footer._element.xml
    html = (ws / "outputs" / "review.html").read_text(encoding="utf-8")
    assert "<nav>" in html and 'href="#sec-6"' in html and "data:image/png;base64," in html and "<script" not in html
    assert "Table 1</strong>: Fee income by region" in html and 'class="callout key"' in html and "42.7%" in html
    md = (ws / "outputs" / "review.md").read_text(encoding="utf-8")
    assert "## Background" in md and "### History" in md and "### Fee income by region" in md


def test_outline_changes(ws, da):
    folder, _ = project(ws, da, name="outline")
    r = da("document add", {"name": "outline", "section": "Risks: what could change the picture (~300 words)", "after": "findings"})
    assert r["ok"] and "number 6" in r["summary"]                                # after Findings and its two sub-sections
    assert da("document add", {"name": "outline", "section": "By product", "under": "findings"})["ok"]
    assert not da("document add", {"name": "outline", "section": "X", "after": "nope"})["ok"]
    rows = da("document status", {"name": "outline"})["table"]["rows"]
    assert [r_[1] for r_ in rows] == ["executive-summary", "background", "findings", "fee-income-by-region", "why-east-fell", "by-product", "risks",
                                      "recommendations", "data-sources"]
    assert rows[5][2].startswith("  ") and rows[6][5] == 300
    assert da("document remove", {"name": "outline", "section": "risks"})["ok"] and not da("document remove", {"name": "outline", "section": "risks"})["ok"]
    assert len(list((folder / "sections").glob("*risks.removed.md"))) == 1
    listing = da("document status", {})
    assert any(row[0] == "outline" for row in listing["table"]["rows"])
    assert "documents here" in da("document status", {"name": "ghost"})["hint"]


def test_a_single_markdown_file_builds_too(ws, da):
    (ws / "notes").mkdir(exist_ok=True)
    (ws / "notes" / "memo.md").write_text("---\ntitle: A short memo\nauthor: Asha\ntheme: ink\ncover: false\n---\n\n# First\n\nHello **there**.\n\n## Detail\n\nMore.\n", encoding="utf-8")
    r = da("document build", {"name": "notes/memo.md"})
    assert r["ok"] and r["saved"][0] == "outputs/memo.docx" and "A short memo" in r["summary"]
    d = docx.Document(str(ws / "outputs" / "memo.docx"))
    assert [p.text for p in d.paragraphs if p.style.name.startswith("Heading")] == ["First", "Detail"]      # not numbered, no contents
    assert "TOC" not in d.element.xml
    (ws / "notes" / "plain.md").write_text("# The title comes from the first heading\n\nText.\n", encoding="utf-8")
    assert "The title comes from the first heading" in da("document build", {"name": "notes/plain.md"})["summary"]
    assert not da("document build", {"name": "../state/settings.md"})["ok"]


def test_style_is_checked(ws, da):
    folder, _ = project(ws, da, name="styled")
    meta = json.loads((folder / "document.json").read_text(encoding="utf-8"))
    meta["style"].update(theme="neon", page="A3")
    (folder / "document.json").write_text(json.dumps(meta), encoding="utf-8")
    r = da("document check", {"name": "styled"})
    assert '"theme" must be one of' in r["text"] and '"style.page" must be one of: A4, Letter' in r["text"]
    assert not da("document build", {"name": "styled"})["ok"]
    (folder / "document.json").write_text("{not json", encoding="utf-8")
    assert "not valid JSON" in da("document status", {"name": "styled"})["error"]
    assert not da("document new", {"name": "t", "title": "t", "outline": OUTLINE, "theme": "neon"})["ok"]


def test_word_count_ignores_what_is_not_prose():
    assert document.words("<!-- a brief of nine words that should not count at all -->\nThree real words.\n\n```\ncode here\n```\n"
                          "::: table x.csv\ncaption: not counted\n:::\n| a | b |\n|---|---|\n") == 5


@pytest.mark.office
def test_pdf_through_word_has_page_numbers_in_the_contents(ws, da):
    config.save_settings({"office": "auto"})
    if not convert.available()["word"] and not convert.available()["libreoffice"]:
        config.save_settings({"office": "none"})
        pytest.skip("needs Word or LibreOffice")
    folder, _ = project(ws, da, name="pdfdoc")
    for f in (folder / "sections").glob("*.md"):
        f.write_text("Some text for this section. " * 60, encoding="utf-8")
    r = da("document build", {"name": "pdfdoc", "pdf_": True})
    assert r["ok"] and "outputs/pdfdoc.pdf" in r["saved"] and re.search(r"\d+ pages", r["summary"]), r
    from pypdf import PdfReader
    pages = PdfReader(str(ws / "outputs" / "pdfdoc.pdf")).pages
    contents = pages[1].extract_text()
    assert "Contents" in contents and "Recommendations" in contents
    try:
        if convert.available()["word"]:
            assert re.search(r"Recommendations\s*\.*\s*\d", contents.replace("\n", " "))       # Word filled in the page numbers
    finally:
        config.save_settings({"office": "none"})
