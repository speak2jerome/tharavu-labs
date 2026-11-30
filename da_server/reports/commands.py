"""`da deck …`: build a deck from a JSON spec in the workspace, as .pptx and optionally .pdf."""
from __future__ import annotations

import json

from .. import config, guides
from ..commands import Arg, command, fail, ok
from . import deck, pdf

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


@command("deck guide", "How to write a deck spec: slide types, fields, rules, an example.", group="Deliver")
def cmd_guide() -> dict:
    return ok("guide: deck", text=deck.GUIDE)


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
          Arg("--pdf", "also export a PDF through PowerPoint", "bool", False, False, dest="pdf_")],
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
    return ok(f"{res['slides']} slide(s) built", saved=saved, notes=notes,
              hint="tell the user where the files are; they open from the Studio's Files panel")
