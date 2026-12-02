"""Schedules: a request that runs by itself at a set time, with its result delivered.

"Send me the branch report at 9 every weekday" becomes a schedule: a prompt, a time, and where the result goes.
When it is due the gateway opens a new chat for it, runs the prompt as a normal turn (same sandbox, same brakes),
collects the files the turn produced, and delivers them: into a dated folder in the workspace always, and by
e-mail when a delivery channel is named.

Who may create one: the user, in the Studio, directly. The analyst may only *propose* one (`da schedule propose`);
it does nothing until the user approves it in the Studio, and it can only name recipients that the user has put on
the channel's list. Sending mail on a timer is an act with an audience, so it is never the model's decision alone.

The clock runs inside the Studio: a schedule fires only while the Studio is running (docs/guide.md: keeping
it running). A run that was missed because the Studio was off is made up once when it next starts, if it is less than
`catch_up_hours` late; otherwise it is recorded as missed.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import secrets
import threading
import time
from pathlib import Path

from . import config, context
from .approvals import approvals, on_decided
from .commands import Arg, command, fail, ok, rows_table
from .sessions import store
from .vault import vault

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
TICK_S = 20
CATCH_UP_HOURS = 6
RUN_SUFFIX = ("\n\n(This is a scheduled run: nobody is watching and nobody can answer questions. Do the work, save every "
              "deliverable as a file in {folder}/, and finish with a summary of at most eight lines that can be read on "
              "its own. If something blocks you, say what in the summary and stop.)")
_lock = threading.RLock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_running: set[str] = set()


class ScheduleError(ValueError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ====================================================================== storage
def _path() -> Path:
    return config.STATE / "schedules.json"


def _load() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def all_() -> list[dict]:
    with _lock:
        items = list(_load().values())
    return sorted(items, key=lambda s: (s.get("next_run") or 9e18, s["name"]))


def get(sid: str) -> dict | None:
    with _lock:
        return _load().get(sid)


def _put(rec: dict) -> dict:
    with _lock:
        data = _load()
        data[rec["id"]] = rec
        _save(data)
    return rec


def delete(sid: str) -> bool:
    with _lock:
        data = _load()
        if sid not in data:
            return False
        del data[sid]
        _save(data)
        return True


# ====================================================================== when
def parse_days(days) -> list[str]:
    """'daily', 'weekdays', 'weekends', 'mon,wed,fri', ['mon', …] -> day names; 'monthly:1' and a date pass through."""
    if isinstance(days, (list, tuple)):
        raw = [str(d).strip().lower()[:3] for d in days]
    else:
        text = str(days or "daily").strip().lower()
        if text in ("daily", "every day", "everyday", "all"):
            return list(DAYS)
        if text in ("weekdays", "weekday", "working days", "workdays"):
            return DAYS[:5]
        if text in ("weekends", "weekend"):
            return DAYS[5:]
        if re.fullmatch(r"monthly:\d{1,2}", text) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return [text]
        raw = [d.strip()[:3] for d in re.split(r"[,\s|]+", text) if d.strip()]
    bad = [d for d in raw if d not in DAYS]
    if bad or not raw:
        raise ScheduleError(f"days not understood: {days}", "use daily, weekdays, weekends, a list such as mon,wed,fri, "
                                                            "monthly:1 (day of the month) or a date YYYY-MM-DD for one run")
    return [d for d in DAYS if d in raw]


def parse_time(at: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2})(?:[:.h](\d{2}))?\s*(am|pm)?\s*", str(at or "").lower())
    if not m:
        raise ScheduleError(f"time not understood: {at}", "use 24-hour HH:MM, for example 09:00 or 17:30")
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) == "am" and h == 12:
        h = 0
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        raise ScheduleError(f"time not understood: {at}")
    return f"{h:02d}:{mi:02d}"


def next_run(at: str, days: list[str], after: dt.datetime | None = None) -> float | None:
    """The next local time this schedule is due, strictly after `after` (default: now). None for a past one-off."""
    now = after or dt.datetime.now()
    h, mi = [int(x) for x in at.split(":")]
    first = days[0] if days else ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", first):
        when = dt.datetime.strptime(first, "%Y-%m-%d").replace(hour=h, minute=mi)
        return when.timestamp() if when > now else None
    for add in range(0, 400):
        day = (now + dt.timedelta(days=add)).replace(hour=h, minute=mi, second=0, microsecond=0)
        if day <= now:
            continue
        if first.startswith("monthly:"):
            want = int(first.split(":")[1])
            last = (day.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
            if day.day == min(want, last.day):
                return day.timestamp()
        elif DAYS[day.weekday()] in days:
            return day.timestamp()
    return None


def describe_when(rec: dict) -> str:
    days = rec["days"]
    if days == DAYS:
        d = "every day"
    elif days == DAYS[:5]:
        d = "on weekdays"
    elif days == DAYS[5:]:
        d = "at weekends"
    elif days and days[0].startswith("monthly:"):
        d = f"on day {days[0].split(':')[1]} of each month"
    elif days and re.fullmatch(r"\d{4}-\d{2}-\d{2}", days[0]):
        d = f"once on {days[0]}"
    else:
        d = "on " + ", ".join(x.capitalize() for x in days)
    return f"{d} at {rec['at']}"


# ====================================================================== channels and creation
def channels() -> list[dict]:
    """Delivery channels the user has set up: name and allowed recipients (never the server or the login)."""
    from .connectors.delivery import addresses
    return [{"name": c["name"], "recipients": addresses((c.get("params") or {}).get("recipients"))}
            for c in vault().list() if c["type"] == "smtp"]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "schedule"


def create(name: str, prompt: str, at: str, days="daily", channel: str | None = None, to=None, by: str = "user",
           memory: str | None = "facts", attach: str | None = None) -> dict:
    """Make a schedule. One made by the analyst waits for the user's approval; one made by the user is active."""
    from .connectors.delivery import addresses
    name = " ".join((name or "").split())[:80]
    prompt = (prompt or "").strip()
    if len(name) < 3 or len(prompt) < 10:
        raise ScheduleError("a schedule needs a name and the request to run (a full sentence saying what to produce)")
    at, days = parse_time(at), parse_days(days)
    to = addresses(to)
    if to and not channel:
        chans = channels()
        if len(chans) == 1:
            channel = chans[0]["name"]
        else:
            raise ScheduleError("say which e-mail channel to send through (--channel)",
                                "channels: " + (", ".join(c["name"] for c in chans) or "none yet: the user adds one in the Studio under Connections → E-mail"))
    if channel:
        ch = next((c for c in channels() if c["name"] == channel.lower()), None)
        if ch is None:
            raise ScheduleError(f"there is no e-mail channel named '{channel}'",
                                "channels: " + (", ".join(c["name"] for c in channels()) or "none yet: the user adds one in the Studio under Connections → E-mail"))
        if not to:
            raise ScheduleError("say who should receive it (--to)", f"allowed on {ch['name']}: {', '.join(ch['recipients']) or 'nobody yet'}")
        outside = [a for a in to if a not in ch["recipients"]]
        if outside:
            raise ScheduleError(f"not on the list of allowed recipients of '{ch['name']}': {', '.join(outside)}",
                                f"allowed: {', '.join(ch['recipients']) or 'nobody yet'}. The user edits the list in the Studio")
        channel = ch["name"]
    rec = {"id": "sch_" + secrets.token_hex(4), "name": name, "slug": _slug(name), "prompt": prompt, "at": at, "days": days,
           "channel": channel, "to": to, "attach": attach, "memory": memory if memory in ("none", "facts", "recent") else "facts",
           "state": "active" if by == "user" else "pending", "enabled": True, "created_by": by, "created_at": time.time(),
           "created_in": context.session(), "next_run": None, "last_run": None, "runs": []}
    from . import workspaces
    rec["workspace"] = workspaces.current_id()               # where it was made is where it runs
    rec["next_run"] = next_run(at, days)
    if rec["next_run"] is None:
        raise ScheduleError("that date and time are already in the past")
    _put(rec)
    if by != "user":
        approvals().request("schedule", f"Run “{name}” {describe_when(rec)}" + (f" and e-mail it to {', '.join(to)}" if to else ""),
                            f"The analyst proposes a scheduled run.\n\nRequest it will run:\n{prompt}\n\nResult: files in "
                            f"outputs/scheduled/{rec['slug']}/<date>/" + (f", sent through “{channel}” to {', '.join(to)}" if to else "") +
                            "\n\nIt runs only while the Studio is running. You can pause, change or delete it under Schedules.",
                            key=rec["id"], payload={"schedule": rec["id"]})
    return rec


@on_decided("schedule")
def _approved(req: dict) -> None:
    rec = get((req.get("payload") or {}).get("schedule") or req.get("key") or "")
    if rec is None:
        return
    if req["state"] == "allowed":
        rec["state"] = "active"
        rec["next_run"] = next_run(rec["at"], rec["days"])
        _put(rec)
    else:
        delete(rec["id"])


def update(sid: str, **patch) -> dict:
    rec = get(sid)
    if rec is None:
        raise KeyError(sid)
    if "at" in patch and patch["at"] is not None:
        rec["at"] = parse_time(patch["at"])
    if "days" in patch and patch["days"] is not None:
        rec["days"] = parse_days(patch["days"])
    for k in ("name", "prompt", "channel", "attach", "memory"):
        if k in patch and patch[k] is not None:
            rec[k] = patch[k]
    if "to" in patch and patch["to"] is not None:
        from .connectors.delivery import addresses
        rec["to"] = addresses(patch["to"])
    if "enabled" in patch and patch["enabled"] is not None:
        rec["enabled"] = bool(patch["enabled"])
    rec["slug"] = _slug(rec["name"])
    rec["next_run"] = next_run(rec["at"], rec["days"]) if rec["enabled"] and rec["state"] == "active" else None
    return _put(rec)


# ====================================================================== running
def _wait_runtime(timeout: float) -> str | None:
    """Make sure the runtime is up and free. Returns None when ready, or why not."""
    from .runtime import runtime
    rt = runtime()
    t0 = time.time()
    if rt.state in ("stopped", "error"):
        rt.start_async()
    while time.time() - t0 < timeout:
        if rt.state == "running" and rt.turn is None and not rt.queue:      # idle, and nobody is waiting in line
            return None
        if rt.state == "error":
            return f"the runtime could not start: {rt.detail}"
        time.sleep(2)
    return "the analyst was busy with another request the whole time" if rt.state == "running" else "the model did not finish loading in time"


def run(sid: str, reason: str = "due", wait_s: float = 1800) -> dict:
    """Run a schedule now, in a chat of its own, in the workspace it was made in, and deliver the result.
    Returns the run record."""
    from . import workspaces
    rec = get(sid)
    if rec is None:
        raise KeyError(sid)
    wid = rec.get("workspace") or workspaces.MAIN
    if not workspaces.exists(wid):
        wid = workspaces.MAIN                                 # its workspace was deleted: the main one takes the run
    with workspaces.use(wid):
        return _run(sid, rec, wid, reason, wait_s)


def _run(sid: str, rec: dict, wid: str, reason: str, wait_s: float) -> dict:
    from .runtime import Busy, RuntimeNotReady, runtime
    with _lock:
        if sid in _running:
            raise ScheduleError("this schedule is already running")
        _running.add(sid)
    started = time.time()
    stamp = time.strftime("%Y-%m-%d_%H%M", time.localtime(started))
    folder = f"outputs/scheduled/{rec['slug']}/{stamp}"
    out = {"at": started, "reason": reason, "status": "error", "session": None, "folder": folder, "files": [], "summary": "",
           "error": None, "delivered": None}
    try:
        (config.WORKSPACE / folder).mkdir(parents=True, exist_ok=True)
        why = _wait_runtime(wait_s)
        if why:
            out.update(status="missed", error=why)
            return out
        chat = store().create(f"⏱ {rec['name']} · {time.strftime('%d %b %H:%M', time.localtime(started))}", memory=rec.get("memory") or "facts",
                              origin=f"schedule:{sid}", workspace=wid)
        out["session"] = chat["id"]
        try:
            turn = runtime().send(chat["id"], rec["prompt"] + RUN_SUFFIX.format(folder=folder))
        except (Busy, RuntimeNotReady) as e:
            out.update(status="missed", error=str(e))
            return out
        t0 = time.time()
        end = None
        while time.time() - t0 < wait_s + 600:
            end = next((e for e in store().events(chat["id"]) if e["type"] == "turn_end" and e.get("turn") == turn), None)
            if end:
                break
            time.sleep(1.5)
        if end is None:
            runtime().stop_turn(chat["id"])
            out.update(status="error", error="the run did not finish in time and was stopped")
            return out
        out["summary"] = (store().get(chat["id"]).get("last_text") or "")
        final = _final_text(chat["id"])
        (config.WORKSPACE / folder / "summary.md").write_text(
            f"# {rec['name']}\n\n{time.strftime('%Y-%m-%d %H:%M', time.localtime(started))}\n\n{final or out['summary']}\n", encoding="utf-8")
        files = sorted(p for p in (config.WORKSPACE / folder).rglob("*") if p.is_file())
        if rec.get("attach"):
            files += [p for p in sorted(config.WORKSPACE.glob(rec["attach"])) if p.is_file() and p not in files and p.stat().st_mtime >= started - 2]
        out["files"] = [config.rel(p) for p in files]
        out["status"] = "done" if end["status"] == "done" else end["status"]
        out["error"] = end.get("error")
        if rec.get("channel") and rec.get("to") and out["status"] == "done":
            out["delivered"] = _deliver(rec, final or out["summary"], files, started)
        return out
    except Exception as e:
        out.update(status="error", error=f"{type(e).__name__}: {e}")
        return out
    finally:
        out["seconds"] = round(time.time() - started, 1)
        with _lock:
            _running.discard(sid)
            data = _load()
            cur = data.get(sid)
            if cur is not None:
                cur["last_run"] = out
                cur["runs"] = ([out] + (cur.get("runs") or []))[:30]
                if cur["days"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cur["days"][0]):
                    cur["enabled"], cur["next_run"] = False, None            # a one-off has had its run
                else:
                    cur["next_run"] = next_run(cur["at"], cur["days"]) if cur.get("enabled") and cur["state"] == "active" else None
                _save(data)


def _final_text(chat: str) -> str:
    try:
        from . import memory
        answers = memory._chat_material(chat)["answers"]
        return answers[-1] if answers else ""
    except Exception:
        return ""


def _deliver(rec: dict, body: str, files: list[Path], started: float) -> dict:
    from .connectors import open_connector
    from . import redact
    subject = f"{rec['name']} — {time.strftime('%d %b %Y', time.localtime(started))}"
    body = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", lambda m: f"[{m.group(1) or 'chart'}: see {Path(m.group(2)).name}]", body)   # a picture in the answer is an attachment in the mail
    text = (re.sub(r"[*_`#]", "", body).strip() or "The scheduled run finished; see the attached files.") + \
           f"\n\n—\nScheduled report “{rec['name']}”, produced automatically on this computer by Tharavu Labs."
    try:
        with open_connector(rec["channel"]) as ch:
            if getattr(ch, "type", "") != "smtp":
                return {"ok": False, "error": f"'{rec['channel']}' is not an e-mail channel"}
            r = ch.send(rec["to"], subject, text, [f for f in files if f.name != "summary.md"])
        return {"ok": True, **r}
    except Exception as e:
        from .connectors import clean_error
        return {"ok": False, "error": redact.scrub_identity(redact.scrub_text(clean_error(e)))}


def due(now: float | None = None) -> list[tuple[dict, str]]:
    """Schedules to run now: (record, 'due' | 'late'). A run more than CATCH_UP_HOURS late is skipped as missed."""
    now = now or time.time()
    out = []
    with _lock:
        data = _load()
        changed = False
        for rec in data.values():
            if rec.get("state") != "active" or not rec.get("enabled") or not rec.get("next_run") or rec["id"] in _running:
                continue
            late = now - rec["next_run"]
            if late < 0:
                continue
            if late > CATCH_UP_HOURS * 3600:
                missed = {"at": rec["next_run"], "reason": "due", "status": "missed", "session": None, "files": [], "summary": "",
                          "error": "the Studio was not running at the time", "delivered": None}
                rec["last_run"] = missed
                rec["runs"] = ([missed] + (rec.get("runs") or []))[:30]
                rec["next_run"] = next_run(rec["at"], rec["days"], dt.datetime.fromtimestamp(now))
                changed = True
                continue
            out.append((dict(rec), "late" if late > 300 else "due"))
        if changed:
            _save(data)
    return out


def _loop() -> None:
    while not _stop.wait(TICK_S):
        try:
            for rec, reason in due():
                threading.Thread(target=run, args=(rec["id"], reason), daemon=True, name=f"schedule-{rec['id']}").start()
                time.sleep(1)
        except Exception as e:
            print(f"[schedules] tick failed: {type(e).__name__}: {e}", flush=True)


def start() -> None:
    """Start the clock (once). Called when the Studio starts."""
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="schedule-clock")
    _thread.start()


def stop() -> None:
    _stop.set()


# ====================================================================== commands
@command("schedule propose", "Propose a report that runs by itself: a request, a time, and optionally who gets it by "
                             "e-mail. Nothing runs until the user approves it in the Studio.",
         [Arg("request", "the request to run each time, as a complete instruction (what to produce, in which form)"),
          Arg("--name", "a short name for the schedule"),
          Arg("--at", "time of day, 24-hour HH:MM"),
          Arg("--days", "daily | weekdays | weekends | mon,wed,fri | monthly:1 | YYYY-MM-DD for one run (default daily)", required=False, default="daily"),
          Arg("--to", "e-mail recipients, separated by commas (only addresses the user allowed on the channel)", required=False),
          Arg("--channel", "the e-mail channel to send through (da schedule list shows them)", required=False)],
         group="Schedule", stdin="request",
         examples=['da schedule propose "Fee income by region for yesterday against target, as a one-page PDF and a short summary." --name "Daily fee report" --at 09:00 --days weekdays --to cfo@example.com'])
def cmd_schedule_propose(request: str, name: str, at: str, days: str = "daily", to: str | None = None, channel: str | None = None) -> dict:
    try:
        rec = create(name, request, at, days, channel=channel, to=to, by="analyst")
    except ScheduleError as e:
        return fail(str(e), e.hint)
    return ok(f"proposed: “{rec['name']}” {describe_when(rec)}" + (f", e-mailed to {', '.join(rec['to'])}" if rec["to"] else ""),
              notes=["it is waiting for the user's approval in the Studio; tell them it is there",
                     "the Studio must be running at that time for it to run"],
              hint="do not promise that it will run: say that you proposed it and that it needs their approval")


@command("schedule list", "The schedules that exist, when each runs next and how the last run went, and the e-mail channels "
                          "with their allowed recipients.", group="Schedule")
def cmd_schedule_list() -> dict:
    rows = []
    for s in all_():
        last = s.get("last_run") or {}
        nxt = time.strftime("%a %d %b %H:%M", time.localtime(s["next_run"])) if s.get("next_run") else ""
        state = "waiting for approval" if s["state"] == "pending" else ("active" if s.get("enabled") else "paused")
        rows.append([s["name"], describe_when(s), state, nxt, last.get("status") or "", ", ".join(s.get("to") or [])])
    chans = channels()
    notes = ["e-mail channels: " + "; ".join(f"{c['name']} → {', '.join(c['recipients']) or 'no recipients allowed yet'}" for c in chans)] if chans \
        else ["no e-mail channel is set up: results are saved to outputs/scheduled/ only (the user adds a channel under Connections → E-mail)"]
    if not rows:
        return ok("no schedules yet", notes=notes, hint='da schedule propose "<request>" --name "<name>" --at 09:00')
    return ok(f"{len(rows)} schedule(s)", table=rows_table(["name", "when", "state", "next run", "last run", "sent to"], rows), notes=notes,
              hint="changing, pausing or deleting a schedule is done by the user in the Studio")
