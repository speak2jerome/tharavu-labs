"""Documents into parts into vectors; the knowledge base; attached files."""
from __future__ import annotations

import io

import numpy as np
import pytest
from fastapi.testclient import TestClient

from da_server import config, ingest, library, ui_api, uploads, vectors, workspaces
from da_server.sessions import store

POLICY = """# Credit policy 2026

## Definitions
An **active customer** is a customer with at least one posted transaction in the last 90 days.
A dormant account has had no customer-initiated transaction for 12 months.

## Approval limits
Unsecured personal loans above INR 500,000 require approval by the regional credit committee.
Loans above INR 5,000,000 go to the head-office credit board. Branch managers may approve up to INR 200,000.

## Fees
Fee income is recognised when the transaction posts. Waived fees are recorded with txn_type = 'fee_waiver'
and must be excluded from net fee income.

## Attrition
Customers who close all accounts within a quarter count as churned in that quarter.
""" + "\n\n".join(f"## Appendix {i}\n\n" + f"Paragraph {i} about branch operations, cash handling and teller procedures. " * 7 for i in range(30))


@pytest.fixture()
def kb():
    made = []

    def make(name, **kw):
        c = library.create_collection(name, **kw)
        made.append(c["id"])
        return c
    yield make
    for cid in made:
        try:
            library.delete_collection(cid)
        except KeyError:
            pass


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def make_pdf(path, pages):
    """A text PDF, one string per page (reportlab-free: python-docx is not a PDF writer, so matplotlib does it)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(path) as pdf:
        for text in pages:
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.08, 0.92, text, va="top", ha="left", fontsize=9, wrap=True)
            pdf.savefig(fig)
            plt.close(fig)


# ---------------------------------------------------------------------------------------------- reading and cutting
def test_markdown_is_cut_by_section_and_headings_stay_with_their_text(tmp_path):
    blocks, info = ingest.read(write(tmp_path, "p.md", POLICY))
    parts = ingest.cut(blocks)
    assert info["kind"] == "markdown" and len(parts) > 20
    assert all(len(p.text) <= ingest.HARD + ingest.OVERLAP + 4 for p in parts)
    assert not any(len(p.text) < 60 for p in parts[:-1])                       # no heading left on its own
    limits = next(p for p in parts if "regional credit committee" in p.text)
    assert "Approval limits" in limits.text and limits.heading.startswith("Credit policy 2026")
    assert sum("Appendix 7" in p.heading for p in parts) >= 1


def test_a_long_paragraph_is_split_at_sentences_and_parts_overlap():
    text = " ".join(f"Sentence number {i} says something about the matter at hand." for i in range(120))
    parts = ingest.cut([ingest.Block(text)])
    assert len(parts) >= 5 and all(len(p.text) <= ingest.HARD + ingest.OVERLAP + 4 for p in parts)
    assert all(p.text.rstrip().endswith(".") for p in parts)                   # never cut mid-sentence
    assert parts[1].text.startswith("… ")
    joined = " ".join(p.text for p in parts)
    assert all(f"Sentence number {i} says" in joined for i in range(120))      # nothing lost


def test_word_slides_html_and_tables_are_read(tmp_path):
    import docx
    from pptx import Presentation
    d = docx.Document()
    d.add_heading("Handbook", 1)
    d.add_heading("Leave", 2)
    d.add_paragraph("Staff are entitled to 24 days of leave.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "Grade", "Days", "A", "30"
    d.save(tmp_path / "h.docx")
    blocks, info = ingest.read(tmp_path / "h.docx")
    assert info["kind"] == "word" and any(b.heading == "Handbook › Leave" and "24 days" in b.text for b in blocks)
    assert any("Grade | Days" in b.text for b in blocks)

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Q3 results"
    s.placeholders[1].text = "Fee income rose 12%"
    s.notes_slide.notes_text_frame.text = "Mention the West region"
    prs.save(tmp_path / "d.pptx")
    blocks, info = ingest.read(tmp_path / "d.pptx")
    assert info["pages"] == 1 and blocks[0].page == 1 and "rose 12%" in blocks[0].text and "West region" in blocks[0].text

    blocks, info = ingest.read(write(tmp_path, "x.html", "<html><body><h1>Rates</h1><p>The base rate is 7.5 percent per year.</p>"
                                                           "<script>evil()</script></body></html>"))
    assert info["kind"] == "html" and any("7.5 percent" in b.text for b in blocks) and not any("evil" in b.text for b in blocks)

    blocks, info = ingest.read(write(tmp_path, "dict.csv", "column,meaning\ntxn_type,fee or interest\nstatus,posted or reversed\n"))
    assert info["kind"] == "table" and blocks[0].text == "column: txn_type | meaning: fee or interest"

    with pytest.raises(ingest.CannotRead):
        ingest.read(write(tmp_path, "x.xyz", "abc"))
    (tmp_path / "bin.txt").write_bytes(b"\x00\x01\x02" * 50)
    with pytest.raises(ingest.CannotRead):
        ingest.read(tmp_path / "bin.txt")


def test_pdf_pages_are_kept(tmp_path):
    make_pdf(tmp_path / "r.pdf", ["Annual report. Revenue grew by nine percent in the year.\n\n" + "Filler text for page one. " * 40,
                                  "Risk section. The loan loss ratio is 2.4 percent.\n\n" + "Filler text for page two. " * 40])
    blocks, info = ingest.read(tmp_path / "r.pdf")
    assert info["kind"] == "pdf" and info["pages"] == 2
    assert any(b.page == 2 and "loan loss ratio" in b.text for b in blocks)
    parts = ingest.cut(blocks)
    assert {p.page for p in parts} == {1, 2}


# ---------------------------------------------------------------------------------------------- vectors
def test_hash_embedder_is_deterministic_and_lexical():
    e = vectors.Hashing()
    a, b, c = e.embed(["the approval limit for unsecured loans", "unsecured loan approval limits", "teller cash handling procedure"])
    assert np.allclose(np.linalg.norm([a, b, c], axis=1), 1.0, atol=1e-5)
    assert a @ b > a @ c + 0.2
    assert np.allclose(e.embed(["x y z"]), e.embed(["x y z"]))


@pytest.mark.parametrize("name", ["chroma", "builtin"])
def test_both_stores_answer_the_same(name):
    s = vectors.store(name)
    assert s.name == name
    e = vectors.Hashing()
    texts = ["alpha beta gamma", "delta epsilon zeta", "alpha beta delta"]
    coll = f"t_{name}"
    s.drop(coll)
    s.upsert(coll, ["a:0", "b:0", "a:1"], e.embed(texts), [{"doc": "a", "n": 0}, {"doc": "b", "n": 0}, {"doc": "a", "n": 1}])
    assert s.count(coll) == 3
    assert s.query(coll, e.embed(["alpha beta gamma"])[0], 2)[0][0] == "a:0"
    assert [i for i, _ in s.query(coll, e.embed(["alpha beta"])[0], 5, {"doc": "b"})] == ["b:0"]
    s.delete(coll, {"doc": "a"})
    assert s.count(coll) == 1
    s.drop(coll)
    assert s.count(coll) == 0 and s.query(coll, e.embed(["alpha"])[0], 2) == []


# ---------------------------------------------------------------------------------------------- the knowledge base
def test_add_search_read_replace_remove(kb, tmp_path):
    c = kb("Policies", description="Bank policies")
    d = library.add(c["id"], write(tmp_path, "Credit policy 2026.md", POLICY))
    assert d["status"] == "ready" and d["parts"] > 20 and library.collection(c["id"])["embedder"] == "hash-512"
    assert library.file_of(d).is_file() and config.STATE in library.file_of(d).parents      # the library keeps its own copy
    hits = library.search("who must approve a large unsecured loan", [c["id"]], k=3)["hits"]
    assert "regional credit committee" in hits[0]["text"] and hits[0]["by"] == "both" and hits[0]["name"] == "Credit policy 2026.md"
    assert "fee_waiver" in library.search("fee_waiver", [c["id"]], k=2)["hits"][0]["text"]          # an exact code
    assert library.search("", [c["id"]])["hits"] == [] and library.search("loans", [])["hits"] == []
    r = library.read(d["id"], part=hits[0]["n"], around=1)
    assert r["parts"] == [max(0, hits[0]["n"] - 1), hits[0]["n"] + 1] and "Approval limits" in r["text"] and r["of"] == d["parts"]
    assert library.find_document("credit policy", [c["id"]])["id"] == d["id"]
    same = library.add(c["id"], write(tmp_path, "Credit policy 2026.md", POLICY))
    assert same["id"] == d["id"]                                                          # the same file again: nothing redone
    new = library.add(c["id"], write(tmp_path, "Credit policy 2026.md", POLICY.replace("500,000", "750,000")))
    assert new["id"] != d["id"] and len(library.documents(c["id"])) == 1                  # a new edition replaces the old
    assert "750,000" in library.search("approval unsecured loans", [c["id"]], k=1)["hits"][0]["text"]
    library.remove(new["id"])
    assert library.search("approval unsecured loans", [c["id"]])["hits"] == [] and library.file_of(new) is None


def test_a_file_that_cannot_be_read_is_an_error_record_not_a_crash(kb, tmp_path):
    c = kb("Odd files")
    (tmp_path / "scan.pdf").write_bytes(b"%PDF-1.4 not really a pdf")
    d = library.add(c["id"], tmp_path / "scan.pdf")
    assert d["status"] == "error" and d["error"] and d["parts"] == 0
    assert library.collections("kb")[[x["id"] for x in library.collections("kb")].index(c["id"])]["documents"] == 0


def test_a_chat_searches_only_the_collections_chosen_for_it(kb, tmp_path, da):
    on = kb("On by default")
    off = kb("Off by default", default_on=False)
    library.add(on["id"], write(tmp_path, "a.md", "# Rates\n\nThe base lending rate is 7.5 percent per year. " * 3))
    library.add(off["id"], write(tmp_path, "b.md", "# Secret plan\n\nProject Falcon launches in March with a budget of nine crore. " * 3))
    chats = [store().create("default"), store().create("picked", kb=[off["id"]]), store().create("none", kb=[])]
    try:
        use = [[c["id"] for c in library.for_session(s["id"])] for s in chats]
        assert on["id"] in use[0] and off["id"] not in use[0] and use[1] == [off["id"]] and use[2] == []
        assert "On by default" in library._library_section(chats[0]["id"]) and "Off by default" not in library._library_section(chats[0]["id"])
        assert library._library_section(chats[2]["id"]) is None
    finally:
        for s in chats:
            store().delete(s["id"])
    # outside a chat (no session): the defaults
    r = da("kb search", {"question": "base lending rate"})
    assert r["ok"] and "7.5 percent" in r["text"] and "a.md" in r["text"] and "da kb read" in r["hint"]
    assert "Falcon" not in da("kb search", {"question": "Project Falcon budget"}).get("text", "")
    assert da("kb read", {"document": "a.md"})["ok"] and not da("kb read", {"document": "b.md"})["ok"]
    assert any(row[1] == "a.md" for row in da("kb list", {})["table"]["rows"])
    assert not da("kb search", {"question": "x", "where": "No such thing"})["ok"]


def test_a_document_is_not_found_by_the_last_letters_of_another_ones_file(kb, tmp_path, da, monkeypatch):
    """CI, 2026-12-01, one run in sixteen: `da kb read b.md` returned a.md. A file kept in the library is stored
    under its id, the id ended in "b", and the name asked for was compared with the end of that stored name."""
    c = kb("Rates only")
    with monkeypatch.context() as m:
        m.setattr(library.secrets, "token_hex", lambda n=5: "0123456789ab"[: 2 * n - 1] + "b")
        doc = library.add(c["id"], write(tmp_path, "a.md", "# Rates\n\nThe base lending rate is 7.5 percent per year. " * 3))
    assert doc["id"].endswith("b") and library.documents(c["id"])[0]["path"].endswith("b.md")
    assert library.find_document("b.md", [c["id"]]) is None and not da("kb read", {"document": "b.md"})["ok"]
    assert library.find_document("a.md", [c["id"]])["id"] == doc["id"] and library.find_document("a", [c["id"]])["id"] == doc["id"]
    assert library.find_document(doc["id"], [c["id"]])["id"] == doc["id"]
    # an attached file is still found by where it is: its path in the workspace, whole names only
    w = workspaces.create("Path match")
    try:
        up = uploads.attach(w["id"], "handbook.md", io.BytesIO(("# Handbook\n\n" + "Leave is 24 days a year. " * 400).encode()))
        cid = library.uploads_collection(w["id"], create=False)
        assert up["mode"] == "indexed" and library.find_document(up["path"], [cid])["name"] == "handbook.md"
        assert library.find_document("handbook.md", [cid]) and library.find_document("book.md", [cid])["name"] == "handbook.md", "a part of the name still finds it"
        assert library.find_document("./" + up["path"], [cid])["name"] == "handbook.md" and library.find_document("nothing-like-it.md", [cid]) is None
    finally:
        library.delete_collection(library.uploads_collection(w["id"], create=False))
        workspaces.delete(w["id"])


def test_a_collection_made_with_one_embedder_is_never_searched_with_another(kb, tmp_path):
    c = kb("Mixed")
    library.add(c["id"], write(tmp_path, "a.md", "# A\n\nRevenue recognition follows the delivery of the service. " * 4))
    with library._lock:
        library.db().execute("UPDATE collections SET embedder = 'endpoint:gone' WHERE id = ?", (c["id"],))
    r = library.search("revenue recognition", [c["id"]])
    assert r["hits"] and r["hits"][0]["by"] == "words" and any("wording only" in n for n in r["notes"])
    out = library.reindex(c["id"])
    assert out["documents"] == 1 and library.collection(c["id"])["embedder"] == "hash-512"
    assert library.search("revenue recognition", [c["id"]])["hits"][0]["by"] == "both"


# ---------------------------------------------------------------------------------------------- attachments
@pytest.fixture()
def ws():
    w = workspaces.create("Attach test")
    yield w["id"]
    cid = library.uploads_collection(w["id"], create=False)
    if cid:
        library.delete_collection(cid)
    workspaces.delete(w["id"])


def test_each_kind_of_attachment_is_told_differently(ws, tmp_path):
    small = uploads.attach(ws, "brief.md", io.BytesIO(b"# Brief\n\nCompare fee income by region for Q1."))
    big = uploads.attach(ws, "policy.md", io.BytesIO(POLICY.encode()))
    table = uploads.attach(ws, "targets.csv", io.BytesIO(b"region,target\nNorth,100\nWest,250\n"))
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, "PNG")
    image = uploads.attach(ws, "chart.png", io.BytesIO(buf.getvalue()))
    archive = uploads.attach(ws, "data.zip", io.BytesIO(b"PK\x03\x04 not a real zip"))
    assert (small["mode"], big["mode"], table["mode"], image["mode"], archive["mode"]) == ("inline", "indexed", "table", "image", "file")
    assert big["parts"] > 20 and table["tables"][0]["rows"] == 2 and image["detail"] == "40×20"
    assert all((workspaces.path(ws) / r["path"]).is_file() for r in (small, big, table, image, archive))
    block, found = uploads.prompt_block(ws, [r["path"] for r in (small, big, table, image, archive)] + ["uploads/nope.txt"])
    assert len(found) == 5
    assert "Compare fee income by region for Q1." in block                      # the short one goes in whole
    assert "regional credit committee" not in block and 'da kb search "<question>" --in "policy.md"' in block      # the long one does not
    assert "`files.targets` (2 rows × 2 columns)" in block and 'da look "uploads/chart.png"' in block and "Unpack it" in block
    # the long one is searchable from a chat in this workspace, and only there
    chat = store().create("attach", workspace=ws)
    other = store().create("elsewhere")
    try:
        assert [c["kind"] for c in library.for_session(chat["id"])][-1] == "uploads"
        cid = library.uploads_collection(ws)
        assert "regional credit committee" in library.search("who approves unsecured loans", [cid], k=2)["hits"][0]["text"]
        assert cid not in [c["id"] for c in library.for_session(other["id"])]
        assert "Attached files (uploads/)" in library._library_section(chat["id"])
    finally:
        store().delete(chat["id"])
        store().delete(other["id"])
    # the same file again is not stored twice; another file of the same name gets a new name
    again = uploads.attach(ws, "policy.md", io.BytesIO(POLICY.encode()))
    other_file = uploads.attach(ws, "policy.md", io.BytesIO(b"a different, short policy"))
    assert again["path"] == big["path"] and other_file["path"] == "uploads/policy (2).md" and other_file["mode"] == "inline"
    assert uploads.remove(ws, big["path"]) and not (workspaces.path(ws) / big["path"]).exists()
    assert library.search("who approves unsecured loans", [library.uploads_collection(ws)])["hits"] == []
    with pytest.raises((uploads.UploadError, PermissionError)):
        uploads.remove(ws, "data/x.csv")


def test_limits_and_names(ws):
    config.save_settings({"attach_max_mb": 1})
    try:
        with pytest.raises(uploads.UploadError, match="larger than the limit"):
            uploads.attach(ws, "huge.bin", io.BytesIO(b"x" * (1024 * 1024 + 10)))
        with pytest.raises(uploads.UploadError, match="empty"):
            uploads.attach(ws, "nothing.txt", io.BytesIO(b""))
    finally:
        config.save_settings({"attach_max_mb": 300})
    r = uploads.attach(ws, "..\\..\\evil:name?.txt", io.BytesIO(b"hello"))
    assert r["path"].startswith("uploads/") and ".." not in r["path"] and (workspaces.path(ws) / r["path"]).parent.name == "uploads"
    assert not list(workspaces.path(ws).glob("uploads/.incoming_*"))


# ---------------------------------------------------------------------------------------------- the Studio's API
def test_api_knowledge_base_and_uploads(tmp_path):
    api = TestClient(ui_api.create_app())
    c = api.post("/api/kb", json={"name": "API collection", "description": "x"}).json()
    try:
        assert api.post("/api/kb", json={"name": "api COLLECTION"}).status_code == 400
        r = api.post(f"/api/kb/{c['id']}/documents", files=[("file", ("policy.md", POLICY.encode())), ("file", ("bad.xyz", b"??"))]).json()
        assert len(r["added"]) == 1 and r["errors"][0]["name"] == "bad.xyz"
        doc = r["added"][0]
        assert api.post(f"/api/kb/{c['id']}/notes", json={"name": "Reminder", "text": "Year end is 31 March."}).json()["name"] == "Reminder.md"
        listed = api.get("/api/kb").json()
        assert next(x for x in listed["collections"] if x["id"] == c["id"])["documents"] == 2 and listed["engine"]["embedder"]["name"] == "hash-512"
        hits = api.get("/api/kb/search", params={"q": "year end", "collections": c["id"]}).json()["hits"]
        assert hits[0]["name"] == "Reminder.md"
        assert "Credit policy" in api.get(f"/api/kb/documents/{doc['id']}/text").json()["text"]
        assert api.put(f"/api/kb/{c['id']}", json={"default_on": False}).json()["default_on"] is False
        assert api.delete(f"/api/kb/documents/{doc['id']}").status_code == 200
        assert api.get("/api/kb/up_main/documents").status_code == 404                  # uploads are not a KB collection
    finally:
        assert api.delete(f"/api/kb/{c['id']}").status_code == 200
    chat = api.post("/api/sessions", json={"new_workspace": "Upload API"}).json()
    try:
        up = api.post("/api/uploads", data={"session": chat["id"]}, files=[("file", ("notes.txt", b"short note")), ("file", ("empty.txt", b""))]).json()
        assert up["workspace"] == chat["workspace"] and up["attached"][0]["mode"] == "inline" and up["errors"][0]["name"] == "empty.txt"
        assert [u["name"] for u in api.get("/api/uploads", headers={"X-Workspace": chat["workspace"]}).json()] == ["notes.txt"]
        assert api.get("/api/uploads").json() == [] or all(u["name"] != "notes.txt" for u in api.get("/api/uploads").json())
        assert api.post(f"/api/sessions/{chat['id']}/messages", json={"text": "", "attachments": []}).status_code == 400
        assert api.delete("/api/uploads", params={"path": up["attached"][0]["path"], "session": chat["id"]}).status_code == 200
    finally:
        api.delete(f"/api/workspaces/{chat['workspace']}", params={"chats": "delete"})
