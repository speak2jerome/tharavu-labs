import { ArrowUp, BookMarked, BookOpen, Check, ChevronDown, Cloud, Cpu, FileSpreadsheet, FileText, Globe, Image as ImageIcon, ListPlus, Paperclip, Play, Ruler, Square, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Attachment, type HarnessChoice, type KbCollection, type MemoryMode, type ModelChoice, type SemSpace, type Session, type SessionPatch, type Status } from "../api";
import { Button, cn, Spinner, Toggle } from "../ui";
import { Check as Tick } from "./dialog";
import { modelLabel } from "./NewChat";
import { errText } from "./panel";

export const STARTERS: { title: string; prompt: string }[] = [
  { title: "See what is here", prompt: "List my data sources, test each connection, and tell me what each one holds." },
  { title: "Answer a question", prompt: "Which regions missed their fee-income target in 2026 H1? Show a chart." },
  { title: "Check data quality", prompt: "Profile the branch master file and report any data-quality problems." },
  { title: "Find what drives an outcome", prompt: "What drives loan defaults? Use the lending data and show the strongest factors." },
  { title: "Build a Power BI report", prompt: "Build a Power BI dashboard of fee income by region and month, with a region slicer." },
  { title: "Make a deck", prompt: "Create a 6-slide deck summarising the findings, as PowerPoint and PDF." },
  { title: "Write a report", prompt: "Write a short report on fee income in 2026 H1 as a Word document, with the key table and one chart." },
  { title: "Build a workbook", prompt: "Build an Excel workbook of fee income by region and month, with totals that recalculate and a chart." },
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

/** How an attached file reaches the analyst, in a few words. */
export function attachedAs(a: Pick<Attachment, "mode" | "tables" | "parts" | "pages">): string {
  if (a.mode === "table") return a.tables?.length ? `a table: ${a.tables[0]}${a.tables.length > 1 ? ` +${a.tables.length - 1}` : ""}` : "a table";
  if (a.mode === "indexed") return `searchable${a.pages ? `, ${a.pages} pages` : a.parts ? `, ${a.parts} parts` : ""}`;
  if (a.mode === "inline") return "read in full";
  if (a.mode === "image") return "a picture";
  return "a file";
}

export function AttachIcon({ mode, className }: { mode: string; className?: string }) {
  const I = mode === "table" ? FileSpreadsheet : mode === "image" ? ImageIcon : FileText;
  return <I className={cn("size-3.5 shrink-0", className)} />;
}

/** What this chat runs on and may use: its model, the knowledge-base collections, whose definitions. */
function ContextMenu({ session, onPatch, compact }: { session: Session | null; onPatch: (p: SessionPatch) => void; compact?: boolean }) {
  const [open, setOpen] = useState(false);
  const [models, setModels] = useState<ModelChoice[]>([]);
  const [harnesses, setHarnesses] = useState<HarnessChoice[]>([]);
  const [kb, setKb] = useState<KbCollection[]>([]);
  const [counts, setCounts] = useState({ user: 0, model: 0 });
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    api.modelChoices().then(setModels, () => undefined);
    api.harnessChoices().then(setHarnesses, () => undefined);
  }, [session?.id, session?.model, session?.harness]);
  useEffect(() => {
    if (!open) return;
    api.modelChoices().then(setModels, () => undefined);
    api.harnessChoices().then(setHarnesses, () => undefined);
    api.kb().then((k) => setKb(k.collections), () => undefined);
    api.semantic().then((s) => setCounts({ user: s.definitions.filter((d) => d.space === "user" && d.status === "active").length, model: s.definitions.filter((d) => d.space === "model" && d.status === "active").length }), () => undefined);
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const model = models.find((m) => m.id === session?.model) ?? models.find((m) => m.default) ?? null;
  const harness = harnesses.find((h) => h.id === session?.harness) ?? harnesses.find((h) => h.default) ?? null;
  const defaultHarness = harnesses.find((h) => h.default);
  const cloud =!!model && model.kind === "cloud" && !model.local;
  const picked = session?.kb == null ? new Set(kb.filter((c) => c.default_on).map((c) => c.id)) : new Set(session.kb);
  const spaces = new Set<SemSpace>(session?.semantic ? session.semantic.spaces : ["user", "model"]);
  const toggleSpace = (s: SemSpace, on: boolean) => { const next = new Set(spaces); if (on) next.add(s); else next.delete(s); onPatch({ semantic: { spaces: [...next], domains: session?.semantic?.domains ?? null } }); };
  const toggleKb = (id: string, on: boolean) => { const next = new Set(picked); if (on) next.add(id); else next.delete(id); onPatch({ kb: [...next] }); };
  if (!model && !session) return null;
  return (
    <div ref={box} className="relative min-w-0">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="dialog" disabled={!session}
        className="flex max-w-full items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-[11.5px] text-muted hover:bg-sunken hover:text-fg disabled:opacity-50"
        title={`The model and harness this chat runs on, and what it may use${harness ? ` (harness: ${harness.name})` : ""}`}>
        {cloud ? <Cloud className="size-3 shrink-0 text-info" /> : <Cpu className="size-3 shrink-0" />}
        <span className="truncate">{model ? (compact ? model.name.split(" ·")[0] : model.name) : "Model"}</span>
        {harness && !compact && <span className="shrink-0 text-faint">· {harness.name}</span>}<ChevronDown className="size-3 shrink-0" />
      </button>
      {open && session && (
        <div role="dialog" aria-label="Model and sources of knowledge for this chat" className="absolute bottom-full left-0 z-30 mb-1.5 max-h-[70vh] w-[360px] max-w-[calc(100vw-1.5rem)] overflow-auto rounded-lg border border-line-strong bg-raised p-3 text-left shadow-xl">
          <label htmlFor="chat-model" className="block text-[12px] font-semibold text-fg">This chat runs on</label>
          <select id="chat-model" value={session.model ?? ""} onChange={(e) => onPatch({ model: e.target.value || null })}
            className="mt-1 h-8 w-full rounded-md border border-line-strong bg-surface px-2 text-[12.5px] text-fg outline-none focus:border-accent">
            <option value="">The default model{models.find((m) => m.default) ? ` (${models.find((m) => m.default)!.name})` : ""}</option>
            {models.map((m) => <option key={m.id} value={m.id}>{modelLabel(m)}</option>)}
          </select>
          <p className="mt-1 text-[11.5px] leading-snug text-faint">
            {cloud ? "A cloud model: this chat and the data the analyst reads are sent to that provider." : "On this computer: nothing leaves it."} Applies from the next message.
            {(session.cost_usd ?? 0) > 0 && ` This chat has cost $${(session.cost_usd ?? 0).toFixed(session.cost_usd! < 1 ? 4 : 2)} so far.`}
          </p>
          {harnesses.length > 0 && (
            <>
              <label htmlFor="chat-harness" className="mt-2.5 block text-[12px] font-semibold text-fg">Harness</label>
              <select id="chat-harness" value={session.harness ?? ""} onChange={(e) => onPatch({ harness: e.target.value || null })}
                className="mt-1 h-8 w-full rounded-md border border-line-strong bg-surface px-2 text-[12.5px] text-fg outline-none focus:border-accent">
                <option value="">The default harness{defaultHarness ? ` (${defaultHarness.name})` : ""}</option>
                {harnesses.map((h) => <option key={h.id} value={h.id}>{h.name}{h.version ? ` ${h.version}` : ""}</option>)}
              </select>
              <p className="mt-1 text-[11.5px] leading-snug text-faint">
                {harness ? `${harness.hint} ` : ""}The program that runs the analyst's steps. Applies from the next message{session.turns > 0 ? "; a harness new to this chat is handed what was asked and answered so far" : ""}.
              </p>
            </>
          )}
          <div className="mt-2.5 flex items-center gap-1.5 text-[12px] font-semibold text-fg"><BookOpen className="size-3.5 text-accent" />Knowledge base</div>
          {kb.length === 0 ? <p className="text-[11.5px] text-faint">No collections yet: add documents under Knowledge.</p>
            : kb.map((c) => <Tick key={c.id} checked={picked.has(c.id)} onChange={(v) => toggleKb(c.id, v)} hint={`${c.documents} document${c.documents === 1 ? "" : "s"}`}>{c.name}</Tick>)}
          <div className="mt-2 flex items-center gap-1.5 text-[12px] font-semibold text-fg"><Ruler className="size-3.5 text-accent" />Definitions</div>
          <Tick checked={spaces.has("user")} onChange={(v) => toggleSpace("user", v)} hint={`${counts.user} metrics, dimensions and rules`}>Yours</Tick>
          <Tick checked={spaces.has("model")} onChange={(v) => toggleSpace("model", v)} hint={`${counts.model} proposed in earlier chats`}>The analyst's</Tick>
        </div>
      )}
    </div>
  );
}

export function Composer({ status, running, onSend, onStop, onStart, draft, setDraft, dock, session, sessions, memoryDefault, web, onPatch, compact, ensureSession }: {
  status: Status | null; running: boolean; onSend: (text: string, attachments: string[]) => void; onStop: () => void; onStart: () => void;
  draft: string; setDraft: (s: string) => void; dock?: ReactNode;
  session: Session | null; sessions: Session[]; memoryDefault: MemoryMode; web: string; onPatch: (p: SessionPatch) => void;
  compact?: boolean;      // a phone: shorter words, larger type in the box
  ensureSession: () => Promise<string>;      // files are attached to a chat: make one when there is none yet
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [starting, setStarting] = useState(false);
  const [attached, setAttached] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(0);
  const [attachError, setAttachError] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const runtime = status?.runtime ?? "stopped";
  const ready = runtime === "running";
  const busyElsewhere = !!status?.busy_session && !running;
  useEffect(() => { setAttached([]); setAttachError(null); }, [session?.id]);

  const attach = async (files: File[]) => {
    if (!files.length) return;
    setAttachError(null); setUploading((n) => n + files.length);
    try {
      const sid = await ensureSession();
      const r = await api.attach(sid, files);
      setAttached((list) => [...list.filter((a) => !r.attached.some((b) => b.path === a.path)), ...r.attached]);
      if (r.errors.length) setAttachError(r.errors.map((e) => `${e.name}: ${e.error}`).join("; "));
    } catch (e) { setAttachError(errText(e)); } finally { setUploading((n) => Math.max(0, n - files.length)); }
  };
  const detach = (a: Attachment) => { setAttached((list) => list.filter((x) => x.path !== a.path)); void api.removeAttachment(a.path, session?.id).catch(() => undefined); };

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
    if ((!text && attached.length === 0) || !ready || uploading > 0) return;      // while a turn is running (here or elsewhere) the message is queued
    onSend(text, attached.map((a) => a.path));
    setDraft("");
    setAttached([]);
  };
  const canSend = (draft.trim() !== "" || attached.length > 0) && ready && uploading === 0;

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
        <div onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setOver(true); } }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { if (e.dataTransfer.files.length) { e.preventDefault(); setOver(false); void attach([...e.dataTransfer.files]); } }}
          className={cn("rounded-xl border bg-surface p-2 shadow-sm focus-within:border-accent", over ? "border-accent bg-accent-soft" : "border-line-strong")}>
          {(attached.length > 0 || uploading > 0 || attachError) && (
            <div className="mb-1.5 flex flex-wrap items-center gap-1.5 px-1">
              {attached.map((a) => (
                <span key={a.path} className="flex max-w-full items-center gap-1.5 rounded-md border border-line bg-sunken py-0.5 pl-1.5 pr-0.5 text-[12px]" title={`${a.path} · ${a.detail}`}>
                  <AttachIcon mode={a.mode} className="text-accent" />
                  <span className="min-w-0 truncate font-medium text-fg">{a.name}</span>
                  <span className="shrink-0 text-faint">{attachedAs(a)}</span>
                  <button type="button" onClick={() => detach(a)} aria-label={`Remove ${a.name}`} className="flex size-5 shrink-0 items-center justify-center rounded text-muted hover:bg-surface hover:text-fg"><X className="size-3" /></button>
                </span>
              ))}
              {uploading > 0 && <span className="flex items-center gap-1.5 text-[12px] text-muted"><Spinner />Reading {uploading} file{uploading === 1 ? "" : "s"}…</span>}
              {attachError && <span className="text-[12px] text-err">{attachError}</span>}
            </div>
          )}
          <div className="flex items-end gap-2">
          <input ref={picker} type="file" multiple hidden onChange={(e) => { void attach([...(e.target.files ?? [])]); e.target.value = ""; }} />
          <button type="button" onClick={() => picker.current?.click()} aria-label="Attach files" title="Attach files: data, documents, pictures. A long document is made searchable instead of being read in full."
            className="flex size-9 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-sunken hover:text-fg"><Paperclip className="size-4" /></button>
          <label htmlFor="composer" className="sr-only">Message the analyst</label>
          <textarea
            id="composer" ref={ref} rows={1} value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onPaste={(e) => { const files = [...e.clipboardData.files]; if (files.length) { e.preventDefault(); void attach(files); } }}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
            placeholder={compact ? (running ? "Working: a message now waits" : busyElsewhere ? "Another chat is working: yours waits" : "Ask about your data")
              : running ? "Working. A message you send now waits for this turn to end." : busyElsewhere ? "Another chat is working: your message will wait its turn." : "Ask a question about your data"}
            className={cn("max-h-[220px] min-h-[36px] min-w-0 flex-1 resize-none bg-transparent px-2 py-1.5 leading-relaxed text-fg outline-none placeholder:text-faint", compact ? "text-[16px]" : "text-[14.5px]")}
          />
          {running && (
            <button type="button" onClick={onStop} aria-label="Stop" title="Stop the turn"
              className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-fg text-bg hover:opacity-85"><Square className="size-3.5 fill-current" /></button>
          )}
          {(!running || draft.trim() || attached.length > 0) && (
            <button type="button" onClick={send} disabled={!canSend}
              aria-label={running || busyElsewhere ? "Add to the queue" : "Send"} title={running || busyElsewhere ? "Send: it waits for the running turn to end (Enter)" : "Send (Enter)"}
              className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg text-accent-fg hover:brightness-110 disabled:opacity-35", running || busyElsewhere ? "bg-muted" : "bg-accent")}>
              {running || busyElsewhere ? <ListPlus className="size-4" /> : <ArrowUp className="size-4" />}</button>
          )}
          </div>
        </div>
        <div className="mt-1 flex items-center gap-1 text-[11.5px] text-faint sm:gap-2">
          <ContextMenu session={session} onPatch={onPatch} compact={compact} />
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
