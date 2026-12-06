import { ArrowLeft, BookMarked, BookOpen, CalendarClock, ChevronsDownUp, ChevronsUpDown, Clock, Command, Cpu, MoreHorizontal, Database, Eye, FolderTree, Gauge, Globe, Hourglass, LayoutGrid, Moon, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, Pencil, Play, Plug, Plus, Ruler, Search, ShieldQuestion, SlidersHorizontal, Square, Sun, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { CommandPalette } from "./components/CommandPalette";
import { Onboarding } from "./components/Onboarding";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { usePrefs } from "./prefs";
import { api, ApiError, isMock, type ApprovalRequest, type MemoryMode, type NewChat, type OnboardingState, type Session, type SessionPatch, type Settings, type Status, type StreamState, type Workspace } from "./api";
import { Composer, STARTERS } from "./components/Composer";
import { LibraryPanel } from "./components/LibraryPanel";
import { MemoryPanel } from "./components/MemoryPanel";
import { ModelsPanel } from "./components/ModelsPanel";
import { NewChatDialog } from "./components/NewChat";
import { SemanticPanel } from "./components/SemanticPanel";
import { WorkspaceChip, WorkspacesDialog } from "./components/Workspaces";
import { ConnectionsPanel, DataPanel, FilesPanel, SystemPanel } from "./components/Panels";
import { Resizer, usePanelWidth } from "./components/Resizer";
import { SchedulesPanel } from "./components/SchedulesPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { TaskDock } from "./components/TaskDock";
import { ApprovalCard, Transcript, type Waiting } from "./components/Transcript";
import { NARROW, useBackCloses, useNarrow } from "./narrow";
import { activity, currentPlan, emptyTranscript, isRunning, reduce, type StreamEvent, type Transcript as TranscriptState } from "./events";
import { Badge, Button, cn, Dot, fmtAge, fmtTokens, IconButton, Spinner, type DetailMode } from "./ui";

type Tab = "files" | "data" | "connections" | "semantic" | "knowledge" | "memory" | "schedules" | "models" | "settings" | "system";
type Action = { type: "reset" } | { type: "events"; events: StreamEvent[] };
const transcriptReducer = (s: TranscriptState, a: Action): TranscriptState => (a.type === "reset" ? emptyTranscript : a.events.reduce(reduce, s));

function useTheme(): [string, () => void] {
  const [theme, setTheme] = useState(() => localStorage.getItem("tharavu.theme") ?? "system");
  useEffect(() => {
    const apply = () => {
      const dark = theme === "dark" || (theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
      document.documentElement.classList.toggle("dark", dark);
    };
    apply();
    localStorage.setItem("tharavu.theme", theme);
    const mq = matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, [theme]);
  const toggle = () => setTheme(document.documentElement.classList.contains("dark") ? "light" : "dark");
  return [theme, toggle];
}

function useStatus(): [Status | null, string | null, () => void] {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.status().then((s) => { setStatus(s); setError(null); }, (e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, []);
  const fast = status?.runtime === "starting" || status?.runtime === "stopping" || !!status?.busy_session;
  useEffect(() => {
    load();
    const id = setInterval(load, fast ? 1500 : 5000);
    return () => clearInterval(id);
  }, [load, fast]);
  return [status, error, load];
}

/** Requests for permission that wait for an answer, from any chat or schedule. */
function useApprovals(): [ApprovalRequest[], () => void] {
  const [items, setItems] = useState<ApprovalRequest[]>([]);
  const load = useCallback(() => { api.approvals().then(setItems, () => undefined); }, []);
  useEffect(() => { load(); const id = setInterval(load, 4000); return () => clearInterval(id); }, [load]);
  return [items, load];
}

// ---------------------------------------------------------------------------------------------- conversations
function bucket(epoch: number): string {
  const d = new Date(epoch * 1000), now = new Date();
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  return diff <= 0 ? "Today" : diff === 1 ? "Yesterday" : diff < 7 ? "This week" : "Earlier";
}

function Sidebar({ sessions, current, onSelect, onNew, onRename, onDelete, busy, waiting, width, overlay, workspaces }: {
  sessions: Session[]; current: string | null; onSelect: (id: string) => void; onNew: () => void;
  onRename: (s: Session) => void; onDelete: (s: Session) => void; busy: string | null; waiting: Set<string>; width: number;
  overlay?: boolean;      // on a narrow screen the list lies over the chat
  workspaces: Workspace[];
}) {
  const wsName = (id: string | undefined) => (workspaces.length > 1 ? workspaces.find((w) => w.id === (id ?? "main"))?.name ?? "deleted workspace" : null);
  const [find, setFind] = useState("");
  const groups = useMemo(() => {
    const q = find.trim().toLowerCase();
    const out: [string, Session[]][] = [];
    for (const s of sessions) {
      if (q && !s.title.toLowerCase().includes(q) && !s.last_text.toLowerCase().includes(q)) continue;
      const b = bucket(s.updated_at);
      const last = out[out.length - 1];
      if (last && last[0] === b) last[1].push(s); else out.push([b, [s]]);
    }
    return out;
  }, [sessions, find]);
  return (
    <aside style={{ width }} aria-label="Conversations" className={cn("flex h-full shrink-0 flex-col overflow-hidden rounded-2xl border border-line", overlay ? "glass-strong anim-slide absolute inset-y-0 left-0 z-40" : "glass")}>
      <div className="flex h-12 shrink-0 items-center gap-2 px-3">
        <img src="/logo.png" alt="" width={28} height={28} className="size-7 shrink-0 rounded-[7px]" />
        <span className="min-w-0 truncate text-[14.5px] font-semibold tracking-tight">Tharavu <span className="font-normal text-muted">Labs</span></span>
        {isMock && <Badge tone="warn">mock</Badge>}
      </div>
      <div className="space-y-2 px-3 pb-2">
        <Button variant="outline" className="w-full justify-start" onClick={onNew}><Plus className="size-4" />New conversation</Button>
        {sessions.length > 6 && (
          <label className="flex h-7 items-center gap-1.5 rounded-md border border-line bg-surface px-2 focus-within:border-accent">
            <Search className="size-3.5 shrink-0 text-faint" />
            <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a conversation" aria-label="Find a conversation"
              className="min-w-0 flex-1 bg-transparent text-[12.5px] text-fg outline-none placeholder:text-faint" />
          </label>
        )}
      </div>
      <nav aria-label="Conversations" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {sessions.length === 0 && <p className="px-2 py-4 text-[12.5px] leading-relaxed text-muted">Conversations with the analyst appear here.</p>}
        {sessions.length > 0 && groups.length === 0 && <p className="px-2 py-4 text-[12.5px] text-muted">Nothing matches “{find}”.</p>}
        {groups.map(([name, list]) => (
          <div key={name}>
            <div className="px-2.5 pb-1 pt-2.5 text-[11px] font-semibold uppercase tracking-wide text-faint">{name}</div>
            <ul className="space-y-0.5">
              {list.map((s) => (
                <li key={s.id} className={cn("group relative rounded-xl", s.id === current ? "bg-surface shadow-sm ring-1 ring-line" : "hover:bg-surface/60")}>
                  <button type="button" onClick={() => onSelect(s.id)} aria-current={s.id === current} className="block w-full px-2.5 py-1.5 text-left">
                    <span className="flex items-center gap-1.5">
                      {(s.status === "running" || busy === s.id) && <Dot tone="busy" />}
                      {s.status === "error" && <Dot tone="err" />}
                      {waiting.has(s.id) && busy !== s.id && <span title="A message is waiting for the running chat to finish"><Hourglass className="size-3 shrink-0 text-warn" /></span>}
                      {s.origin?.startsWith("schedule:") && <span title="A scheduled run"><Clock className="size-3 shrink-0 text-faint" /></span>}
                      <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-fg">{s.title.replace(/^⏱\s*/, "")}</span>
                    </span>
                    <span className="block truncate text-[11.5px] text-faint">{busy === s.id ? "working" : waiting.has(s.id) ? "waiting its turn" : fmtAge(s.updated_at)}{s.turns ? ` · ${s.turns} turn${s.turns === 1 ? "" : "s"}` : ""}{wsName(s.workspace) ? ` · ${wsName(s.workspace)}` : ""}</span>
                  </button>
                  <span className={cn("absolute right-1 top-1 hidden gap-0.5 rounded-md bg-surface group-focus-within:flex group-hover:flex", s.id === current && "touch-flex")}>
                    <IconButton label={`Rename ${s.title}`} onClick={() => onRename(s)} className="size-6"><Pencil className="size-3" /></IconButton>
                    <IconButton label={`Delete ${s.title}`} onClick={() => onDelete(s)} className="size-6"><Trash2 className="size-3" /></IconButton>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
    </aside>
  );
}

function StatusBar({ status, error, transcript, running, stream, onStart, onStop }: {
  status: Status | null; error: string | null; transcript: TranscriptState; running: boolean; stream: StreamState | null;
  onStart: () => void; onStop: () => void;
}) {
  const rt = status?.runtime ?? "stopped";
  const ctx = transcript.context;
  const limit = ctx?.limit || status?.model.ctx || 0;
  const pct = ctx && limit ? Math.min(100, Math.round((ctx.tokens / limit) * 100)) : 0;
  const speed = transcript.speed ?? status?.model.decode_tps ?? null;
  return (
    <div role="status" aria-live="polite" className="glass flex h-8 shrink-0 items-center gap-3 rounded-xl border border-line px-3 text-[11.5px] text-muted max-[720px]:rounded-none max-[720px]:border-x-0 max-[720px]:border-b-0">
      <span className="flex items-center gap-1.5">
        <Dot tone={error ? "err" : rt === "running" ? "ok" : rt === "error" ? "err" : rt === "stopped" ? "idle" : "busy"} />
        {error ? "Server unreachable" : rt === "running" ? "Ready" : rt === "starting" ? status?.runtime_detail || "Starting" : rt === "stopping" ? "Stopping" : rt === "error" ? "Start failed" : "Stopped"}
      </span>
      {status && (rt === "stopped" || rt === "error") && <button type="button" onClick={onStart} className="flex items-center gap-1 font-medium text-accent hover:underline"><Play className="size-3" />Start</button>}
      {status && rt === "running" && !running && <button type="button" onClick={onStop} className="flex items-center gap-1 hover:text-fg"><Square className="size-2.5" />Stop runtime</button>}
      {status?.model.profile && <span className="hidden truncate md:block" title={`${status.model.profile}${status.model.kind === "cloud" ? ` (a cloud model at ${status.model.provider ?? "its provider"})` : ""} on ${status.harness.name ?? status.harness.id ?? ""}`}>
        {status.model.kind === "cloud" ? status.model.profile : status.model.name ?? status.model.profile}{status.model.kind === "cloud" ? " · cloud" : ""}{status.harness.name ? ` · ${status.harness.name}` : ""}</span>}
      <span className="ml-auto flex items-center gap-3">
        {stream === "closed" && <span className="flex items-center gap-1 text-warn"><Spinner className="size-3 text-warn" />Reconnecting</span>}
        {speed != null && speed > 0 && <span className="tabular-nums" title="Decode speed of the last response">{speed.toFixed(0)} tok/s</span>}
        {limit > 0 && (
          <span className="flex items-center gap-1.5" title={`Context in use: ${ctx ? ctx.tokens.toLocaleString() : 0} of ${limit.toLocaleString()} tokens`}>
            <span className="h-1.5 w-20 overflow-hidden rounded-full bg-line" role="img" aria-label={`Context ${pct}% full`}>
              <span className={cn("block h-full rounded-full", pct > 85 ? "bg-err" : pct > 65 ? "bg-warn" : "bg-accent")} style={{ width: `${pct}%` }} />
            </span>
            <span className="tabular-nums">{fmtTokens(ctx?.tokens ?? 0)} / {fmtTokens(limit)}</span>
          </span>
        )}
        {status?.gpu && <span className="hidden tabular-nums lg:block" title={status.gpu.name}><Gauge className="mr-1 inline size-3" />{(status.gpu.vram_used_mib / 1024).toFixed(1)} / {(status.gpu.vram_total_mib / 1024).toFixed(0)} GB</span>}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- empty state
function Welcome({ onPick, status, settings, onOpen }: { onPick: (s: string) => void; status: Status | null; settings: Settings | null; onOpen: (t: Tab) => void }) {
  const [known, setKnown] = useState<{ sources: number; tables: number } | null>(null);
  useEffect(() => { api.knowledge().then((k) => setKnown({ sources: k.sources.length, tables: k.objects.length }), () => undefined); }, []);
  const ready = status?.runtime === "running";
  const web = String(settings?.web_access ?? "on");
  const mem = String(settings?.memory_default ?? "facts");
  const chip = "flex items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 py-1 text-[12px] text-muted hover:border-accent hover:text-fg";
  return (
    <div className="pt-1 sm:pt-[7vh]">
      <h1 className="text-[22px] font-semibold tracking-tight text-fg sm:text-[27px]">What would you like to know?</h1>
      <p className="mt-2 max-w-[620px] text-[14px] leading-relaxed text-muted sm:text-[14.5px]">
        Tharavu Labs is a data analyst that runs on this computer. It reads your sources through connections you set up, works in
        SQL and Python, uses your own definitions of the numbers, looks things up in your documents, builds reports, workbooks, slide decks and
        Power BI reports, and shows every step it takes.
      </p>
      <div className="mt-4 flex flex-wrap gap-1.5">
        <button type="button" className={chip} onClick={() => onOpen("data")}><Database className="size-3.5 text-accent" />{known ? `${known.sources} source${known.sources === 1 ? "" : "s"} · ${known.tables} tables known` : "Sources"}</button>
        <button type="button" className={chip} onClick={() => onOpen("semantic")}><Ruler className="size-3.5 text-accent" />Definitions</button>
        <button type="button" className={chip} onClick={() => onOpen("knowledge")}><BookOpen className="size-3.5 text-accent" />Knowledge base</button>
        <button type="button" className={chip} onClick={() => onOpen("models")}><Cpu className="size-3.5 text-accent" />{status?.model.profile ? (status.model.kind === "cloud" ? status.model.profile : "Runs on this computer") : "Models"}</button>
        <button type="button" className={chip} onClick={() => onOpen("memory")}><BookMarked className="size-3.5 text-accent" />Memory: {mem === "none" ? "off" : mem === "facts" ? "saved facts" : "facts and recent chats"}</button>
        <button type="button" className={chip} onClick={() => onOpen("settings")}><Globe className="size-3.5 text-accent" />Web lookups {web === "off" ? "off" : web === "allowlist" ? "limited" : "on"}</button>
        {status?.vision && <button type="button" className={chip} onClick={() => onOpen("settings")}><Eye className="size-3.5 text-accent" />Reads images</button>}
        <button type="button" className={chip} onClick={() => onOpen("schedules")}><CalendarClock className="size-3.5 text-accent" />Schedules</button>
      </div>
      <div className="mt-5 grid gap-2 sm:mt-6 sm:grid-cols-2">
        {STARTERS.map((s) => (
          <button key={s.title} type="button" onClick={() => onPick(s.prompt)}
            className="rounded-lg border border-line bg-surface px-3.5 py-2.5 text-left transition-colors hover:border-accent hover:bg-accent-soft">
            <span className="block text-[12px] font-semibold text-accent">{s.title}</span>
            <span className="mt-0.5 block text-[13.5px] leading-snug text-fg">{s.prompt}</span>
          </button>
        ))}
      </div>
      {!ready && <p className="mt-4 text-[12.5px] text-faint">Start the runtime below to load the model; picking a prompt puts it in the message box.</p>}
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- approvals
function ApprovalsMenu({ items, sessions, onOpenSession }: { items: ApprovalRequest[]; sessions: Session[]; onOpenSession: (sid: string) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  useEffect(() => { if (items.length === 0) setOpen(false); }, [items.length]);
  if (items.length === 0) return null;
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        aria-label={items.length === 1 ? "Permission needed" : `${items.length} permissions needed`}
        className="flex h-7 items-center gap-1.5 rounded-md border border-warn/40 bg-warn-soft px-2 text-[12.5px] font-medium text-warn hover:brightness-105">
        <ShieldQuestion className="size-3.5" /><span className="sm:hidden">{items.length}</span>
        <span className="hidden sm:inline">{items.length === 1 ? "Permission needed" : `${items.length} permissions needed`}</span>
      </button>
      {open && (
        <div role="dialog" aria-label="Permissions waiting for your answer" className="absolute right-0 top-full z-40 mt-1.5 max-h-[70vh] w-[440px] max-w-[90vw] space-y-2 overflow-auto rounded-lg border border-line-strong bg-raised p-2.5 shadow-xl">
          {items.map((a) => {
            const chat = sessions.find((s) => s.id === a.session);
            return (
              <div key={a.id}>
                <ApprovalCard a={a} />
                {chat && <button type="button" onClick={() => { onOpenSession(chat.id); setOpen(false); }} className="mt-1 px-1 text-[11.5px] text-muted hover:text-accent">Asked in “{chat.title}” {fmtAge(a.created_at)}</button>}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

const LEFT = { initial: 264, min: 200, max: 440 }, RIGHT = { initial: 440, min: 320, max: 900 };
const RAIL_W = 58;

// The side panels in four groups. Simple mode shows the everyday ones (simple: true) and keeps the rest one click away.
const RAIL: { id: Tab; label: string; icon: typeof FolderTree; group: string; simple?: boolean }[] = [
  { id: "files", label: "Files", icon: FolderTree, group: "Work", simple: true }, { id: "knowledge", label: "Knowledge", icon: BookOpen, group: "Work", simple: true },
  { id: "connections", label: "Sources", icon: Plug, group: "Data" }, { id: "data", label: "Data", icon: Database, group: "Data" }, { id: "semantic", label: "Metrics", icon: Ruler, group: "Data" },
  { id: "memory", label: "Memory", icon: BookMarked, group: "Assistant" }, { id: "schedules", label: "Schedules", icon: CalendarClock, group: "Assistant" },
  { id: "models", label: "Models", icon: Cpu, group: "Setup", simple: true }, { id: "settings", label: "Settings", icon: SlidersHorizontal, group: "Setup", simple: true }, { id: "system", label: "System", icon: Gauge, group: "Setup" },
];

export default function App() {
  const [, toggleTheme] = useTheme();
  const [prefs] = usePrefs();
  const [onb, setOnb] = useState<OnboardingState | null>(null);
  useEffect(() => { api.onboarding().then(setOnb, () => undefined); }, []);
  const [showAll, setShowAll] = useState(false);
  const [palette, setPalette] = useState(false);
  const [status, statusError, reloadStatus] = useStatus();
  const [approvals, reloadApprovals] = useApprovals();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [dialog, setDialog] = useState<"new" | "workspaces" | null>(null);
  const [current, setCurrent] = useState<string | null>(() => localStorage.getItem("tharavu.session"));
  const [transcript, dispatch] = useReducer(transcriptReducer, emptyTranscript);
  const [stream, setStream] = useState<StreamState | null>(null);
  const [draft, setDraft] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [left, setLeft] = useState(() => window.innerWidth >= 1000);
  const [right, setRight] = useState(() => window.innerWidth >= 1280);
  const [tab, setTab] = useState<Tab>("files");
  const [openFile, setOpenFile] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [detail, setDetail] = useState<DetailMode>({ open: false, version: 0 });
  const [leftW, setLeftW] = usePanelWidth("tharavu.left", LEFT.initial, LEFT.min, LEFT.max);
  const [vw, setVw] = useState(() => window.innerWidth);
  useEffect(() => { const on = () => setVw(window.innerWidth); window.addEventListener("resize", on); return () => window.removeEventListener("resize", on); }, []);
  const narrow = useNarrow();      // a phone, or a very narrow window: one column, panels lie over the chat
  const rightMax = Math.max(RIGHT.min, Math.min(RIGHT.max, Math.round(vw * 0.6)));
  const [rightW, setRightW] = usePanelWidth("tharavu.right", RIGHT.initial, RIGHT.min, rightMax);
  const pending = useRef<StreamEvent[]>([]);
  const frame = useRef<number | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadSessions = useCallback(() => { api.sessions().then(setSessions, () => undefined); }, []);
  useEffect(() => { loadSessions(); const id = setInterval(loadSessions, 6000); return () => clearInterval(id); }, [loadSessions]);
  const loadWorkspaces = useCallback(() => { api.workspaces().then(setWorkspaces, () => undefined); }, []);
  useEffect(loadWorkspaces, [loadWorkspaces]);
  useEffect(() => { if (current) localStorage.setItem("tharavu.session", current); }, [current]);
  useEffect(() => {
    if (current && sessions.length && !sessions.some((s) => s.id === current)) setCurrent(sessions[0]?.id ?? null);
    if (!current && sessions.length) setCurrent(sessions[0]!.id);
  }, [sessions, current]);
  useEffect(() => { api.settings().then((s) => { setSettings(s); setDetail((d) => ({ open: Boolean(s.ui_expand_details), version: d.version + 1 })); }, () => undefined); }, []);
  const onSettings = useCallback((s: Settings) => {
    setSettings((old) => {
      if (old && Boolean(old.ui_expand_details) !== Boolean(s.ui_expand_details)) setDetail((d) => ({ open: Boolean(s.ui_expand_details), version: d.version + 1 }));
      return s;
    });
  }, []);

  // One WebSocket per open conversation. Events are batched into one render per animation frame, so a fast
  // token stream costs one reducer pass and one paint per frame, not one per delta.
  useEffect(() => {
    dispatch({ type: "reset" });
    setStream(null);
    if (!current) return;
    const flush = () => {
      if (frame.current !== null) cancelAnimationFrame(frame.current);
      if (timer.current !== null) clearTimeout(timer.current);
      frame.current = null;
      timer.current = null;
      const batch = pending.current;
      pending.current = [];
      if (batch.length) {
        dispatch({ type: "events", events: batch });
        if (batch.some((e) => e.type === "turn_end" || e.type === "artifact")) { setRefreshKey((k) => k + 1); loadSessions(); reloadStatus(); }
        if (batch.some((e) => e.type === "approval")) reloadApprovals();
      }
    };
    const close = api.stream(current, 0, (e) => {
      pending.current.push(e);
      // Animation frames stop while the tab is hidden; the timer keeps a background tab up to date (and bounded).
      frame.current ??= requestAnimationFrame(flush);
      timer.current ??= setTimeout(flush, 250);
    }, setStream);
    return () => {
      close();
      if (frame.current !== null) cancelAnimationFrame(frame.current);
      if (timer.current !== null) clearTimeout(timer.current);
      frame.current = null; timer.current = null; pending.current = [];
    };
  }, [current, loadSessions, reloadStatus, reloadApprovals]);

  const running = isRunning(transcript);
  const fail = (e: unknown) => setNotice(e instanceof ApiError || e instanceof Error ? e.message : String(e));
  const session = sessions.find((s) => s.id === current) ?? null;
  // The panels (files, data, attachments) show the workspace of the open chat. Set while rendering, before any panel
  // asks for data; the key below makes them ask again when it changes.
  const workspace = session?.workspace ?? "main";
  api.setWorkspace(workspace);
  const workspaceName = workspaces.find((w) => w.id === workspace)?.name ?? (workspace === "main" ? "Main" : workspace);
  const lastTurn = transcript.turns[transcript.turns.length - 1];
  const doing = useMemo(() => activity(transcript), [transcript]);
  const plan = useMemo(() => currentPlan(transcript), [transcript]);
  const steps = useMemo(() => (lastTurn && !lastTurn.end
    ? lastTurn.items.reduce((n, it) => n + (it.type === "message" && !it.aux ? it.blocks.filter((b) => b.kind === "tool_call").length : 0), 0) : 0), [lastTurn]);

  /** Start a chat with what the user ticked in the dialog. Errors go back to the dialog, which stays open. */
  const createChat = async (init: NewChat) => {
    const s = await api.createSession(init);
    setSessions((x) => [s, ...x]); setCurrent(s.id); setDraft("");
    if (init.new_workspace) loadWorkspaces();
    if (window.innerWidth < NARROW) setLeft(false);
  };
  /** The open chat, or a new one with the defaults (a file is attached to a chat, a message is sent to one). */
  const ensureSession = async (): Promise<string> => {
    if (current && sessions.some((s) => s.id === current)) return current;      // a remembered chat may be gone
    const s = await api.createSession();
    setSessions((x) => [s, ...x]); setCurrent(s.id);
    return s.id;
  };
  const send = async (text: string, attachments: string[] = []) => {
    setNotice(null);
    try {
      const id = await ensureSession();
      await api.sendMessage(id, text, attachments);      // starts now, or waits in the queue behind the running turn
      loadSessions(); reloadStatus();
    } catch (e) { setDraft(text); fail(e); }
  };
  const stop = () => { if (current) api.stopTurn(current).catch(fail); };
  const patchSession = async (p: SessionPatch) => {
    if (!current) return;
    try { const s = await api.updateSession(current, p); setSessions((list) => list.map((x) => (x.id === s.id ? { ...x, ...s } : x))); } catch (e) { fail(e); }
  };
  const rename = async (s: Session) => { const t = prompt("Rename the conversation", s.title); if (t?.trim()) { await api.updateSession(s.id, { title: t.trim() }).catch(fail); loadSessions(); } };
  const remove = async (s: Session) => {
    if (!confirm(`Delete "${s.title}"? Its history is removed and it is no longer remembered; files in the workspace are kept.`)) return;
    try { await api.deleteSession(s.id); if (current === s.id) setCurrent(null); loadSessions(); } catch (e) { fail(e); }
  };
  const start = () => { api.startRuntime().then(reloadStatus, fail); };
  const stopRuntime = () => { if (confirm("Stop the model and the sandbox? This frees the GPU.")) api.stopRuntime().then(reloadStatus, fail); };
  const openSession = useCallback((id: string) => { setCurrent(id); if (window.innerWidth < NARROW) { setLeft(false); setRight(false); } }, []);
  const showFile = useCallback((p: string) => { setOpenFile(p); setTab("files"); setRight(true); }, []);
  const showTab = useCallback((t: Tab) => { setTab(t); setRight(true); }, []);
  useBackCloses(narrow && (left || right), () => { setLeft(false); setRight(false); });      // the phone's Back button
  const activeTab = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (narrow && right) activeTab.current?.scrollIntoView({ inline: "center", block: "nearest" }); }, [narrow, right, tab]);
  const pickTab = (t: Tab) => { if (right && tab === t) setRight(false); else showTab(t); };
  const title = (session?.title ?? "New conversation").replace(/^⏱\s*/, "");
  const hasWork = transcript.turns.length > 0;
  const queue = status?.queue ?? [];
  const waitingHere: Waiting[] = queue.map((q, i) => ({ id: q.id, text: q.text, position: i + 1, session: q.session })).filter((q) => q.session === current);
  const waitingSessions = useMemo(() => new Set(queue.map((q) => q.session)), [queue]);
  const cancelWaiting = (id: string) => { api.cancelQueued(id).then(reloadStatus, (e) => { fail(e); reloadStatus(); }); };
  // Ctrl+B folds the conversations, Ctrl+Alt+B the side panel, Ctrl+K opens the palette
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((v) => !v); return; }
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "b") return;
      e.preventDefault();
      if (e.altKey) setRight((v) => !v); else setLeft((v) => !v);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  return (
    <div className="flex h-full flex-col gap-2 p-2 max-[720px]:gap-0 max-[720px]:p-0">
      <a href="#chat" className="skip-link">Skip to the conversation</a>
      <div className="relative flex min-h-0 flex-1 gap-2 max-[720px]:gap-0">
        {left && narrow && <button type="button" aria-label="Hide conversations" onClick={() => setLeft(false)} className="absolute inset-0 z-30 cursor-default bg-black/45" />}
        {left && <Sidebar sessions={sessions} current={current} onSelect={openSession} onNew={() => setDialog("new")} busy={status?.busy_session ?? null} workspaces={workspaces}
          onRename={(s) => void rename(s)} onDelete={(s) => void remove(s)} waiting={waitingSessions} width={narrow ? Math.min(leftW, vw - 52) : leftW} overlay={narrow} />}
        {left && !narrow && <Resizer side="left" width={leftW} setWidth={setLeftW} min={LEFT.min} max={LEFT.max} initial={LEFT.initial} onCollapse={() => setLeft(false)} label="Width of the conversations list" />}
        <main id="chat" tabIndex={-1} className="glass flex min-w-0 flex-1 flex-col overflow-hidden rounded-2xl border border-line outline-none max-[720px]:rounded-none max-[720px]:border-0">
          <header className="flex h-12 shrink-0 items-center gap-1.5 border-b border-line px-2">
            <IconButton label={left ? "Hide conversations (Ctrl+B)" : "Show conversations (Ctrl+B)"} onClick={() => setLeft(!left)}>{left ? <PanelLeftClose className="size-4" /> : <PanelLeftOpen className="size-4" />}</IconButton>
            <h2 className="min-w-0 flex-1 truncate px-1 text-[13.5px] font-semibold text-fg">{title}</h2>
            {(workspaces.length > 1 || workspace !== "main") && !narrow && <WorkspaceChip name={workspaceName} onClick={() => setDialog("workspaces")} />}
            <ApprovalsMenu items={approvals} sessions={sessions} onOpenSession={openSession} />
            {hasWork && (
              <IconButton label={detail.open ? "Fold all the work into single lines" : "Expand all thinking, commands and output"}
                onClick={() => setDetail((d) => ({ open: !d.open, version: d.version + 1 }))}>
                {detail.open ? <ChevronsDownUp className="size-4" /> : <ChevronsUpDown className="size-4" />}
              </IconButton>
            )}
            <IconButton label="Switch between light and dark" onClick={toggleTheme}><Sun className="hidden size-4 dark:block" /><Moon className="size-4 dark:hidden" /></IconButton>
            {narrow && <IconButton label="Files, data, sources, memory, schedules and settings" onClick={() => setRight(true)} className="size-8"><LayoutGrid className="size-[18px]" /></IconButton>}
          </header>
          {(notice || statusError) && (
            <div role="alert" className="flex items-center gap-2 border-b border-err/30 bg-err-soft px-4 py-1.5 text-[12.5px] text-err">
              <span className="min-w-0 flex-1 break-words">{notice ?? statusError}</span>
              {notice && <button type="button" onClick={() => setNotice(null)} className="font-medium hover:underline">Dismiss</button>}
            </div>
          )}
          <ErrorBoundary key={current ?? "none"} what="This conversation">
            <Transcript state={transcript} live={running} onOpenFile={showFile} detail={detail} waiting={waitingHere} onCancelWaiting={cancelWaiting}
              empty={<Welcome onPick={setDraft} status={status} settings={settings} onOpen={showTab} />} />
          </ErrorBoundary>
          <Composer compact={narrow} status={status} running={running} onSend={(t, files) => void send(t, files)} onStop={stop} onStart={start} draft={draft} setDraft={setDraft}
            ensureSession={ensureSession}
            session={session} sessions={sessions} memoryDefault={(settings?.memory_default as MemoryMode | undefined) ?? "facts"}
            web={String(settings?.web_access ?? "on")} onPatch={(p) => void patchSession(p)}
            dock={<TaskDock running={running} startedAt={lastTurn && !lastTurn.end ? lastTurn.startedAt : null} plan={plan}
              watch={running && status?.busy_session === current ? status?.turn ?? null : null} doing={doing} size={lastTurn?.size} steps={steps} />} />
        </main>
        {right && !narrow && <Resizer side="right" width={rightW} setWidth={setRightW} min={RIGHT.min} max={rightMax} initial={RIGHT.initial} onCollapse={() => setRight(false)} label="Width of the side panel" />}
        {right && (
          <aside style={narrow ? undefined : { width: rightW }} aria-label="Side panel" className={cn("flex h-full shrink-0 flex-col overflow-hidden", narrow ? "glass-strong absolute inset-0 z-30" : "glass anim-slide rounded-2xl border border-line")}>
            {narrow && (
              <div className="flex h-12 shrink-0 items-stretch border-b border-line bg-sunken/60">
                <button type="button" onClick={() => setRight(false)} className="flex shrink-0 items-center gap-1 border-r border-line px-3 text-[13px] font-medium text-fg active:bg-surface">
                  <ArrowLeft className="size-4" />Chat
                </button>
                <div role="tablist" aria-label="Panels" className="no-scrollbar flex min-w-0 flex-1 items-center gap-1 overflow-x-auto px-2">
                  {RAIL.map((t) => (
                    <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} ref={tab === t.id ? activeTab : undefined} onClick={() => setTab(t.id)}
                      className={cn("flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-[12.5px] font-medium",
                        tab === t.id ? "bg-surface text-accent shadow-sm ring-1 ring-line" : "text-muted active:bg-surface/70")}>
                      <t.icon className="size-4" />{t.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <ErrorBoundary key={tab} what={`The ${RAIL.find((t) => t.id === tab)?.label ?? "side"} panel`} compact>
            {tab === "files" && <FilesPanel key={workspace} open={openFile} setOpen={setOpenFile} refreshKey={refreshKey} workspace={workspaces.length > 1 || workspace !== "main" ? workspaceName : null} onWorkspaces={() => setDialog("workspaces")} />}
            {tab === "data" && <DataPanel key={workspace} refreshKey={refreshKey} />}
            {tab === "connections" && <ConnectionsPanel />}
            {tab === "semantic" && <SemanticPanel refreshKey={refreshKey} />}
            {tab === "knowledge" && <LibraryPanel refreshKey={refreshKey} />}
            {tab === "memory" && <MemoryPanel refreshKey={refreshKey} onOpenSession={openSession} />}
            {tab === "schedules" && <SchedulesPanel refreshKey={refreshKey} onOpenSession={openSession} onOpenFile={showFile} />}
            {tab === "models" && <ModelsPanel status={status} refreshKey={refreshKey} />}
            {tab === "settings" && <SettingsPanel status={status} onChanged={onSettings} />}
            {tab === "system" && <SystemPanel status={status} />}
            </ErrorBoundary>
          </aside>
        )}
        {!narrow && <nav aria-label="Side panels" style={{ width: RAIL_W }} className="glass relative z-20 flex h-full shrink-0 flex-col items-center gap-0.5 overflow-y-auto rounded-2xl border border-line py-1.5">
          <button type="button" onClick={() => setRight(!right)} title={right ? "Hide the side panel (Ctrl+Alt+B)" : "Show the side panel (Ctrl+Alt+B)"} aria-label={right ? "Hide the side panel" : "Show the side panel"}
            className="mb-1 flex size-8 items-center justify-center rounded-md text-muted hover:bg-surface/70 hover:text-fg">
            {right ? <PanelRightClose className="size-4" /> : <PanelRightOpen className="size-4" />}
          </button>
          {RAIL.filter((t) => prefs.mode === "advanced" || showAll || t.simple || tab === t.id).map((t, i, list) => {
            const on = right && tab === t.id;
            return (
              <div key={t.id} className="contents">
                {i > 0 && list[i - 1]!.group !== t.group && <span aria-hidden className="my-1 h-px w-8 shrink-0 bg-line" />}
                <button type="button" onClick={() => pickTab(t.id)} aria-pressed={on} title={on ? `Hide ${t.label}` : `${t.label} (${t.group})`}
                  className={cn("flex w-[50px] shrink-0 flex-col items-center gap-1 rounded-xl py-2 text-[10px] font-medium leading-none",
                    on ? "bg-surface text-accent shadow-sm ring-1 ring-line" : "text-muted hover:bg-surface/60 hover:text-fg")}>
                  <t.icon className="size-[18px]" />{t.label}
                </button>
              </div>
            );
          })}
          {prefs.mode === "simple" && (
            <button type="button" onClick={() => setShowAll(!showAll)} aria-expanded={showAll} title={showAll ? "Show the everyday panels only" : "Sources, data, metrics, memory, schedules, system"}
              className="mt-1 flex w-[50px] shrink-0 flex-col items-center gap-1 rounded-xl py-2 text-[10px] font-medium leading-none text-muted hover:bg-surface/60 hover:text-fg">
              {showAll ? <ChevronsDownUp className="size-[18px]" /> : <MoreHorizontal className="size-[18px]" />}{showAll ? "Fewer" : "More"}
            </button>
          )}
          <button type="button" onClick={() => setPalette(true)} title="Go to anything (Ctrl+K)" aria-label="Go to anything"
            className="mt-auto flex w-[50px] shrink-0 flex-col items-center gap-1 rounded-xl py-2 text-[10px] font-medium leading-none text-muted hover:bg-surface/60 hover:text-fg">
            <Command className="size-[18px]" />Ctrl K
          </button>
        </nav>}
      </div>
      <StatusBar status={status} error={statusError} transcript={transcript} running={running} stream={stream} onStart={start} onStop={stopRuntime} />
      {onb && !onb.done && <Onboarding initialName={onb.user_name} onDone={() => { setOnb({ ...onb, done: true }); loadSessions(); loadWorkspaces(); reloadStatus(); }} />}
      {palette && <CommandPalette onClose={() => setPalette(false)} items={[
        { id: "new", label: "New conversation", group: "Actions", icon: <Plus className="size-4" />, run: () => setDialog("new") },
        { id: "ws", label: "Workspaces", hint: "open a folder, the default", group: "Actions", icon: <FolderTree className="size-4" />, run: () => setDialog("workspaces") },
        { id: "theme", label: "Switch between light and dark", group: "Actions", icon: <Moon className="size-4" />, run: toggleTheme },
        status?.runtime === "running" ? { id: "stop", label: "Stop the runtime", hint: "frees the graphics card", group: "Actions", icon: <Square className="size-4" />, run: stopRuntime }
          : { id: "start", label: "Start the runtime", hint: "loads the model", group: "Actions", icon: <Play className="size-4" />, run: start },
        ...RAIL.map((t) => ({ id: `tab-${t.id}`, label: t.label, hint: t.group, group: "Panels", icon: <t.icon className="size-4" />, run: () => showTab(t.id) })),
        ...sessions.slice(0, 30).map((s) => ({ id: `s-${s.id}`, label: s.title.replace(/^⏱\s*/, ""), hint: fmtAge(s.updated_at), group: "Conversations", icon: <Clock className="size-4" />, run: () => openSession(s.id) })),
      ]} />}
      {dialog === "new" && <NewChatDialog currentWorkspace={workspace} memoryDefault={(settings?.memory_default as MemoryMode | undefined) ?? "facts"} onClose={() => setDialog(null)} onCreate={createChat} />}
      {dialog === "workspaces" && <WorkspacesDialog session={session} onClose={() => setDialog(null)} onChanged={() => { loadWorkspaces(); loadSessions(); }}
        onMove={async (wid) => { if (!current) return; const s = await api.updateSession(current, { workspace: wid }); setSessions((list) => list.map((x) => (x.id === s.id ? { ...x, ...s } : x))); setOpenFile(null); }} />}
    </div>
  );
}
