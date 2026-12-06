"""The knowledge base's ways of cutting and of searching (R-023 Phase D): each strategy on a document with headings,
pages and paragraphs; settings per collection and per document; a preview that keeps nothing; search by meaning,
by wording or both, with a floor on similarity and the parts around a hit."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from da_server import ingest, library, ui_api
from da_server.ingest import Block

DOC = [Block("Fee policy", 1, "Fee policy", True)]
DOC += [Block(f"Paragraph {i} of the introduction. " + "Fees are charged monthly. " * 6, 1, "Fee policy") for i in range(3)]
DOC += [Block("Waivers", 2, "Fee policy › Waivers", True), Block("A waiver needs a manager's approval. " * 8, 2, "Fee policy › Waivers")]
DOC += [Block("Short.", 3, "Fee policy › Waivers"), Block("Also short.", 3, "Fee policy › Waivers")]
DOC += [Block("Penalties", 3, "Fee policy › Penalties", True), Block("A late payment costs two percent. " * 40, 3, "Fee policy › Penalties")]


def test_every_strategy_cuts_and_keeps_pages_and_headings():
    out = {s: ingest.cut_with(DOC, s, size=600, overlap=80) for s in ingest.STRATEGIES}
    assert all(out[s] for s in out), {s: len(p) for s, p in out.items()}
    for s, parts in out.items():
        assert [p.n for p in parts] == list(range(len(parts)))
        assert all(len(p.text) <= 900 for p in parts), (s, max(len(p.text) for p in parts))      # long text is split
        assert all(p.page in (1, 2, 3) for p in parts), s
    heads = [p.heading for p in out["headings"]]
    assert heads[0] == "Fee policy" and "Fee policy › Waivers" in heads and "Fee policy › Penalties" in heads
    assert all(p.text.startswith("## ") for p in out["headings"] if p.text.startswith("## "))
    assert {p.page for p in out["pages"]} == {1, 2, 3}
    para = out["paragraphs"]
    assert any("Short." in p.text and "Also short." in p.text for p in para)                     # short ones joined
    assert any(p.text.startswith("## Waivers") and "approval" in p.text for p in para)          # a heading keeps its paragraph
    fixed = out["fixed"]
    assert all(len(p.text) <= 600 for p in fixed) and len(fixed) >= 4
    assert fixed[0].text[-40:] in (fixed[0].text + fixed[1].text) and fixed[1].text[:30].strip() in fixed[0].text + fixed[1].text
    with pytest.raises(ValueError):
        ingest.cut_with(DOC, "by-magic")


def test_the_size_follows_the_embedder():
    assert ingest.size_for("minilm-l6-v2") == ingest.TARGET
    assert ingest.size_for("endpoint:nomic-embed-text") == 1800
    big = ingest.cut_with(DOC, "auto", embedder="endpoint:x")
    small = ingest.cut_with(DOC, "auto", embedder="minilm-l6-v2")
    assert len(big) <= len(small)


def test_settings_are_checked():
    s = library.clean_settings({"chunking": {"strategy": "pages", "size": 99999}, "retrieval": {"mode": "words", "neighbors": 9, "k": 0}})
    assert s["chunking"] == {"strategy": "pages", "size": 8000, "overlap": None}
    assert s["retrieval"]["neighbors"] == 3 and s["retrieval"]["k"] == 1 and s["retrieval"]["mode"] == "words"
    for bad in ({"chunking": {"strategy": "x"}}, {"retrieval": {"mode": "x"}}, {"chunking": {"colour": 1}}):
        with pytest.raises(library.LibraryError):
            library.clean_settings(bad)


@pytest.fixture()
def coll(tmp_path):
    c = library.create_collection(f"Chunking test {tmp_path.name}")
    md = tmp_path / "policy.md"
    md.write_text("# Fee policy\n\n" + "\n\n".join(f"Paragraph {i}: fees are charged monthly on account {i}. " * 3 for i in range(12))
                  + "\n\n## Waivers\n\nA waiver of the annual fee needs a branch manager's approval and a written reason.\n\n"
                  + "## Penalties\n\nA late payment costs two percent of the amount due.\n", encoding="utf-8")
    yield c, md
    library.delete_collection(c["id"])


def test_a_collection_cuts_its_way_and_a_document_its_own(coll):
    c, md = coll
    library.update_collection(c["id"], settings={"chunking": {"strategy": "headings"}})
    assert library.collection(c["id"])["settings"]["chunking"]["strategy"] == "headings"
    d1 = library.add(c["id"], md, name="by-headings.md")
    d2 = library.add(c["id"], md, name="by-sentences.md", chunking={"strategy": "sentences", "size": 300})
    assert d1["status"] == d2["status"] == "ready"
    assert d2["chunking"]["strategy"] == "sentences" and d1["chunking"] is None
    assert d2["parts"] > d1["parts"]
    p = library.preview(md, c["id"], {"strategy": "fixed", "size": 400, "overlap": 50})
    assert p["strategy"]["strategy"] == "fixed" and p["total"] >= 3 and p["sizes"]["max"] <= 400
    assert len(library.documents(c["id"])) == 2                                     # the preview kept nothing
    again = library.reindex(c["id"])
    assert again["documents"] == 2
    assert next(d for d in library.documents(c["id"]) if d["name"] == "by-sentences.md")["chunking"]["strategy"] == "sentences"


def test_search_follows_the_collections_settings(coll):
    c, md = coll
    library.add(c["id"], md)
    q = "who approves a waiver of the annual fee"
    both = library.search(q, [c["id"]], k=3)["hits"]
    assert "manager's approval" in both[0]["text"]
    library.update_collection(c["id"], settings={"retrieval": {"mode": "words"}})
    assert all(h["by"] == "words" for h in library.search(q, [c["id"]], k=3)["hits"])
    library.update_collection(c["id"], settings={"retrieval": {"mode": "meaning", "min_similarity": 0.95}})
    assert library.search("annual fee waiver approval", [c["id"]], k=3)["hits"] == []           # nothing that close
    library.update_collection(c["id"], settings={"retrieval": {"mode": "hybrid", "min_similarity": 0, "neighbors": 1, "k": 2}})
    hits = library.search(q, [c["id"]])["hits"]
    assert len(hits) == 2 and hits[0]["span"][1] - hits[0]["span"][0] >= 1                     # the parts around it came too


def test_the_api(coll):
    c, md = coll
    api = TestClient(ui_api.create_app())
    opts = api.get("/api/kb-options").json()
    assert set(opts["strategies"]) == set(ingest.STRATEGIES) and opts["modes"] == ["hybrid", "meaning", "words"]
    r = api.put(f"/api/kb/{c['id']}", json={"settings": {"retrieval": {"k": 4}}})
    assert r.status_code == 200 and r.json()["settings"]["retrieval"]["k"] == 4
    assert api.put(f"/api/kb/{c['id']}", json={"settings": {"chunking": {"strategy": "nope"}}}).status_code == 400
    with open(md, "rb") as fh:
        pv = api.post(f"/api/kb/{c['id']}/preview", files={"file": ("policy.md", fh)}, data={"chunking": '{"strategy": "pages"}'}).json()
    assert pv["total"] >= 1 and pv["strategy"]["strategy"] == "pages"
    with open(md, "rb") as fh:
        added = api.post(f"/api/kb/{c['id']}/documents", files=[("file", ("a.md", fh))], data={"chunking": '{"strategy": "paragraphs"}'}).json()
    doc = added["added"][0]
    assert doc["chunking"]["strategy"] == "paragraphs"
    again = api.post(f"/api/kb/{c['id']}/preview", data={"document": doc["id"], "chunking": '{"strategy": "headings"}'}).json()
    assert again["total"] >= 3
