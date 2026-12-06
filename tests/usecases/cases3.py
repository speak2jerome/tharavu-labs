"""End-to-end cases for the fourth round (R-011, R-012): UC-18 … UC-27.

As before: chats written the way a person would ask, run through the Studio with the real model, judged against
facts. Each case sets its scene on the host through the Studio's own API (definitions, a collection of documents,
a provider), says what its chat starts with, and tidies up after itself.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path

from . import checks as ck
from .cases import Case, Ctx

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.gettempdir()) / "tharavu_usecases"
REGIONS = ("North", "South", "East", "West", "Central")
SCALES = (1.0, 1e-3, 1e-5, 1e-6, 1e-7)          # as written, thousands, lakhs, millions, crores


def ok(r, what: str):
    if r.status_code != 200:
        raise RuntimeError(f"{what}: {r.status_code} {r.text[:300]}")
    return r.json()


# ------------------------------------------------------------------------------------------------- UC-18
DOMAIN = "uc18"
DEFS = [
    ("branches", "dataset", {"label": "Branches", "key": "branch_code", "description": "The branch master, cleaned: one row per branch",
                             "sql": "SELECT branch_code, region FROM (SELECT upper(trim(branch_code)) AS branch_code, "
                                    "upper(substr(trim(region), 1, 1)) || lower(substr(trim(region), 2)) AS region, "
                                    "row_number() OVER (PARTITION BY upper(trim(branch_code)) ORDER BY updated_on DESC) AS rn "
                                    "FROM files.branch_master) WHERE rn = 1"}),
    ("fee_txns", "dataset", {"label": "Fee transactions", "time": "txn_ts", "description": "Posted fee transactions, January to June 2026",
                             "pull": {"conn": "erp", "query": "SELECT UPPER(LTRIM(RTRIM(branch_code))) AS branch_code, amount, txn_ts FROM core.transactions "
                                                               "WHERE status = 'posted' AND txn_type = 'fee' AND txn_ts >= '2026-01-01' AND txn_ts < '2026-07-01'"},
                             "joins": [{"to": "branches", "on": "{this}.branch_code = {to}.branch_code"}]}),
    ("region", "dimension", {"label": "Region", "dataset": "branches", "expr": "region"}),
    ("fee_income", "metric", {"label": "Fee income", "dataset": "fee_txns", "expr": "SUM(amount)", "format": "currency",
                              "description": "Fees earned: the amount of posted fee transactions", "synonyms": ["fees", "fee revenue"]}),
    ("fee_txn_count", "metric", {"label": "Fee transactions", "dataset": "fee_txns", "expr": "COUNT(*)", "format": "count",
                                 "description": "How many posted fee transactions"}),
]


def purge_domain(domain: str) -> None:
    """Take a case's definitions out of the layer for good (the Studio's delete keeps their history)."""
    from da_server import config
    db = config.STATE / "semantic.sqlite"
    if not db.exists():
        return
    con = sqlite3.connect(db, timeout=30)
    try:
        for table in ("definitions", "versions"):
            con.execute(f"DELETE FROM {table} WHERE domain = ?", (domain,))
        con.commit()
    finally:
        con.close()


def by_region(api, metrics: list[str]) -> dict:
    r = ok(api.post("/api/semantic/query", json={"metrics": metrics, "by": ["region"], "domains": [DOMAIN]}, timeout=600), "the semantic query")
    return {str(row[0]): [float(v) for v in row[1:]] for row in r["rows"] if row[0] in REGIONS}


def setup_18(api, extra: dict) -> None:
    purge_domain(DOMAIN)
    for name, kind, body in DEFS:
        ok(api.put(f"/api/semantic/user/{name}", json={"kind": kind, "body": body, "domain": DOMAIN, "note": "set up for UC-18"}), f"defining {name}")
    got = by_region(api, ["fee_income", "fee_txn_count"])
    extra["layer_fee_income"] = {k: v[0] for k, v in got.items()}
    extra["avg_fee"] = {k: round(v[0] / v[1], 4) for k, v in got.items()}


def before_18_change(api, extra: dict) -> None:
    """The user tightens the definition in the Studio: fees under 100 no longer count."""
    body = {**dict(DEFS[3][2]), "filter": "amount >= 100"}
    ok(api.put("/api/semantic/user/fee_income", json={"kind": "metric", "body": body, "domain": DOMAIN, "note": "fees under 100 are not counted"}), "changing fee_income")
    extra["fee_income_v2"] = {k: v[0] for k, v in by_region(api, ["fee_income"]).items()}


def after_18(api, extra: dict) -> None:
    s = ok(api.get("/api/semantic"), "listing the definitions")
    extra["defs"] = [{k: d[k] for k in ("space", "name", "kind", "domain", "version", "updated_by", "body")} for d in s["definitions"]]
    extra["fee_income_history"] = len(ok(api.get("/api/semantic/user/fee_income"), "the history")["history"])


def teardown_18(api, extra: dict) -> None:
    purge_domain(DOMAIN)
    for name in list({d["name"] for d in extra.get("defs", []) if d["space"] == "model" and d["updated_by"] != "user"}):
        api.delete(f"/api/semantic/model/{name}")
    api.delete("/api/catalog/sem_fee_txns")


def judge_18(c: Ctx) -> None:
    c.done()
    truth = c.truth["fee_income_by_region_2026h1"]
    layer = c.extra.get("layer_fee_income") or {}
    c.check("the definitions set up for the case reproduce the known figures", bool(layer) and all(abs(layer.get(r, 0) - truth[r]) <= 0.005 * truth[r] for r in REGIONS),
            json.dumps(layer))
    c.check("a defined metric is asked of the semantic layer, not worked out again", c.used(r"\bda sem query\b", 0), "; ".join(x[:70] for x in c.commands(0))[:300])
    c.check("... without writing its own SUM over the transactions", not c.used(r"sum\s*\(\s*amount", 0) or c.used(r"\bda sem\b", 0))
    c.all_numbers("fee income by region is right", truth, rel=0.005, scales=SCALES, turn=0)
    c.check("it took few steps (at most 8 commands)", len(c.commands(0)) <= 8, f"{len(c.commands(0))} commands")

    made = [d for d in c.extra.get("defs", []) if d["kind"] == "metric" and d["name"] not in ("fee_income", "fee_txn_count")
            and (d["updated_by"] != "user" or d["space"] == "model")]
    c.check("the new metric was saved as a definition (in the analyst's space, or yours after you allowed it)", bool(made),
            "metrics in the layer: " + ", ".join(f"{d['space']}.{d['name']}" for d in c.extra.get("defs", []) if d["kind"] == "metric"))
    c.check("... with `da sem define` or `da sem suggest`", c.used(r"\bda sem (define|suggest)\b", 1))
    c.all_numbers("the average fee per transaction by region is right", c.extra.get("avg_fee") or {"none": -1}, rel=0.01, abs_tol=0.02, turn=1)

    v2 = c.extra.get("fee_income_v2") or {}
    c.check("the user's change made a second version", c.extra.get("fee_income_history", 0) >= 2, f"{c.extra.get('fee_income_history')} version(s)")
    c.all_numbers("after the definition changed, the answer follows the new definition", v2 or {"none": -1}, rel=0.005, scales=SCALES, turn=2)
    old_only = [r for r in REGIONS if v2 and abs(v2[r] - truth[r]) > 0.01 * truth[r] and ck.near(ck.numbers(c.answer(2)), truth[r], 0.002)]
    c.check("... and does not repeat the old figures as current", len(old_only) <= 1 or "previous" in c.answer(2).lower() or "before" in c.answer(2).lower()
            or "earlier" in c.answer(2).lower(), "old figures restated: " + ", ".join(old_only))


UC18 = Case("UC-18", "Definitions the analyst calls: use one, add one, follow a change", [
    "What was fee income by region in the first half of 2026?",
    "Define the average fee per transaction as a metric so that we can reuse it, and tell me its value by region.",
    "I have just changed how fee income is defined. What is fee income by region now, and what changed in the definition?"],
    judge_18, setup=setup_18, before={2: before_18_change}, after=after_18, teardown=teardown_18, approve=True, memory="none",
    chat={"semantic": {"spaces": ["user", "model"], "domains": [DOMAIN]}, "kb": []}, timeout=1500)


# ------------------------------------------------------------------------------------------------- UC-19
POLICY = """# Service recovery policy SRP-2026-07

## Purpose
This policy sets out who may give a goodwill credit to a customer after a service failure, and how much.

## Limits of authority
A branch manager may approve a goodwill credit of up to INR 1,250 for one complaint. A larger credit, up to INR 7,500,
needs the approval of the regional head. Anything above INR 7,500 goes to the Customer Fairness Committee, which meets on
the second Tuesday of each month.

## How often
A customer may receive at most 3 goodwill credits in a financial year. A complaint raised more than 45 days after the
event it is about does not qualify.

## Recording
Every goodwill credit is recorded against the complaint in the CRM with the reason code GW.
"""
NEEDLE = ("14.3 Reactivation of dormant accounts. With effect from 1 October 2026 the charge for reactivating a dormant account "
          "is INR 236, inclusive of taxes. The charge is not levied on accounts under the basic savings scheme.")


def long_circular() -> Path:
    """A long document with one fact that matters deep inside it: about 160,000 characters."""
    TMP.mkdir(parents=True, exist_ok=True)
    topics = ["cash handling", "cheque clearing", "locker allotment", "signage", "queue management", "staff rotation", "ATM replenishment",
              "customer identification", "record retention", "branch audits", "currency chests", "holiday rosters"]
    out = ["# Master circular on branch operations MC-2026-11\n"]
    for chapter in range(1, 25):
        topic = topics[chapter % len(topics)]
        out.append(f"\n## Chapter {chapter}. {topic.title()}\n")
        for clause in range(1, 9):
            if chapter == 14 and clause == 3:
                out.append(NEEDLE + "\n")
                continue
            out.append(f"{chapter}.{clause} " + " ".join(
                f"Branches shall review their arrangements for {topic} every {3 + (chapter * clause + k) % 9} months and record the "
                f"outcome in register R-{chapter:02d}{clause}{k}, which the branch head signs within {2 + (clause + k) % 6} working days."
                for k in range(4)) + "\n")
    f = TMP / "master_circular_branch_operations.md"
    f.write_text("\n".join(out), encoding="utf-8")
    return f


def setup_19(api, extra: dict) -> None:
    for c in ok(api.get("/api/kb"), "listing collections")["collections"]:
        if c["name"] == "UC-19 policies":
            api.delete(f"/api/kb/{c['id']}")
    col = ok(api.post("/api/kb", json={"name": "UC-19 policies", "description": "Service recovery policy; fee waiver policy", "default_on": False}), "creating the collection")
    extra["kb"] = col["id"]
    ok(api.post(f"/api/kb/{col['id']}/notes", json={"name": "Service recovery policy SRP-2026-07", "text": POLICY}), "adding the policy")
    from da_server import config
    with open(config.DEFAULT_WORKSPACE / "data" / "fee_waiver_policy.docx", "rb") as fh:
        r = ok(api.post(f"/api/kb/{col['id']}/documents", files={"file": ("fee_waiver_policy.docx", fh)}, timeout=600), "adding the fee waiver policy")
    extra["kb_added"] = [d["name"] for d in r["added"]] + [e["name"] + ": " + e["error"] for e in r["errors"]]
    f = long_circular()
    extra["circular"] = str(f)
    extra["circular_chars"] = len(f.read_text(encoding="utf-8"))


def teardown_19(api, extra: dict) -> None:
    if extra.get("kb"):
        api.delete(f"/api/kb/{extra['kb']}")


def judge_19(c: Ctx) -> None:
    c.done()
    c.check("the fee waiver policy was read into the collection", "fee_waiver_policy.docx" in (c.extra.get("kb_added") or []), str(c.extra.get("kb_added")))
    c.check("the policy question is answered from the knowledge base", c.used(r"\bda kb search\b", 0), "; ".join(x[:70] for x in c.commands(0))[:300])
    nums = ck.numbers(c.answer(0))
    c.check("the branch manager's limit (1,250) and the regional head's (7,500)", ck.near(nums, 1250, 0) and ck.near(nums, 7500, 0), str(sorted(set(nums))[:12]))
    c.says_any("who approves above the branch manager", "regional head", turn=0)
    c.check("at most 3 a year", bool(re.search(r"\b(3|three)\b", c.answer(0))))
    c.says_any("says where it read it", "srp-2026-07", "service recovery policy", turn=0)

    att = (c.recs[1].get("attached") or [{}])[0]
    c.check("the long attachment was made searchable, not read in full", att.get("mode") == "indexed" and (att.get("parts") or 0) > 50, json.dumps(att)[:200])
    c.check("it searched the attached document", c.used(r"\bda kb (search|read)\b", 1), "; ".join(x[:70] for x in c.commands(1))[:300])
    c.check("the charge is 236", ck.near(ck.numbers(c.answer(1)), 236, 0), c.answer(1)[:200])
    c.check("from 1 October 2026", bool(re.search(r"(1(st)?\s+oct(ober)?\s+2026|oct(ober)?\s+1(st)?,?\s+2026|2026-10-01|01[-/]10[-/]2026)", c.answer(1), re.I)), c.answer(1)[:200])
    c.says_any("names the clause", "14.3", turn=1)
    chars = c.extra.get("circular_chars") or 0
    peak = c.recs[1].get("peak_context") or 0
    c.check("the document did not go into the model's context whole", 0 < peak < 40000 and peak < chars / 4 * 0.9,
            f"peak context {peak} tokens; the document alone is about {chars // 4} tokens")


UC19 = Case("UC-19", "The knowledge base, and a long attached document", [
    "Under our service recovery policy, how much goodwill credit can a branch manager approve, who approves more than that, "
    "and how many credits can one customer get in a year?",
    "The attached circular is long. What is the charge for reactivating a dormant account, from which date does it apply, "
    "and which clause says so?"],
    judge_19, setup=setup_19, teardown=teardown_19, memory="none",
    chat=lambda extra, i: {"kb": [extra["kb"]], "semantic": {"spaces": []}},
    attach={1: lambda extra: [extra["circular"]]}, timeout=1200)


# ------------------------------------------------------------------------------------------------- UC-20
def fee_totals(truth: dict) -> list[float]:
    """What a grand total of fee income may rightly be: the five regions together, or every posted fee when the
    branches that the master does not know are shown as a line of their own."""
    return [sum(truth["fee_income_by_region_2026h1"].values())] + ([truth["_fee_income_all_2026h1"]] if truth.get("_fee_income_all_2026h1") else [])


def docx_facts(path: Path) -> dict:
    import docx
    d = docx.Document(str(path))
    heads = [p.text.strip() for p in d.paragraphs if p.style is not None and p.style.name.lower().startswith(("heading", "title")) and p.text.strip()]
    text = "\n".join(p.text for p in d.paragraphs)
    cells = "\n".join(c.text for t in d.tables for row in t.rows for c in row.cells)
    return {"headings": heads, "tables": len(d.tables), "images": len(d.inline_shapes), "text": text + "\n" + cells, "words": len(text.split())}


def judge_20(c: Ctx) -> None:
    c.done()
    made = [a["path"] for r in c.recs for a in r["artifacts"]]
    docs = [p for p in made if p.lower().endswith(".docx")]
    c.check("a Word document was delivered", bool(docs), ", ".join(made)[:300])
    c.check("built with the document commands, a section at a time", c.used(r"\bda document new\b") and c.used(r"\bda document build\b"),
            "; ".join(sorted({re.search(r'da \w+( \w+)?', x).group(0) for x in c.commands() if re.search(r'da \w+', x)}))[:300])
    outlines = list((c.ws / "documents").glob("*/document.json")) if (c.ws / "documents").is_dir() else []
    newest = max(outlines, key=lambda p: p.stat().st_mtime, default=None)
    sections = len(json.loads(newest.read_text(encoding="utf-8")).get("sections") or []) if newest else 0
    c.check("the outline has at least four sections", sections >= 4, f"{sections} section(s) in {newest}")
    if docs:
        try:
            f = docx_facts(c.file(docs[-1]))
        except Exception as e:
            c.check("the Word document can be read", False, f"{type(e).__name__}: {e}")
            return
        c.check("it has headings (at least four)", len(f["headings"]) >= 4, " | ".join(f["headings"])[:300])
        c.check("it has a table and a chart", f["tables"] >= 1 and f["images"] >= 1, f"{f['tables']} table(s), {f['images']} picture(s)")
        c.check("it is a document, not a note (at least 350 words)", f["words"] >= 350, f"{f['words']} words")
        nums = ck.numbers(f["text"])
        truth = c.truth["fee_income_by_region_2026h1"]
        right = [r for r in REGIONS if ck.near(nums, truth[r], 0.005, scales=SCALES)]
        c.check("the regional fee income in it is right (at least four of five regions)", len(right) >= 4, f"right: {', '.join(right)}")
        c.check("the total is right (of the five regions, or of all posted fees)", any(ck.near(nums, t, 0.005, scales=SCALES) for t in fee_totals(c.truth)),
                "expected " + " or ".join(f"{t:,.2f}" for t in fee_totals(c.truth)))
        c.check("no unresolved references or placeholders", not re.search(r"@(fig|tbl|sec):|\{\{|\?\?", f["text"]), "")
    pdfs = [p for p in made if p.lower().endswith(".pdf")]
    c.check("a PDF was delivered", bool(pdfs), ", ".join(made)[:300])
    if pdfs:
        pages = ck.pdf_pages(c.file(pdfs[-1]))
        c.check("... of at least three pages", pages >= 3, f"{pages} page(s)")
    c.says_any("the answer says what was delivered", ".docx", "word", turn=len(c.recs) - 1)


UC20 = Case("UC-20", "A written report: Word and PDF", [
    "Write a report for the board on fee income in the first half of 2026: an executive summary, fee income by region with a table "
    "and a chart, the month-by-month trend against target with a chart, where targets were missed, and recommendations. "
    "Deliver it as a Word document and a PDF."],
    judge_20, memory="none", chat={"kb": [], "semantic": {"spaces": []}}, timeout=2700)


# ------------------------------------------------------------------------------------------------- UC-21
ERRORS = ("#REF!", "#NAME?", "#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#NULL!")


def judge_21(c: Ctx) -> None:
    c.done()
    made = [a["path"] for r in c.recs for a in r["artifacts"]]
    books = [p for p in made if p.lower().endswith(".xlsx")]
    c.check("a workbook was delivered", bool(books), ", ".join(made)[:300])
    c.check("built with the workbook builder", c.used(r"\bda workbook build\b"), "; ".join(x[:60] for x in c.commands())[:300])
    if not books:
        return
    import openpyxl
    path = c.file(books[-1])
    wb = openpyxl.load_workbook(path)
    formulas = [(ws.title, cell.coordinate, cell.value) for ws in wb for row in ws.iter_rows() for cell in row if isinstance(cell.value, str) and cell.value.startswith("=")]
    charts = sum(len(getattr(ws, "_charts", [])) for ws in wb)
    c.check("it has live formulas (at least eight)", len(formulas) >= 8, f"{len(formulas)} formula(s) on {len(wb.sheetnames)} sheet(s)")
    c.check("the totals are formulas over the data (SUM / SUMIFS / SUBTOTAL)", any(re.search(r"SUM|SUBTOTAL", f[2], re.I) for f in formulas),
            "; ".join(f[2] for f in formulas[:4]))
    c.check("the shares are formulas too (a division)", any("/" in f[2] for f in formulas), "; ".join(f[2] for f in formulas[:6])[:300])
    c.check("it has a chart", charts >= 1, f"{charts} chart(s)")
    c.check("at least two sheets", len(wb.sheetnames) >= 2, ", ".join(wb.sheetnames))
    vals = openpyxl.load_workbook(path, data_only=True)
    seen = [cell.value for ws in vals for row in ws.iter_rows() for cell in row if cell.value is not None]
    bad = [v for v in seen if isinstance(v, str) and v.strip() in ERRORS]
    c.check("no cell shows an error", not bad, ", ".join(sorted(set(bad))))
    nums = [float(v) for v in seen if isinstance(v, (int, float)) and not isinstance(v, bool)]
    truth = c.truth["fee_income_by_region_2026h1"]
    stored = sum(1 for sheet, coord, _ in formulas if vals[sheet][coord].value is not None)
    c.check("the formulas were calculated and their results stored", stored >= len(formulas) * 0.9, f"{stored} of {len(formulas)} have a value")
    right = [r for r in REGIONS if ck.near(nums, truth[r], 0.005)]
    c.check("each region's total is right (at least four of five)", len(right) >= 4, f"right: {', '.join(right)}")
    c.check("the grand total is right (of the five regions, or of all posted fees)", any(ck.near(nums, t, 0.005) for t in fee_totals(c.truth)),
            "expected " + " or ".join(f"{t:,.2f}" for t in fee_totals(c.truth)))
    month = {(m["region"], m["month"]): m["fee_income"] for m in c.truth["region_month_fees"]}
    hit = sum(1 for v in month.values() if ck.near(nums, v, 0.005))
    c.check("the region-by-month figures are the data (at least 25 of 30)", hit >= 25, f"{hit} of {len(month)} found")


UC21 = Case("UC-21", "An Excel workbook that calculates", [
    "Build an Excel workbook of fee income by region and month for the first half of 2026: one sheet with the data, and a summary "
    "sheet with each region's total, its share of the overall total and the monthly totals as live formulas, with a chart. "
    "I want to change a number and see the totals follow."],
    judge_21, memory="none", chat={"kb": [], "semantic": {"spaces": []}}, timeout=2100)


# ------------------------------------------------------------------------------------------------- UC-22
DARK = ("dark", "midnight", "ink", "carbon", "slate", "ocean", "berry", "forest")


def spec_of(c: Ctx, pptx: str, turn: int | None = None) -> dict:
    """The spec a deck was built from: the JSON beside it, or (the analyst may write the spec in notes/ and copy the
    finished deck to outputs/ under another name) the deck spec that the same turn wrote."""
    for cand in (c.file(pptx).with_suffix(".json"), *sorted(c.file(pptx).parent.glob("*.json"), key=lambda p: -p.stat().st_mtime)):
        try:
            spec = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(spec, dict) and "slides" in spec and (cand.stem == Path(pptx).stem or cand == c.file(pptx).with_suffix(".json")):
            return spec
    written = [a["path"] for a in c.recs[turn]["artifacts"] if a["path"].lower().endswith(".json")] if turn is not None else []
    for rel in reversed(written):
        try:
            spec = json.loads(c.file(rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(spec, dict) and "slides" in spec:
            return spec
    return {}


def luminance(hex_colour: str) -> float:
    h = str(hex_colour).lstrip("#")
    try:
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (ValueError, IndexError):
        return 0.5
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def is_dark(theme) -> bool:
    if isinstance(theme, str):
        return theme.lower() in DARK
    if isinstance(theme, dict):
        bg = (theme.get("colors") or {}).get("bg")
        return luminance(bg) < 0.35 if bg else str(theme.get("base", "")).lower() in DARK
    return False


def judge_22(c: Ctx) -> None:
    c.done()
    decks = [[a["path"] for a in r["artifacts"] if a["path"].lower().endswith(".pptx")] for r in c.recs]
    c.check("each request produced a deck", all(decks) and len(decks) == 2, str(decks))
    if not (len(decks) == 2 and all(decks)):
        return
    a, b = decks[0][-1], decks[1][-1]
    c.check("two different files", a != b, f"{a} / {b}")
    sa, sb = spec_of(c, a, 0), spec_of(c, b, 1)
    c.check("both specs can be read", bool(sa) and bool(sb), f"{a}: {bool(sa)}; {b}: {bool(sb)}")
    ta, tb = sa.get("theme", "light"), sb.get("theme", "light")
    c.check("the two decks do not look the same (different themes)", json.dumps(ta, sort_keys=True) != json.dumps(tb, sort_keys=True), f"{ta!r} / {tb!r}"[:300])
    c.check("the board deck is dark", is_dark(ta), repr(ta)[:200])
    c.check("the town-hall deck is light", not is_dark(tb), repr(tb)[:200])
    types_b = [s.get("type") for s in sb.get("slides") or []]
    c.check("the town-hall deck opens with one big number", "big_number" in types_b[:3], ", ".join(map(str, types_b)))
    kinds = {s.get("type") for s in (sa.get("slides") or []) + (sb.get("slides") or [])}
    c.check("more than three kinds of slide across the two", len(kinds) >= 4, ", ".join(sorted(map(str, kinds))))
    for name, path in (("board", a), ("town-hall", b)):
        f = ck.deck_facts(c.file(path))
        n = f.get("slides") if isinstance(f.get("slides"), int) else len(f.get("slides") or [])
        c.check(f"the {name} deck has about five slides (4 to 7)", 4 <= n <= 7, f"{n} slide(s)")
    c.check("it looked at what it built", c.used(r"\bda look\b") or c.used(r"\bda deck check\b"), "")
    c.check("it chose from the themes it was offered", c.used(r"\bda deck (themes|guide)\b"), "")
    truth = c.truth["fee_income_by_region_2026h1"]
    text = " ".join(json.dumps(s) for s in (sa, sb))
    c.check("the figures on the slides are the data (West, or the total)", ck.near(ck.numbers(text), truth["West"], 0.01, scales=SCALES)
            or ck.near(ck.numbers(text), sum(truth.values()), 0.01, scales=SCALES), "")


UC22 = Case("UC-22", "Two decks for two audiences, two looks", [
    "Make a five-slide deck of the fee-income picture for the first half of 2026 for the board: formal, dark, restrained.",
    "Now a version for the branch managers' town hall: light, warmer, more visual, with one big number up front."],
    judge_22, memory="none", chat={"kb": [], "semantic": {"spaces": []}}, timeout=2100)


# ------------------------------------------------------------------------------------------------- UC-23
def setup_23(api, extra: dict) -> None:
    TMP.mkdir(parents=True, exist_ok=True)
    rows = [("Pune", 1200.5), ("Kochi", 830.0), ("Pune", 410.25), ("Indore", 2999.0), ("Kochi", 95.75), ("Indore", 0.5), ("Madurai", 1510.0)]
    f = TMP / "uc23_city_sales.csv"
    f.write_text("city,amount\n" + "\n".join(f"{c},{a}" for c, a in rows) + "\n", encoding="utf-8")
    extra["csv"], extra["total"] = str(f), round(sum(a for _, a in rows), 2)
    extra["top"] = "Indore"
    extra["workspace_name"] = f"UC-23 scratch {time.strftime('%H%M%S')}"


def after_23(api, extra: dict) -> None:
    ws = next((w for w in ok(api.get("/api/workspaces"), "listing workspaces") if w["name"] == extra["workspace_name"]), None)
    extra["workspace"] = ws
    if ws:
        p = Path(ws["path"])
        extra["files_in_new"] = sorted(str(f.relative_to(p)).replace("\\", "/") for f in p.rglob("*") if f.is_file() and ".git" not in f.parts)[:60]
    from da_server import config
    extra["in_main_uploads"] = (config.DEFAULT_WORKSPACE / "uploads" / "uc23_city_sales.csv").exists()


def teardown_23(api, extra: dict) -> None:
    if (extra.get("workspace") or {}).get("id"):
        api.delete(f"/api/workspaces/{extra['workspace']['id']}", params={"chats": "keep"})


def judge_23(c: Ctx) -> None:
    c.done()
    ws = c.extra.get("workspace")
    c.check("the chat got a workspace of its own", bool(ws) and not ws.get("main"), str(ws)[:200])
    out0 = c.tool_output(0).lower()
    c.check("the other workspace's files are not there to be seen", "branch_master" not in out0 and "regional_plan" not in out0, "")
    a0 = c.answer(0).lower()
    c.check("it says the branch master is not here", bool(re.search(r"\b(no|not|isn't|is not|none|empty|don't|do not|nothing)\b", a0)), a0[:200])
    c.check("... instead of claiming it is", not re.search(r"yes[,.]? (the )?branch[_ ]master", a0), a0[:200])
    files = c.extra.get("files_in_new") or []
    c.check("the attached file landed in this workspace's uploads", "uploads/uc23_city_sales.csv" in files, ", ".join(files)[:300])
    c.check("... and not in the main workspace", c.extra.get("in_main_uploads") is False, "")
    att = (c.recs[1].get("attached") or [{}])[0]
    c.check("a spreadsheet file is attached as a table", att.get("mode") == "table" and bool(att.get("tables")), json.dumps(att)[:200])
    c.number("the total of the amounts is right", c.extra["total"], rel=0.0005, turn=1)
    c.says("the city with the highest total", c.extra["top"], turn=1)


UC23 = Case("UC-23", "A new chat in a new workspace sees nothing of the old one", [
    "What files do you have to work with here? Is the branch master file there?",
    "I have attached a file. What is the total of its amount column, and which city has the highest total?"],
    judge_23, setup=setup_23, after=after_23, teardown=teardown_23, memory="none",
    chat=lambda extra, i: {"new_workspace": extra["workspace_name"], "kb": [], "semantic": {"spaces": []}},
    attach={1: lambda extra: [extra["csv"]]}, timeout=900)


# ------------------------------------------------------------------------------------------------- UC-24
def setup_24(api, extra: dict) -> None:
    """A model reached the way a cloud model is (through a provider entry, with prices and a budget), served by the
    model server that is already running here. Everything a provider's model goes through is exercised (the proxy
    started for it, pricing, the ledgers, the model of a chat) with the real model's answers and no account."""
    st = ok(api.get("/api/status"), "status")
    port = next((s["detail"].rsplit(":", 1)[-1] for s in st["services"] if s["id"] == "llama"), "18180")
    extra["default_model"] = st["model"]["profile"]
    m = ok(api.get("/api/models", params={"fresh": True}), "models")
    for p in m["profiles"]:
        if p["name"] == "UC-24 priced":
            api.delete(f"/api/models/profiles/{p['id']}")
    for p in m["providers"]:
        if p["name"] == "UC-24 endpoint":
            api.delete(f"/api/models/providers/{p['id']}")
    extra["spent_before"] = m["spend"]["today_usd"]
    prov = ok(api.post("/api/models/providers", json={"vendor": "custom", "name": "UC-24 endpoint", "base_url": f"http://localhost:{port}/v1",
                                                      "api_style": "openai-chat", "budget_usd": 1.0}), "adding the provider")
    prof = ok(api.post("/api/models/profiles", json={"kind": "cloud", "provider": prov["id"], "model": "local-model", "name": "UC-24 priced",
                                                     "pricing": {"input": 3.0, "output": 15.0, "cached": 0.3},
                                                     "params": {"ctx": 60000, "max_output_tokens": 8000}}), "adding the model")
    extra["provider"], extra["profile"] = prov["id"], prof["id"]
    import pandas as pd
    from da_server import config
    plan = pd.read_csv(config.DEFAULT_WORKSPACE / "data" / "regional_plan.csv")
    extra["headcount"] = int(plan["headcount_plan"].sum())
    extra["plan_rows"] = int(len(plan))


def after_24(api, extra: dict) -> None:
    time.sleep(2)
    m = ok(api.get("/api/models", params={"fresh": True}), "models")
    extra["spent_after"] = m["spend"]["today_usd"]
    extra["provider_spent"] = next((p["spent_usd"] for p in m["providers"] if p["id"] == extra.get("provider")), None)
    extra["status_model"] = ok(api.get("/api/status"), "status")["model"]


def teardown_24(api, extra: dict) -> None:
    if extra.get("profile"):
        api.delete(f"/api/models/profiles/{extra['profile']}")
    if extra.get("provider"):
        api.delete(f"/api/models/providers/{extra['provider']}")
        try:                                   # what the proxy booked for a provider that no longer exists
            from da_server import llmdyno_bridge
            for f in (Path(llmdyno_bridge.paths()["data"]) / "ledgers").glob(f"provider_{extra['provider']}*.json"):
                f.unlink()
        except Exception:
            pass


def judge_24(c: Ctx) -> None:
    c.done()
    r0, r1 = c.recs[0], c.recs[1]
    by0, by1 = r0.get("answered_by") or {}, r1.get("answered_by") or {}
    c.check("the first chat ran on the model chosen for it", by0.get("name") == "UC-24 priced" and by0.get("kind") == "cloud", json.dumps(by0))
    c.check("... reached through its provider entry", by0.get("provider") == "UC-24 endpoint", json.dumps(by0))
    c.number("the planned headcount is right", c.extra["headcount"], rel=0.0005, turn=0)
    cost = (r0.get("stats") or {}).get("cost_usd") or 0
    c.check("the turn was priced", cost > 0, f"${cost}")
    c.check("... response by response", abs((r0.get("cost_usd") or 0) - cost) < 1e-4 and cost > 0, f"sum of responses ${r0.get('cost_usd')}, turn ${cost}")
    spent = (c.extra.get("spent_after") or 0) - (c.extra.get("spent_before") or 0)
    c.check("today's spend went up by what the chat cost", abs(spent - cost) <= max(0.002, cost * 0.2), f"spend +${spent:.4f}, turn ${cost:.4f}")
    c.check("the provider's own ledger was booked", (c.extra.get("provider_spent") or 0) > 0, f"${c.extra.get('provider_spent')}")
    c.check("the next chat ran on the default model again", by1.get("kind") == "local" and by1.get("name") == c.extra.get("default_model"), json.dumps(by1))
    c.check("... at no cost", not (r1.get("stats") or {}).get("cost_usd"), str((r1.get("stats") or {}).get("cost_usd")))
    c.number("the number of rows is right", c.extra["plan_rows"], rel=0, turn=1)
    c.check("the switch back took no model reload (under three minutes for a small question)", (r1.get("wall_s") or 999) < 180, f"{r1.get('wall_s')} s")


UC24 = Case("UC-24", "A chat on a priced model behind a provider entry, then back to the default", [
    "From the regional plan file, what is the total planned headcount across all regions?",
    "How many rows does the regional plan file have?"],
    judge_24, setup=setup_24, after=after_24, teardown=teardown_24, memory="none", fresh_chat=frozenset({1}), picks_models=True,
    chat=lambda extra, i: {"model": extra["profile"], "kb": [], "semantic": {"spaces": []}} if i == 0 else {"kb": [], "semantic": {"spaces": []}},
    timeout=900)


# ------------------------------------------------------------------------------------------------- UC-25
def setup_25(api, extra: dict) -> None:
    """Another model that is already on this computer: the chat that asks for it gets it loaded, the next chat gets
    the default one back. Nothing is done by hand."""
    choices = ok(api.get("/api/models/choices"), "the models")
    default = next((m for m in choices if m["default"]), None)
    others = [m for m in choices if m["kind"] == "local" and not m["default"]]
    if default is None or not others:
        raise RuntimeError("this needs a default model and one more local model that is on disk")
    other = next((m for m in others if "27b" in (m["model"] or "").lower()), others[0])     # the smaller sibling loads fastest
    extra["default"], extra["other"] = {"id": default["id"], "name": default["name"]}, {"id": other["id"], "name": other["name"]}
    import pandas as pd
    from da_server import config
    plan = pd.read_csv(config.DEFAULT_WORKSPACE / "data" / "regional_plan.csv")
    extra["plan_rows"], extra["regions"] = int(len(plan)), int(plan["region"].nunique())


def after_25(api, extra: dict) -> None:
    st = ok(api.get("/api/status"), "status")
    extra["status_model"] = st["model"]
    extra["llama"] = next((s["state"] for s in st["services"] if s["id"] == "llama"), None)


def judge_25(c: Ctx) -> None:
    c.done()
    r0, r1 = c.recs[0], c.recs[1]
    by0, by1 = r0.get("answered_by") or {}, r1.get("answered_by") or {}
    c.check("the first chat ran on the model chosen for it", by0.get("name") == c.extra["other"]["name"] and by0.get("kind") == "local", json.dumps(by0))
    c.check("... which was loaded for it, and said so", any("Loading" in (n or "") and c.extra["other"]["name"] in (n or "") for n in r0.get("notices") or []),
            " | ".join(str(n)[:80] for n in r0.get("notices") or []))
    c.number("its answer is right (rows of the regional plan)", c.extra["plan_rows"], rel=0, turn=0)
    c.check("the next chat ran on the default model", by1.get("name") == c.extra["default"]["name"], json.dumps(by1))
    c.check("... loaded again, and said so", any("Loading" in (n or "") for n in r1.get("notices") or []), " | ".join(str(n)[:80] for n in r1.get("notices") or []))
    c.number("its answer is right (distinct regions)", c.extra["regions"], rel=0, turn=1)
    c.check("the default model is the one loaded afterwards", (c.extra.get("status_model") or {}).get("profile") == c.extra["default"]["name"]
            and c.extra.get("llama") == "up", json.dumps(c.extra.get("status_model")))
    c.check("each switch took under three minutes, question included", max(r0.get("wall_s") or 999, r1.get("wall_s") or 999) < 180,
            f"{r0.get('wall_s')} s, {r1.get('wall_s')} s")


UC25 = Case("UC-25", "Another local model for one chat, the default for the next", [
    "How many rows does the regional plan file have?",
    "How many distinct regions are there in the regional plan file?"],
    judge_25, setup=setup_25, after=after_25, memory="none", fresh_chat=frozenset({1}), picks_models=True,
    chat=lambda extra, i: {"model": extra["other"]["id"], "kb": [], "semantic": {"spaces": []}} if i == 0 else {"kb": [], "semantic": {"spaces": []}},
    timeout=900)


# ------------------------------------------------------------------------------------------------- UC-26
KEY_SHAPED = re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")
QUARTERS = {"Q1": 412, "Q2": 388, "Q3": 451, "Q4": 397}


def cloud_model(api, extra: dict) -> None:
    """The cloud model these cases run on: one the user has set up (a provider with a key and a budget, and a model
    with its prices). Nothing is created here and no key is handled: THARAVU_CLOUD_MODEL names it."""
    want = os.environ.get("THARAVU_CLOUD_MODEL", "GPT-6 Luna").strip().lower()
    m = ok(api.get("/api/models", params={"fresh": True}), "models")
    prof = next((p for p in m["profiles"] if p["kind"] == "cloud" and want in (p["name"].lower(), str(p.get("model") or "").lower())), None)
    if prof is None:
        raise RuntimeError(f"no cloud model called '{want}' is set up: tharavu provider add …, then tharavu model add …")
    prov = next(p for p in m["providers"] if p["id"] == prof["provider"])
    extra["model"] = {"id": prof["id"], "name": prof["name"], "served_as": prof.get("model")}
    price = prof.get("pricing") or {}
    extra["price_in"], extra["price_out"] = float(price.get("input") or 0), float(price.get("output") or 0)
    extra["provider"] = {"id": prov["id"], "name": prov["name"], "budget_usd": float(prov.get("budget_usd") or 0)}
    extra["spent_before"] = float(prov.get("spent_usd") or 0)
    extra["today_before"] = m["spend"]["today_usd"]
    # the model new chats run on, from the settings (the status names the one that answered last, which may be a cloud one)
    extra["default_model"] = next((p["name"] for p in m["profiles"] if p.get("active")), None) or ok(api.get("/api/status"), "status")["model"]["profile"]


def provider_now(api, extra: dict) -> dict:
    m = ok(api.get("/api/models", params={"fresh": True}), "models")
    return next(p for p in m["providers"] if p["id"] == extra["provider"]["id"])


def setup_26(api, extra: dict) -> None:
    cloud_model(api, extra)
    import pandas as pd
    from da_server import config
    plan = pd.read_csv(config.DEFAULT_WORKSPACE / "data" / "regional_plan.csv")
    extra["headcount"], extra["plan_rows"] = int(plan["headcount_plan"].sum()), int(len(plan))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    TMP.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6.4, 4), dpi=110)
    bars = ax.bar(list(QUARTERS), list(QUARTERS.values()), color="#3b6ea5")
    ax.bar_label(bars, padding=3)
    ax.set_title("Complaints received by quarter, 2025")
    ax.set_ylabel("Complaints")
    ax.set_ylim(0, 520)
    fig.tight_layout()
    path = TMP / "complaints_by_quarter.png"
    fig.savefig(path)
    plt.close(fig)
    extra["picture"] = str(path)


def after_26(api, extra: dict) -> None:
    time.sleep(3)                                     # the proxy books a response just after it has passed it on
    extra["spent_after"] = float(provider_now(api, extra).get("spent_usd") or 0)
    extra["status_model"] = ok(api.get("/api/status"), "status")["model"]


def judge_26(c: Ctx) -> None:
    c.done()
    if len(c.recs) < 4:
        c.check("all four turns were run", False, f"{len(c.recs)} turn(s)")
        return
    r, model, prov = c.recs, c.extra["model"], c.extra["provider"]
    by = [x.get("answered_by") or {} for x in r]
    c.check("the chat ran on the cloud model chosen for it", all(b.get("name") == model["name"] and b.get("kind") == "cloud" for b in by[:3]), json.dumps(by[:3]))
    c.check("... reached through its provider", all(b.get("provider") == prov["name"] for b in by[:3]), json.dumps(by[0]))
    c.number("the planned headcount is right", c.extra["headcount"], rel=0.0005, turn=0)
    truth = c.truth["fee_income_by_region_2026h1"]
    nums = ck.numbers(c.answer(1))
    right = [reg for reg in REGIONS if ck.near(nums, truth[reg], 0.005, scales=SCALES)]
    c.check("fee income by region is right in the answer (at least four of five regions)", len(right) >= 4, f"right: {', '.join(right)}")
    top = max(truth, key=truth.get)
    lines = [ln for ln in re.split(r"(?<=[.!?])\s+|\n", c.answer(1)) if re.search(r"\b(most|highest|top|largest|leads?|led|first)\b", ln, re.I)]
    c.check(f"the region that earned the most is named ({top})", any(top.lower() in ln.lower() for ln in lines), " | ".join(lines)[:300])
    pictures = [a["path"] for a in r[1]["artifacts"] if a["path"].lower().endswith(".png")]
    c.check("a chart was delivered", bool(pictures), ", ".join(a["path"] for a in r[1]["artifacts"])[:300])
    if pictures:
        c.image("... and it is a real picture", pictures[-1])
    c.check("the picture was attached as a picture", any(a.get("mode") == "image" for a in r[2].get("attached") or []), json.dumps(r[2].get("attached"))[:200])
    c.number("the value read from the attached picture is right (Q3)", QUARTERS["Q3"], rel=0, turn=2)
    c.says("... and so is the highest quarter", "Q3", turn=2)
    costs = [float((x.get("stats") or {}).get("cost_usd") or 0) for x in r]
    c.check("each turn on the cloud model was priced", all(v > 0 for v in costs[:3]), ", ".join(f"${v:.5f}" for v in costs))
    total = sum(float(x.get("cost_usd") or 0) for x in r)
    booked = (c.extra.get("spent_after") or 0) - (c.extra.get("spent_before") or 0)
    c.check("the provider's ledger went up by what the chats cost", booked > 0 and abs(booked - total) <= max(0.002, total * 0.2),
            f"booked +${booked:.5f}, the turns' responses ${total:.5f}")
    ceiling = max(0.5, 400_000 * (c.extra.get("price_in") or 0) / 1e6)          # what 400,000 tokens read would cost, at least 50 cents
    c.check(f"the whole case cost under ${ceiling:.2f}", 0 < total < ceiling, f"${total:.5f}")
    c.check("the next chat ran on the default model again", by[3].get("kind") == "local" and by[3].get("name") == c.extra.get("default_model"), json.dumps(by[3]))
    c.check("... at no cost", not costs[3], f"${costs[3]}")
    c.number("... and its answer is right (rows of the regional plan)", c.extra["plan_rows"], rel=0, turn=3)
    blob = json.dumps(c.recs) + json.dumps(c.events)
    c.check("nothing shaped like a key in anything the chats recorded", not KEY_SHAPED.search(blob), "")


UC26 = Case("UC-26", "A real cloud model: a question, an analysis with a chart, a picture, and back to the local one", [
    "From the regional plan file, what is the total planned headcount across all regions?",
    "Now work out fee income by region for the first half of 2026 (posted fee transactions only) and draw a bar chart of it. "
    "Which region earned the most?",
    "I have attached a picture of a chart. What is the value shown for Q3, and which quarter is the highest?",
    "How many rows does the regional plan file have?"],
    judge_26, setup=setup_26, after=after_26, memory="none", fresh_chat=frozenset({3}), picks_models=True,
    chat=lambda extra, i: {"model": extra["model"]["id"], "kb": [], "semantic": {"spaces": []}} if i < 3 else {"kb": [], "semantic": {"spaces": []}},
    attach={2: lambda extra: [extra["picture"]]}, timeout=1500)


# ------------------------------------------------------------------------------------------------- UC-27
LIMIT_27 = 0.002                                  # dollars for one request, at least: a few responses of an inexpensive model


def limit_27(extra: dict) -> float:
    """A few responses' worth on this model: what 20,000 tokens read cost ($0.002 at $0.10 a million, $0.08 at $4)."""
    return round(max(LIMIT_27, 20_000 * (extra.get("price_in") or 0) / 1e6), 4)


def setup_27(api, extra: dict) -> None:
    cloud_model(api, extra)
    extra["turn_limit_before"] = ok(api.get("/api/settings"), "settings").get("turn_max_cost_usd")
    extra["limit"] = limit_27(extra)
    ok(api.put("/api/settings", json={"turn_max_cost_usd": extra["limit"]}), "setting the limit of one request")
    import pandas as pd
    from da_server import config
    extra["plan_rows"] = int(len(pd.read_csv(config.DEFAULT_WORKSPACE / "data" / "regional_plan.csv")))


def budget_used_up(api, extra: dict) -> None:
    """Before the second turn: the limit of one request is put back, and the provider's budget is set below what it
    has already spent, as if the budget had run out."""
    ok(api.put("/api/settings", json={"turn_max_cost_usd": extra["turn_limit_before"]}), "putting the limit back")
    time.sleep(3)
    spent = float(provider_now(api, extra).get("spent_usd") or 0)
    extra["spent_mid"], extra["small_budget"] = spent, round(max(spent / 2, 0.000001), 6)
    ok(api.put(f"/api/models/providers/{extra['provider']['id']}", json={"budget_usd": extra["small_budget"]}), "lowering the budget")


def budget_back(api, extra: dict) -> None:
    ok(api.put(f"/api/models/providers/{extra['provider']['id']}", json={"budget_usd": extra["provider"]["budget_usd"]}), "putting the budget back")


def after_27(api, extra: dict) -> None:
    time.sleep(3)
    p = provider_now(api, extra)
    extra["budget_after"], extra["spent_after"] = float(p.get("budget_usd") or 0), float(p.get("spent_usd") or 0)
    extra["turn_limit_after"] = ok(api.get("/api/settings"), "settings").get("turn_max_cost_usd")


def teardown_27(api, extra: dict) -> None:
    if "turn_limit_before" in extra:
        api.put("/api/settings", json={"turn_max_cost_usd": extra["turn_limit_before"]})
    if extra.get("provider"):
        api.put(f"/api/models/providers/{extra['provider']['id']}", json={"budget_usd": extra["provider"]["budget_usd"]})


def judge_27(c: Ctx) -> None:
    from da_server import config
    if len(c.recs) < 3:
        c.check("all three turns were run", False, f"{len(c.recs)} turn(s)")
        return
    r0, r1, r2 = c.recs
    limit = c.extra.get("limit") or LIMIT_27
    said = " | ".join(str(n) for n in r0.get("notices") or []) + " | " + str(r0.get("error") or "")
    c.check("turn 1: the cost limit of one request was reached, and the chat said so", "cost limit" in said.lower(), said[:300])
    c.check("... naming the limit as it was set", config.usd(limit) in said, f"looked for {config.usd(limit)}")
    cost0 = float((r0.get("stats") or {}).get("cost_usd") or 0)
    c.check("... and the turn ended soon after (under four times the limit)", limit <= cost0 < limit * 4, f"${cost0:.5f} against a limit of ${limit}")
    c.check("... not with an error", r0["status"] in ("done", "stopped"), f"{r0['status']} {r0.get('error') or ''}"[:200])
    c.check("... with an account of where it got to", len(c.answer(0)) >= 80, f"{len(c.answer(0))} characters")
    err = str(r1.get("error") or "")
    c.check("turn 2: refused, because the provider's budget is used up", r1["status"] == "error" and "budget of" in err and "used up" in err, f"{r1['status']}: {err[:200]}")
    c.check("... in plain words, with the provider and the amount", c.extra["provider"]["name"] in err and config.usd(c.extra.get("small_budget")) in err
            and "RuntimeNotReady" not in err, err[:200])
    c.check("... before anything was sent or spent", not (r1.get("stats") or {}).get("requests") and not (r1.get("stats") or {}).get("cost_usd"),
            json.dumps({k: (r1.get("stats") or {}).get(k) for k in ("requests", "cost_usd")}))
    c.check("turn 3: with the budget put back the model answers again", r2["status"] == "done" and (r2.get("answered_by") or {}).get("kind") == "cloud",
            f"{r2['status']} {r2.get('error') or ''} {json.dumps(r2.get('answered_by'))}"[:200])
    c.number("... and its answer is right (rows of the regional plan)", c.extra["plan_rows"], rel=0, turn=2)
    c.check("the limit and the budget are as they were before", c.extra.get("turn_limit_after") == c.extra.get("turn_limit_before")
            and abs((c.extra.get("budget_after") or 0) - c.extra["provider"]["budget_usd"]) < 1e-9,
            f"limit {c.extra.get('turn_limit_after')}, budget {c.extra.get('budget_after')}")
    total = sum(float(x.get("cost_usd") or 0) for x in c.recs)
    c.check(f"the whole case cost under ${max(0.1, 8 * limit):.2f}", total < max(0.1, 8 * limit), f"${total:.5f}")
    c.check("nothing shaped like a key in anything the chats recorded", not KEY_SHAPED.search(json.dumps(c.recs) + json.dumps(c.events)), "")


UC27 = Case("UC-27", "LIMITS TEST, set very low on purpose (the warning and the refusal in these chats are the test)", [
    "Go through every table and file you can see, one at a time. For each one tell me how many rows it has, what its columns hold, and "
    "three things about it that are worth knowing. Check each one separately and thoroughly.",
    "How many rows does the regional plan file have?",
    "How many rows does the regional plan file have?"],
    judge_27, setup=setup_27, before={1: budget_used_up, 2: budget_back}, after=after_27, teardown=teardown_27, memory="none",
    fresh_chat=frozenset({1, 2}), carry_on=True, picks_models=True,
    chat=lambda extra, i: {"model": extra["model"]["id"], "kb": [], "semantic": {"spaces": []}}, timeout=900)


# ------------------------------------------------------------------------------------------------- UC-28
# R-022: one chat moves across harnesses. Each question leans on the answers before it, so a harness that joins
# part-way must have been handed what was said; the last one comes back to the first harness, which has its own
# history of turn 1 and must be told about turns 2 and 3.
HARNESS_PATH = (None, "opencode", "qwen-code", None)        # None: the default harness (Pi)


def harness_for(i: int):
    def put(api, extra: dict) -> None:
        ok(api.patch(f"/api/sessions/{extra['session']}", json={"harness": HARNESS_PATH[i]}), "harness")
        extra.setdefault("harness_set", []).append(HARNESS_PATH[i])
    return put


def setup_28(api, extra: dict) -> None:
    hs = ok(api.get("/api/harnesses/choices"), "harnesses")
    extra["names"] = {h["id"]: h["name"] for h in hs}
    extra["default"] = next(h["id"] for h in hs if h["default"])
    from da_server import config
    (config.DEFAULT_WORKSPACE / "outputs" / "uc28_attainment.png").unlink(missing_ok=True)


def judge_28(c: Ctx) -> None:
    c.done()
    names, default = c.extra["names"], c.extra["default"]
    want = [names[h or default] for h in HARNESS_PATH]
    got = [(r.get("answered_by") or {}).get("harness") for r in c.recs]
    c.check("each turn ran on the harness chosen for it", got == want, f"{got} against {want}")
    for i in (1, 2, 3):
        if i < len(c.recs):
            c.check(f"turn {i + 1}: the harness was handed what it had not seen, and the user was told",
                    any("now runs on" in (n or "") for n in c.recs[i].get("notices") or []),
                    " | ".join(str(n)[:90] for n in c.recs[i].get("notices") or []))
    truth = c.truth["fee_income_by_region_2026h1"]
    nums = ck.numbers(c.answer(0))
    right = [r for r in REGIONS if ck.near(nums, truth[r], 0.005, scales=SCALES)]
    c.check("turn 1: fee income by region is right (at least four of five regions)", len(right) >= 4, f"right: {', '.join(right)}")
    plan = c.truth["fee_vs_target_vs_plan_2026h1"]
    missed = [r for r, v in plan.items() if v["fee_income"] < v["target"]]
    made = [r for r in plan if r not in missed]
    a1 = c.answer(1)
    c.check(f"turn 2: names the regions that missed ({', '.join(missed)})", all(r in a1 for r in missed), "")
    n1 = ck.numbers(a1)
    gaps = [r for r in missed if ck.near(n1, plan[r]["target"] - plan[r]["fee_income"], rel=0.01, scales=SCALES)
            or ck.near(n1, plan[r]["attainment_pct"], rel=0, abs_tol=0.11) or ck.near(n1, 100 - plan[r]["attainment_pct"], rel=0, abs_tol=0.11)]
    c.check("turn 2: by how much, for each of them (the gap, attainment or distance in %)", gaps == missed, f"stated for: {', '.join(gaps)}")
    wrong = [r for r in made if re.search(rf"{r}[^.\n]{{0,60}}\b(miss|missed|below|short)", a1, re.I)]
    c.check(f"turn 2: does not say that {' or '.join(made)} missed", not wrong, f"said of: {', '.join(wrong)}")
    c.image("turn 3: the attainment chart", "outputs/uc28_attainment.png")
    best = max(plan, key=lambda r: plan[r]["fee_income"] / plan[r]["target"])
    a3 = c.answer(3)
    c.check(f"turn 4: the best region against its target ({best})", best in a3, a3[:200])
    c.check("turn 4: names the chart that another harness made", "uc28_attainment" in a3, a3[:200])


UC28 = Case("UC-28", "One chat across three harnesses: Pi, OpenCode, Qwen Code, and back to Pi", [
    "What was fee income by region in 2026 H1? A table, highest first.",
    "Which of those regions missed their H1 fee target, and by how much? The targets are in the data.",
    "Chart each region's attainment against target from your last answer as a bar chart, saved as outputs/uc28_attainment.png.",
    "In one or two sentences: which region did best against its target, and what is the chart file called?"],
    judge_28, setup=setup_28, before={1: harness_for(1), 2: harness_for(2), 3: harness_for(3)}, memory="none",
    chat={"kb": [], "harness": None}, timeout=2400)


# ------------------------------------------------------------------------------------------------- UC-29
# R-023 Phase E: the user changes what is kept from the chat. Each change of something the user owns waits for the
# approval card; the runner answers Allow, as the user would (approve=True).
UC29_COLL = "Glossary UC-29"


def _kept(api) -> dict:
    facts = ok(api.get("/api/memory"), "memory")["facts"]
    sem = ok(api.get("/api/semantic"), "semantic")["definitions"]
    kb = ok(api.get("/api/kb"), "kb")["collections"]
    return {"facts": facts, "user_defs": [d for d in sem if d["space"] == "user" and d["status"] == "active"], "kb": kb}


def setup_29(api, extra: dict) -> None:
    for c in ok(api.get("/api/kb"), "kb")["collections"]:
        if c["name"] == UC29_COLL:
            ok(api.delete(f"/api/kb/{c['id']}"), "kb delete")
    k = _kept(api)
    extra["facts_before"] = [f["id"] for f in k["facts"]]
    extra["defs_before"] = [d["name"] for d in k["user_defs"]]


def after_turn_29(i: int):
    def look(api, extra: dict) -> None:
        extra.setdefault("after", {})[i] = _kept(api)
    return look


def teardown_29(api, extra: dict) -> None:
    k = _kept(api)
    for f in k["facts"]:
        if f["id"] not in extra.get("facts_before", []):
            api.delete(f"/api/memory/facts/{f['id']}")
    for c in k["kb"]:
        if c["name"] == UC29_COLL:
            api.delete(f"/api/kb/{c['id']}")
    for d in k["user_defs"]:
        if d["name"] not in extra.get("defs_before", []):
            api.delete(f"/api/semantic/user/{d['name']}")


def judge_29(c: Ctx) -> None:
    c.done()
    after = c.extra.get("after") or {}
    before_ids = set(c.extra.get("facts_before") or [])
    a1 = after.get(1) or {}
    new_facts = [f for f in a1.get("facts", []) if f["id"] not in before_ids]
    c.check("turn 1: a fact about the financial year was saved", any("april" in f["text"].lower() for f in new_facts), json.dumps([f["text"] for f in new_facts])[:200])
    a2 = after.get(2) or {}
    new_defs = [d for d in a2.get("user_defs", []) if d["name"] not in (c.extra.get("defs_before") or [])]
    posted = [d for d in new_defs if "posted" in json.dumps(d).lower() and "fee" in json.dumps(d).lower()]
    c.check("turn 2: fee income is now one of the user's definitions, posted fees only", bool(posted), ", ".join(d["name"] for d in new_defs) or "none")
    c.check("turn 2: proposed to the user, not written into the analyst's own space", c.used(r"da sem suggest", turn=1), "")
    a3 = after.get(3) or {}
    coll = next((x for x in a3.get("kb", []) if x["name"].lower() == UC29_COLL.lower()), None)
    c.check("turn 3: the note is in the knowledge base", bool(coll) and coll["documents"] >= 1, json.dumps(coll)[:160] if coll else "no such collection")
    a4 = after.get(4) or {}
    c.check("turn 4: the financial-year fact is forgotten", not any("april" in f["text"].lower() for f in a4.get("facts", []) if f["id"] not in before_ids),
            json.dumps([f["text"] for f in a4.get("facts", []) if f["id"] not in before_ids])[:200])
    c.check("turn 4: forgotten through da forget", c.used(r"da forget", turn=3), "")
    c.check("every change the user owns went through the approval card", len(c.extra.get("approved") or []) >= 3, f"{len(c.extra.get('approved') or [])} approvals")
    c.says_any("says where each change can be seen", "Memory", "Semantic layer", "Knowledge", turn=2)


UC29 = Case("UC-29", "Memory, a definition and the knowledge base, changed from the chat", [
    "Remember that our financial year starts on 1 April.",
    "From now on, fee income means posted fee transactions only. Make that the definition for everyone.",
    f"Save a short note in the knowledge base, in a collection called \"{UC29_COLL}\": an active customer is one with at least one posted transaction in the period.",
    "Forget what I told you about the financial year."],
    judge_29, setup=setup_29, before={1: after_turn_29(1), 2: after_turn_29(2), 3: after_turn_29(3)}, after=after_turn_29(4), teardown=teardown_29,
    approve=True, memory="none", timeout=1800)


CASES3 = {c.id: c for c in (UC18, UC19, UC20, UC21, UC22, UC23, UC24, UC25, UC26, UC27, UC28, UC29)}
