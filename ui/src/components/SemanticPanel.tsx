// The semantic layer: the business's own definitions. Metrics, dimensions, datasets, calculations and rules, in two
// spaces: yours, and the ones the analyst proposed. Every change is a version; a metric can be tried on the spot.
import { ArrowLeft, Check as CheckIcon, Download, FileUp, History, Play, Plus, Ruler, Search, Trash2, Undo2, UserCheck } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type SemBody, type SemDefinition, type SemDetail, type SemKind, type SemResult, type SemSpace, type SemState } from "../api";
import { Badge, Button, cn, Empty, ErrorNote, fieldCls, fmtAge, IconButton, inputCls, SectionTitle, Spinner } from "../ui";
import { DataTable } from "./DataTable";
import { Field } from "./dialog";
import { errText, PanelHeader, PanelNote, useLoad } from "./panel";

const KIND: Record<SemKind, { one: string; many: string; tone: "accent" | "info" | "ok" | "warn" | "neutral"; help: string }> = {
  metric: { one: "Metric", many: "Metrics", tone: "accent", help: "A number: an aggregate over one dataset, or a formula over other metrics." },
  dimension: { one: "Dimension", many: "Dimensions", tone: "info", help: "Something to group or filter by: a column or an expression of a dataset." },
  dataset: { one: "Dataset", many: "Datasets", tone: "ok", help: "A table metrics are computed over, and how it joins to others." },
  calc: { one: "Calculation", many: "Calculations", tone: "warn", help: "A reusable per-row formula with arguments, callable in SQL." },
  rule: { one: "Rule", many: "Rules", tone: "neutral", help: "A business rule in words that the analyst must follow." },
};
const mono = cn(inputCls, "h-auto py-1.5 font-mono text-[12px] leading-relaxed");
const text = (v: unknown) => (v == null ? "" : Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v, null, 1) : String(v));

type Draft = { name: string; kind: SemKind; space: SemSpace; domain: string; note: string; f: Record<string, string>; mode: "aggregate" | "formula" };

function toDraft(d: SemDefinition | null, kind: SemKind, space: SemSpace): Draft {
  const b = d?.body ?? {};
  const f: Record<string, string> = {};
  for (const [k, v] of Object.entries(b)) f[k] = k === "joins" ? (v as { to: string; on: string }[]).map((j) => `${j.to}: ${j.on}`).join("\n") : text(v);
  return { name: d?.name ?? "", kind: d?.kind ?? kind, space: d?.space ?? space, domain: d?.domain ?? "", note: "", f, mode: b.formula ? "formula" : "aggregate" };
}

function toBody(dr: Draft, keep: SemBody): SemBody {
  const f = dr.f, out: SemBody = {};
  const put = (k: string, v?: unknown) => { const x = v === undefined ? (f[k] ?? "").trim() : v; if (x !== "" && x != null) out[k] = x; };
  ["label", "description"].forEach((k) => put(k));
  if (f.synonyms?.trim()) out.synonyms = f.synonyms.split(/[,;]\s*/).map((s) => s.trim()).filter(Boolean);
  if (dr.kind === "metric") {
    if (dr.mode === "formula") put("formula"); else { put("dataset"); put("expr"); put("filter"); }
    put("format"); put("unit");
    if (f.decimals?.trim()) out.decimals = Number(f.decimals);
  } else if (dr.kind === "dimension") { put("dataset"); put("expr"); put("type"); }
  else if (dr.kind === "dataset") {
    put("source"); put("sql"); put("time"); put("key"); put("filter");
    const joins = (f.joins ?? "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const i = l.indexOf(":"); return { to: l.slice(0, i).trim(), on: l.slice(i + 1).trim() }; });
    if (joins.length) out.joins = joins;
  } else if (dr.kind === "calc") { if (f.params?.trim()) out.params = f.params.split(/[,;\s]+/).filter(Boolean); put("expr"); put("returns"); }
  else { put("text"); put("sql"); if (f.applies_to?.trim()) out.applies_to = f.applies_to.split(/[,;]\s*/).filter(Boolean); }
  // what the form does not show (where a definition came from, its Power BI origin) travels with it unchanged
  for (const k of ["origin", "pbi", "dax", "translated", "pull", "owner", "tags", "notes"]) if (keep[k] !== undefined && out[k] === undefined) out[k] = keep[k];
  return out;
}

function Editor({ state, existing, initial, onBack, onSaved }: {
  state: SemState; existing: SemDetail | null; initial: { kind: SemKind; space: SemSpace }; onBack: () => void; onSaved: (space: SemSpace, name: string) => void;
}) {
  const [dr, setDr] = useState<Draft>(() => toDraft(existing?.definition ?? null, initial.kind, initial.space));
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [problems, setProblems] = useState<string[]>(existing?.problems ?? []);
  const [saved, setSaved] = useState(false);
  const [by, setBy] = useState<string[]>([]);
  const [result, setResult] = useState<SemResult | null>(null);
  const [showSql, setShowSql] = useState(false);
  useEffect(() => { setDr(toDraft(existing?.definition ?? null, initial.kind, initial.space)); setProblems(existing?.problems ?? []); setResult(null); }, [existing, initial.kind, initial.space]);

  const set = (k: string, v: string) => setDr((d) => ({ ...d, f: { ...d.f, [k]: v } }));
  const d = existing?.definition ?? null;
  const active = state.definitions.filter((x) => x.status === "active");
  const datasets = [...new Set(active.filter((x) => x.kind === "dataset").map((x) => x.name))].sort();
  const dims = [...new Set(active.filter((x) => x.kind === "dimension").map((x) => x.name))].sort();
  const domains = state.domains.map((x) => x.domain).filter(Boolean);
  const inp = (k: string, placeholder?: string, cls = inputCls) => <input value={dr.f[k] ?? ""} onChange={(e) => set(k, e.target.value)} placeholder={placeholder} spellCheck={false} className={cls} />;
  const area = (k: string, rows: number, placeholder?: string) => <textarea value={dr.f[k] ?? ""} onChange={(e) => set(k, e.target.value)} rows={rows} placeholder={placeholder} spellCheck={false} className={mono} />;
  const pick = (k: string, options: string[], empty: string) => (
    <select value={dr.f[k] ?? ""} onChange={(e) => set(k, e.target.value)} className={inputCls}>
      <option value="">{empty}</option>
      {options.map((o) => <option key={o} value={o}>{o}</option>)}
      {dr.f[k] && !options.includes(dr.f[k]!) && <option value={dr.f[k]}>{dr.f[k]}</option>}
    </select>
  );

  const save = async () => {
    setBusy("save"); setError(null); setSaved(false);
    try {
      const name = dr.name.trim().toLowerCase();
      const r = await api.semanticSave(dr.space, name, { kind: dr.kind, body: toBody(dr, d?.body ?? {}), domain: dr.domain.trim(), note: dr.note.trim() });
      setProblems(r.problems); setSaved(true); setTimeout(() => setSaved(false), 1600);
      onSaved(dr.space, name);
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  };
  const act = async (what: string, fn: () => Promise<unknown>, after: () => void) => { setBusy(what); setError(null); try { await fn(); after(); } catch (e) { setError(errText(e)); } finally { setBusy(null); } };
  const tryIt = async () => {
    if (!d) return;
    setBusy("try"); setError(null);
    try { setResult(await api.semanticQuery({ metrics: [d.name], by, limit: 50 })); } catch (e) { setError(errText(e)); setResult(null); } finally { setBusy(null); }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title={<span className="flex items-center gap-1.5"><IconButton label="All definitions" onClick={onBack}><ArrowLeft className="size-4" /></IconButton>
        <span className="truncate">{d ? d.label || d.name : `New ${KIND[dr.kind].one.toLowerCase()}`}</span></span>}>
        {d && <Badge tone={d.space === "user" ? "accent" : "neutral"}>{d.space === "user" ? "yours" : "the analyst's"} · v{d.version}</Badge>}
      </PanelHeader>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
        {d?.shadowed && <p className="rounded-md border border-warn/30 bg-warn-soft px-2.5 py-1.5 text-[12px] text-warn">You have a definition with this name. Yours is the one that is used.</p>}
        {!d && (
          <div className="grid grid-cols-2 gap-2">
            <Field label="Kind"><select value={dr.kind} onChange={(e) => setDr({ ...dr, kind: e.target.value as SemKind })} className={inputCls}>
              {state.kinds.map((k) => <option key={k} value={k}>{KIND[k].one}</option>)}</select></Field>
            <Field label="Name" help="Lower case, with _"><input autoFocus value={dr.name} onChange={(e) => setDr({ ...dr, name: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_") })} placeholder="net_fee_income" spellCheck={false} className={cn(inputCls, "font-mono text-[12.5px]")} /></Field>
          </div>
        )}
        {!d && <p className="-mt-1 text-[12px] leading-snug text-muted">{KIND[dr.kind].help}</p>}
        <div className="grid grid-cols-2 gap-2">
          <Field label="Readable name">{inp("label", "Net fee income")}</Field>
          <Field label="Subject area"><input value={dr.domain} onChange={(e) => setDr({ ...dr, domain: e.target.value })} list="sem-domains" placeholder="finance" className={inputCls} />
            <datalist id="sem-domains">{domains.map((x) => <option key={x} value={x} />)}</datalist></Field>
        </div>
        <Field label={dr.kind === "rule" ? "Summary (optional)" : "What it means"}>{inp("description", dr.kind === "metric" ? "Fees earned from customers, before waivers" : undefined)}</Field>

        {dr.kind === "metric" && (
          <>
            <div className="flex gap-1 rounded-md bg-sunken p-0.5 text-[12.5px]">
              {(["aggregate", "formula"] as const).map((m) => (
                <button key={m} type="button" onClick={() => setDr({ ...dr, mode: m })} className={cn("flex-1 rounded px-2 py-1 font-medium", dr.mode === m ? "bg-surface text-fg shadow-sm" : "text-muted hover:text-fg")}>
                  {m === "aggregate" ? "An aggregate over a dataset" : "A formula over other metrics"}</button>
              ))}
            </div>
            {dr.mode === "aggregate" ? (
              <>
                <Field label="Dataset">{pick("dataset", datasets, datasets.length ? "Choose a dataset" : "Define a dataset first")}</Field>
                <Field label="Expression" help="SQL that aggregates: SUM(amount), COUNT(DISTINCT customer_id), AVG(balance)">{area("expr", 2, "SUM(amount)")}</Field>
                <Field label="Only rows where (optional)">{area("filter", 2, "txn_type = 'fee'")}</Field>
              </>
            ) : <Field label="Formula" help="Other metrics in braces: {fee_income} / NULLIF({txn_count}, 0)">{area("formula", 2, "{fee_income} / NULLIF({txn_count}, 0)")}</Field>}
            <div className="grid grid-cols-3 gap-2">
              <Field label="Shown as">{pick("format", state.formats, "A number")}</Field>
              <Field label="Unit">{inp("unit", "INR")}</Field>
              <Field label="Decimals"><input type="number" min={0} max={6} value={dr.f.decimals ?? ""} onChange={(e) => set("decimals", e.target.value)} className={inputCls} /></Field>
            </div>
          </>
        )}
        {dr.kind === "dimension" && (
          <>
            <Field label="Dataset">{pick("dataset", datasets, datasets.length ? "Choose a dataset" : "Define a dataset first")}</Field>
            <Field label="Column or expression" help="A column of the dataset, or an expression of its columns: upper(trim(region)), date_trunc('month', txn_ts)">{area("expr", 2, "region")}</Field>
          </>
        )}
        {dr.kind === "dataset" && (
          <>
            <Field label="Table" help="cache.<name>, files.<name>, <connection>.<schema>.<table> or pbi.<Table>. Leave empty to give a SELECT instead.">{inp("source", "erp.core.transactions", cn(inputCls, "font-mono text-[12.5px]"))}</Field>
            {!dr.f.source?.trim() && <Field label="… or a SELECT">{area("sql", 3, "SELECT * FROM cache.txns_2026 WHERE status = 'posted'")}</Field>}
            <div className="grid grid-cols-2 gap-2">
              <Field label="Date column">{inp("time", "txn_ts", cn(inputCls, "font-mono text-[12.5px]"))}</Field>
              <Field label="Key column">{inp("key", "txn_id", cn(inputCls, "font-mono text-[12.5px]"))}</Field>
            </div>
            <Field label="Always only rows where (optional)">{area("filter", 2)}</Field>
            <Field label="Joins to other datasets" help="One per line, many rows here to one there:  branches: {this}.branch_code = {to}.branch_code">{area("joins", 2, "branches: {this}.branch_code = {to}.branch_code")}</Field>
          </>
        )}
        {dr.kind === "calc" && (
          <>
            <Field label="Arguments" help="Names, separated by commas">{inp("params", "amount, rate", cn(inputCls, "font-mono text-[12.5px]"))}</Field>
            <Field label="Expression" help="Usable in SQL as the calculation's name: net_of_tax(amount, 0.18)">{area("expr", 2, "amount / (1 + rate)")}</Field>
          </>
        )}
        {dr.kind === "rule" && (
          <>
            <Field label="The rule" help="One or two sentences the analyst must follow.">
              <textarea value={dr.f.text ?? ""} onChange={(e) => set("text", e.target.value)} rows={3} className={cn(inputCls, "h-auto py-1.5 leading-relaxed")} placeholder="A customer is active when they made at least one transaction in the last 90 days." /></Field>
            <Field label="Applies to" help="Datasets or metrics, separated by commas (optional)">{inp("applies_to", "txns, fee_income")}</Field>
            <Field label="As SQL (optional)" help="How to apply it, when it can be written as a condition">{area("sql", 2)}</Field>
          </>
        )}
        <Field label="Other names people use (optional)" help="Separated by commas: helps the analyst find it">{inp("synonyms", "fees, fee revenue")}</Field>
        {d && <Field label="What changed (kept with this version)"><input value={dr.note} onChange={(e) => setDr({ ...dr, note: e.target.value })} placeholder="Waivers are no longer counted" className={inputCls} /></Field>}

        {error && <ErrorNote>{error}</ErrorNote>}
        {problems.length > 0 && <div className="rounded-md border border-warn/30 bg-warn-soft px-2.5 py-1.5 text-[12px] leading-snug text-warn">{problems.map((p) => <div key={p}>{p}</div>)}</div>}
        <div className="flex flex-wrap items-center gap-1.5">
          <Button variant="primary" busy={busy === "save"} disabled={!dr.name.trim()} onClick={() => void save()}>{d ? "Save as a new version" : "Save"}</Button>
          {saved && <span className="flex items-center gap-1 text-[12px] text-ok"><CheckIcon className="size-3.5" />Saved</span>}
          <span className="flex-1" />
          {d?.space === "model" && <Button size="sm" busy={busy === "promote"} onClick={() => void act("promote", () => api.semanticPromote(d.name), () => onSaved("user", d.name))} title="Make it one of your definitions"><UserCheck className="size-3.5" />Adopt</Button>}
          {d && <Button size="sm" variant="danger" onClick={() => { if (confirm(`Delete "${d.name}"? Its history is kept; the analyst no longer uses it.`)) void act("delete", () => api.semanticDelete(d.space, d.name), onBack); }}><Trash2 className="size-3.5" />Delete</Button>}
        </div>

        {d?.kind === "metric" && (
          <section>
            <SectionTitle>Try it</SectionTitle>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[12px] text-muted">By</span>
              {dims.slice(0, 14).map((x) => (
                <button key={x} type="button" onClick={() => setBy(by.includes(x) ? by.filter((y) => y !== x) : [...by, x])}
                  className={cn("rounded-full border px-2 py-0.5 text-[11.5px]", by.includes(x) ? "border-accent bg-accent-soft text-accent" : "border-line text-muted hover:text-fg")}>{x}</button>
              ))}
              <Button size="sm" busy={busy === "try"} onClick={() => void tryIt()} className="ml-auto"><Play className="size-3" />Run</Button>
            </div>
            {result && (
              <div className="mt-2">
                <DataTable columns={result.columns} rows={result.rows} />
                {result.notes.map((n) => <p key={n} className="mt-1 text-[11.5px] text-faint">{n}</p>)}
              </div>
            )}
            {(result?.sql ?? existing?.sql) && (
              <>
                <button type="button" onClick={() => setShowSql(!showSql)} className="mt-1.5 text-[11.5px] text-muted hover:text-accent">{showSql ? "Hide" : "Show"} the SQL it compiles to</button>
                {showSql && <pre className="mt-1 max-h-56 overflow-auto rounded-md border border-line bg-sunken p-2 font-mono text-[11.5px] leading-relaxed text-fg">{result?.sql ?? existing?.sql}</pre>}
              </>
            )}
          </section>
        )}

        {existing && existing.history.length > 0 && (
          <section>
            <SectionTitle>Versions</SectionTitle>
            <ul className="overflow-hidden rounded-md border border-line bg-surface">
              {existing.history.map((h, i) => (
                <li key={h.version} className="flex items-start gap-2 border-b border-line/60 px-2.5 py-1.5 last:border-0">
                  <History className="mt-0.5 size-3.5 shrink-0 text-faint" />
                  <div className="min-w-0 flex-1">
                    <div className="text-[12px] text-fg">v{h.version} · {h.by === "user" ? "you" : "the analyst"} · {fmtAge(h.at)}{h.status !== "active" ? ` · ${h.status}` : ""}</div>
                    {h.note && <div className="text-[12px] text-muted">“{h.note}”</div>}
                    {h.changes.slice(0, 6).map((c) => <div key={c} className="truncate font-mono text-[11px] text-faint" title={c}>{c}</div>)}
                  </div>
                  {i > 0 && d && <IconButton label={`Go back to version ${h.version}`} className="size-6" onClick={() => void act("revert", () => api.semanticRevert(d.space, d.name, h.version), () => onSaved(d.space, d.name))}><Undo2 className="size-3" /></IconButton>}
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

export function SemanticPanel({ refreshKey }: { refreshKey: number }) {
  const st = useLoad(() => api.semantic(), [refreshKey]);
  const [open, setOpen] = useState<{ space: SemSpace; name: string } | "new" | null>(null);
  const [detail, setDetail] = useState<SemDetail | null>(null);
  const [kind, setKind] = useState<SemKind | "all">("all");
  const [space, setSpace] = useState<SemSpace | "all">("all");
  const [find, setFind] = useState("");
  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  const [pbi, setPbi] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open || open === "new") { setDetail(null); return; }
    let live = true;
    api.semanticGet(open.space, open.name).then((d) => { if (live) setDetail(d); }, (e) => { if (live) { setMsg({ tone: "err", text: errText(e) }); setOpen(null); } });
    return () => { live = false; };
  }, [open, st.data]);

  const list = useMemo(() => {
    const q = find.trim().toLowerCase();
    return (st.data?.definitions ?? []).filter((d) => (kind === "all" || d.kind === kind) && (space === "all" || d.space === space)
      && (!q || d.name.includes(q) || d.label.toLowerCase().includes(q) || d.description.toLowerCase().includes(q) || d.domain.toLowerCase().includes(q)))
      .sort((a, b) => a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name) || a.space.localeCompare(b.space) * -1);
  }, [st.data, kind, space, find]);

  const run = async (what: string, fn: () => Promise<string>) => { setBusy(what); setMsg(null); try { setMsg({ tone: "ok", text: await fn() }); st.reload(); } catch (e) { setMsg({ tone: "err", text: errText(e) }); } finally { setBusy(null); } };
  const exportAll = async () => {
    const data = await api.semanticExport();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: "application/json" }));
    a.download = "semantic-layer.json";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const importPbi = () => run("pbi", async () => {
    const r = await api.semanticImportPbi(pbi?.trim() || null, "user");
    setPbi(null);
    const un = (r.untranslated as string[] | undefined) ?? [];
    return `Imported: ${r.dataset ?? 0} datasets, ${r.dimension ?? 0} dimensions, ${r.metric ?? 0} metrics.${un.length ? ` ${un.length} measure(s) use DAX that could not be turned into SQL and are kept as text: ${un.slice(0, 4).join(", ")}.` : ""}`;
  });

  if (open && st.data && (open === "new" || detail)) {
    return <Editor state={st.data} existing={open === "new" ? null : detail} initial={{ kind: kind === "all" ? "metric" : kind, space: "user" }}
      onBack={() => { setOpen(null); st.reload(); }} onSaved={(s, n) => { st.reload(); setOpen({ space: s, name: n }); }} />;
  }
  const defs = st.data?.definitions ?? [];
  const count = (k: SemKind | "all") => defs.filter((d) => (k === "all" || d.kind === k) && (space === "all" || d.space === space)).length;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="Definitions">
        <IconButton label="Save all definitions as a file" onClick={() => void exportAll()}><Download className="size-3.5" /></IconButton>
        <input ref={file} type="file" accept="application/json,.json" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void run("import", async () => { const r = await api.semanticImport(JSON.parse(await f.text()), "user"); return `Imported: ${r.created ?? 0} new, ${r.changed ?? 0} changed.`; }); }} />
        <IconButton label="Load definitions from a file" onClick={() => file.current?.click()}><FileUp className="size-3.5" /></IconButton>
        <Button size="sm" variant="primary" onClick={() => setOpen("new")}><Plus className="size-3.5" />New</Button>
      </PanelHeader>
      <PanelNote icon={<Ruler className="size-3.5" />}>
        What your business means by its numbers. The analyst computes a defined metric exactly as written here instead of working it out again, and can propose new ones for you to adopt.
      </PanelNote>
      <div className="min-h-0 flex-1 space-y-2.5 overflow-auto p-3">
        {st.error && <ErrorNote>{st.error}</ErrorNote>}
        {msg && (msg.tone === "err" ? <ErrorNote>{msg.text}</ErrorNote> : <p className="rounded-md border border-ok/25 bg-ok-soft px-2.5 py-1.5 text-[12px] leading-snug text-ok">{msg.text}</p>)}
        <div className="flex flex-wrap gap-1">
          {(["all", ...(st.data?.kinds ?? [])] as (SemKind | "all")[]).map((k) => (
            <button key={k} type="button" onClick={() => setKind(k)} className={cn("rounded-full border px-2.5 py-0.5 text-[12px]", kind === k ? "border-accent bg-accent-soft font-medium text-accent" : "border-line text-muted hover:text-fg")}>
              {k === "all" ? "All" : KIND[k].many} <span className="text-faint">{count(k)}</span></button>
          ))}
        </div>
        <div className="flex gap-1.5">
          <label className="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-md border border-line-strong bg-surface px-2 focus-within:border-accent">
            <Search className="size-3.5 shrink-0 text-faint" />
            <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a definition" aria-label="Find a definition" className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-faint" />
          </label>
          <select value={space} onChange={(e) => setSpace(e.target.value as SemSpace | "all")} aria-label="Whose definitions" className={cn(fieldCls, "w-[132px]")}>
            <option value="all">Everyone's</option><option value="user">Yours</option><option value="model">The analyst's</option>
          </select>
        </div>
        {!st.data && !st.error && <div className="flex justify-center py-6"><Spinner /></div>}
        {st.data && defs.length === 0 && (
          <Empty icon={<Ruler className="size-7" />} title="No definitions yet">
            Start with a dataset (the table your numbers come from), then a metric over it, such as fee income = SUM(amount) where the type is a fee. Or bring in the measures of a Power BI report below.
          </Empty>
        )}
        {st.data && defs.length > 0 && list.length === 0 && <p className="px-1 py-3 text-[12.5px] text-muted">Nothing matches.</p>}
        <ul className="overflow-hidden rounded-md border border-line bg-surface empty:hidden">
          {list.map((d) => (
            <li key={`${d.space}:${d.name}`} className="border-b border-line/60 last:border-0">
              <button type="button" onClick={() => setOpen({ space: d.space, name: d.name })} className={cn("block w-full px-2.5 py-1.5 text-left hover:bg-sunken", (d.shadowed || d.status !== "active") && "opacity-60")}>
                <span className="flex items-center gap-1.5">
                  <Badge tone={KIND[d.kind].tone}>{KIND[d.kind].one}</Badge>
                  <span className="min-w-0 flex-1 truncate text-[12.5px] font-medium text-fg">{d.label || d.name}</span>
                  {d.space === "model" && <Badge>{d.shadowed ? "yours is used" : "the analyst's"}</Badge>}
                  {d.status !== "active" && <Badge tone="warn">{d.status}</Badge>}
                </span>
                <span className="mt-0.5 block truncate font-mono text-[11px] text-faint">
                  {d.name}{d.domain ? ` · ${d.domain}` : ""} · v{d.version}
                  {d.kind === "metric" && (d.body.formula ? ` · ${text(d.body.formula)}` : d.body.expr ? ` · ${text(d.body.expr)}${d.body.filter ? ` where ${text(d.body.filter)}` : ""}` : d.body.dax ? " · DAX, not converted" : "")}
                  {d.kind === "dimension" && ` · ${text(d.body.dataset)}: ${text(d.body.expr)}`}
                  {d.kind === "dataset" && ` · ${text(d.body.source ?? "a query")}`}
                </span>
                {d.description && <span className="block truncate text-[11.5px] text-muted">{d.description}</span>}
              </button>
            </li>
          ))}
        </ul>
        <section className="rounded-md border border-dashed border-line-strong p-2.5">
          <div className="text-[12.5px] font-semibold text-fg">From a Power BI report</div>
          <p className="mt-0.5 text-[12px] leading-snug text-muted">Tables become datasets, columns dimensions, measures metrics. Simple DAX is turned into SQL; the rest is kept as text and marked.</p>
          {pbi === null ? (
            <Button size="sm" className="mt-1.5" onClick={() => setPbi("")}>Import a model</Button>
          ) : (
            <form className="mt-1.5 flex gap-1.5" onSubmit={(e) => { e.preventDefault(); void importPbi(); }}>
              <input autoFocus value={pbi} onChange={(e) => setPbi(e.target.value)} placeholder="pbi/Report.pbix — empty: the report that is open" aria-label="Path of the report in the workspace" className={cn(inputCls, "font-mono text-[12px]")} />
              <Button type="submit" variant="primary" busy={busy === "pbi"}>Import</Button>
              <Button type="button" variant="ghost" onClick={() => setPbi(null)}>Cancel</Button>
            </form>
          )}
        </section>
      </div>
    </div>
  );
}
