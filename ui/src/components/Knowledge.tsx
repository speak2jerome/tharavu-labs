// What the analyst already knows about the sources: tables, columns, profiles and notes, read once and kept.
// Shown so the user can see it, refresh it when a source changes, and add the things only they know.
import { ArrowLeft, ChevronRight, KeyRound, NotebookPen, RefreshCw, Table2, Trash2, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { api, type Knowledge, type KnownObject, type ProfileColumn } from "../api";
import { Badge, Button, cn, Empty, ErrorNote, fmtAge, fmtInt, IconButton, inputCls, Spinner } from "../ui";
import { errText, PanelHeader, PanelNote, useLoad } from "./panel";

const refOf = (o: KnownObject) => (o.conn === "files" ? `files.${o.name}` : o.ref);
const show = (v: unknown) => (v === null || v === undefined ? "" : typeof v === "number" ? v.toLocaleString("en-US", { maximumFractionDigits: 4 }) : String(v));

function ColumnRow({ c, rows }: { c: ProfileColumn; rows: number }) {
  const range = c.min !== undefined && c.min !== null ? `${show(c.min)} … ${show(c.max)}` : null;
  return (
    <li className="border-b border-line/60 px-2.5 py-1.5 last:border-0">
      <div className="flex items-baseline gap-2">
        <span className="min-w-0 truncate font-mono text-[12.5px] font-medium text-fg">{c.name}</span>
        {c.unique && <span title="Every row has a different value: a key" className="flex shrink-0 items-center gap-0.5 text-[11px] text-ok"><KeyRound className="size-3" />key</span>}
        <span className="shrink-0 font-mono text-[11px] text-faint">{c.type.toLowerCase()}</span>
        <span className="ml-auto shrink-0 text-[11.5px] tabular-nums text-muted">{fmtInt(c.distinct)} distinct{c.nulls_pct > 0 && <span className={cn(c.nulls_pct > 20 && "text-warn")}> · {c.nulls_pct}% empty</span>}</span>
      </div>
      {(range || c.top) && (
        <div className="mt-0.5 truncate text-[11.5px] text-muted">
          {range && <span className="tabular-nums">{range}{c.mean !== undefined && ` · mean ${show(c.mean)}`}</span>}
          {c.top && <span>{range && " · "}{c.top.slice(0, 6).map(([v, n]) => `${v} (${rows ? Math.round((n / rows) * 100) : 0}%)`).join(", ")}</span>}
        </div>
      )}
      {c.flags?.map((f) => <div key={f} className="mt-0.5 flex items-center gap-1 text-[11.5px] text-warn"><TriangleAlert className="size-3 shrink-0" />{f}</div>)}
    </li>
  );
}

function TableView({ o, know, onBack, onChanged }: { o: KnownObject; know: Knowledge; onBack: () => void; onChanged: () => void }) {
  const ref = refOf(o);
  const [force, setForce] = useState(0);
  const prof = useLoad(() => api.profile(ref, force > 0), [ref, force]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const notes = know.notes.filter((n) => n.ref === ref.toLowerCase());
  const add = async () => {
    if (!note.trim()) return;
    setBusy(true); setError(null);
    try { await api.addNote(ref, note.trim()); setNote(""); onChanged(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const p = prof.data;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title={<span className="font-mono font-normal">{ref}</span>}>
        <IconButton label="Back" onClick={onBack}><ArrowLeft className="size-4" /></IconButton>
        <IconButton label="Read the table again" onClick={() => setForce((n) => n + 1)} disabled={prof.loading}><RefreshCw className={cn("size-4", prof.loading && "animate-spin")} /></IconButton>
      </PanelHeader>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
        {prof.loading && !p && <div className="flex items-center gap-2 text-[12.5px] text-muted"><Spinner />Reading the table and measuring its columns…</div>}
        {prof.error && <ErrorNote>{prof.error}</ErrorNote>}
        {p && (
          <>
            <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
              <Badge>{p.rows != null ? `${fmtInt(p.rows)} rows` : "rows unknown"}</Badge>
              <Badge>{p.profile.columns.length + p.profile.more_columns} columns</Badge>
              <Badge tone="ok">measured {fmtAge(p.profiled_at)}</Badge>
              {p.sampled && <Badge tone="warn" className="cursor-help"><span title={`Statistics come from a sample of ${fmtInt(p.profile.rows_profiled)} rows`}>from a sample</span></Badge>}
              {p.profile.keys.length > 0 && <Badge tone="info"><KeyRound className="size-2.5" />{p.profile.keys.join(", ")}</Badge>}
            </div>
            <ul className="overflow-hidden rounded-md border border-line bg-surface">
              {p.profile.columns.map((c) => <ColumnRow key={c.name} c={c} rows={p.profile.rows_profiled} />)}
            </ul>
            {p.profile.more_columns > 0 && <p className="text-[11.5px] text-faint">{p.profile.more_columns} more columns are not measured.</p>}
          </>
        )}
        <section>
          <h3 className="mb-1.5 flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-faint"><NotebookPen className="size-3" />Notes the analyst reads</h3>
          {notes.length === 0 && <p className="mb-2 text-[12px] leading-snug text-muted">Nothing yet. Write down what the data does not say by itself: what a status code means, which rows to leave out, how a measure is defined.</p>}
          <ul className="mb-2 space-y-1">
            {notes.map((n) => (
              <li key={n.id} className="group flex items-start gap-2 rounded-md border border-line bg-surface px-2.5 py-1.5 text-[12.5px]">
                <span className="min-w-0 flex-1 text-fg">{n.column && <span className="mr-1 font-mono text-[12px] text-accent">{n.column}:</span>}{n.text}
                  <span className="ml-2 text-[11px] text-faint">{n.by === "user" ? "you" : "the analyst"} · {fmtAge(n.at)}</span></span>
                <IconButton label="Delete this note" className="touch-show size-6 opacity-0 focus:opacity-100 group-hover:opacity-100" onClick={() => { void api.deleteNote(n.id).then(onChanged); }}><Trash2 className="size-3" /></IconButton>
              </li>
            ))}
          </ul>
          <form onSubmit={(e) => { e.preventDefault(); void add(); }} className="flex gap-2">
            <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="status = 'R' means reversed: leave those rows out" aria-label="New note" className={inputCls} />
            <Button type="submit" size="md" busy={busy} disabled={!note.trim()}>Add</Button>
          </form>
          {error && <p className="mt-1 text-[12px] text-err">{error}</p>}
        </section>
      </div>
    </div>
  );
}

export function KnowledgeView({ refreshKey }: { refreshKey: number }) {
  const know = useLoad(() => api.knowledge(), [refreshKey]);
  const [open, setOpen] = useState<KnownObject | null>(null);
  const [closed, setClosed] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const bySource = useMemo(() => {
    const g: Record<string, KnownObject[]> = {};
    know.data?.objects.forEach((o) => (g[o.conn] ??= []).push(o));
    return g;
  }, [know.data]);
  const refresh = async (conn?: string) => {
    setBusy(conn ?? "*"); setError(null);
    try { await api.refreshKnowledge(conn); know.reload(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  };
  if (open && know.data) return <TableView o={open} know={know.data} onBack={() => setOpen(null)} onChanged={know.reload} />;
  const total = know.data?.objects.length ?? 0;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelNote>
        The analyst reads each source's tables and columns once and keeps them, so it does not look them up again in every chat.
        Refresh after a source changes. {total > 0 && <span className="text-fg">{total} tables known.</span>}
        <button type="button" onClick={() => void refresh()} disabled={busy !== null} className="ml-1 font-medium text-accent hover:underline disabled:opacity-50">
          {busy === "*" ? "Reading all sources…" : "Refresh all"}
        </button>
      </PanelNote>
      <div className="min-h-0 flex-1 overflow-auto">
        {(know.error || error) && <div className="p-3"><ErrorNote>{know.error ?? error}</ErrorNote></div>}
        {know.loading && !know.data && <div className="flex justify-center py-8"><Spinner /></div>}
        {know.data && know.data.sources.length === 0 && (
          <Empty icon={<Table2 className="size-7" />} title="No sources yet">Add a connection, or drop files into <span className="font-mono">data/</span>. What they hold appears here.</Empty>
        )}
        {know.data?.sources.map((s) => {
          const objs = bySource[s.conn] ?? [];
          const shut = closed[s.conn];
          return (
            <section key={s.conn} className="border-b border-line/70">
              <div className="flex items-center gap-1.5 px-3 py-1.5">
                <button type="button" onClick={() => setClosed((c) => ({ ...c, [s.conn]: !shut }))} aria-expanded={!shut} className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
                  <ChevronRight className={cn("size-3.5 shrink-0 text-faint transition-transform", !shut && "rotate-90")} />
                  <span className="truncate font-mono text-[13px] font-semibold text-fg">{s.conn}</span>
                  <span className="shrink-0 text-[11.5px] text-faint">{objs.length ? `${objs.length} table${objs.length === 1 ? "" : "s"}` : ""}{s.listed_at ? ` · read ${fmtAge(s.listed_at)}` : objs.length ? "" : "not read yet"}</span>
                </button>
                <IconButton label={`Read ${s.conn} again`} onClick={() => void refresh(s.conn)} disabled={busy !== null}><RefreshCw className={cn("size-3.5", busy === s.conn && "animate-spin")} /></IconButton>
              </div>
              {!shut && objs.length > 0 && (
                <ul className="pb-1.5">
                  {objs.map((o) => (
                    <li key={o.ref}>
                      <button type="button" onClick={() => setOpen(o)} className="flex w-full items-center gap-2 py-1 pl-8 pr-3 text-left hover:bg-sunken/70">
                        <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-fg">{o.conn === "files" ? o.name : [o.schema, o.name].filter(Boolean).join(".")}</span>
                        {o.profiled_at && <span className="size-1.5 shrink-0 rounded-full bg-ok" title={`Columns measured ${fmtAge(o.profiled_at)}`} />}
                        <span className="shrink-0 text-[11.5px] tabular-nums text-faint">{o.columns ? `${o.columns.length} cols` : ""}</span>
                        <span className="w-20 shrink-0 text-right text-[11.5px] tabular-nums text-muted">{o.rows != null ? `${o.approx ? "~" : ""}${fmtInt(o.rows)}` : ""}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}
