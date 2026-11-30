"""The analyst's task list: `da plan …`.

A plan is the restated goal plus three to seven steps, exactly one of them in progress. It lives with the chat
(STATE/sessions/<id>/plan.json), is shown pinned in the Studio, and is what the watchdog quotes back when a turn
runs long. It serves two purposes that the first real use showed were missing (ledger/PERFORMANCE.md): the user
can see what is being worked on and what is left, and the model commits to a scope before it starts, which is
what keeps "top line findings on this report" from becoming "rebuild the report".
"""
from __future__ import annotations

import json
import re
import time

from . import context
from .commands import Arg, command, fail, ok
from .sessions import store

MAX_STEPS = 12
STATUSES = ("pending", "in_progress", "completed", "dropped")


def _path(sid: str):
    return store().folder / sid / "plan.json"


def load(sid: str) -> dict | None:
    p = _path(sid)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def save(sid: str, plan: dict) -> dict:
    plan["updated_at"] = time.time()
    p = _path(sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    store().append(sid, "plan", turn=context.turn(), goal=plan.get("goal"), steps=plan["steps"])
    return plan


def clear_if_finished(sid: str) -> None:
    """A new request starts with a clean list when the previous plan was completed."""
    plan = load(sid)
    if plan and all(s["status"] in ("completed", "dropped") for s in plan["steps"]):
        try:
            _path(sid).unlink()
        except OSError:
            pass


def current_step(sid: str) -> str | None:
    plan = load(sid) or {}
    return next((s["text"] for s in plan.get("steps", []) if s["status"] == "in_progress"), None)


def _split(steps: str) -> list[str]:
    parts = re.split(r"\s*\|\s*|\r?\n", steps or "")
    out = []
    for p in parts:
        p = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", p).strip()
        if p:
            out.append(p[:160])
    return out


def _render(plan: dict) -> str:
    mark = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]", "dropped": "[-]"}
    lines = [f"goal: {plan['goal']}"] if plan.get("goal") else []
    lines += [f"{i}. {mark[s['status']]} {s['text']}" + (f"  — {s['note']}" if s.get("note") else "")
              for i, s in enumerate(plan["steps"], 1)]
    return "\n".join(lines)


def _need_session() -> str | None:
    return context.session()


@command("plan set", "Write the task list for this request: the goal in one line and 3 to 7 steps. Do this before "
                     "any work that needs more than a few tool calls; it replaces the previous list.",
         [Arg("steps", "the steps, separated by ' | ' or one per line"),
          Arg("--goal", "the request restated in one line: what, for which period, in which form", required=False)],
         group="Plan", stdin="steps",
         examples=['da plan set --goal "Fee income by region, H1 2026, as a table" "Check the sources | Clean the branch master | Join and aggregate | Cross-check the total | Answer"'])
def cmd_plan_set(steps: str, goal: str | None = None) -> dict:
    sid = _need_session()
    if sid is None:
        return fail("there is no running request to plan for")
    items = _split(steps)
    if not items:
        return fail("give at least one step", 'da plan set "first step | second step | third step"')
    if len(items) > MAX_STEPS:
        return fail(f"{len(items)} steps is too many: a plan is 3 to 7 steps", "merge small steps; details belong in the work, not the list")
    plan = {"goal": (goal or "").strip()[:240] or None, "created_at": time.time(),
            "steps": [{"text": t, "status": "in_progress" if i == 0 else "pending"} for i, t in enumerate(items)]}
    save(sid, plan)
    return ok(f"plan set: {len(items)} steps, now on step 1", text=_render(plan),
              hint="when a step is finished: da plan next")


@command("plan next", "Mark the step in progress as done and start the next one.",
         [Arg("--note", "a few words on what the finished step found", required=False)], group="Plan",
         examples=["da plan next", 'da plan next --note "57 branches after cleaning"'])
def cmd_plan_next(note: str | None = None) -> dict:
    sid = _need_session()
    plan = load(sid) if sid else None
    if not plan:
        return fail("there is no plan yet", 'da plan set "first step | second step | …"')
    steps = plan["steps"]
    cur = next((i for i, s in enumerate(steps) if s["status"] == "in_progress"), None)
    if cur is not None:
        steps[cur]["status"] = "completed"
        if note:
            steps[cur]["note"] = note.strip()[:160]
    nxt = next((i for i, s in enumerate(steps) if s["status"] == "pending"), None)
    if nxt is not None:
        steps[nxt]["status"] = "in_progress"
    save(sid, plan)
    done = sum(1 for s in steps if s["status"] == "completed")
    summary = f"step {nxt + 1} of {len(steps)} started" if nxt is not None else f"all {done} steps done"
    return ok(summary, text=_render(plan), hint=None if nxt is not None else "now give the user the answer")


@command("plan add", "Add a step to the list (after the one in progress, or at the end with --last).",
         [Arg("step", "the step"), Arg("--last", "put it at the end", "bool", False, False, "last")], group="Plan",
         examples=['da plan add "Check the orphan branches"'])
def cmd_plan_add(step: str, last: bool = False) -> dict:
    sid = _need_session()
    plan = load(sid) if sid else None
    if not plan:
        return fail("there is no plan yet", 'da plan set "first step | second step | …"')
    if len(plan["steps"]) >= MAX_STEPS:
        return fail(f"the plan already has {MAX_STEPS} steps", "finish or drop steps instead of adding more")
    cur = next((i for i, s in enumerate(plan["steps"]) if s["status"] == "in_progress"), len(plan["steps"]) - 1)
    item = {"text": step.strip()[:160], "status": "pending"}
    if last:
        plan["steps"].append(item)
    else:
        plan["steps"].insert(cur + 1, item)
    if not any(s["status"] == "in_progress" for s in plan["steps"]):
        item["status"] = "in_progress"
    save(sid, plan)
    return ok(f"step added ({len(plan['steps'])} steps)", text=_render(plan))


@command("plan drop", "Take a step off the list because it turned out not to be needed, saying why.",
         [Arg("number", "the step's number", "int"), Arg("--why", "the reason, in a few words", required=False)],
         group="Plan", examples=['da plan drop 4 --why "the user only asked for the table"'])
def cmd_plan_drop(number: int, why: str | None = None) -> dict:
    sid = _need_session()
    plan = load(sid) if sid else None
    if not plan:
        return fail("there is no plan yet")
    if not 1 <= number <= len(plan["steps"]):
        return fail(f"there is no step {number}", "da plan show")
    step = plan["steps"][number - 1]
    was_current = step["status"] == "in_progress"
    step["status"] = "dropped"
    if why:
        step["note"] = why.strip()[:160]
    if was_current:
        nxt = next((s for s in plan["steps"] if s["status"] == "pending"), None)
        if nxt:
            nxt["status"] = "in_progress"
    save(sid, plan)
    return ok(f"step {number} dropped", text=_render(plan))


@command("plan show", "The current task list.", group="Plan")
def cmd_plan_show() -> dict:
    sid = _need_session()
    plan = load(sid) if sid else None
    if not plan:
        return ok("no plan", hint='da plan set "first step | second step | …"')
    done = sum(1 for s in plan["steps"] if s["status"] == "completed")
    return ok(f"{done} of {len(plan['steps'])} steps done", text=_render(plan))
