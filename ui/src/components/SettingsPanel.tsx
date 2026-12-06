// Settings the user may change, the permissions they have given, and the small decision models.
import { Check, ChevronDown, Puzzle, RefreshCw, Search, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Decision, type Plugin, type RemoteStatus, type Settings, type Status } from "../api";
import { Badge, Button, cn, ErrorNote, fieldCls, fmtAge, IconButton, inputCls, SectionTitle, Spinner, Toggle } from "../ui";
import { Markdown } from "./Markdown";
import { errText, PanelHeader, useLoad } from "./panel";
import { usePrefs, ZOOMS } from "../prefs";

type Spec = {
  key: string; label: string; help?: string; kind: "bool" | "int" | "choice" | "text" | "list";
  options?: [string, string][]; unit?: string; min?: number; placeholder?: string;
};
const GROUPS: { title: string; note?: string; specs: Spec[] }[] = [
  { title: "Display", specs: [
    { key: "ui_expand_details", label: "Show the work expanded", kind: "bool", help: "Off: thinking, commands, code and output are folded into one line each until you open them." },
  ] },
  { title: "Keeping a turn on track", note: "These stop a turn that runs away, repeats itself or waits on a command that never returns.", specs: [
    { key: "size_requests", label: "Size each request first", kind: "bool", help: "A quick question gets tighter limits than a build. The limits below are for a full analysis." },
    { key: "thinking_budget_tokens", label: "Thinking per response", kind: "int", unit: "tokens", min: -1, help: "How long the model may deliberate before it acts. −1 removes the limit. Applies when the runtime next starts." },
    { key: "turn_checkin_minutes", label: "Ask it to wrap up after", kind: "int", unit: "min", min: 0 },
    { key: "turn_max_minutes", label: "Stop a turn after", kind: "int", unit: "min", min: 0, help: "0 means no limit." },
    { key: "tool_max_seconds", label: "End one command after", kind: "int", unit: "s", min: 0 },
    { key: "stall_seconds", label: "Stop when nothing happens for", kind: "int", unit: "s", min: 0 },
    { key: "nudge_tool_calls", label: "Remind it of the goal after", kind: "int", unit: "steps", min: 0 },
    { key: "max_tool_calls", label: "Stop a turn after", kind: "int", unit: "steps", min: 0 },
    { key: "loop_repeat_limit", label: "Same command, same result", kind: "int", unit: "times", min: 2, help: "Then it is told it is repeating itself; at twice this the turn is wound down." },
  ] },
  { title: "The web", note: "Searches and pages go through the gateway on this computer. The analyst's sandbox itself has no internet access, and nothing that names a connection can be sent out.", specs: [
    { key: "web_access", label: "Web lookups", kind: "choice", options: [["on", "Search and read public pages"], ["allowlist", "Only the sites listed below"], ["off", "Off"]] },
    { key: "web_allow_domains", label: "Listed sites", kind: "list", placeholder: "duckdb.org\nlearn.microsoft.com", help: "One domain per line. Used when lookups are limited to listed sites." },
    { key: "web_search_engine", label: "Search engine", kind: "choice", options: [["auto", "Automatic (first that answers)"], ["duckduckgo", "DuckDuckGo"], ["bing", "Bing results (through Yahoo)"], ["brave", "Brave"], ["mojeek", "Mojeek"]] },
    { key: "web_max_requests_per_turn", label: "Requests per turn, at most", kind: "int", unit: "requests", min: 0 },
  ] },
  { title: "Reading images", specs: [
    { key: "vision", label: "Let the model look at images", kind: "choice", options: [["auto", "On, when the vision part is installed"], ["off", "Off"]],
      help: "Charts, PDF pages and Power BI captures. The vision part runs on the processor, so it takes no video memory from the model. Applies when the runtime next starts." },
  ] },
  { title: "What is known about the data", specs: [
    { key: "profile_on_start", label: "Measure new tables in the background", kind: "bool", help: "After start, reads a sample (up to 50,000 rows) of each table that has not been measured, so the analyst knows what its columns hold before the first question. Off: a table is measured the first time it is used." },
    { key: "schema_ttl_hours", label: "Re-read table lists after", kind: "int", unit: "hours", min: 0 },
    { key: "profile_ttl_hours", label: "Re-measure a table after", kind: "int", unit: "hours", min: 0, help: "A table is also re-measured when its row count or columns change." },
  ] },
  { title: "Memory", specs: [
    { key: "memory_auto_summary", label: "Summarise finished chats", kind: "bool", help: "A short summary is kept for later chats that start with “facts and recent chats”." },
  ] },
  { title: "Attached files and the knowledge base", note: "A short attached text goes to the analyst in full with your message. A long one is cut into parts and made searchable, so only the passages that matter are read.", specs: [
    { key: "attach_inline_chars", label: "Read in full up to", kind: "int", unit: "characters", min: 0, help: "Longer documents are made searchable instead." },
    { key: "attach_max_mb", label: "Largest file", kind: "int", unit: "MB", min: 1 },
    { key: "kb_results", label: "Passages a search returns", kind: "int", unit: "passages", min: 1 },
    { key: "embedding", label: "Meaning is measured by", kind: "choice", options: [["auto", "The best available here"], ["minilm", "A small model on this computer"], ["hash", "Word statistics only (no model)"], ["endpoint", "An embeddings server (below)"]],
      help: "Runs on this computer unless you name a server. Changing it applies to documents added from now on; “read again” in a collection re-indexes the rest." },
    { key: "embedding_endpoint", label: "Embeddings server", kind: "text", placeholder: "http://localhost:11434/v1" },
    { key: "embedding_model", label: "Its model", kind: "text", placeholder: "nomic-embed-text" },
    { key: "vector_store", label: "Vectors are kept in", kind: "choice", options: [["auto", "Chroma when installed"], ["chroma", "Chroma"], ["builtin", "The built-in store"]] },
  ] },
  { title: "Programs on this computer", note: "What the Studio uses when it is there. Without them the files are still made; what could not be made is said in the answer.", specs: [
    { key: "office", label: "PDFs and recalculated workbooks", kind: "choice", options: [["auto", "Microsoft Office, else LibreOffice"], ["libreoffice", "LibreOffice only"], ["none", "Neither"]],
      help: "Word, PowerPoint and Excel files are written without either. A PDF of them, slide previews, and formula results stored in a workbook need one." },
    { key: "powerbi", label: "Power BI reports", kind: "choice", options: [["auto", "Power BI Desktop when installed"], ["files", "Read report files only"]],
      help: "Power BI Desktop runs on Windows. Without it reports are read from their files and dashboards are delivered as workbooks." },
  ] },
  { title: "From your phone or another computer", note: "The Studio has no login of its own, so it answers on this computer only. With Tailscale it can also be opened from your other devices: nothing is exposed to the internet or the local network, and only devices signed in to your own Tailscale account are let in.", specs: [
    { key: "remote_access", label: "Remote access", kind: "choice", options: [["off", "Off: this computer only"], ["tailscale", "Through Tailscale, for my account"]] },
    { key: "lan_access", label: "On this computer's network", kind: "choice", options: [["off", "Off"], ["on", "On, no login (home Wi-Fi)"]],
      help: "Devices on the same Wi-Fi or LAN open the Studio by this computer's address. There is no login: anyone on the network can use it, your data sources included. Use it on a network you trust. Takes effect when the Studio is restarted." },
  ] },
  { title: "Typed decisions", note: "Yes/no and pick-one questions over many rows (da decide). Empty: the loaded model answers them. A Jev-compatible server (for example Ollaya on localhost) can take them over.", specs: [
    { key: "decision_endpoint", label: "Decision server", kind: "text", placeholder: "http://localhost:11435" },
    { key: "decision_model", label: "Its model", kind: "text", placeholder: "decider" },
  ] },
];

function Row({ spec, value, onSave }: { spec: Spec; value: Settings[string]; onSave: (v: Settings[string]) => Promise<void> }) {
  const asText = (v: Settings[string]) => (Array.isArray(v) ? v.join("\n") : v === null || v === undefined ? "" : String(v));
  const [draft, setDraft] = useState(asText(value));
  const [state, setState] = useState<"idle" | "saved" | string>("idle");
  useEffect(() => setDraft(asText(value)), [value]);
  const save = async (v: Settings[string]) => {
    try { await onSave(v); setState("saved"); setTimeout(() => setState("idle"), 1400); } catch (e) { setState(errText(e)); }
  };
  const commit = () => { if (draft !== asText(value)) void save(spec.kind === "int" ? Number(draft) : spec.kind === "list" ? draft.split(/[\n,]+/).map((x) => x.trim()).filter(Boolean) : draft.trim()); };
  const id = `set-${spec.key}`;
  return (
    <div className="py-1.5">
      <div className="flex items-center gap-2">
        <label htmlFor={id} className="min-w-0 flex-1 text-[12.5px] text-fg">{spec.label}</label>
        {state === "saved" && <Check className="size-3.5 text-ok" aria-label="Saved" />}
        {spec.kind === "bool" && <Toggle checked={Boolean(value)} onChange={(v) => void save(v)} label={spec.label} />}
        {spec.kind === "int" && (
          <span className="flex shrink-0 items-center gap-1.5">
            <input id={id} type="number" min={spec.min} value={draft} onChange={(e) => setDraft(e.target.value)} onBlur={commit}
              onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} className={cn(fieldCls, "h-7 w-20 text-right tabular-nums")} />
            <span className="w-14 text-[11.5px] text-faint">{spec.unit}</span>
          </span>
        )}
        {spec.kind === "choice" && (
          <select id={id} value={String(value ?? "")} onChange={(e) => void save(e.target.value)} className={cn(fieldCls, "h-7 w-[210px] shrink-0")}>
            {spec.options!.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        )}
        {spec.kind === "text" && <input id={id} value={draft} placeholder={spec.placeholder} spellCheck={false} onChange={(e) => setDraft(e.target.value)} onBlur={commit}
          onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} className={cn(fieldCls, "h-7 w-[210px] shrink-0 font-mono text-[12px]")} />}
      </div>
      {spec.kind === "list" && <textarea id={id} rows={3} value={draft} placeholder={spec.placeholder} spellCheck={false} onChange={(e) => setDraft(e.target.value)} onBlur={commit}
        className={cn(inputCls, "mt-1 h-auto py-1.5 font-mono text-[12px]")} />}
      {spec.help && <p className="mt-0.5 text-[11.5px] leading-snug text-faint">{spec.help}</p>}
      {state !== "idle" && state !== "saved" && <p className="mt-0.5 text-[11.5px] text-err">{state}</p>}
    </div>
  );
}

const GRANT_KIND: Record<string, string> = { pbi_report: "Open a Power BI report", pbi_attach: "Read an open Power BI report", schedule: "Scheduled run", decision_live: "Decision model answers by itself" };

function Grants() {
  const g = useLoad(() => api.grants(), []);
  if (!g.data || g.data.length === 0) {
    return <p className="text-[12px] leading-snug text-muted">Nothing yet. When the analyst needs your permission (to open one of your Power BI reports, to switch on a schedule) and you allow it, it is listed here and can be taken back.</p>;
  }
  return (
    <ul className="overflow-hidden rounded-md border border-line bg-surface">
      {g.data.map((x) => (
        <li key={`${x.kind}:${x.key}`} className="flex items-center gap-2 border-b border-line/60 px-2.5 py-1.5 last:border-0">
          <ShieldCheck className="size-3.5 shrink-0 text-ok" />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[12.5px] text-fg">{GRANT_KIND[x.kind] ?? x.kind}</span>
            <span className="block truncate text-[11.5px] text-faint">{x.note || x.key} · {fmtAge(x.at)}</span>
          </span>
          <IconButton label="Take this permission back" className="size-6" onClick={() => { void api.revokeGrant(x.kind, x.key).then(g.reload); }}><Trash2 className="size-3" /></IconButton>
        </li>
      ))}
    </ul>
  );
}

/** Under the remote-access switch: the address to open on the phone, or what is missing. */
function RemoteInfo({ mode }: { mode: string }) {
  const [r, setR] = useState<RemoteStatus | null>(null);
  useEffect(() => { let live = true; api.remote().then((x) => { if (live) setR(x); }, () => undefined); return () => { live = false; }; }, [mode]);
  if (!r || mode !== "tailscale") return null;
  if (r.tailscale !== "running") {
    return <p className="mt-1 text-[12px] leading-snug text-warn">Tailscale is {r.tailscale} on this computer. Open Tailscale and sign in; the address appears here.</p>;
  }
  return (
    <div className="mt-1.5 rounded-md border border-line bg-surface px-2.5 py-2 text-[12px] leading-snug text-muted">
      <div>Open this on a device signed in to <span className="text-fg">{r.account}</span> in Tailscale:</div>
      {r.urls.slice(0, 1).map((u) => <div key={u} className="mt-1 select-all break-all font-mono text-[12.5px] text-accent">{u}</div>)}
      <div className="mt-1.5">Use the name, not the number ({r.ip}): Tailscale forwards by name. It forwards once you have run, on this computer:</div>
      <div className="mt-1 select-all break-all font-mono text-[11.5px] text-fg">{r.serve}</div>
    </div>
  );
}

function LanInfo({ mode }: { mode: string }) {
  const [r, setR] = useState<RemoteStatus | null>(null);
  useEffect(() => { let live = true; api.remote().then((x) => { if (live) setR(x); }, () => undefined); return () => { live = false; }; }, [mode]);
  if (!r?.lan || mode !== "on") return null;
  if (!r.lan.urls.length) return <p className="mt-1 text-[12px] leading-snug text-warn">This computer has no network address right now. Connect it to the Wi-Fi; the address appears here.</p>;
  return (
    <div className="mt-1.5 rounded-md border border-line bg-surface px-2.5 py-2 text-[12px] leading-snug text-muted">
      <div>Open this on a device on the same network:</div>
      {r.lan.urls.slice(0, 2).map((u) => <div key={u} className="mt-1 select-all break-all font-mono text-[12.5px] text-accent">{u}</div>)}
      <div className="mt-1.5">If it does not open, restart the Studio (it listens on the network from its next start), and allow port {r.lan.port} in the firewall for private networks.</div>
    </div>
  );
}

function DecisionCard({ d, onChanged }: { d: Decision; onChanged: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [report, setReport] = useState<string | null>(null);
  const act = async (a: "train" | "live" | "shadow" | "record") => { setBusy(a); setMsg(null); try { await api.decisionAction(d.name, a); onChanged(); } catch (e) { setMsg(errText(e)); } finally { setBusy(null); } };
  const tone = d.mode === "live" ? "ok" : d.mode === "shadow" ? "info" : "neutral";
  const word = d.mode === "live" ? "answers by itself" : d.mode === "shadow" ? "being checked" : "learning";
  return (
    <li className="rounded-md border border-line bg-surface p-2.5">
      <div className="flex items-center gap-1.5">
        <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] font-semibold text-fg">{d.name}</span>
        <Badge tone={tone}>{word}</Badge>
      </div>
      <p className="mt-0.5 line-clamp-2 text-[12px] leading-snug text-muted">{d.question}</p>
      <p className="mt-1 text-[11.5px] text-faint">
        {d.answers.join(" | ")} · {d.recorded} answers recorded
        {d.shadow_agreement != null && ` · agrees with the large model on ${(d.shadow_agreement * 100).toFixed(0)}% of ${d.counts.shadow_n ?? 0}`}
        {d.model?.coverage != null && ` · would answer about ${(d.model.coverage * 100).toFixed(0)}% itself`}
      </p>
      {d.mode !== "live" && d.blockers.length > 0 && <p className="mt-1 text-[11.5px] leading-snug text-warn">Before it can answer by itself: {d.blockers.join("; ")}.</p>}
      <div className="mt-2 flex flex-wrap gap-1.5">
        <Button size="sm" busy={busy === "train"} disabled={busy !== null} onClick={() => void act("train")}>{d.model ? "Train again" : "Train"}</Button>
        {d.mode === "shadow" && <Button size="sm" variant="primary" busy={busy === "live"} disabled={busy !== null || !d.ready} onClick={() => void act("live")}>Let it answer</Button>}
        {d.mode === "live" && <Button size="sm" busy={busy === "shadow"} disabled={busy !== null} onClick={() => void act("shadow")}>Back to checking</Button>}
        {d.model && <Button size="sm" variant="ghost" onClick={() => { if (report !== null) setReport(null); else void api.decisionReport(d.name).then(setReport, (e) => setMsg(errText(e))); }}>{report !== null ? "Hide report" : "Audit report"}</Button>}
      </div>
      {msg && <p className="mt-1.5 text-[12px] text-err">{msg}</p>}
      {report !== null && <div className="mt-2 max-h-80 overflow-auto rounded border border-line bg-bg p-2.5"><Markdown text={report} /></div>}
    </li>
  );
}

/** Extensions: code the user chose to add. Nothing runs until it is switched on here; changed code is held back. */
function Extensions() {
  const p = useLoad(() => api.plugins(), []);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const act = (id: string, fn: () => Promise<unknown>) => { setBusy(id); setError(null); fn().then(p.reload, (e) => setError(errText(e))).finally(() => setBusy(null)); };
  const adds = (x: Plugin) => {
    const v = x.provides, parts: string[] = [];
    if (v.connectors.length) parts.push(`${v.connectors.length} source type${v.connectors.length === 1 ? "" : "s"}`);
    if (v.commands.length) parts.push(`commands: ${v.commands.slice(0, 4).join(", ")}`);
    if (v.skills.length) parts.push(`recipes: ${v.skills.slice(0, 4).join(", ")}`);
    if (v.themes.length) parts.push(`deck themes: ${v.themes.join(", ")}`);
    if (v.guides.length && !parts.length) parts.push(`${v.guides.length} guide${v.guides.length === 1 ? "" : "s"}`);
    return parts.join(" · ");
  };
  return (
    <section>
      <SectionTitle action={<IconButton label="Look for extensions again" onClick={() => act("reload", () => api.reloadPlugins())}>{busy === "reload" ? <Spinner /> : <RefreshCw className="size-3.5" />}</IconButton>}>Extensions</SectionTitle>
      <p className="mb-2 text-[12px] leading-snug text-muted">
        Plugins add source types, commands, analysis recipes and deck themes. An extension is code that runs inside the Studio with its rights, so nothing
        runs until you switch it on, and one whose code changed is held back until you switch it on again. The analyst cannot add or change one.
      </p>
      {p.error && <ErrorNote>{p.error}</ErrorNote>}
      {error && <ErrorNote>{error}</ErrorNote>}
      {p.data?.plugins.length === 0 && <p className="text-[12px] text-faint">None found.</p>}
      <ul className="overflow-hidden rounded-md border border-line bg-surface empty:hidden">
        {p.data?.plugins.map((x) => (
          <li key={x.id} className="flex items-start gap-2 border-b border-line/60 px-2.5 py-2 last:border-0">
            <Puzzle className={cn("mt-0.5 size-3.5 shrink-0", x.enabled && x.loaded ? "text-ok" : "text-faint")} />
            <span className="min-w-0 flex-1">
              <span className="flex flex-wrap items-center gap-1.5">
                <span className="text-[12.5px] font-medium text-fg">{x.name}</span><span className="text-[11.5px] text-faint">{x.version}</span>
                {x.changed && <Badge tone="warn">changed: switch on again to allow it</Badge>}
                {x.enabled && x.error && <Badge tone="err">did not load</Badge>}
              </span>
              {x.description && <span className="block text-[12px] leading-snug text-muted">{x.description}</span>}
              {x.enabled && x.loaded && adds(x) && <span className="block text-[11.5px] text-faint">Adds {adds(x)}</span>}
              {x.error && <span className="block text-[11.5px] text-err">{x.error}</span>}
              <span className="block truncate font-mono text-[11px] text-faint" title={x.path}>{x.source === "package" ? "installed package" : x.path}</span>
            </span>
            {busy === x.id ? <Spinner /> : <Toggle checked={x.enabled} label={`${x.enabled ? "Switch off" : "Switch on"} ${x.name}`}
              onChange={(v) => { if (!v || confirm(`Switch on "${x.name}"?\n\nIts code will run inside the Studio with access to your data sources. Only switch on extensions you trust.`)) act(x.id, () => api.pluginAction(x.id, v ? "enable" : "disable")); }} />}
          </li>
        ))}
      </ul>
      {p.data && <p className="mt-1.5 text-[11.5px] leading-snug text-faint">Put an extension's folder in <span className="select-all font-mono text-[11px]">{p.data.folder}</span>, or install its package; start one with <span className="font-mono text-[11px]">tharavu plugins new &lt;name&gt;</span>.</p>}
    </section>
  );
}

// Groups every reader may want; the rest are folded under Advanced (and all are found by the search box).
const BASIC = new Set(["Display", "Memory", "The web", "Reading images", "From your phone or another computer"]);

/** How the Studio looks for you, kept in this browser. */
function Interface() {
  const [p, set] = usePrefs();
  const chip = (on: boolean) => cn("rounded-full border px-3 py-1 text-[12.5px]", on ? "border-accent bg-accent-soft text-fg" : "border-line text-muted hover:text-fg");
  return (
    <section>
      <SectionTitle>Interface</SectionTitle>
      <div className="space-y-3 rounded-2xl border border-line bg-surface p-3">
        <div>
          <div className="mb-1 text-[12.5px] font-medium text-fg">Panels</div>
          <div role="radiogroup" aria-label="Panels shown" className="flex flex-wrap gap-1.5">
            <button type="button" role="radio" aria-checked={p.mode === "simple"} onClick={() => set({ mode: "simple" })} className={chip(p.mode === "simple")}>Simple: the everyday ones</button>
            <button type="button" role="radio" aria-checked={p.mode === "advanced"} onClick={() => set({ mode: "advanced" })} className={chip(p.mode === "advanced")}>Everything</button>
          </div>
          <p className="mt-1 text-[11.5px] leading-snug text-faint">Simple shows Files, Knowledge, Models and Settings; the rest are one click away under More, and Ctrl+K reaches anything.</p>
        </div>
        <div>
          <div className="mb-1 text-[12.5px] font-medium text-fg">Text size</div>
          <div role="radiogroup" aria-label="Text size" className="flex flex-wrap gap-1.5">
            {ZOOMS.map((z) => <button key={z} type="button" role="radio" aria-checked={p.zoom === z} onClick={() => set({ zoom: z })} className={chip(p.zoom === z)} style={{ fontSize: `${12.5 * z}px` }}>{z === 1 ? "Normal" : z < 1 ? "Smaller" : z === 1.1 ? "Larger" : "Largest"}</button>)}
          </div>
        </div>
        <label className="flex items-center justify-between gap-3 text-[12.5px] text-fg">Less motion<Toggle checked={p.reduceMotion} onChange={(v) => set({ reduceMotion: v })} label="Less motion" /></label>
        <label className="flex items-center justify-between gap-3 text-[12.5px] text-fg">Solid panels instead of glass<Toggle checked={p.reduceTransparency} onChange={(v) => set({ reduceTransparency: v })} label="Solid panels instead of glass" /></label>
        <div className="flex items-center justify-between gap-3 border-t border-line pt-3 text-[12.5px] text-fg">
          <span>Setting up<span className="block text-[11.5px] text-faint">Your name, what fits this computer, your model and folder</span></span>
          <Button size="sm" onClick={() => void api.saveOnboarding({ done: false }).then(() => location.reload())}>Run setup again</Button>
        </div>
      </div>
    </section>
  );
}

export function SettingsPanel({ status, onChanged }: { status: Status | null; onChanged: (s: Settings) => void }) {
  const set = useLoad(() => api.settings(), []);
  const dec = useLoad(() => api.decisions(), []);
  const [values, setValues] = useState<Settings | null>(null);
  const [find, setFind] = useState("");
  const [advanced, setAdvanced] = useState(false);
  useEffect(() => { if (set.data) setValues(set.data); }, [set.data]);
  const save = async (key: string, v: Settings[string]) => { const next = await api.saveSettings({ [key]: v }); setValues(next); onChanged(next); };
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="Settings" />
      <div className="min-h-0 flex-1 space-y-5 overflow-auto p-3">
        <label className="flex h-9 items-center gap-2 rounded-xl border border-line-strong bg-surface px-3 focus-within:border-accent">
          <Search className="size-4 shrink-0 text-faint" />
          <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a setting" aria-label="Find a setting" className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-faint" />
        </label>
        {!find && <Interface />}
        {set.error && <ErrorNote>{set.error}</ErrorNote>}
        {!values && !set.error && <div className="flex justify-center py-8"><Spinner /></div>}
        {values && !find && (
          <button type="button" onClick={() => setAdvanced(!advanced)} aria-expanded={advanced}
            className="flex w-full items-center justify-between rounded-xl border border-line bg-surface px-3 py-2 text-left text-[12.5px] text-fg hover:border-accent/50">
            <span><span className="font-medium">{advanced ? "Showing every setting" : "Advanced settings"}</span><span className="block text-[11.5px] text-faint">Turn limits, data profiling, files and the knowledge base, programs, typed decisions</span></span>
            <ChevronDown className={cn("size-4 text-muted transition-transform", advanced && "rotate-180")} />
          </button>
        )}
        {values && GROUPS.filter((g) => (find ? true : advanced || BASIC.has(g.title))).map((g) => {
          const q = find.trim().toLowerCase();
          const specs = q ? g.specs.filter((s) => `${g.title} ${s.label} ${s.help ?? ""} ${s.key}`.toLowerCase().includes(q)) : g.specs;
          if (!specs.length) return null;
          return (
          <section key={g.title} className="anim-fade">
            <SectionTitle>{g.title}</SectionTitle>
            {g.note && !q && <p className="mb-1 text-[12px] leading-snug text-muted">{g.note}</p>}
            <div className="divide-y divide-line/60">
              {specs.map((s) => <Row key={s.key} spec={s} value={values[s.key] ?? null} onSave={(v) => save(s.key, v)} />)}
            </div>
            {g.title === "From your phone or another computer" && <RemoteInfo mode={String(values.remote_access ?? "off")} />}
            {g.title === "From your phone or another computer" && <LanInfo mode={String(values.lan_access ?? "off")} />}
            {g.title === "Reading images" && status && (
              <p className="mt-1 text-[11.5px] text-faint">Now: {status.vision ? "the model can look at images." : status.runtime === "running" ? "not available (the vision part is not installed, or it is switched off)." : "known once the runtime is running."}</p>
            )}
          </section>
          );
        })}
        {(advanced || find) && <Extensions />}
        <section>
          <SectionTitle>Permissions you have given</SectionTitle>
          <Grants />
        </section>
        <section>
          <SectionTitle>Decision models</SectionTitle>
          <p className="mb-2 text-[12px] leading-snug text-muted">
            A question the analyst asks again and again (“is this complaint about fees?”) can be handed to a small, fast model. It first records what the large model answers, is then checked against it, and answers by itself only once it agrees often enough and you allow it. Uncertain cases always go back to the large model.
          </p>
          {dec.error && <ErrorNote>{dec.error}</ErrorNote>}
          {dec.data?.length === 0 && <p className="text-[12px] text-faint">None yet. They appear when a named decision is used (da decide … --name).</p>}
          <ul className="space-y-2">{dec.data?.map((d) => <DecisionCard key={d.name} d={d} onChanged={dec.reload} />)}</ul>
        </section>
      </div>
    </div>
  );
}
