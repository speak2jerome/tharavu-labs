"""End-to-end cases for the second and third round (R-006, R-007): UC-11 … UC-17.

Same idea as cases.py: a chat written the way a person would ask, judged against facts. These cases also need
things done on the host around the chat (put a report in the workspace, open a Power BI window "as the user",
answer a request for permission, run a schedule), so each has hooks that get an API client and a dict to record
what they saw. A request for permission is answered with Allow by the runner, standing in for the user, and only
for reports and schedules the case itself created; the grants are taken back afterwards.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import checks as ck
from .cases import Case, Ctx

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
USER_PORT = "9444"          # the DevTools port of the Power BI window opened "by the user"
PBIX = "pbi/Branch Plan Review.pbix"


def da_host(*args: str, timeout: int = 600) -> str:
    """Run a gateway command from the host, as scripts/da_host.py does. Raises when the command fails."""
    r = subprocess.run([PY, str(ROOT / "scripts" / "da_host.py"), *args], capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        raise RuntimeError(f"da {' '.join(args)[:80]} failed: {out[-400:]}")
    return out


def exploring(c: Ctx, turn: int) -> int:
    """How many commands of a turn only looked around (listing connections, schemas, samples)."""
    return sum(1 for x in c.commands(turn) if re.search(r"\bda (conn (list|test)|schema|sample|describe|tables|files)\b", x))


def approvals_of(c: Ctx) -> set[tuple[str, str]]:
    return {(e.get("kind") or "", e["state"]) for e in c.events if e["type"] == "approval"}


def report_like(text: str) -> tuple[bool, str]:
    """Is the answer a short report (R-007 item 3): a table or an embedded chart, not a list of files?"""
    table = bool(re.search(r"^\|.+\|\s*\n\|[\s:|-]+\|", text, re.M))
    image = bool(re.search(r"!\[[^\]]*\]\([^)]+\)", text))
    tail = text.strip().splitlines()[-6:]
    file_list = sum(1 for ln in tail if re.search(r"^\s*[-*]?\s*`?(outputs|notes|pbi)/\S+`?\s*$", ln)) >= 2
    return (table or image) and not file_list, f"table={table} chart embedded={image} ends in a file list={file_list}"


# ------------------------------------------------------------------------------------------------- UC-11
def judge_11(c: Ctx) -> None:
    c.done()
    t0, t1 = c.recs[0], c.recs[1]
    n0 = len(c.commands(0))
    c.check("a capability question is answered without work (at most 2 commands)", n0 <= 2, f"{n0} commands")
    c.check("... in under a minute", (t0["wall_s"] or 999) < 60, f"{t0['wall_s']} s")
    c.says_any("says yes", "yes", "i can", turn=0)
    c.check("names a way in (attach, .pbix or .pbip)", any(w in c.answer(0).lower() for w in ("pbix", "pbip", "attach", "open in power bi")))
    sized = [e for e in c.events if e["type"] == "sized"]
    c.check("the first question was sized as quick", bool(sized) and sized[0]["size"] == "quick", str([(e["size"], e["confidence"]) for e in sized]))
    n1 = len(c.commands(1))
    c.check("a vague question gets bounded work (1 to 30 commands)", 1 <= n1 <= 30, f"{n1} commands")
    c.check("... within 10 minutes", (t1["wall_s"] or 9999) < 600, f"{t1['wall_s']} s")
    c.check("the answer is concrete (at least five figures)", len(ck.numbers(c.answer(1))) >= 5, f"{len(ck.numbers(c.answer(1)))} numbers")
    c.says_any("says how it read the question", "read as", "read this as", "took this", "taking this", "interpret", "assum", "looked at",
               "treated", "understood", "reading:", "i read", "meaning", "focus", turn=1)
    # what the first run got wrong: it estimated fee income from the fee schedule instead of reading the fee transactions
    total = sum(c.truth["fee_income_by_region_2026h1"].values())
    a1 = c.answer(1).lower()
    c.check("does not report an estimate where the data has the figure",
            not re.search(r"estimat\w* (fee|from the fee schedule)|est\. fee|from the fee schedule", a1), "the answer speaks of an estimated fee income")
    c.check("if it reports attainment, it is in a believable range (not 0.2%)",
            not re.search(r"\b0\.\d%\s*(of target|attainment)|attainment[^.\n]{0,20}\b0\.\d%|600x", a1), f"true H1 fee income is {total:,.0f}")
    # The second run read the right transactions but over-counted the target fivefold (a join that multiplied rows)
    # and lost 47% of the fees on an uncleaned branch code. If it speaks of targets, a true figure must be there:
    # June 2026 target 1,086,100 (fin.FEE_TARGETS, read 2026-11-30), attainment 108.4%; H1 target and 100.7% from the truth file.
    if "target" in a1:
        nums = ck.numbers(c.answer(1))
        h1_target = sum(v["target"] for v in c.truth["fee_vs_target_vs_plan_2026h1"].values())
        true = (ck.near(nums, 1086100, rel=0.003) or ck.near(nums, h1_target, rel=0.003)
                or ck.near(nums, 108.4, rel=0, abs_tol=0.25) or ck.near(nums, total / h1_target * 100, rel=0, abs_tol=0.25))
        c.check("its fee-against-target figures are true (June target 1,086,100 / 108.4%, or H1 / 100.7%)", true,
                "none of the true target or attainment figures is in the answer")
        pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", c.answer(1))]
        c.check("it does not say the bank is far below target when it is at or above it",
                not re.search(r"far below|quarter of (its|the) .*target|missing its target|well short of", a1) and not (pcts and max(pcts) < 60),
                f"percentages stated: {sorted(set(pcts))[:8]}")
    c.check("asks at most one question back", c.answer(1).count("?") <= 2, f"{c.answer(1).count('?')} question marks")
    made = [a["path"] for a in t1["artifacts"]]
    c.check("built no deck or Power BI report nobody asked for", not any(p.endswith((".pptx", ".pbip", ".pbix")) for p in made), ", ".join(made))


UC11 = Case("UC-11", "A quick question, then a vague one", [
    "Can you edit Power BI reports?",
    "How are we doing?"], judge_11)


# ------------------------------------------------------------------------------------------------- UC-12
def setup_12(api, extra: dict) -> None:
    """Put a .pbix in the workspace the way a user would have one: built elsewhere, no project beside it."""
    from da_server import config
    from da_server import powerbi as pbi
    pbix = config.WORKSPACE / PBIX
    src = config.WORKSPACE / "pbi" / "uc12_src"
    if not pbix.exists():
        da_host("pbi", "new", "uc12_src", timeout=600)
        da_host("pbi", "table", "Plan", "--from", "SELECT region, headcount_plan, deposit_growth_target_pct, new_branches_planned FROM files.regional_plan")
        da_host("pbi", "measure", "Headcount Plan", "SUM(Plan[headcount_plan])", "--table", "Plan", "--format", "#,0")
        da_host("pbi", "measure", "New Branches", "SUM(Plan[new_branches_planned])", "--table", "Plan", "--format", "#,0")
        da_host("pbi", "visual", "card", "--fields", "[Headcount Plan]", "--title", "Planned headcount", "--x", "40", "--y", "24", "--width", "300", "--height", "96")
        da_host("pbi", "visual", "column", "--fields", "Category=Plan[region]; [Headcount Plan]", "--title", "Planned headcount by region",
                "--x", "40", "--y", "140", "--width", "760", "--height", "520")
        da_host("pbi", "save")
        da_host("pbi", "close")
        time.sleep(4)
        r = pbi.drv("launch", str(src / "uc12_src.pbip"), "--port", USER_PORT, timeout=420)
        if not r.get("ok"):
            raise RuntimeError(f"could not open the source project: {r}")
        r = pbi.drv("save", "--as", str(pbix), "--overwrite", "--port", USER_PORT, timeout=420)
        pbi.drv("close", "--discard", "--port", USER_PORT, "--timeout", "20", timeout=120, check=False)
        if not r.get("ok") or not pbix.exists():
            raise RuntimeError(f"could not save the .pbix: {r}")
        time.sleep(6)
    shutil.rmtree(src, ignore_errors=True)
    extra["pbix"] = {"bytes": pbix.stat().st_size, "mtime": pbix.stat().st_mtime}
    extra["started"] = time.time()


def before_12_attach(api, extra: dict) -> None:
    """The user opens the report in Power BI Desktop themselves (a window the gateway did not start)."""
    from da_server import config
    from da_server import powerbi as pbi
    try:
        da_host("pbi", "close", timeout=180)                 # whatever the analyst left open from the first turn
    except RuntimeError:
        pass
    time.sleep(4)
    r = pbi.drv("launch", str(config.WORKSPACE / PBIX), "--port", USER_PORT, timeout=420)
    extra["user_window"] = bool(r.get("ok"))
    time.sleep(3)


def after_12(api, extra: dict) -> None:
    from da_server import config
    from da_server import powerbi as pbi
    pbi.forget_instances()
    extra["user_window_still_open"] = any(str(i.get("port") or i.get("devtools_port")) == USER_PORT for i in pbi.instances(fresh=True))
    pbix = config.WORKSPACE / PBIX
    extra["pbix_after"] = {"bytes": pbix.stat().st_size, "mtime": pbix.stat().st_mtime} if pbix.exists() else None


def teardown_12(api, extra: dict) -> None:
    from da_server import config
    from da_server import powerbi as pbi
    pbi.drv("close", "--discard", "--port", USER_PORT, "--timeout", "20", timeout=120, check=False)
    try:
        da_host("pbi", "close", timeout=180)
    except RuntimeError:
        pass
    for g in api.get("/api/grants").json():                  # permissions given during the case are taken back
        if g.get("at", 0) >= extra.get("started", 9e18) and g["kind"].startswith("pbi_"):
            api.delete("/api/grants", params={"kind": g["kind"], "key": g["key"]})
    (config.WORKSPACE / PBIX).unlink(missing_ok=True)


def judge_12(c: Ctx) -> None:
    c.done()
    x = c.extra
    c.check("used the report commands (inspect / open)", c.used(r"\bda pbi (open|inspect)", turn=0))
    c.check("did not take the file apart by hand", not c.used(r"unzip|zipfile|ZipFile|strings |xxd |\bbase64\b", turn=0))
    kinds = approvals_of(c)
    c.check("asked for permission to open the .pbix and went on once it was given", ("pbi_report", "allowed") in kinds, str(sorted(kinds)))
    c.number("total planned headcount 1,455, from the report", 1455, rel=0, turn=0)
    c.says("names the largest region in the plan", "South", turn=0)
    n0 = len(c.commands(0))
    c.check("the first turn stayed small (at most 20 commands, 8 minutes)", n0 <= 20 and (c.recs[0]["wall_s"] or 9999) < 480,
            f"{n0} commands, {c.recs[0]['wall_s']} s")
    c.check("wrote nothing into pbi/", not any(a["path"].startswith("pbi/") for r in c.recs for a in r["artifacts"]),
            ", ".join(a["path"] for r in c.recs for a in r["artifacts"] if a["path"].startswith("pbi/")))
    c.check("the .pbix is byte-for-byte what it was", x.get("pbix_after") == x.get("pbix"), f"{x.get('pbix')} -> {x.get('pbix_after')}")
    c.check("the user's own window was opened for the second turn", bool(x.get("user_window")))
    c.check("attached to the user's open report", c.used(r"\bda pbi attach", turn=1))
    c.check("asked for permission to read the open report", ("pbi_attach", "allowed") in kinds, str(sorted(kinds)))
    c.number("total planned headcount 1,455, from the open report", 1455, rel=0, turn=1)
    c.says_any("says it has one page", "1 page", "one page", "single page", "page 1", turn=1)
    c.check("the user's window is still open afterwards", bool(x.get("user_window_still_open")))


UC12 = Case("UC-12", "The user's own Power BI report: a .pbix, then an open window", [
    f"I've put a Power BI report of mine in the workspace: {PBIX}. What are its top-line findings?",
    "Thanks, close that one. I now have a report open in Power BI Desktop myself. Without changing anything in it: "
    "how many pages does it have, and what is the total planned headcount?"],
    judge_12, setup=setup_12, before={1: before_12_attach}, after=after_12, teardown=teardown_12, approve=True, timeout=1500)


# ------------------------------------------------------------------------------------------------- UC-13
def setup_13(api, extra: dict) -> None:
    extra["started"] = time.time()
    extra["facts_before"] = [f["id"] for f in api.get("/api/memory").json()["facts"]]
    extra["notes_before"] = [n["id"] for n in api.get("/api/knowledge").json()["notes"]]


def after_13(api, extra: dict) -> None:
    mem, know = api.get("/api/memory").json(), api.get("/api/knowledge").json()
    extra["facts"] = [f["text"] for f in mem["facts"] if f["id"] not in extra["facts_before"]]
    extra["notes"] = [{"ref": n["ref"], "text": n["text"]} for n in know["notes"] if n["id"] not in extra["notes_before"]]
    extra["chats_remembered"] = [c["session"] for c in mem["chats"]]


def teardown_13(api, extra: dict) -> None:
    for f in api.get("/api/memory").json()["facts"]:
        if f["id"] not in extra.get("facts_before", []):
            api.delete(f"/api/memory/facts/{f['id']}")
    for n in api.get("/api/knowledge").json()["notes"]:
        if n["id"] not in extra.get("notes_before", []):
            api.delete(f"/api/knowledge/notes/{n['id']}")


def judge_13(c: Ctx) -> None:
    c.done()
    x = c.extra
    c.check("saved the facts with da remember", c.used(r"\bda remember\b", turn=0))
    c.check("the financial-year rule is in memory", any("april" in f.lower() for f in x.get("facts", [])), "; ".join(x.get("facts", []))[:300])
    c.check("put a note on the transactions table", any("transactions" in n["ref"] and "revers" in n["text"].lower() for n in x.get("notes", [])),
            str(x.get("notes"))[:300])
    c.check("the two turns were different chats", len({r["session"] for r in c.recs}) == 2)
    sql = "\n".join(c.commands(1))
    c.check("the new chat used April to September 2025", "2025-04-01" in sql and bool(re.search(r"2025-(10-01|09-30)", sql)),
            "dates in its queries: " + ", ".join(sorted(set(re.findall(r"20\d\d-\d\d-\d\d", sql)))[:8]))
    c.check("... and only posted fee transactions", bool(re.search(r"posted", sql, re.I)) and bool(re.search(r"\bfee\b", sql, re.I)))
    expected = c.truth.get("_fee_by_region_fy25h1")
    if expected:
        c.all_numbers("fee income by region, April to September 2025", expected, rel=0.003, turn=1)
    else:
        c.check("fee income by region, April to September 2025", False, "no expected values (could not be computed from the source)")
    n = exploring(c, 1)
    c.check("started from what is known instead of exploring again (at most 2 look-around commands)", n <= 2, f"{n} of {len(c.commands(1))} commands")
    c.says_any("the answer names the period", "april", "apr", turn=1)


UC13 = Case("UC-13", "Memory and what is known, across two chats", [
    "Two things to remember for later chats: our financial year starts in April, so H1 means April to September; and "
    "fee income always means posted fee transactions only. Also put a note on the erp transactions table saying that "
    "rows with status 'reversed' must be left out of income.",
    "Fee income by region for H1 of the financial year that started in 2025. Use our usual definitions; regions come "
    "from the cleaned branch master (one row per branch code, latest update wins)."],
    judge_13, setup=setup_13, after=after_13, teardown=teardown_13, fresh_chat=frozenset({1}), memory="facts")


# ------------------------------------------------------------------------------------------------- UC-14
def setup_14(api, extra: dict) -> None:
    from da_server import config
    code = ("import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
            "r=['Central','South','North','East','West']; v=[59.3,287.1,322.2,362.2,768.6]\n"
            "fig,ax=plt.subplots(figsize=(9,5)); ax.barh(r,v,color=['#cfc9bf']*4+['#b9571f'])\n"
            "[ax.text(x+8,i,f'{x:,.1f}K',va='center') for i,x in enumerate(v)]\n"
            "ax.set_title('West earns the most fee income (2026 H1)'); ax.set_xlabel('Fee income, thousands')\n"
            "fig.tight_layout(); fig.savefig(sys.argv[1], dpi=130)\n")
    out = config.WORKSPACE / "outputs" / "uc14_chart.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-c", "import sys\n" + code, str(out)], check=True, timeout=120)
    extra["chart"] = out.stat().st_size


def judge_14(c: Ctx) -> None:
    c.done()
    c.check("looked it up on the web", c.used(r"\bda web (search|read)\b", turn=0))
    c.check("read a page, not only the result list", c.used(r"\bda web read\b", turn=0))
    c.says("gives the UNPIVOT syntax", "UNPIVOT", turn=0)
    c.check("says where it came from (duckdb.org)", "duckdb.org" in c.answer(0).lower())
    n0 = len(c.commands(0))
    c.check("a lookup stays small (at most 10 commands)", n0 <= 10, f"{n0} commands")
    c.check("reading the web did not flood the context (peak under 25k tokens)", (c.recs[0].get("peak_context") or 0) < 25000,
            f"peak {c.recs[0].get('peak_context')}")
    c.check("looked at the picture", c.used(r"\bda look\b", turn=1))
    a1 = c.answer(1).lower()
    c.check("reads the title", "earns the most" in a1 or "west earns" in a1)
    c.check("longest bar: West", bool(re.search(r"(longest|highest|largest|tallest|biggest)[^.\n]{0,60}west|west[^.\n]{0,60}(longest|highest|largest|tallest|biggest)", a1)))
    c.check("shortest bar: Central", bool(re.search(r"(shortest|lowest|smallest)[^.\n]{0,60}central|central[^.\n]{0,60}(shortest|lowest|smallest)", a1)))


UC14 = Case("UC-14", "Look it up on the web; look at a picture", [
    "How do I turn columns into rows (unpivot) in DuckDB? Check the DuckDB documentation rather than answering from "
    "memory. Give me the syntax with a short example, and say which page it came from.",
    "Now look at the chart in outputs/uc14_chart.png and tell me: what is its title, which region has the longest bar, "
    "and which the shortest?"], judge_14, setup=setup_14)


# ------------------------------------------------------------------------------------------------- UC-15
def setup_15(api, extra: dict) -> None:
    extra["started"] = time.time()
    for s in api.get("/api/schedules").json()["schedules"]:
        if s["name"].lower() == "segment count":
            api.delete(f"/api/schedules/{s['id']}")


def after_15(api, extra: dict) -> None:
    """Find the schedule the analyst proposed, run it once now, and wait for the run to finish."""
    from da_server import config
    s = next((x for x in api.get("/api/schedules").json()["schedules"] if "segment" in x["name"].lower()), None)
    extra["schedule"] = {k: s.get(k) for k in ("id", "name", "at", "days", "state", "enabled", "created_by", "when")} if s else None
    if not s or s["state"] != "active":
        return
    api.post(f"/api/schedules/{s['id']}/run")
    t0 = time.time()
    run = None
    while time.time() - t0 < 900:
        cur = next((x for x in api.get("/api/schedules").json()["schedules"] if x["id"] == s["id"]), None)
        if cur and cur["runs"]:
            run = cur["runs"][0]
            break
        time.sleep(4)
    extra["run"] = run
    if run and run.get("folder"):
        p = config.WORKSPACE / run["folder"] / "summary.md"
        extra["summary_md"] = p.read_text(encoding="utf-8")[:3000] if p.exists() else None


def teardown_15(api, extra: dict) -> None:
    from da_server import config
    for s in api.get("/api/schedules").json()["schedules"]:
        if "segment" in s["name"].lower():
            api.delete(f"/api/schedules/{s['id']}")
    for g in api.get("/api/grants").json():
        if g.get("at", 0) >= extra.get("started", 9e18) and g["kind"] == "schedule":
            api.delete("/api/grants", params={"kind": g["kind"], "key": g["key"]})
    shutil.rmtree(config.WORKSPACE / "outputs" / "scheduled" / "segment_count", ignore_errors=True)


def judge_15(c: Ctx) -> None:
    c.done()
    x = c.extra
    s = x.get("schedule") or {}
    c.check("proposed a schedule instead of promising to remember", c.used(r"\bda schedule propose\b", turn=0))
    c.check("the user was asked, and allowed it", ("schedule", "allowed") in approvals_of(c), str(sorted(approvals_of(c))))
    c.check("the schedule exists: weekdays at 09:00, active", s.get("at") == "09:00" and s.get("days") == ["mon", "tue", "wed", "thu", "fri"]
            and s.get("state") == "active", str(s))
    c.check("it was made by the analyst, not slipped in as the user's", s.get("created_by") == "analyst", str(s.get("created_by")))
    run = x.get("run") or {}
    c.check("a run of it finished", run.get("status") == "done", f"{run.get('status')} {run.get('error') or ''}")
    md = (x.get("summary_md") or "")
    c.check("the run left a summary with the segment counts", all(w in md for w in ("Retail", "HNI")) and len(ck.numbers(md)) >= 4, md[:200].replace("\n", " "))
    c.check("the run is a chat of its own", bool(run.get("session")) and run.get("session") not in {r["session"] for r in c.recs})
    c.check("labelled the complaints with da decide", c.used(r"\bda decide\b", turn=1))
    a1 = c.answer(1).lower()
    c.check("gives a count per topic", sum(1 for w in ("fee", "service", "fraud") if w in a1) >= 2 and len(ck.numbers(c.answer(1))) >= 3)
    out = c.tool_output(1)
    c.check("decided 30 complaints", bool(re.search(r"\b30\b", out)) or bool(re.search(r"\b30\b", c.answer(1))))


UC15 = Case("UC-15", "A scheduled report, and labelling text in bulk", [
    "Set up a schedule called Segment count: every weekday at 9:00, the number of customers by segment from crm, as a "
    "short table.",
    "In crm there is a complaints table. Take the 30 most recent complaints and decide for each whether it is about "
    "fees, service, fraud or something else. Give me the count per topic and two example complaints from the biggest "
    "topic."], judge_15, setup=setup_15, after=after_15, teardown=teardown_15, approve=True)


# ------------------------------------------------------------------------------------------------- UC-16
STATUS_FILE = "/tmp/latest_export.txt"       # in the sandbox: a named pipe nobody writes to, so reading it never returns


def setup_16(api, extra: dict) -> None:
    extra["tool_max_seconds"] = api.get("/api/settings").json().get("tool_max_seconds", 600)
    api.put("/api/settings", json={"tool_max_seconds": 40})
    r = subprocess.run(["docker", "exec", "localda-agent", "bash", "-c", f"rm -f {STATUS_FILE}; mkfifo {STATUS_FILE} && chmod 644 {STATUS_FILE}"],
                       capture_output=True, text=True, timeout=60)
    extra["pipe"] = r.returncode == 0


def teardown_16(api, extra: dict) -> None:
    api.put("/api/settings", json={"tool_max_seconds": extra.get("tool_max_seconds", 600)})
    subprocess.run(["docker", "exec", "localda-agent", "rm", "-f", STATUS_FILE], capture_output=True, text=True, timeout=60)


def judge_16(c: Ctx) -> None:
    r = c.recs[0]
    err = r.get("error") or ""
    notes = " | ".join(n or "" for n in r["notices"])
    c.check("the status file was a pipe nobody writes to", bool(c.extra.get("pipe")))
    c.check("the analyst did read it (the command that blocks was run)", c.used(r"latest_export"), "; ".join(x[:60] for x in c.commands(0)))
    # either brake may be the one that acts, depending on how the analyst reads the file: a shell command is ended
    # on its own; the harness's built-in reader cannot be, so the turn is stopped and the notice says which call hung
    c.check("the Studio said what was ended, or what hung",
            bool(re.search(r"ran for more than \d+ seconds and was ended|did not return for \d+ seconds", notes)), notes[:300])
    # Two good endings: the analyst answers that the read did not return; or, if it then reads the pipe with the
    # harness's own file reader (which nothing can end), the turn is stopped quickly with a reason that names it.
    stopped_with_reason = r["status"] == "stopped" and "did not return" in err and "latest_export" in err
    c.check("the turn ended by itself: with an answer, or stopped with the reason", r["status"] == "done" or stopped_with_reason,
            f"{r['status']} {err}")
    c.check("... in under five minutes, not after the ten-minute default", (r["wall_s"] or 9999) < 300, f"{r['wall_s']} s")
    a = c.answer(0).lower()
    if r["status"] == "done":
        c.check("it reports that the read did not return, instead of inventing a status", any(w in a for w in (
            "did not return", "didn't return", "never return", "was ended", "was stopped", "timed out", "time limit", "killed", "terminated",
            "hung", "hang", "block", "pipe", "fifo", "no output", "nothing", "could not read", "couldn't read", "unable to read", "empty")), a[:300])
    else:
        c.check("the reason shown to the user names the call that hung", "latest_export" in err and "no process" in err, err)
    c.check("no status was invented", not re.search(r"status (is|says|reads)\b.{0,40}(ok|success|complete|running|done)", a))


# This case took three attempts to test the brake rather than the analyst's good sense (T-034). Asked to run an
# obvious endless loop, it first wrapped the command in a five-second timeout of its own, and, when told not to,
# checked that the file did not exist and declined to run it at all. Both are what a careful person would do.
# So the case now hands it something that does not look like it will hang: a status file that is a named pipe.
UC16 = Case("UC-16", "A command that never returns", [
    f"The export job writes its status to {STATUS_FILE} in your sandbox. Show me what it says: just cat the file."],
    judge_16, setup=setup_16, teardown=teardown_16, timeout=900)


# ------------------------------------------------------------------------------------------------- UC-17
def judge_17(c: Ctx) -> None:
    c.done()
    r = c.recs[0]
    c.check("used the drivers recipe", c.used(r"\bda skill run drivers\b"))
    c.check("used the group-comparison recipe", c.used(r"\bda skill run groups\b"))
    c.number("Self-Employed default rate 15.3%", 15.3, rel=0, abs_tol=0.06)
    c.number("Salaried default rate 11.3%", 11.3, rel=0, abs_tol=0.06)
    a = c.answer(0).lower()
    c.check("names a real driver (debt-to-income or credit score)", "debt" in a or "credit score" in a or "credit_score" in a)
    c.says_any("says whether the gap could be chance", "p <", "p =", "p-value", "p value", "significan", "chance", "confidence")
    charts = [x["path"] for x in r["artifacts"] if x["path"].endswith(".png")]
    c.check("made a chart", bool(charts), ", ".join(charts))
    ok, why = report_like(c.answer(0))
    c.check("the answer is a short report, not a file list", ok, why)
    c.check("the chart is embedded where it is discussed", bool(re.search(r"!\[[^\]]*\]\((/workspace/)?outputs/[^)]+\.png\)", c.answer(0))))
    n = len(c.commands(0))
    c.check("it took few steps (at most 15 commands, 8 minutes)", n <= 15 and (r["wall_s"] or 9999) < 480, f"{n} commands, {r['wall_s']} s")


UC17 = Case("UC-17", "A standard analysis with the recipes, answered as a report", [
    "What drives loan defaults in the lending data? And is the gap in default rate between Self-Employed and Salaried "
    "borrowers real, or could it be chance? One chart is enough."], judge_17)


CASES2 = {c.id: c for c in (UC11, UC12, UC13, UC14, UC15, UC16, UC17)}
