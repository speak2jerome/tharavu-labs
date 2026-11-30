// The knowledge base: collections of documents the analyst can search. Add documents, see how they were read,
// try a search, and decide which collections new conversations start with.
import { ArrowLeft, BookOpen, FilePlus2, FileText, NotebookPen, Plus, RefreshCw, Search, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { api, type KbCollection, type KbDocument, type KbHit } from "../api";
import { Badge, Button, cn, Empty, ErrorNote, fmtAge, fmtBytes, fmtInt, IconButton, inputCls, Spinner, Toggle } from "../ui";
import { errText, PanelHeader, PanelNote, useLoad } from "./panel";

function Hits({ hits, onOpen }: { hits: KbHit[]; onOpen: (h: KbHit) => void }) {
  if (hits.length === 0) return <p className="px-1 py-3 text-[12.5px] text-muted">Nothing in the documents matches.</p>;
  return (
    <ul className="space-y-1.5">
      {hits.map((h) => (
        <li key={`${h.doc}:${h.n}`}>
          <button type="button" onClick={() => onOpen(h)} className="block w-full rounded-md border border-line bg-surface p-2 text-left hover:border-accent">
            <span className="flex items-center gap-1.5 text-[12px]">
              <FileText className="size-3.5 shrink-0 text-accent" />
              <span className="min-w-0 flex-1 truncate font-medium text-fg">{h.name}</span>
              {h.page != null && <span className="shrink-0 text-faint">p. {h.page}</span>}
              <Badge tone={h.by === "both" ? "ok" : "neutral"}>{h.by === "both" ? "meaning + words" : h.by === "meaning" ? "meaning" : "words"}</Badge>
            </span>
            {h.heading && <span className="mt-0.5 block truncate text-[11.5px] font-medium text-muted">{h.heading}</span>}
            <span className="mt-0.5 line-clamp-3 block whitespace-pre-wrap text-[12px] leading-snug text-muted">{h.text.replace(/^##\s.*\n+/, "")}</span>
            <span className="mt-0.5 block text-[11px] text-faint">{h.collection_name}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function Reader({ doc, title, part, onBack }: { doc: string; title: string; part: number; onBack: () => void }) {
  const [at, setAt] = useState(part);
  const t = useLoad(() => api.kbText(doc, at), [doc, at]);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title={<span className="flex items-center gap-1.5"><IconButton label="Back" onClick={onBack}><ArrowLeft className="size-4" /></IconButton><span className="truncate">{title}</span></span>} />
      <PanelNote>The text as it was read and cut into parts for searching. This is what the analyst gets, a few parts at a time.</PanelNote>
      <div className="min-h-0 flex-1 overflow-auto p-3">
        {t.error && <ErrorNote>{t.error}</ErrorNote>}
        {t.loading && !t.data && <div className="flex justify-center py-6"><Spinner /></div>}
        {t.data && <pre className="whitespace-pre-wrap break-words font-sans text-[12.5px] leading-relaxed text-fg">{t.data.text}</pre>}
      </div>
      {t.data && (
        <div className="flex shrink-0 items-center gap-2 border-t border-line px-3 py-1.5 text-[12px] text-muted">
          <Button size="sm" variant="ghost" disabled={at <= 0} onClick={() => setAt(Math.max(0, at - 4))}>Earlier</Button>
          <span className="flex-1 text-center">part {at + 1} of {t.data.of}</span>
          <Button size="sm" variant="ghost" disabled={at + 3 >= t.data.of} onClick={() => setAt(Math.min(t.data!.of - 1, at + 4))}>Later</Button>
        </div>
      )}
    </div>
  );
}

function Documents({ c, onBack, onChanged, onRead }: { c: KbCollection; onBack: () => void; onChanged: () => void; onRead: (d: KbDocument) => void }) {
  const docs = useLoad(() => api.kbDocuments(c.id), [c.id]);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  const [note, setNote] = useState<{ name: string; text: string } | null>(null);
  const [over, setOver] = useState(false);
  const changed = () => { docs.reload(); onChanged(); };
  const add = async (files: File[]) => {
    if (!files.length) return;
    setBusy("add"); setMsg(null);
    try {
      const r = await api.kbAdd(c.id, files);
      setMsg(r.errors.length ? { tone: "err", text: r.errors.map((e) => `${e.name}: ${e.error}`).join("; ") } : { tone: "ok", text: `${r.added.length} document${r.added.length === 1 ? "" : "s"} read and indexed.` });
      changed();
    } catch (e) { setMsg({ tone: "err", text: errText(e) }); } finally { setBusy(null); }
  };
  const run = async (what: string, fn: () => Promise<unknown>, ok?: string) => {
    setBusy(what); setMsg(null);
    try { await fn(); if (ok) setMsg({ tone: "ok", text: ok }); changed(); } catch (e) { setMsg({ tone: "err", text: errText(e) }); } finally { setBusy(null); }
  };
  return (
    <div className="flex min-h-0 flex-1 flex-col" onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); void add([...e.dataTransfer.files]); }}>
      <PanelHeader title={<span className="flex items-center gap-1.5"><IconButton label="All collections" onClick={onBack}><ArrowLeft className="size-4" /></IconButton><span className="truncate">{c.name}</span></span>}>
        <IconButton label="Read every document again and rebuild the index" onClick={() => void run("reindex", () => api.kbReindex(c.id), "Read again and indexed.")}>{busy === "reindex" ? <Spinner /> : <RefreshCw className="size-3.5" />}</IconButton>
      </PanelHeader>
      <div className={cn("min-h-0 flex-1 space-y-3 overflow-auto p-3", over && "bg-accent-soft")}>
        <div className="flex flex-wrap gap-1.5">
          <input ref={input} type="file" multiple hidden onChange={(e) => { void add([...(e.target.files ?? [])]); e.target.value = ""; }} />
          <Button size="sm" variant="primary" busy={busy === "add"} onClick={() => input.current?.click()}><Upload className="size-3.5" />Add documents</Button>
          <Button size="sm" onClick={() => setNote(note ? null : { name: "", text: "" })}><NotebookPen className="size-3.5" />Write a note</Button>
          <span className="self-center text-[11.5px] text-faint">PDF, Word, PowerPoint, Markdown, HTML, text. Or drop files here.</span>
        </div>
        {note && (
          <form className="space-y-1.5 rounded-md border border-line bg-surface p-2.5" onSubmit={(e) => { e.preventDefault(); void run("note", async () => { await api.kbAddNote(c.id, note.name || "Note", note.text); setNote(null); }, "Note saved and indexed."); }}>
            <input value={note.name} onChange={(e) => setNote({ ...note, name: e.target.value })} placeholder="Title" aria-label="Title of the note" className={inputCls} />
            <textarea value={note.text} onChange={(e) => setNote({ ...note, text: e.target.value })} rows={6} placeholder="What the analyst should know. Markdown is fine: headings keep their text together when it is searched."
              aria-label="Text of the note" className={cn(inputCls, "h-auto py-1.5 leading-relaxed")} />
            <div className="flex justify-end gap-1.5"><Button size="sm" variant="ghost" type="button" onClick={() => setNote(null)}>Cancel</Button><Button size="sm" variant="primary" type="submit" busy={busy === "note"} disabled={!note.text.trim()}>Save</Button></div>
          </form>
        )}
        {msg && (msg.tone === "err" ? <ErrorNote>{msg.text}</ErrorNote> : <p className="text-[12px] text-ok">{msg.text}</p>)}
        {docs.error && <ErrorNote>{docs.error}</ErrorNote>}
        {docs.data?.length === 0 && <Empty icon={<FilePlus2 className="size-7" />} title="No documents yet">Add the documents the analyst should be able to look things up in: policies, manuals, definitions, meeting notes.</Empty>}
        <ul className="overflow-hidden rounded-md border border-line bg-surface empty:hidden">
          {docs.data?.map((d) => (
            <li key={d.id} className="group flex items-center gap-2 border-b border-line/60 px-2.5 py-1.5 last:border-0">
              <FileText className={cn("size-3.5 shrink-0", d.status === "error" ? "text-err" : "text-accent")} />
              <button type="button" onClick={() => onRead(d)} disabled={d.status !== "ready"} className="min-w-0 flex-1 text-left">
                <span className="block truncate text-[12.5px] font-medium text-fg">{d.name}</span>
                <span className="block truncate text-[11.5px] text-faint">
                  {d.status === "error" ? <span className="text-err">{d.error}</span>
                    : <>{d.pages ? `${d.pages} pages · ` : ""}{fmtInt(d.parts)} parts · {fmtBytes(d.bytes)} · added {fmtAge(d.added_at)}{d.added_by !== "user" ? ` by ${d.added_by}` : ""}</>}
                </span>
              </button>
              <IconButton label={`Remove ${d.name}`} className="size-6" onClick={() => { if (confirm(`Remove "${d.name}" from the knowledge base?`)) void run("rm", () => api.kbRemove(d.id)); }}><Trash2 className="size-3" /></IconButton>
            </li>
          ))}
        </ul>
        <p className="text-[11.5px] leading-snug text-faint">Indexed with {c.embedder} in {c.store === "chroma" ? "Chroma" : "the built-in store"}. Searches match by meaning and by exact words, so product codes and names are found too.</p>
      </div>
    </div>
  );
}

export function LibraryPanel({ refreshKey }: { refreshKey: number }) {
  const kb = useLoad(() => api.kb(), [refreshKey]);
  const [open, setOpen] = useState<string | null>(null);
  const [reading, setReading] = useState<{ doc: string; title: string; part: number } | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<KbHit[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);

  const search = async () => {
    if (!q.trim()) { setHits(null); return; }
    setSearching(true); setError(null);
    try { setHits((await api.kbSearch(q.trim(), undefined, 8)).hits); } catch (e) { setError(errText(e)); } finally { setSearching(false); }
  };
  const create = async () => {
    setError(null);
    try { const c = await api.saveKbCollection({ name, description }); setName(""); setDescription(""); setAdding(false); kb.reload(); setOpen(c.id); } catch (e) { setError(errText(e)); }
  };
  const act = (fn: () => Promise<unknown>) => { setError(null); fn().then(kb.reload, (e) => setError(errText(e))); };

  if (reading) return <Reader {...reading} onBack={() => setReading(null)} />;
  const current = kb.data?.collections.find((c) => c.id === open);
  if (current) return <Documents c={current} onBack={() => setOpen(null)} onChanged={kb.reload} onRead={(d) => setReading({ doc: d.id, title: d.title || d.name, part: 0 })} />;

  const engine = kb.data?.engine;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="Knowledge base">
        <Button size="sm" variant="ghost" onClick={() => setAdding(!adding)}><Plus className="size-3.5" />Collection</Button>
      </PanelHeader>
      <PanelNote icon={<BookOpen className="size-3.5" />}>
        Documents the analyst can look things up in. Pick which collections a conversation may search when you start it; nothing here is read unless a search finds it.
      </PanelNote>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
        {kb.error && <ErrorNote>{kb.error}</ErrorNote>}
        {error && <ErrorNote>{error}</ErrorNote>}
        {adding && (
          <form className="space-y-1.5 rounded-md border border-line bg-surface p-2.5" onSubmit={(e) => { e.preventDefault(); void create(); }}>
            <input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Name, for example: Policies" aria-label="Name of the collection" className={inputCls} />
            <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What is in it (the analyst sees this line)" aria-label="Description" className={inputCls} />
            <div className="flex justify-end gap-1.5"><Button size="sm" variant="ghost" type="button" onClick={() => setAdding(false)}>Cancel</Button><Button size="sm" variant="primary" type="submit" disabled={!name.trim()}>Create</Button></div>
          </form>
        )}
        {kb.data && kb.data.collections.length > 0 && (
          <form onSubmit={(e) => { e.preventDefault(); void search(); }} className="flex gap-1.5">
            <label className="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-md border border-line-strong bg-surface px-2 focus-within:border-accent">
              <Search className="size-3.5 shrink-0 text-faint" />
              <input value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value) setHits(null); }} placeholder="Try a search, as the analyst would" aria-label="Search the knowledge base"
                className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-faint" />
            </label>
            <Button type="submit" busy={searching} disabled={!q.trim()}>Search</Button>
          </form>
        )}
        {hits && <Hits hits={hits} onOpen={(h) => setReading({ doc: h.doc, title: h.name, part: Math.max(0, h.n - 1) })} />}
        {!hits && kb.data?.collections.length === 0 && !adding && (
          <Empty icon={<BookOpen className="size-7" />} title="No collections yet">A collection is a set of documents on one subject. Create one, add your policies, manuals or notes, and the analyst can answer from them and say where it read it.</Empty>
        )}
        {!hits && (
          <ul className="space-y-2">
            {kb.data?.collections.map((c) => (
              <li key={c.id} className="group rounded-md border border-line bg-surface p-2.5 hover:border-accent/60">
                <div className="flex items-start gap-2">
                  <button type="button" onClick={() => setOpen(c.id)} className="min-w-0 flex-1 text-left">
                    <span className="block truncate text-[13px] font-semibold text-fg">{c.name}</span>
                    {c.description && <span className="block text-[12px] leading-snug text-muted">{c.description}</span>}
                    <span className="mt-0.5 block text-[11.5px] text-faint">{c.documents} document{c.documents === 1 ? "" : "s"} · {fmtInt(c.parts)} parts · changed {fmtAge(c.updated_at)}</span>
                  </button>
                  <IconButton label={`Delete the collection ${c.name}`} className="size-6" onClick={() => { if (confirm(`Delete the collection "${c.name}" and its ${c.documents} document(s)?`)) act(() => api.deleteKbCollection(c.id)); }}><Trash2 className="size-3" /></IconButton>
                </div>
                <label className="mt-1.5 flex items-center gap-2 text-[12px] text-muted">
                  <Toggle checked={c.default_on} onChange={(v) => act(() => api.saveKbCollection({ default_on: v }, c.id))} label={`Ticked when a conversation starts: ${c.name}`} />
                  Ticked when a conversation starts
                </label>
              </li>
            ))}
          </ul>
        )}
        {engine && (
          <p className="text-[11.5px] leading-snug text-faint">
            Stored in {engine.store === "chroma" ? "Chroma" : "the built-in store"} on this computer; meaning is measured with {engine.embedder.name}, which also runs here.
            {engine.minilm_problem && <span className="text-warn"> The better local model could not be loaded ({engine.minilm_problem}), so a simpler one is used.</span>}
          </p>
        )}
      </div>
    </div>
  );
}
