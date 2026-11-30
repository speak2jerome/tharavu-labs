// Scheduled requests: "send the fee report at 9 every weekday". Each run is a chat of its own; its files land in
// outputs/scheduled/<name>/<date>/ and can be e-mailed through a delivery channel the user has set up.
import { ArrowLeft, CalendarClock, ChevronRight, FolderOpen, Mail, MessageSquare, Pause, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Channel, type MemoryMode, type Schedule, type ScheduleBody, type ScheduleRun } from "../api";
import { Badge, Button, cn, Dot, Empty, ErrorNote, fmtAge, fmtDuration, fieldCls, fmtWhen, IconButton, inputCls, Spinner } from "../ui";
import { errText, PanelHeader, PanelNote, useLoad } from "./panel";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
type Repeat = "daily" | "weekdays" | "custom" | "monthly" | "once";

function repeatOf(days: string[]): { repeat: Repeat; picked: string[]; day: string; date: string } {
  const first = days[0] ?? "";
  if (/^\d{4}-\d{2}-\d{2}$/.test(first)) return { repeat: "once", picked: [], day: "1", date: first };
  if (first.startsWith("monthly:")) return { repeat: "monthly", picked: [], day: first.slice(8), date: "" };
  if (days.length === 7) return { repeat: "daily", picked: [], day: "1", date: "" };
  if (days.join() === DAYS.slice(0, 5).join()) return { repeat: "weekdays", picked: [], day: "1", date: "" };
  return { repeat: "custom", picked: days, day: "1", date: "" };
}

function ScheduleForm({ editing, channels, onDone }: { editing: Schedule | null; channels: Channel[]; onDone: (saved: boolean) => void }) {
  const init = repeatOf(editing?.days ?? [...DAYS.slice(0, 5)]);
  const [name, setName] = useState(editing?.name ?? "");
  const [prompt, setPrompt] = useState(editing?.prompt ?? "");
  const [at, setAt] = useState(editing?.at ?? "09:00");
  const [repeat, setRepeat] = useState<Repeat>(init.repeat);
  const [picked, setPicked] = useState<string[]>(init.picked.length ? init.picked : ["mon"]);
  const [day, setDay] = useState(init.day);
  const [date, setDate] = useState(init.date);
  const [channel, setChannel] = useState(editing?.channel ?? "");
  const [to, setTo] = useState<string[]>(editing?.to ?? []);
  const [memory, setMemory] = useState<MemoryMode>(editing?.memory ?? "facts");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const allowed = channels.find((c) => c.name === channel)?.recipients ?? [];
  useEffect(() => { setTo((cur) => cur.filter((a) => allowed.includes(a))); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [channel]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const days = repeat === "daily" ? "daily" : repeat === "weekdays" ? "weekdays" : repeat === "monthly" ? `monthly:${day}` : repeat === "once" ? date : picked;
    const body: Partial<ScheduleBody> = { name: name.trim(), prompt: prompt.trim(), at, days, channel: channel || null, to: channel ? to : null, memory };
    setBusy(true); setError(null);
    try { await api.saveSchedule(body, editing?.id); onDone(true); } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  };
  const label = "mb-1 block text-[12px] font-medium text-muted";
  return (
    <form onSubmit={(e) => void submit(e)} className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title={editing ? `Edit “${editing.name}”` : "New schedule"}>
        <IconButton label="Back" type="button" onClick={() => onDone(false)}><ArrowLeft className="size-4" /></IconButton>
      </PanelHeader>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
        <div><label htmlFor="sc-name" className={label}>Name</label>
          <input id="sc-name" required minLength={3} value={name} onChange={(e) => setName(e.target.value)} placeholder="Daily fee report" className={inputCls} /></div>
        <div><label htmlFor="sc-prompt" className={label}>What to do each time</label>
          <textarea id="sc-prompt" required minLength={10} rows={5} value={prompt} onChange={(e) => setPrompt(e.target.value)}
            placeholder="Fee income by region for yesterday against the same weekday last week, with a chart and three lines on what changed."
            className={cn(inputCls, "h-auto py-1.5 leading-snug")} />
          <p className="mt-1 text-[11.5px] leading-snug text-faint">Write it as you would in a chat. Nobody is there to answer questions when it runs, so say exactly what you want back.</p></div>
        <div className="grid grid-cols-[110px_1fr] gap-2">
          <div><label htmlFor="sc-at" className={label}>Time</label><input id="sc-at" type="time" required value={at} onChange={(e) => setAt(e.target.value)} className={inputCls} /></div>
          <div><label htmlFor="sc-repeat" className={label}>Repeats</label>
            <select id="sc-repeat" value={repeat} onChange={(e) => setRepeat(e.target.value as Repeat)} className={inputCls}>
              <option value="daily">Every day</option><option value="weekdays">Monday to Friday</option><option value="custom">On chosen days</option>
              <option value="monthly">Once a month</option><option value="once">Once, on a date</option>
            </select></div>
        </div>
        {repeat === "custom" && (
          <div className="flex gap-1" role="group" aria-label="Days">
            {DAYS.map((d) => (
              <button key={d} type="button" aria-pressed={picked.includes(d)} onClick={() => setPicked((p) => (p.includes(d) ? p.filter((x) => x !== d) : [...p, d]))}
                className={cn("h-7 flex-1 rounded border text-[12px] font-medium capitalize", picked.includes(d) ? "border-accent bg-accent-soft text-accent" : "border-line text-muted hover:bg-sunken")}>{d}</button>
            ))}
          </div>
        )}
        {repeat === "monthly" && (
          <div><label htmlFor="sc-day" className={label}>Day of the month</label>
            <input id="sc-day" type="number" min={1} max={31} value={day} onChange={(e) => setDay(e.target.value)} className={cn(fieldCls, "w-24")} />
            <p className="mt-1 text-[11.5px] text-faint">In a shorter month it runs on the last day.</p></div>
        )}
        {repeat === "once" && <div><label htmlFor="sc-date" className={label}>Date</label><input id="sc-date" type="date" required value={date} onChange={(e) => setDate(e.target.value)} className={cn(fieldCls, "w-44")} /></div>}
        <div>
          <label htmlFor="sc-ch" className={label}>Send the result by e-mail</label>
          <select id="sc-ch" value={channel} onChange={(e) => setChannel(e.target.value)} className={inputCls}>
            <option value="">No: keep the files in the workspace</option>
            {channels.map((c) => <option key={c.name} value={c.name}>through “{c.name}”</option>)}
          </select>
          {channels.length === 0 && <p className="mt-1 text-[11.5px] leading-snug text-faint">To e-mail results, add a connection of type “E-mail (SMTP)” under Sources, with the addresses it may send to.</p>}
          {channel && (
            <div className="mt-1.5 space-y-1">
              {allowed.length === 0 && <p className="text-[11.5px] text-warn">This channel lists no recipients. Edit the connection to add them.</p>}
              {allowed.map((a) => (
                <label key={a} className="flex items-center gap-2 text-[12.5px] text-fg">
                  <input type="checkbox" checked={to.includes(a)} onChange={(e) => setTo((t) => (e.target.checked ? [...t, a] : t.filter((x) => x !== a)))} className="size-3.5 accent-[var(--accent)]" />
                  <span className="font-mono text-[12px]">{a}</span>
                </label>
              ))}
            </div>
          )}
        </div>
        <div><label htmlFor="sc-mem" className={label}>Each run starts with</label>
          <select id="sc-mem" value={memory} onChange={(e) => setMemory(e.target.value as MemoryMode)} className={inputCls}>
            <option value="facts">Your saved facts and preferences</option><option value="recent">Facts and recent chats</option><option value="none">Nothing</option>
          </select></div>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
      <div className="flex shrink-0 justify-end gap-2 border-t border-line p-3">
        <Button type="button" onClick={() => onDone(false)}>Cancel</Button>
        <Button type="submit" variant="primary" busy={busy} disabled={(repeat === "custom" && picked.length === 0) || (!!channel && to.length === 0)}>{editing ? "Save changes" : "Create schedule"}</Button>
      </div>
    </form>
  );
}

function RunRow({ r, onOpenSession, onOpenFolder }: { r: ScheduleRun; onOpenSession: (sid: string) => void; onOpenFolder: (p: string) => void }) {
  const tone = r.status === "done" ? "ok" : r.status === "missed" ? "warn" : "err";
  const sent = r.delivered && typeof r.delivered === "object" ? (r.delivered as { ok?: boolean; error?: string; to?: string[] }) : null;
  return (
    <li className="flex items-start gap-2 py-1 text-[12px]">
      <span className="mt-[5px]"><Dot tone={tone} /></span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 text-fg">
          <span>{fmtWhen(r.at)}</span>
          <span className="text-faint">{r.status === "done" ? "finished" : r.status}{r.seconds ? ` in ${fmtDuration(r.seconds)}` : ""}{r.reason === "run now" ? " · run by hand" : r.reason === "late" ? " · ran late" : ""}</span>
          {sent && <span className={cn("flex items-center gap-1", sent.ok ? "text-ok" : "text-err")}><Mail className="size-3" />{sent.ok ? "sent" : "not sent"}</span>}
        </div>
        {(r.error || (sent && !sent.ok && sent.error)) && <div className="break-words text-err">{r.error ?? sent?.error}</div>}
        {r.status === "done" && r.summary && <div className="line-clamp-2 text-muted">{r.summary}</div>}
      </div>
      {r.session && <IconButton label="Open the chat of this run" className="size-6" onClick={() => onOpenSession(r.session!)}><MessageSquare className="size-3" /></IconButton>}
      {r.folder && r.files.length > 0 && <IconButton label={`Open ${r.folder}`} className="size-6" onClick={() => onOpenFolder(r.files[0]!)}><FolderOpen className="size-3" /></IconButton>}
    </li>
  );
}

function ScheduleRow({ s, onEdit, onChanged, onOpenSession, onOpenFolder }: {
  s: Schedule; onEdit: () => void; onChanged: () => void; onOpenSession: (sid: string) => void; onOpenFolder: (p: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>, done?: string) => { setBusy(true); setMsg(null); try { await fn(); if (done) setMsg(done); onChanged(); } catch (e) { setMsg(errText(e)); } finally { setBusy(false); } };
  const pending = s.state === "pending";
  const last = s.last_run;
  return (
    <li className="border-b border-line/70">
      <div className="flex items-center gap-2 px-3 py-2">
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`Details of ${s.name}`} className="shrink-0 rounded p-0.5 text-faint hover:bg-sunken">
          <ChevronRight className={cn("size-3.5 transition-transform", open && "rotate-90")} /></button>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-[13px] font-semibold text-fg">{s.name}</span>
            {pending ? <Badge tone="warn">needs your approval</Badge> : !s.enabled ? <Badge>paused</Badge> : null}
            {last && last.status !== "done" && <Badge tone={last.status === "missed" ? "warn" : "err"}>last run {last.status}</Badge>}
          </div>
          <div className="truncate text-[11.5px] text-muted">
            {s.when}{s.to?.length ? ` · e-mail to ${s.to.join(", ")}` : ""}
            {s.enabled && !pending && s.next_run ? <span className="text-faint"> · next {fmtWhen(s.next_run)}</span> : null}
          </div>
        </div>
        {!pending && <IconButton label="Run it now" disabled={busy} onClick={() => void act(() => api.runSchedule(s.id), "Started. It appears as a new chat.")}><Play className="size-3.5" /></IconButton>}
        {!pending && <IconButton label={s.enabled ? "Pause" : "Resume"} disabled={busy} onClick={() => void act(() => api.saveSchedule({ enabled: !s.enabled }, s.id))}>{s.enabled ? <Pause className="size-3.5" /> : <Play className="size-3.5 text-ok" />}</IconButton>}
        <IconButton label={`Edit ${s.name}`} onClick={onEdit}><Pencil className="size-3.5" /></IconButton>
        <IconButton label={`Delete ${s.name}`} onClick={() => { if (confirm(`Delete the schedule “${s.name}”? Files from its earlier runs are kept.`)) void act(() => api.deleteSchedule(s.id)); }}><Trash2 className="size-3.5" /></IconButton>
      </div>
      {msg && <div className="px-3 pb-2 pl-10 text-[12px] text-muted">{msg}</div>}
      {open && (
        <div className="space-y-2 bg-sunken/60 px-3 pb-2.5 pl-10 pt-1">
          {pending && <p className="text-[12px] leading-snug text-warn">The analyst proposed this schedule in a chat. It does nothing until you allow it there, or from the approvals button at the top.</p>}
          <p className="whitespace-pre-wrap rounded border border-line bg-surface px-2.5 py-1.5 text-[12.5px] leading-snug text-fg">{s.prompt}</p>
          <div className="text-[11.5px] text-faint">Made by {s.created_by === "user" ? "you" : "the analyst"} {fmtAge(s.created_at)} · each run starts with {s.memory === "none" ? "no memory" : s.memory === "facts" ? "your saved facts" : "facts and recent chats"}</div>
          {s.runs.length > 0 ? <ul className="divide-y divide-line/60">{s.runs.map((r, i) => <RunRow key={i} r={r} onOpenSession={onOpenSession} onOpenFolder={onOpenFolder} />)}</ul>
            : <p className="text-[12px] text-muted">It has not run yet.</p>}
        </div>
      )}
    </li>
  );
}

export function SchedulesPanel({ refreshKey, onOpenSession, onOpenFile }: { refreshKey: number; onOpenSession: (sid: string) => void; onOpenFile: (p: string) => void }) {
  const data = useLoad(() => api.schedules(), [refreshKey]);
  const [form, setForm] = useState<{ editing: Schedule | null } | null>(null);
  useEffect(() => { const id = setInterval(data.reload, 15000); return () => clearInterval(id); }, [data.reload]);
  if (form && data.data) return <ScheduleForm editing={form.editing} channels={data.data.channels} onDone={(saved) => { setForm(null); if (saved) data.reload(); }} />;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="Schedules">
        <Button size="sm" variant="primary" onClick={() => setForm({ editing: null })} disabled={!data.data}><Plus className="size-3.5" />New</Button>
      </PanelHeader>
      <PanelNote icon={<CalendarClock className="size-4 text-accent" />}>
        A schedule sends a request to the analyst at a set time; the answer and its files are kept, and can be e-mailed. Schedules run while Tharavu Labs is running on this computer. A run missed by less than six hours is made up when it starts again.
      </PanelNote>
      <div className="min-h-0 flex-1 overflow-auto">
        {data.error && <div className="p-3"><ErrorNote>{data.error}</ErrorNote></div>}
        {data.loading && !data.data && <div className="flex justify-center py-8"><Spinner /></div>}
        {data.data?.schedules.length === 0 && (
          <Empty icon={<CalendarClock className="size-7" />} title="Nothing scheduled">
            Create one here, or ask in a chat: “send me this report every weekday at 9”. The analyst proposes it and you approve.
          </Empty>
        )}
        <ul>{data.data?.schedules.map((s) => <ScheduleRow key={s.id} s={s} onEdit={() => setForm({ editing: s })} onChanged={data.reload} onOpenSession={onOpenSession} onOpenFolder={onOpenFile} />)}</ul>
      </div>
    </div>
  );
}
