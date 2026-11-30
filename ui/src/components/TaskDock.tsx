// The dock above the message box: what the analyst is doing now, its task list, and the commands it has running.
// It is the answer to "is it stuck?": a clock, a step counter, every process with its age and a way to end it.
import { Check, ChevronDown, Circle, CircleDashed, CircleSlash, ListChecks, Square, TerminalSquare, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Process, type TurnWatch } from "../api";
import type { Plan, PlanStep, RequestSize } from "../events";
import { cn, fmtClock, fmtDuration, Spinner } from "../ui";

function StepMark({ s }: { s: PlanStep["status"] }) {
  if (s === "completed") return <Check className="size-3.5 text-ok" aria-label="Done" />;
  if (s === "in_progress") return <Spinner className="size-3.5 text-accent" />;
  if (s === "dropped") return <CircleSlash className="size-3.5 text-faint" aria-label="Dropped" />;
  return <Circle className="size-3.5 text-faint" aria-label="To do" />;
}

function ProcessRow({ p, limit }: { p: Process; limit: number }) {
  const [busy, setBusy] = useState(false);
  const near = limit > 0 && p.seconds > limit * 0.8;
  const stop = async () => { setBusy(true); try { await api.stopProcess(p.pgid); } catch { /* it may have just ended */ } finally { setBusy(false); } };
  return (
    <li className="flex items-center gap-2 py-1 text-[12px]">
      <TerminalSquare className="size-3.5 shrink-0 text-faint" />
      <span className="min-w-0 flex-1 truncate font-mono text-fg" title={p.command}>{p.command}</span>
      <span className={cn("shrink-0 tabular-nums", near ? "text-warn" : "text-muted")} title={limit ? `Ended automatically after ${fmtDuration(limit)}` : undefined}>{fmtDuration(p.seconds)}</span>
      <span className="hidden w-16 shrink-0 text-right tabular-nums text-faint sm:block">{Math.round(p.cpu)}% CPU</span>
      <span className="hidden w-16 shrink-0 text-right tabular-nums text-faint sm:block">{p.mem_mb >= 1024 ? `${(p.mem_mb / 1024).toFixed(1)} GB` : `${Math.round(p.mem_mb)} MB`}</span>
      <button type="button" onClick={() => void stop()} disabled={busy} title="End this command; the analyst carries on"
        className="flex shrink-0 items-center gap-1 rounded border border-line-strong bg-surface px-1.5 py-0.5 text-[11.5px] font-medium text-fg hover:border-err hover:text-err disabled:opacity-50">
        <Square className="size-2.5 fill-current" />End
      </button>
    </li>
  );
}

const SIZE: Record<RequestSize, string> = { quick: "quick question", analysis: "analysis", build: "build" };

export function TaskDock({ running, startedAt, plan, watch, doing, size, steps }: {
  running: boolean; startedAt: number | null; plan: Plan | null; watch: TurnWatch | null;
  doing: { verb: string; detail?: string } | null; size?: RequestSize; steps: number;
}) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [open, setOpen] = useState(() => localStorage.getItem("localda.dock") !== "closed");
  const [peek, setPeek] = useState(false);
  useEffect(() => { if (!running) return; const id = setInterval(() => setNow(Date.now() / 1000), 1000); return () => clearInterval(id); }, [running]);
  useEffect(() => { localStorage.setItem("localda.dock", open ? "open" : "closed"); }, [open]);
  if (!running && !plan) return null;

  const procs = (running ? watch?.processes ?? [] : []).filter((p) => p.seconds >= 3);
  const done = plan ? plan.steps.filter((s) => s.status === "completed").length : 0;
  const total = plan ? plan.steps.filter((s) => s.status !== "dropped").length : 0;
  const current = plan?.steps.find((s) => s.status === "in_progress");
  const elapsed = running && startedAt ? now - startedAt : 0;
  const limit = watch?.limits.turn_max_s ?? 0;
  const calls = Math.max(steps, watch?.tool_calls ?? 0);
  const hasBody = !!plan || procs.length > 0;
  const finished = !running && total === done;            // a finished list folds to one line; it can still be looked at
  const expanded = finished ? peek : open;

  return (
    <div className="mb-2 overflow-hidden rounded-xl border border-line bg-surface shadow-sm" aria-label="Current task">
      <button type="button" onClick={() => (finished ? setPeek(!peek) : setOpen(!open))} aria-expanded={expanded} disabled={!hasBody}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12.5px] hover:bg-sunken/60 disabled:cursor-default disabled:hover:bg-transparent">
        {running ? <Spinner className="size-3.5 shrink-0 text-accent" /> : <ListChecks className="size-3.5 shrink-0 text-muted" />}
        <span className="min-w-0 flex-1 truncate">
          {running ? (
            <>
              <span className="font-medium text-fg">{current?.text ?? doing?.verb ?? "Working"}</span>
              {doing && (current || doing.detail) && <span className="ml-2 font-mono text-[12px] text-faint">{current ? `${doing.verb.toLowerCase()}${doing.detail ? `: ${doing.detail}` : ""}` : doing.detail}</span>}
            </>
          ) : (
            <><span className={cn("font-medium", finished ? "text-muted" : "text-fg")}>{plan?.goal ?? "Task list"}</span>
              <span className="ml-2 text-faint">{finished ? "all steps done" : `${total - done} step${total - done === 1 ? "" : "s"} left`}</span></>
          )}
        </span>
        {watch?.wrapping_up && <span className="flex shrink-0 items-center gap-1 rounded border border-warn/30 bg-warn-soft px-1.5 py-px text-[11px] font-medium text-warn" title={watch.reason ?? undefined}><TriangleAlert className="size-3" />wrapping up</span>}
        {running && size && <span className="hidden shrink-0 rounded border border-line bg-sunken px-1.5 py-px text-[11px] text-muted sm:block" title="How the request was sized before work began">{SIZE[size]}</span>}
        {plan && <span className="shrink-0 tabular-nums text-muted">{done}/{total}</span>}
        {running && <span className="shrink-0 tabular-nums text-muted" title="Commands run in this turn">{calls} step{calls === 1 ? "" : "s"}</span>}
        {running && <span className={cn("shrink-0 tabular-nums", limit && elapsed > limit * 0.8 ? "text-warn" : "text-muted")} title={limit ? `The turn is stopped after ${fmtDuration(limit)}` : undefined}>{fmtClock(elapsed)}</span>}
        {hasBody && <ChevronDown className={cn("size-3.5 shrink-0 text-faint transition-transform", !expanded && "-rotate-90")} />}
      </button>
      {expanded && hasBody && (
        <div className="max-h-[38vh] overflow-y-auto border-t border-line px-3 py-2">
          {plan && (
            <>
              {running && plan.goal && <div className="mb-1 text-[12px] text-muted">{plan.goal}</div>}
              <ol className="space-y-0.5">
                {plan.steps.map((s, i) => (
                  <li key={i} className="flex items-start gap-2 text-[12.5px] leading-snug">
                    <span className="mt-[2px] shrink-0">{running || s.status !== "in_progress" ? <StepMark s={s.status} /> : <CircleDashed className="size-3.5 text-accent" aria-label="Paused" />}</span>
                    <span className={cn("min-w-0 flex-1", s.status === "completed" && "text-muted", s.status === "dropped" && "text-faint line-through", s.status === "in_progress" && "font-medium text-fg", s.status === "pending" && "text-fg")}>
                      {s.text}{s.note && <span className="ml-2 font-normal text-faint">{s.note}</span>}
                    </span>
                  </li>
                ))}
              </ol>
            </>
          )}
          {procs.length > 0 && (
            <div className={cn(plan && "mt-2 border-t border-line pt-2")}>
              <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Running in the sandbox</div>
              <ul>{procs.map((p) => <ProcessRow key={p.pgid} p={p} limit={watch?.limits.tool_max_s ?? 0} />)}</ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
