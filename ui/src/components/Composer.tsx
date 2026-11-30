import { ArrowUp, BookMarked, Check, ChevronDown, Globe, ListPlus, Play, Square } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { MemoryMode, Session, SessionPatch, Status } from "../api";
import { Button, cn, Spinner, Toggle } from "../ui";

export const STARTERS: { title: string; prompt: string }[] = [
  { title: "See what is here", prompt: "List my data sources, test each connection, and tell me what each one holds." },
  { title: "Answer a question", prompt: "Which regions missed their fee-income target in 2026 H1? Show a chart." },
  { title: "Check data quality", prompt: "Profile the branch master file and report any data-quality problems." },
  { title: "Find what drives an outcome", prompt: "What drives loan defaults? Use the lending data and show the strongest factors." },
  { title: "Build a Power BI report", prompt: "Build a Power BI dashboard of fee income by region and month, with a region slicer." },
  { title: "Make a deck", prompt: "Create a 6-slide deck summarising the findings, as PowerPoint and PDF." },
];

const MODES: { id: MemoryMode; label: string; help: string }[] = [
  { id: "none", label: "Nothing", help: "A clean slate: no saved facts, no earlier chats. What you ask it to remember is still saved, unless you switch that off below." },
  { id: "facts", label: "Saved facts", help: "Your preferences and the facts you or the analyst saved." },
  { id: "recent", label: "Facts and recent chats", help: "Also short summaries of your latest chats." },
];

function MemoryMenu({ session, sessions, fallback, onPatch }: {
  session: Session | null; sessions: Session[]; fallback: MemoryMode; onPatch: (p: SessionPatch) => void;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const mode = session?.memory ?? fallback;
  const saves = session?.save_memory !== false;
  const from = sessions.find((s) => s.id === session?.continue_from);
  const others = sessions.filter((s) => s.id !== session?.id && s.turns > 0).slice(0, 30);
  // what the chat starts with; whether it is itself remembered is the other choice, shown after it
  const label = from ? "continues a chat" : mode === "none" ? "starts clean" : mode === "facts" ? "saved facts" : "facts + recent chats";
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="dialog" disabled={!session}
        className="flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-[11.5px] text-muted hover:bg-sunken hover:text-fg disabled:opacity-50"
        title="What this chat remembers from earlier ones">
        <BookMarked className="size-3" />Memory: {label}{!saves && " · not saved"}<ChevronDown className="size-3" />
      </button>
      {open && session && (
        <div role="dialog" aria-label="Memory for this chat" className="absolute bottom-full left-0 z-30 mb-1.5 w-[340px] max-w-[calc(100vw-1.5rem)] rounded-lg border border-line-strong bg-raised p-3 text-left shadow-xl">
          <div className="text-[12px] font-semibold text-fg">This chat starts with</div>
          <div className="mt-1.5 space-y-1">
            {MODES.map((m) => (
              <button key={m.id} type="button" onClick={() => onPatch({ memory: m.id })}
                className={cn("flex w-full items-start gap-2 rounded-md border px-2 py-1.5 text-left", mode === m.id ? "border-accent bg-accent-soft" : "border-line hover:bg-sunken")}>
                <span className="mt-0.5 flex size-3.5 shrink-0 items-center justify-center">{mode === m.id && <Check className="size-3.5 text-accent" />}</span>
                <span><span className="block text-[12.5px] font-medium text-fg">{m.label}</span><span className="block text-[11.5px] leading-snug text-muted">{m.help}</span></span>
              </button>
            ))}
          </div>
          <label className="mt-2.5 flex items-center gap-2 text-[12.5px] text-fg">
            <Toggle checked={saves} onChange={(v) => onPatch({ save_memory: v })} label="Remember this chat in later chats" />
            Remember this chat in later chats
          </label>
          <label htmlFor="mem-from" className="mt-2.5 block text-[12px] font-medium text-muted">Continue from an earlier chat</label>
          <select id="mem-from" value={session.continue_from ?? ""} onChange={(e) => onPatch({ continue_from: e.target.value })}
            className="mt-1 h-8 w-full rounded-md border border-line-strong bg-surface px-2 text-[12.5px] text-fg outline-none focus:border-accent">
            <option value="">No: start fresh</option>
            {others.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
          <p className="mt-2 text-[11.5px] leading-snug text-faint">Changes apply from the next message. Everything remembered is listed under Memory, where you can edit or delete it.</p>
        </div>
      )}
    </div>
  );
}

export function Composer({ status, running, onSend, onStop, onStart, draft, setDraft, dock, session, sessions, memoryDefault, web, onPatch, compact }: {
  status: Status | null; running: boolean; onSend: (text: string) => void; onStop: () => void; onStart: () => void;
  draft: string; setDraft: (s: string) => void; dock?: ReactNode;
  session: Session | null; sessions: Session[]; memoryDefault: MemoryMode; web: string; onPatch: (p: SessionPatch) => void;
  compact?: boolean;      // a phone: shorter words, larger type in the box
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [starting, setStarting] = useState(false);
  const runtime = status?.runtime ?? "stopped";
  const ready = runtime === "running";
  const busyElsewhere = !!status?.busy_session && !running;

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
    el.style.overflowY = el.scrollHeight > 220 ? "auto" : "hidden";      // no scrollbar until there is something to scroll
  }, [draft, compact]);
  useEffect(() => { if (runtime !== "stopped" && runtime !== "error") setStarting(false); }, [runtime]);

  const send = () => {
    const text = draft.trim();
    if (!text || !ready) return;                      // while a turn is running (here or elsewhere) the message is queued
    onSend(text);
    setDraft("");
  };

  return (
    <div className="shrink-0 bg-bg">
      <div className="mx-auto w-full max-w-[820px] px-3 pb-2 pt-1 sm:px-5 sm:pb-3">
        {dock}
        {!ready && (
          <div className={cn("mb-2 flex items-center gap-2 rounded-lg border px-3 py-2 text-[12.5px]",
            runtime === "error" ? "border-err/30 bg-err-soft text-err" : "border-line bg-sunken text-muted")}>
            {runtime === "starting" || runtime === "stopping" || starting ? <Spinner /> : null}
            <span className="min-w-0 flex-1 break-words">
              {runtime === "starting" ? `Starting the runtime: ${status?.runtime_detail || "preparing"}…`
                : runtime === "stopping" ? "Stopping the runtime…"
                : runtime === "error" ? `The runtime failed to start: ${status?.runtime_detail}`
                : "The model and sandbox are not running."}
            </span>
            {(runtime === "stopped" || runtime === "error") && (
              <Button variant="primary" size="sm" busy={starting} onClick={() => { setStarting(true); onStart(); }}>
                <Play className="size-3.5" />Start
              </Button>
            )}
          </div>
        )}
        <div className="flex items-end gap-2 rounded-xl border border-line-strong bg-surface p-2 shadow-sm focus-within:border-accent">
          <label htmlFor="composer" className="sr-only">Message the analyst</label>
          <textarea
            id="composer" ref={ref} rows={1} value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
            placeholder={compact ? (running ? "Working: a message now waits" : busyElsewhere ? "Another chat is working: yours waits" : "Ask about your data")
              : running ? "Working. A message you send now waits for this turn to end." : busyElsewhere ? "Another chat is working: your message will wait its turn." : "Ask a question about your data"}
            className={cn("max-h-[220px] min-h-[36px] min-w-0 flex-1 resize-none bg-transparent px-2 py-1.5 leading-relaxed text-fg outline-none placeholder:text-faint", compact ? "text-[16px]" : "text-[14.5px]")}
          />
          {running && (
            <button type="button" onClick={onStop} aria-label="Stop" title="Stop the turn"
              className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-fg text-bg hover:opacity-85"><Square className="size-3.5 fill-current" /></button>
          )}
          {(!running || draft.trim()) && (
            <button type="button" onClick={send} disabled={!draft.trim() || !ready}
              aria-label={running || busyElsewhere ? "Add to the queue" : "Send"} title={running || busyElsewhere ? "Send: it waits for the running turn to end (Enter)" : "Send (Enter)"}
              className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg text-accent-fg hover:brightness-110 disabled:opacity-35", running || busyElsewhere ? "bg-muted" : "bg-accent")}>
              {running || busyElsewhere ? <ListPlus className="size-4" /> : <ArrowUp className="size-4" />}</button>
          )}
        </div>
        <div className="mt-1 flex items-center gap-2 text-[11.5px] text-faint">
          <MemoryMenu session={session} sessions={sessions} fallback={memoryDefault} onPatch={onPatch} />
          <span className="flex items-center gap-1 whitespace-nowrap" title={web === "off" ? "Web lookups are switched off in Settings" : "The analyst can search and read public pages through the gateway. Its sandbox itself has no internet access."}>
            <Globe className="size-3" />Web: {web === "off" ? "off" : web === "allowlist" ? (compact ? "listed sites" : "listed sites only") : compact ? "on" : "search and read"}
          </span>
          <span className="ml-auto hidden sm:block">Enter to send · Shift+Enter for a new line</span>
        </div>
      </div>
    </div>
  );
}
