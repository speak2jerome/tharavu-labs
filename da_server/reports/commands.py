"""`da deck …`: build a deck from a JSON spec in the workspace, as .pptx and optionally .pdf."""
from __future__ import annotations

import json

from .. import config, guides
from ..commands import Arg, command, fail, ok, rows_table
from . import deck, deck_themes, pdf

guides.register("deck", deck.GUIDE)


def _load(path: str) -> tuple[dict | None, dict | None]:
    f = config.in_workspace(path, must_exist=True)
    try:
        return json.loads(f.read_text(encoding="utf-8")), None
    except ValueError as e:
        return None, fail(f"{path} is not valid JSON: {e}", "fix the JSON (quotes, commas, brackets) and run the command again")


def _problems(errors: list[str]) -> dict:
    shown = errors[:12]
    more = f" (and {len(errors) - 12} more)" if len(errors) > 12 else ""
    return {"ok": False, "error": f"the deck spec has {len(errors)} problem(s){more}",
            "text": "\n".join(f"- {e}" for e in shown), "hint": "fix these in the spec file and run the command again; da deck guide shows the format"}


@command("deck guide", "How to design and write a deck: themes, slide types, layouts, rules, an example. Topics: layouts "
                       "(what each layout looks like), free (slides you compose yourself on a grid).",
         [Arg("topic", "layouts or free (default: the main guide)", required=False)], group="Deliver",
         examples=["da deck guide", "da deck guide layouts", "da deck guide free"])
def cmd_guide(topic: str | None = None) -> dict:
    if topic and topic.lower() not in ("layouts", "free"):
        return fail(f"no deck guide '{topic}'", "topics: layouts, free")
    return ok("guide: deck" + (f" ({topic.lower()})" if topic else ""), text=deck.deck_guide(topic))


@command("deck themes", "The looks a deck can have: each theme's character, what it suits, its typefaces and style. Choose "
                        "one by audience and subject, or base a theme of your own on one.", group="Deliver")
def cmd_themes() -> dict:
    rows = []
    for name, t in deck_themes.THEMES.items():
        st = t["style"]
        fonts = t["fonts"]["heading"] + (" / " + t["fonts"]["body"] if t["fonts"]["body"] != t["fonts"]["heading"] else "")
        rows.append([name, t["about"], fonts, f"titles: {st['header']} · cover: {st['cover']} · cards: {st['cards']}",
                     f"#{t['colors']['bg']} / #{t['colors']['accent']}"])
    return ok(f"{len(rows)} themes", table=rows_table(["theme", "character and use", "typefaces", "style", "ground / accent"], rows),
              hint='"theme": "<name>" in the spec, or a theme of your own: "theme": {"base": "<name>", "colors": {…}, "fonts": {…}, '
                   '"style": {…}} (da deck guide)')


@command("deck check", "Validate a deck spec without building it.", [Arg("spec", "workspace path to the spec, e.g. outputs/review.json")],
         group="Deliver")
def cmd_check(spec: str) -> dict:
    data, err = _load(spec)
    if err:
        return err
    errors = deck.validate_spec(data, config.WORKSPACE)
    return _problems(errors) if errors else ok(f"the spec is valid: {len(data['slides'])} slide(s)")


@command("deck build", "Build a presentation from a JSON deck spec: a designed .pptx, and a .pdf with --pdf.",
         [Arg("spec", "workspace path to the spec, e.g. outputs/review.json"),
          Arg("--out", "target .pptx (default: next to the spec, same name)", required=False),
          Arg("--pdf", "also export a PDF (through PowerPoint, or LibreOffice where there is no PowerPoint)", "bool", False, False, dest="pdf_")],
         group="Deliver", examples=["da deck build outputs/fee_review.json --pdf"])
def cmd_build(spec: str, out: str | None = None, pdf_: bool = False) -> dict:
    data, err = _load(spec)
    if err:
        return err
    spec_path = config.in_workspace(spec)
    target = config.in_workspace(out) if out else spec_path.with_suffix(".pptx")
    if target.suffix.lower() != ".pptx":
        return fail("--out must be a .pptx file")
    try:
        res = deck.build_deck(data, config.WORKSPACE, target)
    except deck.DeckSpecError as e:
        return _problems(e.errors)
    except PermissionError:
        return fail(f"{config.rel(target)} could not be written: it is probably open in PowerPoint",
                    "close it there, or build to another file with --out")
    saved = [res["path"]]
    notes = [f"warning: {w}" for w in res["warnings"]]
    if pdf_:
        p = pdf.pptx_to_pdf(target, target.with_suffix(".pdf"))
        if p["ok"]:
            saved.append(config.rel(target.with_suffix(".pdf")))
        else:
            notes.append(f"the PDF was not created: {p['error']}")
    return ok(f"{res['slides']} slide(s) built, theme {res.get('theme', 'light')}", saved=saved, notes=notes,
              hint=f'look at a slide before you hand it over: da look {res["path"]} --slide 2 "is anything cut off, crowded or hard to read?"')
