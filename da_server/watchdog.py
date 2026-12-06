"""Brakes for a turn: time limits, loop and stall detection, and a watcher for the processes a turn starts.

Why this exists: in the first real use a turn ran for 22 minutes on one obstacle, reopening Power BI seven times,
and nothing distinguished it from a turn that was working (ledger/PERFORMANCE.md). A turn now has four brakes:

  nudge     The analyst is told, with the result of its next `da` command, that it is repeating itself, failing
            repeatedly, running long, or working around a refusal, and what to do instead. Cheap, and usually
            enough: the model reads tool output carefully.
  tool      One tool call (a shell command, a script) that runs longer than the limit is ended. The harness gets
            an error for that call and the analyst can carry on.
  wrap-up   When a hard limit is reached the analyst gets one last message ("answer now, no more tools") and a
            short grace period.
  stop      After the grace period, or when nothing at all has happened for too long, the turn is stopped and the
            reason is shown to the user.

The Watch only decides; the runtime acts (it owns the processes).
"""
from __future__ import annotations

import collections
import hashlib
import re
import threading
import time

from . import config

GRACE_S = 150                      # after a hard limit: this long to wrap up before the turn is stopped
BUILTIN_MAX_S = 90        # a tool call that runs inside the harness (no process of its own) and has not come back
POLL_S = 4.0                       # how often the sandbox's process list is read
REFUSAL = re.compile(r"not available to the analyst|may not use|is not permitted|not available through|"
                     r"needs the user's approval|was not approved|read-only for the agent|are not available to the analyst",
                     re.I)
# "Error: (none)" is Qwen Code's line for a command that succeeded (its results also say "Exit Code: 0"), T-067.
FAILED = re.compile(r"(?:^|\n)error:(?!\s*\(none\))|Command exited with code [1-9]|\nExit Code: [1-9]|"
                    r"Traceback \(most recent call last\)", re.I)


def family(command: str) -> str:
    """`da pbi open "x"` -> 'da pbi open'; `python3 notes/a.py` -> 'python3'; used to count failures of one kind."""
    c = re.sub(r"^(cd \S+ *(&&|;) *)+", "", " ".join(command.split()))
    words = c.split(" ")
    if words[:1] == ["da"]:
        n = 3 if len(words) > 2 and words[1] in ("pbi", "conn", "model", "deck", "plan", "memory", "web", "decide", "schedule", "skill") else 2
        return " ".join(words[:n])
    return words[0] if words else ""


def normalise(name: str, command: str) -> str:
    return (name or "tool") + ":" + " ".join(command.split())[:500]


class Watch:
    def __init__(self, settings: dict, harness_pid_file=None):
        s = settings
        self.turn_max_s = int(s.get("turn_max_minutes") or 0) * 60
        self.checkin_s = int(s.get("turn_checkin_minutes") or 0) * 60
        self.tool_max_s = int(s.get("tool_max_seconds") or 0)
        self.stall_s = int(s.get("stall_seconds") or 0)
        self.max_calls = int(s.get("max_tool_calls") or 0)
        self.nudge_calls = int(s.get("nudge_tool_calls") or 0)
        self.repeat_limit = max(2, int(s.get("loop_repeat_limit") or 4))
        self.grace_s = int(s.get("wrap_up_grace_seconds") or GRACE_S)
        self.max_cost = float(s.get("turn_max_cost_usd") or 0)          # dollars one request may cost (cloud models)
        self.max_tokens = int(s.get("turn_max_tokens") or 0)            # output tokens of one request
        self.cost = 0.0
        self.tokens = 0
        self.size: str | None = None
        self.harness_pid_file = harness_pid_file
        self.t0 = self.last_activity = time.time()
        self._open: dict[str, float] = {}               # tool calls that have not come back yet: when each was made
        self._last_proc = 0.0                           # when a tool process was last seen running in the sandbox
        self.calls = 0
        self.repeats: collections.Counter = collections.Counter()      # the same command, whatever came back
        self.same: collections.Counter = collections.Counter()         # the same command with the same result
        self._names: dict[str, str] = {}
        self.failures: collections.Counter = collections.Counter()
        self.streak = 0                                 # failed tool calls in a row
        self.refusals = 0
        self.pending: list[str] = []                    # messages for the analyst, delivered with its next da result
        self.notices: list[tuple[str, str]] = []        # (level, text) for the user, drained by the runtime
        self.said: set[str] = set()
        self.wrap_up_at: float | None = None            # when set: the turn is stopped at this time
        self.stop_reason: str | None = None
        self.procs: list[dict] = []                     # tool process groups, for the Studio
        self.kill: list[dict] = []                      # groups the runtime should end
        self._killed: set[int] = set()
        self._last_poll = 0.0
        self._by_call: dict[str, str] = {}
        self._lock = threading.RLock()

    def resize(self, size: str, confidence: float) -> None:
        """Fit the soft limits to the kind of request (decisions.size_request): a quick question that is still
        going after a dozen tool calls has gone wrong much earlier than an analysis would have; a build is given
        more room. Hard limits (the turn's maximum, the tool-call ceiling) are only ever raised, never lowered."""
        if confidence < 0.6:
            return
        self.size = size
        if size == "quick":
            self.nudge_calls = min(self.nudge_calls or 12, 12)
            self.checkin_s = min(self.checkin_s or 180, 180)
        elif size == "build":
            self.nudge_calls = int(self.nudge_calls * 2)
            self.checkin_s = int(self.checkin_s * 2)
            self.turn_max_s = int(self.turn_max_s * 1.5)

    # ------------------------------------------------------------------ what the turn reports
    def activity(self) -> None:
        self.last_activity = time.time()

    def spend(self, cost_usd: float | None, output_tokens: int | None) -> None:
        """A response came back: what it cost and how much it wrote. At a limit the analyst is told to wrap up; well
        past it (the answer it writes on the way out also costs) the turn is stopped."""
        self.cost += float(cost_usd or 0)
        self.tokens += int(output_tokens or 0)
        if self.max_cost and self.cost >= self.max_cost:
            self._wrap_up(f"the cost limit of {config.usd(self.max_cost)} for one request was reached ({config.usd(self.cost)} spent)")
        if self.max_tokens and self.tokens >= self.max_tokens:
            self._wrap_up(f"the limit of {self.max_tokens:,} output tokens for one request was reached")

    def _nudge(self, key: str, to_analyst: str, to_user: str | None = None, level: str = "warn") -> None:
        with self._lock:
            if key in self.said:
                return
            self.said.add(key)
            self.pending.append(to_analyst)
            if to_user:
                self.notices.append((level, to_user))

    def _wrap_up(self, reason: str) -> None:
        with self._lock:
            if self.wrap_up_at is not None:
                return
            self.wrap_up_at = time.time() + self.grace_s
            self.stop_reason = reason
            self.pending.append(f"STOP NOW: {reason}. Make no more tool calls. In your next message tell the user what you "
                                "found so far, what is not done, and what you need from them.")
            self.notices.append(("warn", f"{reason[0].upper() + reason[1:]}: the analyst has been told to wrap up, and the "
                                         f"turn will be stopped in {self.grace_s} seconds if it does not."))

    def on_tool_call(self, call_id: str, name: str, command: str) -> None:
        self.activity()
        with self._lock:
            self.calls += 1
            self._by_call[call_id] = command
            self._names[call_id] = name
            self._open[call_id] = time.time()
        if self.nudge_calls and self.calls == self.nudge_calls:
            lead = "this looked like a quick question, and it" if self.size == "quick" else "this request"
            self._nudge("calls", f"{lead} has taken {self.calls} tool calls so far. Wrap up: give the user what you "
                                 "have and say plainly what is left, rather than continuing to dig.",
                        f"{self.calls} tool calls in this turn; the analyst was told to wrap up.", "info")
        if self.max_calls and self.calls >= self.max_calls:
            self._wrap_up(f"the limit of {self.max_calls} tool calls for one request was reached")

    def on_tool_result(self, call_id: str, text: str, is_error: bool) -> None:
        self.activity()
        self._open.pop(call_id, None)
        command = self._by_call.get(call_id, "")
        failed = bool(is_error) or bool(FAILED.search(text or ""))
        fam = family(command)
        # A loop is the same command with the same outcome: that is no progress. The same command with a different
        # outcome each time may be polling (`da pbi status` between steps), so it only earns a remark much later.
        key = normalise(self._names.get(call_id, "tool"), command)
        outcome = key + "#" + hashlib.sha1(re.sub(r"\d+ ms|\d+(\.\d+)? s\b", "", text or "")[:4000].encode()).hexdigest()[:12]
        with self._lock:
            self.repeats[key] += 1
            self.same[outcome] += 1
            n_same, n_any = self.same[outcome], self.repeats[key]
        short = " ".join(command.split())[:110]
        if n_same == self.repeat_limit:
            self._nudge("repeat:" + key,
                        f"you have now run this same command {n_same} times with the same result: `{short}`. Running it "
                        "again will not change anything. Stop and think about what is actually blocking you; if you "
                        "cannot get past it, tell the user what blocks you and what you need.",
                        f"The analyst ran the same command {n_same} times with the same result; it was told to change course.")
        elif n_same >= 2 * self.repeat_limit:
            self._wrap_up(f"the same command was run {n_same} times with the same result")
        elif n_any == 3 * self.repeat_limit:
            self._nudge("often:" + key, f"you have run `{short}` {n_any} times in this request. If you are waiting for "
                                        "something to change, say so to the user instead of polling.")
        with self._lock:
            self.streak = self.streak + 1 if failed else 0
            if failed:
                self.failures[fam] += 1
            refused = bool(REFUSAL.search(text or ""))
            if refused:
                self.refusals += 1
            streak, fam_fail, refusals = self.streak, self.failures[fam], self.refusals
        if refused and refusals >= 2:
            self._nudge("refusal",
                        "the gateway has refused twice for a policy reason. A refusal is a decision, not an obstacle: do "
                        "not look for another way to do the same thing, and do not edit the user's files to get past it. "
                        "Tell the user what was refused, why, and what they can do (for example approve it in the Studio).",
                        "The analyst was refused twice by a guard and was told not to work around it.")
        if streak == 3:
            self._nudge(f"streak:{self.calls // 10}",
                        "three commands in a row have failed. Read the three errors together before trying again; if it is "
                        "the same obstacle each time, stop and tell the user.")
        if fam and fam_fail == 5:
            self._nudge("family:" + fam,
                        f"`{fam}` has now failed {fam_fail} times in this request. Stop repeating variations of it: say "
                        "what you were trying to achieve, what blocks it, and ask the user how to proceed.",
                        f"`{fam}` failed {fam_fail} times; the analyst was told to stop and report.")
        if fam and fam_fail >= 9:
            self._wrap_up(f"`{fam}` failed {fam_fail} times")

    def take_nudges(self) -> list[str]:
        with self._lock:
            out, self.pending = self.pending, []
            return out

    def take_notices(self) -> list[tuple[str, str]]:
        with self._lock:
            out, self.notices = self.notices, []
            return out

    # ------------------------------------------------------------------ the clock and the process list
    def tick(self, list_processes=None) -> str | None:
        """Called about once a second by the runtime. Returns a reason when the turn must be stopped now."""
        now = time.time()
        elapsed = now - self.t0
        if self.checkin_s and elapsed >= self.checkin_s:
            self._nudge("checkin", f"this request has been running for {int(elapsed // 60)} minutes. If you are not about "
                                   "to finish, stop and tell the user where things stand: what is done, what is not, and "
                                   "what you would do next.",
                        f"This turn has been running for {int(elapsed // 60)} minutes; the analyst was asked to report.", "info")
        if self.turn_max_s and elapsed >= self.turn_max_s:
            self._wrap_up(f"the time limit of {self.turn_max_s // 60} minutes for one request was reached")
        if list_processes is not None and now - self._last_poll >= POLL_S:
            self._last_poll = now
            self._poll(list_processes())
        if self.wrap_up_at is not None and now >= self.wrap_up_at:
            return self.stop_reason
        if self.max_cost and self.cost >= self.max_cost * 1.5:
            return f"the cost limit of {config.usd(self.max_cost)} for one request was passed by half again ({config.usd(self.cost)} spent)"
        # A tool call with no process in the sandbox runs inside the harness itself (its built-in read, write, edit).
        # Those take milliseconds. One that has not come back is stuck where there is no process to end: the only
        # remedy is to stop the turn, and to say what hung. (Found in UC-16: the harness's `read` on a named pipe
        # hung the turn for five silent minutes until the stall rule below fired.)
        if self._open and not self.procs:
            call_id, since = min(self._open.items(), key=lambda kv: kv[1])
            # any sign of life counts: a process seen, or the harness talking to the model (it compacts between steps)
            if now - max(since, self._last_proc, self.last_activity) >= BUILTIN_MAX_S:
                what = f"{self._names.get(call_id, 'tool')} {self._by_call.get(call_id, '')}".strip()[:120]
                return f"a tool call did not return for {BUILTIN_MAX_S} seconds and has no process that could be ended: {what}"
        if self.stall_s and now - self.last_activity >= self.stall_s and not self.procs:
            return f"nothing happened for {self.stall_s} seconds (the model or the agent stopped responding)"
        return None

    def _harness_pgid(self, procs: list[dict]) -> int | None:
        try:
            pid = int(self.harness_pid_file.read_text().strip()) if self.harness_pid_file else None
        except (OSError, ValueError):
            pid = None
        for p in procs:
            if p["pid"] == pid:
                return p["pgid"]
        return None

    def _poll(self, procs: list[dict]) -> None:
        """Group what runs in the sandbox by process group; every group that is not the harness's own is a tool
        call (harnesses start tools in groups of their own, which is also what lets one be ended on its own)."""
        own = self._harness_pgid(procs)
        groups: dict[int, list[dict]] = collections.defaultdict(list)
        for p in procs:
            groups[p["pgid"]].append(p)
        tools = []
        for pgid, members in groups.items():
            leader = next((m for m in members if m["pid"] == pgid), min(members, key=lambda m: m["pid"]))
            if pgid == own or own is None or leader["ppid"] == 0:      # the harness itself, or something we started
                continue
            tools.append({"pgid": pgid, "command": leader["command"][:300], "seconds": max(m["seconds"] for m in members),
                          "cpu": round(sum(m["cpu"] for m in members), 1), "mem_mb": sum(m["mem_mb"] for m in members),
                          "processes": len(members)})
        tools.sort(key=lambda t: -t["seconds"])
        with self._lock:
            self.procs = tools
            if tools:
                self.last_activity = max(self.last_activity, time.time() - 1)     # a running tool is not a stall
                self._last_proc = time.time()
            for t in tools:
                if self.tool_max_s and t["seconds"] > self.tool_max_s and t["pgid"] not in self._killed:
                    self._killed.add(t["pgid"])
                    self.kill.append(t)
                    self.notices.append(("warn", f"A command ran for more than {self.tool_max_s} seconds and was ended: "
                                                 f"{t['command'][:140]}"))
                    self.pending.append(f"a command you started ran for more than {self.tool_max_s} seconds and was ended by "
                                        f"the watchdog: `{t['command'][:120]}`. Do not simply run it again: make it smaller "
                                        "(a sample, a filter, fewer iterations) or tell the user it needs more time.")

    def take_kills(self) -> list[dict]:
        with self._lock:
            out, self.kill = self.kill, []
            return out

    def snapshot(self) -> dict:
        with self._lock:
            return {"elapsed_s": int(time.time() - self.t0), "tool_calls": self.calls, "processes": list(self.procs),
                    "wrapping_up": self.wrap_up_at is not None, "reason": self.stop_reason,
                    "limits": {"turn_max_s": self.turn_max_s, "tool_max_s": self.tool_max_s, "max_tool_calls": self.max_calls,
                               "max_cost_usd": self.max_cost, "max_tokens": self.max_tokens},
                    "cost_usd": round(self.cost, 4), "output_tokens": self.tokens}
