import { AttachIcon, attachedAs } from "./Composer";
import { fmtUsd } from "./dialog";
import { AlertTriangle, ArrowDown, Bot, Brain, ChevronRight, CircleAlert, Clock, Download, FileSpreadsheet, FileText, Image as ImageIcon, Info, MessageSquareText, Paperclip, Presentation, ShieldQuestion, Square, X } from "lucide-react";
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { toolState, type Approval, type Artifact, type Block, type Notice, type Transcript as TranscriptState, type Turn } from "../events";
import { segments, type Step } from "../segments";
import { Badge, Button, cn, DetailContext, fmtBytes, fmtDuration, fmtTokens, Spinner, useDetail, type DetailMode } from "../ui";
import { CopyButton, embeddedImages, Markdown, MarkdownActions } from "./Markdown";
import { ToolCall } from "./ToolCall";

// ---------------------------------------------------------------------------------------------- steps
const firstLine = (s: string, max = 160) => { const t = s.trim().split("\n")[0] ?? ""; return t.length > max ? t.slice(0, max - 1) + "…" : t; };
const lastLine = (s: string, max = 160) => { const t = s.trim().split("\n").pop() ?? ""; return t.length > max ? "…" + t.slice(-max) : t; };

const ThinkingRow = memo(function ThinkingRow({ block, live }: { block: Block; live: boolean }) {
  const [open, toggle] = useDetail();
  const secs = (block.endedAt ?? Date.now() / 1000) - block.startedAt;
  return (
    <div className={cn(open && "bg-surface")}>
      <button type="button" onClick={toggle} aria-expanded={open} className="flex w-full items-center gap-2 px-2.5 py-[5px] text-left hover:bg-sunken/70">
        <ChevronRight className={cn("size-3 shrink-0 text-faint transition-transform", open && "rotate-90")} />
        <Brain className="size-3.5 shrink-0 text-faint" />
        <span className={cn("shrink-0 text-[12.5px] text-muted", live && "shimmer")}>{live ? "Thinking" : `Thought for ${fmtDuration(Math.max(secs, 0.1))}`}</span>
        {!open && <span className="min-w-0 flex-1 truncate text-[12px] italic text-faint">{live ? lastLine(block.text) : firstLine(block.text)}</span>}
      </button>
      {open && (
        <div className={cn("whitespace-pre-wrap border-t border-line/70 px-3 pb-3 pt-2.5 pl-[30px] text-[13px] leading-relaxed text-muted", live && "caret")}>{block.text.trim()}</div>
      )}
    </div>
  );
});

const SayRow = memo(function SayRow({ block }: { block: Block }) {
  const [open, toggle] = useDetail();
  return (
    <div className={cn(open && "bg-surface")}>
      <button type="button" onClick={toggle} aria-expanded={open} className="flex w-full items-center gap-2 px-2.5 py-[5px] text-left hover:bg-sunken/70">
        <ChevronRight className={cn("size-3 shrink-0 text-faint transition-transform", open && "rotate-90")} />
        <MessageSquareText className="size-3.5 shrink-0 text-faint" />
        {!open ? <span className="min-w-0 flex-1 truncate text-[12.5px] text-muted">{firstLine(block.text, 220)}</span> : <span className="text-[12.5px] text-muted">Remark</span>}
      </button>
      {open && <div className="border-t border-line/70 px-3 pb-3 pt-2.5 pl-[30px]"><Markdown text={block.text} /></div>}
    </div>
  );
});

const TAIL = 4;      // while a turn runs, the work group shows its latest steps and folds the earlier ones

const WorkGroup = memo(function WorkGroup({ steps, sub, live, turnEnded, onOpenFile }: {
  steps: Step[]; sub: boolean; live: boolean; turnEnded: boolean; onOpenFile: (p: string) => void;
}) {
  const [open, toggle] = useDetail();
  const tools = steps.filter((s) => s.kind === "tool");
  const failed = tools.filter((s) => toolState(s.block, turnEnded) === "error").length;
  const first = steps[0]!.block, last = steps[steps.length - 1]!.block;
  const secs = Math.max(0, (last.result?.t ?? last.endedAt ?? Date.now() / 1000) - first.startedAt);
  const small = steps.length <= 2 && !sub;                 // one or two steps need no summary line
  const shown = open || small ? steps : live ? steps.slice(-TAIL) : [];
  const hidden = steps.length - shown.length;
  const label = sub ? "Sub-agent" : live ? "Working" : "Worked";
  return (
    <div className={cn("overflow-hidden rounded-lg border bg-sunken/45", sub ? "border-dashed border-line-strong" : "border-line")}>
      {!small && (
        <button type="button" onClick={toggle} aria-expanded={open}
          className={cn("flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[12.5px] hover:bg-sunken", shown.length > 0 && "border-b border-line/70")}>
          <ChevronRight className={cn("size-3 shrink-0 text-faint transition-transform", open && "rotate-90")} />
          {sub ? <Bot className="size-3.5 shrink-0 text-faint" /> : live ? <Spinner className="size-3.5 text-accent" /> : null}
          <span className={cn("font-medium text-fg", live && "shimmer")}>{label}</span>
          <span className="text-muted">
            {live ? "" : `for ${fmtDuration(secs)} · `}{tools.length || steps.length} {(tools.length || steps.length) === 1 ? "step" : "steps"}
          </span>
          {failed > 0 && <span className="text-err">{failed} failed</span>}
          <span className="ml-auto text-[11.5px] text-faint">{open ? "Hide steps" : hidden > 0 && live ? `${hidden} earlier` : "Show steps"}</span>
        </button>
      )}
      <div className="divide-y divide-line/60">
        {shown.map((s) =>
          s.kind === "thinking" ? <ThinkingRow key={s.block.index + s.block.startedAt} block={s.block} live={s.live} />
          : s.kind === "tool" ? <ToolCall key={s.block.id ?? s.block.index + s.block.startedAt} block={s.block} turnEnded={turnEnded} onOpenFile={onOpenFile} />
          : <SayRow key={s.block.index + s.block.startedAt} block={s.block} />)}
      </div>
    </div>
  );
});

// ---------------------------------------------------------------------------------------------- lines and cards
function NoticeRow({ n }: { n: Notice }) {
  const Icon = n.level === "error" ? CircleAlert : n.level === "warn" ? AlertTriangle : Info;
  return (
    <div className={cn("flex items-start gap-2 px-0.5 text-[12.5px] leading-snug", n.level === "error" ? "text-err" : n.level === "warn" ? "text-warn" : "text-faint")}>
      <Icon className="mt-[2px] size-3.5 shrink-0" /><span className="break-words">{n.text}</span>
    </div>
  );
}

const APPROVAL_NOTE: Record<string, string> = {
  schedule: "Allowing it switches the schedule on. You can pause or remove it under Schedules.",
  decision_live: "Allowing it lets the small model answer by itself; uncertain cases still go to the large one.",
  pbi_report: "Allowing it applies to this version of the file; if its queries or scripts change, you are asked again.",
  pbi_attach: "Allowing it lets the analyst read the open report. It does not save or change it.",
};

export function ApprovalCard({ a, compact }: { a: Pick<Approval, "id" | "kind" | "action" | "detail" | "state">; compact?: boolean }) {
  const [busy, setBusy] = useState<"allow" | "deny" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const decide = async (decision: "allow" | "deny") => {
    setBusy(decision);
    setError(null);
    try { await api.decideApproval(a.id, decision); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(null); }
  };
  const pending = a.state === "pending";
  return (
    <div className={cn("rounded-lg border p-3", pending ? "border-warn/45 bg-warn-soft" : "border-line bg-sunken/50")}>
      <div className="flex items-start gap-2 text-[13px] font-semibold text-fg">
        <ShieldQuestion className={cn("mt-0.5 size-4 shrink-0", pending ? "text-warn" : "text-faint")} />
        <span className="min-w-0 flex-1 break-words">{pending ? "The analyst asks for permission: " : "Permission: "}{a.action}</span>
        {!pending && <Badge tone={a.state === "allowed" ? "ok" : a.state === "denied" ? "err" : "neutral"}>{a.state}</Badge>}
      </div>
      {a.detail && (pending || !compact) && (
        <pre className="mt-2 max-h-44 overflow-auto whitespace-pre-wrap rounded border border-line bg-surface px-2.5 py-1.5 font-mono text-[12px] leading-snug text-fg">{a.detail}</pre>
      )}
      {pending && (
        <>
          <div className="mt-2.5 flex items-center gap-2">
            <Button variant="primary" size="sm" busy={busy === "allow"} disabled={busy !== null} onClick={() => void decide("allow")}>Allow</Button>
            <Button size="sm" busy={busy === "deny"} disabled={busy !== null} onClick={() => void decide("deny")}>Deny</Button>
          </div>
          <p className="mt-2 text-[11.5px] leading-snug text-muted">
            {APPROVAL_NOTE[a.kind ?? ""] ?? "Nothing happens until you answer."} The analyst waits about a minute; if you answer later, tell it to go ahead.
          </p>
        </>
      )}
      {error && <p className="mt-2 text-[12px] text-err">{error}</p>}
    </div>
  );
}

function FigureCard({ a, onOpenFile, onZoom }: { a: Artifact; onOpenFile: (p: string) => void; onZoom: (p: string) => void }) {
  const name = a.path.split("/").pop() ?? a.path;
  return (
    <figure className="m-0 overflow-hidden rounded-lg border border-line bg-surface">
      <button type="button" onClick={() => onZoom(a.path)} className="block w-full bg-white" title="Enlarge">
        <img src={api.rawUrl(a.path)} alt={name} loading="lazy" className="mx-auto max-h-[420px] w-auto max-w-full" />
      </button>
      <figcaption className="flex items-center gap-2 border-t border-line px-2.5 py-1.5 text-[12px] text-muted">
        <button type="button" onClick={() => onOpenFile(a.path)} className="min-w-0 flex-1 truncate text-left font-mono hover:text-accent">{a.path}</button>
        <span className="shrink-0 text-faint">{fmtBytes(a.bytes)}</span>
      </figcaption>
    </figure>
  );
}

function FileRow({ a, onOpenFile, onZoom }: { a: Artifact; onOpenFile: (p: string) => void; onZoom: (p: string) => void }) {
  const name = a.path.split("/").pop() ?? a.path;
  const Icon = a.kind === "deck" ? Presentation : a.kind === "table" ? FileSpreadsheet : a.kind === "image" ? ImageIcon : FileText;
  return (
    <li className="flex items-center gap-2 px-2.5 py-1 hover:bg-sunken/70">
      {a.kind === "image"
        ? <button type="button" onClick={() => onZoom(a.path)} title="Enlarge" className="size-7 shrink-0 overflow-hidden rounded border border-line bg-white">
            <img src={api.rawUrl(a.path)} alt="" loading="lazy" className="size-full object-cover" /></button>
        : <span className="flex size-7 shrink-0 items-center justify-center rounded bg-accent-soft text-accent"><Icon className="size-3.5" /></span>}
      <button type="button" onClick={() => onOpenFile(a.path)} className="min-w-0 flex-1 truncate text-left" title={`Open ${a.path} in Files`}>
        <span className="font-mono text-[12.5px] text-fg hover:text-accent">{name}</span>
        <span className="ml-2 text-[11.5px] text-faint">{a.path.includes("/") ? a.path.slice(0, a.path.lastIndexOf("/")) : "workspace"}</span>
      </button>
      <span className="shrink-0 text-[11.5px] tabular-nums text-faint">{fmtBytes(a.bytes)}</span>
      <a href={api.rawUrl(a.path, true)} download aria-label={`Download ${name}`} title="Download"
        className="inline-flex size-6 shrink-0 items-center justify-center rounded text-muted hover:bg-surface hover:text-fg"><Download className="size-3.5" /></a>
    </li>
  );
}

const KIND_WORD: Record<string, [string, string]> = { image: ["chart", "charts"], table: ["table", "tables"], deck: ["deck", "decks"], pdf: ["PDF", "PDFs"],
  report: ["report", "reports"], notebook: ["notebook", "notebooks"], file: ["other file", "other files"] };

/** Everything a turn wrote, folded into one line under the answer: a long list of files must not bury the answer. */
function FilesFold({ files, onOpenFile, onZoom }: { files: Artifact[]; onOpenFile: (p: string) => void; onZoom: (p: string) => void }) {
  const [open, toggle] = useDetail();
  const counts = new Map<string, number>();
  files.forEach((f) => counts.set(f.kind, (counts.get(f.kind) ?? 0) + 1));
  const order = ["image", "deck", "pdf", "report", "table", "notebook", "file"];
  const summary = order.filter((k) => counts.has(k)).map((k) => `${counts.get(k)} ${KIND_WORD[k]![counts.get(k) === 1 ? 0 : 1]}`).join(" · ");
  const sorted = [...files].sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind));
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-sunken/45">
      <button type="button" onClick={toggle} aria-expanded={open} className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[12.5px] hover:bg-sunken">
        <ChevronRight className={cn("size-3 shrink-0 text-faint transition-transform", open && "rotate-90")} />
        <Paperclip className="size-3.5 shrink-0 text-faint" />
        <span className="font-medium text-fg">{files.length} {files.length === 1 ? "file" : "files"}</span>
        <span className="min-w-0 flex-1 truncate text-muted">{summary}</span>
        <span className="shrink-0 text-[11.5px] text-faint">{open ? "Hide" : "Show"}</span>
      </button>
      {open && <ul className="max-h-[340px] overflow-y-auto border-t border-line/70 py-1">{sorted.map((a) => <FileRow key={a.path} a={a} onOpenFile={onOpenFile} onZoom={onZoom} />)}</ul>}
    </div>
  );
}

const SIZE_LABEL = { quick: "quick question", analysis: "analysis", build: "build" } as const;
const LOOSE_CHARTS = 2;        // charts the answer did not embed: the newest few are still shown, the rest are in the fold

const TurnView = memo(function TurnView({ turn, live, onOpenFile, onZoom }: {
  turn: Turn; live: boolean; onOpenFile: (p: string) => void; onZoom: (p: string) => void;
}) {
  const ended = !!turn.end;
  const running = live && !ended;
  const segs = useMemo(() => segments(turn, running), [turn, running]);
  const answer = segs.filter((s) => s.kind === "prose").map((s) => (s as { text: string }).text).join("\n\n");
  const lastWork = segs.map((s) => s.kind).lastIndexOf("work");
  const lastProse = segs.map((s) => s.kind).lastIndexOf("prose");
  // Charts belong where the answer discusses them. When it embedded none, the newest ones are shown under it, so a
  // chart is never one click away from a reader who was promised one.
  const embedded = useMemo(() => new Set(embeddedImages(answer)), [answer]);
  const loose = embedded.size === 0 ? turn.artifacts.filter((a) => a.kind === "image").slice(-LOOSE_CHARTS) : [];
  return (
    <section aria-label={`Turn ${turn.number}`} className="space-y-3.5">
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-accent-soft px-3.5 py-2 text-[14.5px] leading-relaxed text-fg">
          {(turn.attachments?.length ?? 0) > 0 && (
            <div className={cn("flex flex-wrap gap-1.5", turn.text && "mb-1.5")}>
              {turn.attachments!.map((a) => (
                <button key={a.path} type="button" onClick={() => onOpenFile(a.path)} title={`Open ${a.path}`}
                  className="flex max-w-full items-center gap-1.5 rounded-md border border-accent/25 bg-surface/70 px-1.5 py-0.5 text-[12px] hover:border-accent">
                  <AttachIcon mode={a.mode} className="text-accent" /><span className="truncate font-medium">{a.name}</span><span className="shrink-0 text-faint">{attachedAs({ mode: a.mode as "file", tables: [], parts: null, pages: null })}</span>
                </button>
              ))}
            </div>
          )}
          {turn.text && <div className="whitespace-pre-wrap">{turn.text}</div>}
        </div>
      </div>
      {segs.map((s, i) =>
        s.kind === "work" ? <WorkGroup key={s.key} steps={s.steps} sub={s.sub} live={running && i === lastWork && i === segs.length - 1} turnEnded={ended} onOpenFile={onOpenFile} />
        : s.kind === "prose" ? <Markdown key={s.key} text={s.text} streaming={s.streaming} answer={i === lastProse} />
        : s.kind === "notice" ? <NoticeRow key={s.key} n={s.n} />
        : s.kind === "approval" ? <ApprovalCard key={s.key} a={s.a} compact />
        : <div key={s.key} role="alert" className="flex items-start gap-2 rounded-md border border-err/30 bg-err-soft px-3 py-2 text-[12.5px] text-err">
            <CircleAlert className="mt-0.5 size-3.5 shrink-0" /><span className="break-words">{s.text}</span></div>)}
      {running && segs.length === 0 && <div className="flex items-center gap-2 text-[12.5px] text-muted"><Spinner className="text-accent" /><span className="shimmer">Starting the analyst…</span></div>}
      {loose.length > 0 && (
        <div className={cn("grid gap-2.5", loose.length > 1 ? "sm:grid-cols-2" : "grid-cols-1")}>
          {loose.map((a) => <FigureCard key={a.path} a={a} onOpenFile={onOpenFile} onZoom={onZoom} />)}
        </div>
      )}
      {turn.artifacts.length > 0 && <FilesFold files={turn.artifacts} onOpenFile={onOpenFile} onZoom={onZoom} />}
      {turn.end && (
        <footer className="space-y-2">
          {turn.end.status === "error" && (
            <div role="alert" className="flex items-start gap-2 rounded-md border border-err/30 bg-err-soft px-3 py-2 text-[12.5px] text-err">
              <CircleAlert className="mt-0.5 size-3.5 shrink-0" /><span className="break-words">{turn.end.error ?? "The turn failed."}</span>
            </div>
          )}
          {turn.end.status === "stopped" && turn.end.error && (
            <div className="flex items-start gap-2 text-[12.5px] leading-snug text-warn">
              <AlertTriangle className="mt-[2px] size-3.5 shrink-0" /><span className="break-words">{turn.end.error}</span>
            </div>
          )}
          <div className="group flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11.5px] text-faint">
            {turn.end.status === "stopped" && <Badge tone="warn"><Square className="size-2.5" />Stopped</Badge>}
            {turn.end.status === "error" && <Badge tone="err">Failed</Badge>}
            <span>{fmtDuration(turn.end.wall_s)}</span>
            <span aria-hidden>·</span>
            <span>{turn.end.stats.tool_calls} {turn.end.stats.tool_calls === 1 ? "step" : "steps"}</span>
            <span aria-hidden>·</span>
            <span title={`${turn.end.stats.requests} model calls`}>{fmtTokens(turn.end.stats.output_tokens)} tokens written</span>
            {turn.model && <><span aria-hidden>·</span><span title={turn.model.kind === "cloud" ? `A cloud model at ${turn.model.provider ?? "its provider"}` : "A model on this computer"}>{turn.model.name}</span></>}
            {turn.model?.harness && <><span aria-hidden>·</span><span title="The agent harness that ran this turn">{turn.model.harness}</span></>}
            {(turn.end.stats.cost_usd ?? 0) > 0 && <><span aria-hidden>·</span><span title="What this answer cost at the model's prices">{fmtUsd(turn.end.stats.cost_usd)}</span></>}
            {turn.size && <><span aria-hidden>·</span><span title="How the request was sized before work began">treated as {turn.size === "quick" ? "a" : turn.size === "analysis" ? "an" : "a"} {SIZE_LABEL[turn.size]}</span></>}
            {answer.trim() && <CopyButton text={answer} className="touch-show ml-auto opacity-0 focus:opacity-100 group-hover:opacity-100" />}
          </div>
        </footer>
      )}
    </section>
  );
});

export function Lightbox({ path, onClose }: { path: string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div role="dialog" aria-modal="true" aria-label={path} onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-6">
      <img src={api.rawUrl(path)} alt={path} className="max-h-full max-w-full rounded-lg bg-white shadow-2xl" onClick={(e) => e.stopPropagation()} />
      <button type="button" aria-label="Close" onClick={onClose} className="absolute right-4 top-4 rounded-full bg-black/60 p-2 text-white hover:bg-black"><X className="size-5" /></button>
    </div>
  );
}

export type Waiting = { id: string; text: string; position: number };

/** A message that waits for the running turn (here or in another chat) to end. */
function QueuedBubble({ q, onCancel }: { q: Waiting; onCancel: (id: string) => void }) {
  return (
    <div className="flex flex-col items-end gap-1">
      <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md border border-dashed border-line-strong bg-sunken/60 px-3.5 py-2 text-[14.5px] leading-relaxed text-muted">{q.text}</div>
      <div className="flex items-center gap-2 text-[11.5px] text-faint">
        <Clock className="size-3" />
        {q.position === 1 ? "Waiting: next in line" : `Waiting: ${q.position - 1} ${q.position === 2 ? "message" : "messages"} ahead`}
        <button type="button" onClick={() => onCancel(q.id)} className="font-medium text-muted hover:text-err">Cancel</button>
      </div>
    </div>
  );
}

/** The conversation. Follows new output while the reader is at the bottom; stops following when they scroll up. */
export function Transcript({ state, live, onOpenFile, empty, detail, waiting = [], onCancelWaiting }: {
  state: TranscriptState; live: boolean; onOpenFile: (p: string) => void; empty: React.ReactNode; detail: DetailMode;
  waiting?: Waiting[]; onCancelWaiting?: (id: string) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const [follow, setFollow] = useState(true);
  const [zoom, setZoom] = useState<string | null>(null);
  const actions = useMemo(() => ({ onZoom: setZoom, onOpenFile }), [onOpenFile]);

  const blank = state.turns.length === 0 && waiting.length === 0;
  const isBlank = useRef(blank);
  isBlank.current = blank;
  const onScroll = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    setFollow(isBlank.current || el.scrollHeight - el.scrollTop - el.clientHeight < 80);
  }, []);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && follow) el.scrollTop = blank ? 0 : el.scrollHeight;      // a chat with nothing in it shows its welcome from the top
  }, [state, follow, waiting.length, blank]);
  // the task dock below grows and shrinks: keep the latest line in view when the room for the transcript changes
  const following = useRef(follow);
  following.current = follow;
  useEffect(() => {
    const el = scroller.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { if (following.current && !isBlank.current) el.scrollTop = el.scrollHeight; });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const jump = () => { const el = scroller.current; if (el) { el.scrollTo({ top: el.scrollHeight, behavior: "smooth" }); setFollow(true); } };

  return (
    <DetailContext.Provider value={detail}>
     <MarkdownActions.Provider value={actions}>
      <div className="relative min-h-0 flex-1">
        <div ref={scroller} onScroll={onScroll} className="h-full overflow-y-auto">
          <div className="mx-auto w-full max-w-[820px] space-y-8 px-3.5 pb-8 pt-4 sm:px-5 sm:pt-6">
            {state.orphans.map((n) => <NoticeRow key={n.seq} n={n} />)}
            {blank ? empty : state.turns.map((t, i) => (
              <TurnView key={t.number} turn={t} live={live && i === state.turns.length - 1} onOpenFile={onOpenFile} onZoom={setZoom} />
            ))}
            {waiting.map((q) => <QueuedBubble key={q.id} q={q} onCancel={(id) => onCancelWaiting?.(id)} />)}
          </div>
        </div>
        {!follow && state.turns.length > 0 && (
          <button type="button" onClick={jump}
            className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-line-strong bg-raised px-3 py-1.5 text-[12.5px] font-medium text-fg shadow-lg hover:bg-sunken">
            <ArrowDown className="size-3.5" />{live ? "Follow latest" : "Jump to latest"}
          </button>
        )}
        {zoom && <Lightbox path={zoom} onClose={() => setZoom(null)} />}
      </div>
     </MarkdownActions.Provider>
    </DetailContext.Provider>
  );
}
