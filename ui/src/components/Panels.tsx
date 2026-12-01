import { ArrowLeft, ChevronRight, Database, Download, File as FileIcon, FileSpreadsheet, FileText, Folder, FolderOpen, Image as ImageIcon, KeyRound, Lock, Pencil, Plug, Plus, Presentation, RefreshCw, ShieldCheck, Trash2, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import { api, type CatalogEntry, type Connection, type ConnectionBody, type ConnectionType, type FieldSpec, type FileEntry, type Preview, type SchemaObject, type Status, type TableData, type TestResult } from "../api";
import { Badge, Button, cn, Dot, Empty, ErrorNote, fmtAge, fmtBytes, fmtInt, IconButton, SectionTitle, Spinner } from "../ui";
import { DataTable } from "./DataTable";
import { KnowledgeView } from "./Knowledge";
import { Code, Markdown } from "./Markdown";
import { errText, PanelHeader, PanelNote, useLoad } from "./panel";

// ------------------------------------------------------------------------------------------------ Files
function fileIcon(e: { kind: string; dir?: boolean }) {
  if (e.dir || e.kind === "dir") return <Folder className="size-4 text-accent" />;
  if (e.kind === "image") return <ImageIcon className="size-4 text-info" />;
  if (e.kind === "table") return <FileSpreadsheet className="size-4 text-ok" />;
  if (e.kind === "deck") return <Presentation className="size-4 text-warn" />;
  if (e.kind === "pdf" || e.kind === "report") return <FileText className="size-4 text-muted" />;
  return <FileIcon className="size-4 text-faint" />;
}

function FilePreview({ path, onBack }: { path: string; onBack: () => void }) {
  const [sheet, setSheet] = useState<string | undefined>();
  const name = path.split("/").pop() ?? path;
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  const direct = ["png", "jpg", "jpeg", "gif", "svg", "webp"].includes(ext) ? "image" : ext === "pdf" ? "pdf" : null;
  const { data, error, loading } = useLoad<Preview | null>(() => (direct ? Promise.resolve(null) : api.preview(path, sheet)), [path, sheet, direct]);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title={<span className="font-mono font-normal">{path}</span>}>
        <IconButton label="Back to the folder" onClick={onBack}><ArrowLeft className="size-4" /></IconButton>
        <a href={api.rawUrl(path, true)} download title="Download" aria-label={`Download ${name}`}
          className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:bg-sunken hover:text-fg"><Download className="size-4" /></a>
      </PanelHeader>
      <div className="min-h-0 flex-1 overflow-auto p-3">
        {direct === "image" && <img src={api.rawUrl(path)} alt={name} className="mx-auto max-w-full rounded-md border border-line bg-white" />}
        {direct === "pdf" && <iframe title={name} src={api.rawUrl(path)} className="h-full min-h-[480px] w-full rounded-md border border-line bg-white" />}
        {!direct && loading && <div className="flex justify-center py-8"><Spinner /></div>}
        {!direct && error && <ErrorNote>{error}</ErrorNote>}
        {data?.kind === "table" && (
          <div className="space-y-2">
            {data.sheets && data.sheets.length > 1 && (
              <div className="flex flex-wrap gap-1" role="tablist" aria-label="Sheets">
                {data.sheets.map((s) => (
                  <button key={s} type="button" role="tab" aria-selected={(sheet ?? data.sheets![0]) === s} onClick={() => setSheet(s)}
                    className={cn("rounded border px-2 py-0.5 text-[12px]", (sheet ?? data.sheets![0]) === s ? "border-accent bg-accent-soft text-accent" : "border-line text-muted hover:bg-sunken")}>{s}</button>
                ))}
              </div>
            )}
            <DataTable columns={data.columns} rows={data.rows} maxHeight={560}
              footer={`${fmtInt(data.rows.length)} of ${fmtInt(data.total_rows)} rows · ${data.columns.length} columns`} />
          </div>
        )}
        {data?.kind === "text" && (data.language === "markdown"
          ? <div className="rounded-md border border-line bg-surface p-4"><Markdown text={data.text} /></div>
          : <Code code={data.text} language={data.language} />)}
        {data?.kind === "text" && data.truncated && <div className="mt-2 text-[12px] text-muted">Showing the first part of a large file.</div>}
        {data?.kind === "binary" && (
          <Empty icon={<FileIcon className="size-7" />} title={name}>
            {fmtBytes(data.bytes)}. This file type has no preview here.
            <div className="mt-3"><a href={api.rawUrl(path, true)} download className="font-medium text-accent hover:underline">Download it</a></div>
          </Empty>
        )}
      </div>
    </div>
  );
}

export function FilesPanel({ open, setOpen, refreshKey, workspace, onWorkspaces }: {
  open: string | null; setOpen: (p: string | null) => void; refreshKey: number;
  workspace?: string | null;      // its name, shown when there is more than one
  onWorkspaces?: () => void;
}) {
  const [dir, setDir] = useState("");
  const [drag, setDrag] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const { data, error, loading, reload } = useLoad(() => api.files(dir), [dir, refreshKey]);
  useEffect(() => { if (open && open.includes("/")) setDir(open.slice(0, open.lastIndexOf("/"))); }, [open]);

  const upload = async (files: File[]) => {
    if (!files.length) return;
    const target = dir || "data";
    try {
      const saved = await api.upload(files, target);
      setMsg(`Uploaded ${saved.length} file${saved.length === 1 ? "" : "s"} to ${target}/`);
      if (!dir) setDir("data"); else reload();
    } catch (e) { setMsg(errText(e)); }
  };
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); void upload([...e.dataTransfer.files]); };
  const remove = async (e: FileEntry) => {
    if (!confirm(`Delete ${e.path}?`)) return;
    try { await api.deleteFile(e.path); reload(); } catch (err) { setMsg(errText(err)); }
  };

  if (open) return <FilePreview path={open} onBack={() => setOpen(null)} />;
  const crumbs = dir ? dir.split("/") : [];
  return (
    <div className={cn("flex min-h-0 flex-1 flex-col", drag && "outline-2 -outline-offset-2 outline-dashed outline-accent")}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}>
      <PanelHeader title={
        <nav aria-label="Folder" className="flex items-center gap-0.5 font-mono font-normal">
          {workspace && <button type="button" onClick={onWorkspaces} title="The workspace of the open conversation. Click to manage workspaces." className="mr-1 max-w-[120px] truncate rounded border border-line bg-surface px-1.5 font-sans text-[11.5px] font-medium text-accent hover:border-accent">{workspace}</button>}
          <button type="button" onClick={() => setDir("")} className="rounded px-1 hover:bg-sunken">workspace</button>
          {crumbs.map((c, i) => (
            <span key={i} className="flex items-center gap-0.5"><ChevronRight className="size-3 text-faint" />
              <button type="button" onClick={() => setDir(crumbs.slice(0, i + 1).join("/"))} className="rounded px-1 hover:bg-sunken">{c}</button></span>
          ))}
        </nav>}>
        <input ref={input} type="file" multiple hidden onChange={(e) => { void upload([...(e.target.files ?? [])]); e.target.value = ""; }} />
        <IconButton label={`Upload to ${dir || "data"}/`} onClick={() => input.current?.click()}><Upload className="size-4" /></IconButton>
        <IconButton label="Refresh" onClick={reload}><RefreshCw className="size-4" /></IconButton>
      </PanelHeader>
      {msg && <div className="border-b border-line bg-sunken px-3 py-1.5 text-[12px] text-muted">{msg}</div>}
      <div className="min-h-0 flex-1 overflow-auto">
        {error && <div className="p-3"><ErrorNote>{error}</ErrorNote></div>}
        {loading && !data && <div className="flex justify-center py-8"><Spinner /></div>}
        {data && data.entries.length === 0 && (
          <Empty icon={<FolderOpen className="size-7" />} title="This folder is empty">Drop files here to upload them. Files in <span className="font-mono">data/</span> become tables the analyst can query.</Empty>
        )}
        <ul>
          {data?.entries.map((e) => (
            <li key={e.path} className="group flex items-center border-b border-line/70 hover:bg-sunken/70">
              <button type="button" onClick={() => (e.dir ? setDir(e.path) : setOpen(e.path))} className="flex min-w-0 flex-1 items-center gap-2 px-3 py-1.5 text-left">
                {fileIcon(e)}
                <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-fg">{e.name}</span>
                {!e.dir && <span className="shrink-0 text-[11.5px] tabular-nums text-faint">{fmtBytes(e.bytes)}</span>}
                <span className="hidden w-20 shrink-0 text-right text-[11.5px] text-faint sm:block">{fmtAge(e.modified)}</span>
              </button>
              {!(e.dir && !dir) && (
                <IconButton label={`Delete ${e.name}`} onClick={() => void remove(e)} className="touch-show mr-1 opacity-0 focus:opacity-100 group-hover:opacity-100">
                  <Trash2 className="size-3.5" /></IconButton>
              )}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ Connections
function Field({ f, value, onChange, saved }: { f: FieldSpec; value: unknown; onChange: (v: unknown) => void; saved: boolean }) {
  const id = `f-${f.key}`;
  const base = "h-8 w-full rounded-md border border-line-strong bg-surface px-2.5 text-[13px] text-fg outline-none focus:border-accent";
  return (
    <div>
      <label htmlFor={id} className="mb-1 flex items-center gap-1.5 text-[12px] font-medium text-muted">
        {f.label}{f.required && <span className="text-err" aria-label="required">*</span>}
        {f.secret && <Badge tone={saved ? "ok" : "neutral"}><Lock className="size-2.5" />{saved ? "saved, encrypted" : "stored encrypted"}</Badge>}
      </label>
      {f.kind === "select" ? (
        <select id={id} value={String(value ?? f.default ?? "")} onChange={(e) => onChange(e.target.value)} className={base}>
          {f.options?.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      ) : f.kind === "bool" ? (
        <label className="flex h-8 items-center gap-2 text-[13px] text-fg">
          <input id={id} type="checkbox" checked={Boolean(value ?? f.default ?? false)} onChange={(e) => onChange(e.target.checked)} className="size-4 accent-[var(--accent)]" />
          Enabled
        </label>
      ) : f.kind === "textarea" ? (
        <textarea id={id} rows={3} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} className={cn(base, "h-auto py-1.5 font-mono")} />
      ) : (
        <input id={id} type={f.kind === "password" ? "password" : f.kind === "number" ? "number" : "text"} autoComplete={f.kind === "password" ? "new-password" : "off"}
          spellCheck={false} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}
          placeholder={f.secret && saved ? "leave blank to keep the saved value" : f.default !== undefined ? String(f.default) : ""}
          className={cn(base, f.kind !== "password" && "font-mono")} />
      )}
      {f.help && <p className="mt-1 text-[11.5px] leading-snug text-faint">{f.help}</p>}
    </div>
  );
}

function ConnectionForm({ types, editing, onDone }: { types: ConnectionType[]; editing: Connection | null; onDone: (saved: boolean) => void }) {
  const [type, setType] = useState(editing?.type ?? types[0]?.type ?? "");
  const [name, setName] = useState(editing?.name ?? "");
  const [mode, setMode] = useState<"read" | "write">(editing?.mode ?? "read");
  const [values, setValues] = useState<Record<string, unknown>>(editing?.params ?? {});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const spec = types.find((t) => t.type === type);
  const delivery = spec?.category === "Delivery";
  const groups = useMemo(() => {
    const g: Record<string, ConnectionType[]> = {};
    types.forEach((t) => (g[t.category] ??= []).push(t));
    return g;
  }, [types]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!spec) return;
    const params: Record<string, unknown> = {}, secrets: Record<string, string> = {};
    for (const f of spec.fields) {
      const v = values[f.key];
      if (v === undefined || v === "") continue;
      if (f.secret) secrets[f.key] = String(v); else params[f.key] = v;
    }
    const body: ConnectionBody = { name: name.trim().toLowerCase(), type, mode, params, secrets };
    setBusy(true);
    setError(null);
    try { await api.saveConnection(body, !editing); onDone(true); } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title={editing ? `Edit ${editing.name}` : "New connection"}>
        <IconButton label="Back" onClick={() => onDone(false)} type="button"><ArrowLeft className="size-4" /></IconButton>
      </PanelHeader>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
        {!editing && (
          <div>
            <label htmlFor="ctype" className="mb-1 block text-[12px] font-medium text-muted">Source type</label>
            <select id="ctype" value={type} onChange={(e) => { setType(e.target.value); setValues({}); }}
              className="h-8 w-full rounded-md border border-line-strong bg-surface px-2.5 text-[13px] text-fg outline-none focus:border-accent">
              {Object.entries(groups).map(([cat, list]) => (
                <optgroup key={cat} label={cat}>{list.map((t) => <option key={t.type} value={t.type}>{t.label}</option>)}</optgroup>
              ))}
            </select>
          </div>
        )}
        <div>
          <label htmlFor="cname" className="mb-1 block text-[12px] font-medium text-muted">Name<span className="text-err"> *</span></label>
          <input id="cname" value={name} disabled={!!editing} onChange={(e) => setName(e.target.value)} placeholder="erp" spellCheck={false} required
            pattern="[a-z][a-z0-9_]{1,40}" className="h-8 w-full rounded-md border border-line-strong bg-surface px-2.5 font-mono text-[13px] text-fg outline-none focus:border-accent disabled:opacity-60" />
          <p className="mt-1 text-[11.5px] leading-snug text-faint">Lowercase letters, digits and underscores. {delivery
            ? "Schedules send their results through this channel, and only to the addresses listed below."
            : <>The analyst uses this name in SQL: <span className="font-mono">{name || "erp"}.schema.table</span></>}</p>
        </div>
        {spec?.fields.map((f) => (
          <Field key={`${type}-${f.key}`} f={f} value={values[f.key]} saved={!!editing?.secrets_set.includes(f.key)}
            onChange={(v) => setValues((s) => ({ ...s, [f.key]: v }))} />
        ))}
        <fieldset hidden={delivery}>
          <legend className="mb-1 text-[12px] font-medium text-muted">Access</legend>
          <div className="grid grid-cols-2 gap-2">
            {(["read", "write"] as const).map((m) => (
              <label key={m} className={cn("flex cursor-pointer items-start gap-2 rounded-md border p-2 text-[12.5px]", mode === m ? "border-accent bg-accent-soft" : "border-line hover:bg-sunken")}>
                <input type="radio" name="mode" checked={mode === m} onChange={() => setMode(m)} className="mt-0.5 accent-[var(--accent)]" />
                <span><span className="block font-medium text-fg">{m === "read" ? "Read-only" : "Read and write"}</span>
                  <span className="text-[11.5px] leading-snug text-muted">{m === "read" ? "Only SELECT-type statements reach the source." : "The analyst may change data in this source."}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
      <div className="flex shrink-0 justify-end gap-2 border-t border-line p-3">
        <Button type="button" onClick={() => onDone(false)}>Cancel</Button>
        <Button type="submit" variant="primary" busy={busy}>{editing ? "Save changes" : "Add connection"}</Button>
      </div>
    </form>
  );
}

function ConnectionRow({ c, onEdit, onChanged }: { c: Connection; onEdit: () => void; onChanged: () => void }) {
  const [test, setTest] = useState<TestResult | null>(c.last_test);
  const [testing, setTesting] = useState(false);
  const [objects, setObjects] = useState<SchemaObject[] | null>(null);
  const [schemaErr, setSchemaErr] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const run = async () => { setTesting(true); try { setTest(await api.testConnection(c.name)); } catch (e) { setTest({ ok: false, latency_ms: 0, detail: null, error: errText(e) }); } finally { setTesting(false); } };
  const delivery = c.category === "Delivery";
  const toggle = async () => {
    setOpen(!open);
    if (!open && objects === null && !delivery) {
      const r = await api.connectionSchema(c.name).catch((e) => ({ ok: false, error: errText(e) } as { ok: boolean; objects?: SchemaObject[]; error?: string }));
      if (r.ok) setObjects(r.objects ?? []); else setSchemaErr(r.error ?? "could not read the schema");
    }
  };
  const remove = async () => { if (confirm(`Delete the connection "${c.name}"? Its stored credentials are erased.`)) { await api.deleteConnection(c.name); onChanged(); } };
  return (
    <li className="border-b border-line/70">
      <div className="flex items-center gap-2 px-3 py-2">
        <button type="button" onClick={() => void toggle()} aria-expanded={open} aria-label={`Show what ${c.name} holds`} className="shrink-0 rounded p-0.5 text-faint hover:bg-sunken">
          <ChevronRight className={cn("size-3.5 transition-transform", open && "rotate-90")} /></button>
        <Dot tone={testing ? "busy" : !test ? "idle" : test.ok ? "ok" : "err"} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate font-mono text-[13px] font-semibold text-fg">{c.name}</span>
            <Badge>{c.label}</Badge>
            {delivery ? <Badge tone="info">sends e-mail</Badge> : c.mode === "write" ? <Badge tone="warn">read + write</Badge> : <Badge tone="ok">read-only</Badge>}
          </div>
          <div className="truncate text-[11.5px] text-faint">
            {testing ? "Testing…" : !test ? "Not tested yet" : test.ok ? `${test.detail ?? "OK"} · ${test.latency_ms} ms` : test.error}
          </div>
        </div>
        <Button size="sm" variant="ghost" busy={testing} onClick={() => void run()}>Test</Button>
        <IconButton label={`Edit ${c.name}`} onClick={onEdit}><Pencil className="size-3.5" /></IconButton>
        <IconButton label={`Delete ${c.name}`} onClick={() => void remove()}><Trash2 className="size-3.5" /></IconButton>
      </div>
      {open && (
        <div className="bg-sunken/60 px-3 pb-2.5 pl-10">
          <dl className="mb-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11.5px]">
            {Object.entries(c.params).map(([k, v]) => (<div key={k} className="contents"><dt className="text-faint">{k}</dt><dd className="truncate font-mono text-muted">{String(v)}</dd></div>))}
            {c.secrets_set.map((k) => (<div key={k} className="contents"><dt className="text-faint">{k}</dt><dd className="flex items-center gap-1 text-muted"><KeyRound className="size-3" />stored encrypted, never shown</dd></div>))}
          </dl>
          {schemaErr && <ErrorNote>{schemaErr}</ErrorNote>}
          {!schemaErr && objects === null && !delivery && <Spinner />}
          {objects && objects.length === 0 && <div className="text-[12px] text-muted">No tables visible to this account.</div>}
          {objects && objects.length > 0 && (
            <ul className="max-h-52 overflow-auto rounded border border-line bg-surface">
              {objects.map((o) => (
                <li key={`${o.schema}.${o.name}`} className="flex items-center gap-2 border-b border-line/60 px-2 py-1 last:border-0">
                  <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-fg">{[c.name, o.schema, o.name].filter(Boolean).join(".")}</span>
                  <span className="text-[11px] text-faint">{o.kind}</span>
                  <span className="w-16 text-right text-[11px] tabular-nums text-faint">{o.rows != null ? fmtInt(o.rows) : ""}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </li>
  );
}

export function ConnectionsPanel() {
  const types = useLoad(() => api.connectionTypes(), []);
  const conns = useLoad(() => api.connections(), []);
  const [form, setForm] = useState<{ editing: Connection | null } | null>(null);
  if (form && types.data) return <ConnectionForm types={types.data} editing={form.editing} onDone={(saved) => { setForm(null); if (saved) conns.reload(); }} />;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="Sources">
        <IconButton label="Refresh" onClick={conns.reload}><RefreshCw className="size-4" /></IconButton>
        <Button size="sm" variant="primary" onClick={() => setForm({ editing: null })} disabled={!types.data}><Plus className="size-3.5" />Add</Button>
      </PanelHeader>
      <PanelNote icon={<ShieldCheck className="size-4 text-ok" />}>
        Credentials are encrypted on this computer and are never shown again, to you or to the analyst. The analyst works in a sandbox and refers to a source only by its name.
      </PanelNote>
      <div className="min-h-0 flex-1 overflow-auto">
        {(conns.error || types.error) && <div className="p-3"><ErrorNote>{conns.error ?? types.error}</ErrorNote></div>}
        {conns.loading && !conns.data && <div className="flex justify-center py-8"><Spinner /></div>}
        {conns.data?.length === 0 && (
          <Empty icon={<Plug className="size-7" />} title="No connections yet">
            Add a database, an API or a folder of files. Files you drop into <span className="font-mono">data/</span> need no connection.
          </Empty>
        )}
        <ul>{conns.data?.map((c) => <ConnectionRow key={`${c.name}-${c.updated_at}`} c={c} onEdit={() => setForm({ editing: c })} onChanged={conns.reload} />)}</ul>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ Data (cache)
/** Two views of the data: what the analyst knows about the sources, and what it has pulled into the local cache. */
export function DataPanel({ refreshKey }: { refreshKey: number }) {
  const [view, setView] = useState<"known" | "cache">(() => (localStorage.getItem("tharavu.data") === "cache" ? "cache" : "known"));
  useEffect(() => { localStorage.setItem("tharavu.data", view); }, [view]);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-11 shrink-0 items-center border-b border-line px-3">
        <div className="grid grid-cols-2 gap-0.5 rounded-md border border-line bg-sunken p-0.5" role="tablist" aria-label="Data views">
          {([["known", "Known tables"], ["cache", "Local cache"]] as const).map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={view === id} onClick={() => setView(id)}
              className={cn("rounded px-2.5 py-0.5 text-[12.5px] font-medium", view === id ? "bg-surface text-fg shadow-sm" : "text-muted hover:text-fg")}>{label}</button>
          ))}
        </div>
      </div>
      {view === "known" ? <KnowledgeView refreshKey={refreshKey} /> : <CachePanel refreshKey={refreshKey} />}
    </div>
  );
}

function CachePanel({ refreshKey }: { refreshKey: number }) {
  const cat = useLoad(() => api.catalog(), [refreshKey]);
  const [open, setOpen] = useState<CatalogEntry | null>(null);
  const prev = useLoad<TableData | null>(() => (open ? api.catalogPreview(open.name) : Promise.resolve(null)), [open?.name]);
  const drop = async (c: CatalogEntry) => { if (confirm(`Remove cache.${c.name} from the local cache?`)) { await api.dropCatalog(c.name); setOpen(null); cat.reload(); } };
  if (open) {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <PanelHeader title={<span className="font-mono font-normal">cache.{open.name}</span>}>
          <IconButton label="Back" onClick={() => setOpen(null)}><ArrowLeft className="size-4" /></IconButton>
          <IconButton label="Remove from the cache" onClick={() => void drop(open)}><Trash2 className="size-4" /></IconButton>
        </PanelHeader>
        <div className="min-h-0 flex-1 space-y-2.5 overflow-auto p-3">
          <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-muted">
            <Badge>{fmtInt(open.rows)} rows</Badge><Badge>{open.columns.length} columns</Badge>
            <Badge tone={open.stale ? "warn" : "ok"}>{open.stale ? "stale" : "fresh"} · {fmtAge(open.created_at)}</Badge>
            {open.source && <Badge tone="info">from {open.source}</Badge>}
          </div>
          {open.query && <Code code={open.query} language={open.query.trim().startsWith("{") ? "json" : "sql"} label={open.kind === "derived" ? "DuckDB SQL that produced it" : `query run at ${open.source}`} maxHeight={180} />}
          {prev.error && <ErrorNote>{prev.error}</ErrorNote>}
          {prev.loading && <Spinner />}
          {prev.data && <DataTable columns={prev.data.columns} rows={prev.data.rows} maxHeight={520} footer={`${fmtInt(prev.data.rows.length)} of ${fmtInt(prev.data.total_rows)} rows`} />}
        </div>
      </div>
    );
  }
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelNote>
        Data pulled from your sources is kept in a local file, so it can be joined and re-used without asking the source again.
        <button type="button" onClick={cat.reload} className="ml-1 font-medium text-accent hover:underline">Refresh</button>
      </PanelNote>
      <div className="min-h-0 flex-1 overflow-auto">
        {cat.error && <div className="p-3"><ErrorNote>{cat.error}</ErrorNote></div>}
        {cat.loading && !cat.data && <div className="flex justify-center py-8"><Spinner /></div>}
        {cat.data?.length === 0 && (
          <Empty icon={<Database className="size-7" />} title="Nothing cached yet">Tables appear here as the analyst pulls data.</Empty>
        )}
        <ul>
          {cat.data?.map((c) => (
            <li key={c.name} className="border-b border-line/70">
              <button type="button" onClick={() => setOpen(c)} className="flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-sunken/70">
                <Database className="size-4 shrink-0 text-accent" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-mono text-[12.5px] font-semibold text-fg">cache.{c.name}</span>
                  <span className="block truncate text-[11.5px] text-faint">{c.kind === "derived" ? "result of a query" : c.kind === "auto" ? `copy of a ${c.source} table` : `pulled from ${c.source}`} · {fmtAge(c.created_at)}</span>
                </span>
                <span className="shrink-0 text-[11.5px] tabular-nums text-muted">{fmtInt(c.rows)} rows</span>
                {c.stale && <Badge tone="warn">stale</Badge>}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ System
export function SystemPanel({ status }: { status: Status | null }) {
  if (!status) return <div className="flex flex-1 justify-center py-8"><Spinner /></div>;
  const g = status.gpu;
  const pct = g ? Math.round((g.vram_used_mib / g.vram_total_mib) * 100) : 0;
  const row = (k: string, v: ReactNode) => (<div className="contents"><dt className="text-faint">{k}</dt><dd className="min-w-0 break-words text-fg">{v}</dd></div>);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="System" />
      <div className="min-h-0 flex-1 space-y-4 overflow-auto p-3 text-[12.5px]">
        <section>
          <SectionTitle>Services</SectionTitle>
          <ul className="overflow-hidden rounded-md border border-line bg-surface">
            {status.services.map((s) => (
              <li key={s.id} className="flex items-center gap-2 border-b border-line/70 px-2.5 py-1.5 last:border-0">
                <Dot tone={s.state === "up" ? "ok" : s.state === "starting" ? "busy" : s.state === "error" ? "err" : s.state === "idle" ? "idle" : "warn"} />
                <span className="font-medium text-fg">{s.label}</span>
                <span className="ml-auto min-w-0 truncate text-right text-[11.5px] text-muted">{s.detail || s.state}</span>
              </li>
            ))}
          </ul>
        </section>
        <section>
          <SectionTitle>Model and harness</SectionTitle>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            {row("Profile", status.model.profile ?? "not selected")}
            {row("Model", status.model.name ?? "—")}
            {row("Context", status.model.ctx ? `${fmtInt(status.model.ctx)} tokens` : "—")}
            {row("Speed", status.model.decode_tps ? `${status.model.decode_tps} tokens/s` : "—")}
            {row("Images", status.runtime !== "running" ? "—" : status.vision ? "can look at charts, PDF pages and screenshots" : "text only")}
            {row("Harness", status.harness.name ? `${status.harness.name} ${status.harness.version ?? ""}` : status.harness.id ?? "not selected")}
            {row("Chosen with", "LLMDyno (see ledger/MODEL_SELECTION.md)")}
          </dl>
        </section>
        {g && (
          <section>
            <SectionTitle>GPU</SectionTitle>
            <div className="mb-1 flex justify-between"><span className="text-fg">{g.name}</span><span className="tabular-nums text-muted">{(g.vram_used_mib / 1024).toFixed(1)} / {(g.vram_total_mib / 1024).toFixed(1)} GB · {g.util_pct}%</span></div>
            <div className="h-2 overflow-hidden rounded-full bg-sunken" role="img" aria-label={`GPU memory ${pct}% used`}>
              <div className={cn("h-full rounded-full", pct > 94 ? "bg-err" : pct > 85 ? "bg-warn" : "bg-accent")} style={{ width: `${pct}%` }} />
            </div>
            {pct > 94 && <p className="mt-1 text-[11.5px] text-warn">Video memory is nearly full. If the model spills into shared memory it runs many times slower.</p>}
          </section>
        )}
        <section>
          <SectionTitle>Workspace</SectionTitle>
          <p className="break-all font-mono text-[12px] text-muted">{status.workspace}</p>
          <p className="mt-1 text-[11.5px] leading-snug text-faint">The only folder the analyst can see. Inside its sandbox it appears as /workspace.</p>
        </section>
      </div>
    </div>
  );
}
