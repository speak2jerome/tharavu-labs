"""`da document …`: long documents written a section at a time, built as Word, PDF and a web page."""
from __future__ import annotations

from pathlib import Path

from .. import config, guides
from ..commands import Arg, command, fail, ok, rows_table
from . import convert, document
from . import deck_themes as themes

guides.register("document", document.GUIDE)


def _table_loader(ref: str, limit: int):
    """A table of the analytics engine (cache.x, files.x, conn.schema.table) as (columns, rows)."""
    from ..engine import engine, jsonable
    table, _ = engine().run(f"SELECT * FROM {ref} LIMIT {int(limit)}")
    cols = table.column_names
    rows = [[jsonable(v) for v in r] for r in zip(*[c.to_pylist() for c in table.columns])] if cols else []
    return cols, rows


def _project(name: str) -> tuple[Path | None, dict | None, dict | None]:
    try:
        folder = document.project_dir(config.WORKSPACE, name)
        return folder, document.load_project(folder), None
    except document.DocumentError as e:
        existing = sorted(p.parent.name for p in (config.WORKSPACE / "documents").glob("*/document.json")) if (config.WORKSPACE / "documents").is_dir() else []
        return None, None, fail(str(e), e.hint if not existing else "documents here: " + ", ".join(existing))
    except ValueError as e:
        return None, None, fail(str(e))


@command("document guide", "How to write a long document: a project with an outline, one section at a time, then build. "
                           "The Markdown it understands (figures, tables from data, callouts, references).", group="Deliver")
def cmd_guide() -> dict:
    return ok("guide: document", text=document.GUIDE)


@command("document new", "Start a long document: its title, its look and its outline. Creates one file per section for you "
                         "to write, one at a time.",
         [Arg("name", "a short name for the project, e.g. fee-review"), Arg("--title", "the document's title"),
          Arg("--outline", 'sections separated by |: "Summary: what it must say (~250 words) | Findings > By region | Appendix: Sources"'),
          Arg("--subtitle", "a line under the title", required=False), Arg("--author", "who it is from", required=False),
          Arg("--kind", "one of: " + ", ".join(document.KINDS), required=False, default="report"),
          Arg("--theme", "the look: one of the deck themes (da deck themes)", required=False, default="light")],
         group="Deliver", stdin="outline",
         examples=['da document new fee-review --title "Fee income review, 2026 H1" --theme ocean --outline "Executive summary: the answer in a '
                   'page (~250 words) | Background | Findings > Fee income by region | Findings > Why East fell | Recommendations | Appendix: Data sources"'])
def cmd_new(name: str, title: str, outline: str, subtitle: str | None = None, author: str | None = None, kind: str = "report",
            theme: str = "light") -> dict:
    try:
        r = document.new_project(config.WORKSPACE, name, title, outline, subtitle or "", author or "", kind, theme)
    except (document.DocumentError, ValueError) as e:
        return fail(str(e), getattr(e, "hint", None))
    st = document.status(r["folder"], r["meta"])
    return ok(f"document '{r['folder'].name}' started: {len(st)} section(s) to write",
              table=rows_table(["#", "section", "write it in", "aim"], [[s["n"], ("  " * (s["level"] - 1)) + s["title"], s["file"],
                                                                         f"~{s['target']} words" if s["target"] else ""] for s in st]),
              hint=f"write one section per step into its file (sub-headings start at #; do not repeat the section's title). "
                   f"Then: da document status {r['folder'].name} · da document build {r['folder'].name} --pdf")


@command("document status", "A document's outline: each section's file, how much is written, what is left. With no name: the "
                            "documents in this workspace.",
         [Arg("name", "the document's name", required=False)], group="Deliver")
def cmd_status(name: str | None = None) -> dict:
    if not name:
        root = config.WORKSPACE / "documents"
        rows = []
        for f in sorted(root.glob("*/document.json")) if root.is_dir() else []:
            try:
                meta = document.load_project(f.parent)
            except document.DocumentError:
                continue
            st = document.status(f.parent, meta)
            rows.append([f.parent.name, meta["title"][:60], len(st), sum(s["words"] for s in st), sum(s["state"] == "written" for s in st)])
        if not rows:
            return ok("no documents yet", hint="da document new <name> --title … --outline … (da document guide)")
        return ok(f"{len(rows)} document(s)", table=rows_table(["name", "title", "sections", "words", "written"], rows))
    folder, meta, err = _project(name)
    if err:
        return err
    st = document.status(folder, meta)
    left = [s for s in st if s["state"] not in ("written", "group")]
    rows = [[s["n"], s["id"], ("  " * (s["level"] - 1)) + s["title"] + (" (appendix)" if s["appendix"] else ""), s["file"].split("/sections/")[-1],
             s["words"], s["target"] or "", "heading only" if s["state"] == "group" else s["state"]] for s in st]
    nxt = next((s for s in left if s["state"] in ("empty", "missing")), None) or (left[0] if left else None)
    hint = (f"next: {nxt['file']}" + (f" — {nxt['brief']}" if nxt["brief"] else "")) if nxt else f"all written: da document check {folder.name}, then da document build {folder.name} --pdf"
    to_write = [s for s in st if s["state"] != "group"]
    return ok(f"“{meta['title']}”: {len(to_write) - len(left)} of {len(to_write)} section(s) written, {sum(s['words'] for s in st):,} words",
              table=rows_table(["#", "id", "section", "file (in sections/)", "words", "aim", "state"], rows), hint=hint)


@command("document add", "Add a section to a document's outline (at the end, after a section, or under one).",
         [Arg("name", "the document's name"), Arg("section", 'the section: "Title: what it must say (~300 words)"'),
          Arg("--after", "put it after the section with this id", required=False),
          Arg("--under", "make it a sub-section of the section with this id", required=False),
          Arg("--appendix", "it is an appendix", "bool", False, False)],
         group="Deliver", examples=['da document add fee-review "Risks: what could change the picture" --after findings'])
def cmd_add(name: str, section: str, after: str | None = None, under: str | None = None, appendix: bool = False) -> dict:
    folder, meta, err = _project(name)
    if err:
        return err
    new = document.parse_outline(section)
    if len(new) != 1:
        return fail('give one section: "Title: what it must say"')
    s = new[0]
    ids = [x["id"] for x in meta["sections"]]
    base, n = s["id"], 2
    while s["id"] in ids:
        s["id"], n = f"{base}-{n}", n + 1
    s["appendix"] = bool(appendix) or s["appendix"]
    anchor = under or after
    if anchor and anchor not in ids:
        return fail(f"there is no section '{anchor}'", "ids: " + ", ".join(ids))
    at = len(ids)
    if anchor:
        at = ids.index(anchor) + 1
        lvl = meta["sections"][ids.index(anchor)].get("level", 1)
        while at < len(ids) and meta["sections"][at].get("level", 1) > lvl:      # past the anchor's own sub-sections
            at += 1
        s["level"] = min(2, lvl + 1) if under else lvl
    number = max([int(x["file"].split("/")[-1][:2]) for x in meta["sections"] if x.get("file", "")[9:11].isdigit()] or [0]) + 1
    s["file"] = f"sections/{number:02d}-{s['id']}.md"
    (folder / s["file"]).write_text(f"<!-- {s['title']}. {s['brief'] or 'Write this section.'} Replace this comment with the text. -->\n", encoding="utf-8")
    meta["sections"].insert(at, s)
    document.save_project(folder, meta)
    return ok(f"section “{s['title']}” added as number {at + 1}", hint=f"write it in documents/{folder.name}/{s['file']}")


@command("document remove", "Take a section out of a document's outline (its file is kept, renamed, in case it is wanted back).",
         [Arg("name", "the document's name"), Arg("section", "the section's id (da document status)")], group="Deliver")
def cmd_remove(name: str, section: str) -> dict:
    folder, meta, err = _project(name)
    if err:
        return err
    hit = next((x for x in meta["sections"] if x["id"] == section), None)
    if hit is None:
        return fail(f"there is no section '{section}'", "ids: " + ", ".join(x["id"] for x in meta["sections"]))
    meta["sections"].remove(hit)
    f = folder / hit.get("file", "")
    if f.is_file():
        f.replace(f.with_suffix(".removed.md"))
    document.save_project(folder, meta)
    return ok(f"section “{hit['title']}” removed from the outline")


def _assemble(target: str):
    """(assembled, name for the output files, project folder or None, the texts) for a project name or a .md path."""
    if target.lower().endswith((".md", ".markdown", ".txt")):
        f = config.in_workspace(target, must_exist=True)
        meta, text = document.from_file(f)
        return document.Assembled(config.WORKSPACE, meta, [(None, text)], _table_loader), document.slug(f.stem, 60), None, [(None, text)]
    folder = document.project_dir(config.WORKSPACE, target)
    meta = document.load_project(folder)
    texts = [(s, (folder / s.get("file", "")).read_text(encoding="utf-8", errors="replace") if (folder / s.get("file", "")).is_file() else "")
             for s in meta["sections"]]
    a = document.Assembled(config.WORKSPACE, meta, texts, _table_loader)
    for st in document.status(folder, meta):
        if st["state"] in ("missing", "empty"):
            a.problems.append(f"section {st['n']} “{st['title']}” is not written yet ({st['file']})")
    return a, folder.name, folder, texts


def _style_problems(a) -> list[str]:
    out = []
    st = a.meta.get("style") or {}
    if st.get("theme") and themes.problems(st["theme"]):
        out += [f'"style": {p}' for p in themes.problems(st["theme"])]
    if st.get("page") and st["page"] not in document.PAGES:
        out.append(f'"style.page" must be one of: {", ".join(document.PAGES)}')
    if st.get("margins") and st["margins"] not in document.MARGINS:
        out.append(f'"style.margins" must be one of: {", ".join(document.MARGINS)}')
    return out


@command("document check", "What would go wrong in a build: sections not written, missing pictures, tables that do not load, "
                           "references that point at nothing, values not in the data.",
         [Arg("name", "the document's name, or a Markdown file in the workspace")], group="Deliver")
def cmd_check(name: str) -> dict:
    try:
        a, out_name, _, _ = _assemble(name)
    except document.DocumentError as e:
        return fail(str(e), e.hint)
    problems = list(dict.fromkeys(_style_problems(a) + a.problems))
    facts = f"{a.word_count:,} words, {a.figures} figure(s), {a.tables} table(s), {len(a.toc)} heading(s)"
    if problems:
        return {"ok": False, "error": f"{len(problems)} thing(s) to fix before building ({facts})",
                "text": "\n".join(f"- {p}" for p in problems[:25]), "hint": f"fix them, then da document build {name} --pdf"}
    return ok(f"ready to build: {facts}", hint=f"da document build {name} --pdf")


@command("document build", "Build a document as Word (.docx) and a web page (.html), and as PDF with --pdf: cover, contents, "
                           "numbered headings, figures and tables, page numbers. From a project, or from one Markdown file.",
         [Arg("name", "the document's name, or a Markdown file in the workspace (notes/memo.md)"),
          Arg("--pdf", "also a PDF (through Word, or LibreOffice where there is no Word)", "bool", False, False, dest="pdf_"),
          Arg("--out", "base name of the output files in outputs/ (default: the document's name)", required=False),
          Arg("--md", "also one Markdown file of the whole document", "bool", False, False)],
         group="Deliver", examples=["da document build fee-review --pdf", "da document build notes/memo.md"])
def cmd_build(name: str, pdf_: bool = False, out: str | None = None, md: bool = False) -> dict:
    try:
        a, out_name, folder, texts = _assemble(name)
    except document.DocumentError as e:
        return fail(str(e), e.hint)
    style = _style_problems(a)
    if style:
        return {"ok": False, "error": f"the document's style has {len(style)} problem(s)", "text": "\n".join(f"- {p}" for p in style)}
    base = config.in_workspace(f"outputs/{document.slug(out or out_name, 60)}")
    docx = base.with_suffix(".docx")
    try:
        document.write_docx(a, docx)
    except PermissionError:
        return fail(f"{config.rel(docx)} could not be written: it is probably open in Word", "close it there, or build under another name with --out")
    saved = [config.rel(docx)]
    document.write_html(a, base.with_suffix(".html"))
    saved.append(config.rel(base.with_suffix(".html")))
    notes = [f"to fix — {p}" for p in list(dict.fromkeys(a.problems))[:12]]
    pages = None
    if pdf_:
        r = convert.docx_to_pdf(docx, base.with_suffix(".pdf"))
        if r["ok"]:
            saved.append(config.rel(base.with_suffix(".pdf")))
            try:
                from pypdf import PdfReader
                pages = len(PdfReader(str(base.with_suffix(".pdf"))).pages)
            except Exception:
                pages = None
        else:
            notes.append(f"the PDF was not created: {r['error']}")
    elif a.style.get("toc"):
        if not convert.update_docx(docx).get("ok"):
            notes.append("the page numbers in the table of contents appear when the document is opened in Word (it asks to update its fields)")
    if md:
        document.write_markdown(a, folder, texts, base.with_suffix(".md"))
        saved.append(config.rel(base.with_suffix(".md")))
    facts = f"{a.word_count:,} words" + (f", {pages} pages" if pages else "") + f", {a.figures} figure(s), {a.tables} table(s)"
    hint = (f'look at it before you hand it over: da look {config.rel(base.with_suffix(".pdf"))} --page 2 "is anything cut off or out of place?"'
            if pages else "tell the user where the files are; they open from the Studio's Files panel")
    return ok(f"“{a.meta['title']}” built: {facts}", saved=saved, notes=notes, hint=hint)
