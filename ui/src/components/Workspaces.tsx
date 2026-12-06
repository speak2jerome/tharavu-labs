// Workspaces: the folders the analyst works in, like a coding agent's project folder. Any folder of yours can be one
// (its files are the data; Tharavu keeps its own in a hidden .tharavu/ there), or one Tharavu makes. A chat belongs to
// one; new chats start in the default; the panels show the one of the open chat.
import { ArrowUp, Check as CheckIcon, ChevronRight, Folder, FolderOpen, FolderPlus, HardDrive, Lock, Pencil, Pin, PinOff, Star, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type FolderListing, type Session, type Workspace } from "../api";
import { Badge, Button, cn, ErrorNote, fmtAge, fmtBytes, IconButton, inputCls, Spinner } from "../ui";
import { Check, Field, Modal } from "./dialog";
import { errText, useLoad } from "./panel";

/** In the header: which workspace the open chat works in. */
export function WorkspaceChip({ name, onClick }: { name: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} title="The folder this conversation works in. Click to manage workspaces."
      className="flex h-7 max-w-[190px] shrink-0 items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 text-[12px] text-muted hover:border-accent hover:text-fg">
      <FolderOpen className="size-3.5 shrink-0 text-accent" /><span className="truncate">{name}</span>
    </button>
  );
}

/** Browse the computer's folders (names only) and choose one. Used to open a folder as a workspace and in onboarding. */
export function FolderPicker({ onChoose, choosing, label = "Use this folder", start }: {
  onChoose: (path: string) => void | Promise<void>; choosing?: boolean; label?: string; start?: string | null;
}) {
  const [where, setWhere] = useState<string | null>(start ?? null);
  const [list, setList] = useState<FolderListing | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setError(null);
    api.folders(where).then((l) => { if (live) { setList(l); setTyped(l.path ?? ""); } }, (e) => { if (live) setError(errText(e)); });
    return () => { live = false; };
  }, [where]);
  const crumbs = list?.path ? list.path.split(/(?<=[\\/])/).reduce<{ name: string; path: string }[]>((acc, part) => {
    const path = (acc[acc.length - 1]?.path ?? "") + part;
    return [...acc, { name: part.replace(/[\\/]$/, "") || part, path }];
  }, []) : [];
  return (
    <div className="rounded-xl border border-line bg-surface/70">
      <div className="flex items-center gap-1 border-b border-line px-2 py-1.5">
        <IconButton label="Up one folder" disabled={!list?.parent && !list?.path} onClick={() => setWhere(list?.parent ?? null)} className="size-7"><ArrowUp className="size-3.5" /></IconButton>
        <nav aria-label="Where you are" className="no-scrollbar flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto text-[12.5px]">
          <button type="button" onClick={() => setWhere(null)} className="shrink-0 rounded px-1 text-muted hover:text-fg">This computer</button>
          {crumbs.map((c) => (
            <span key={c.path} className="flex shrink-0 items-center gap-0.5"><ChevronRight className="size-3 text-faint" />
              <button type="button" onClick={() => setWhere(c.path)} className="rounded px-1 text-fg hover:text-accent">{c.name}</button></span>
          ))}
        </nav>
      </div>
      <ul className="max-h-[260px] min-h-[120px] overflow-auto p-1" aria-label="Folders">
        {!list && !error && <li className="flex justify-center py-6"><Spinner /></li>}
        {list && list.dirs.length === 0 && <li className="px-2 py-4 text-[12.5px] text-faint">No folders in here.</li>}
        {list?.dirs.map((d) => (
          <li key={d.path}>
            <button type="button" onClick={() => setWhere(d.path)}
              className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[13px] text-fg hover:bg-accent-soft focus-visible:bg-accent-soft">
              {list.path ? <Folder className="size-4 shrink-0 text-accent" /> : <HardDrive className="size-4 shrink-0 text-accent" />}
              <span className="min-w-0 flex-1 truncate">{d.name}</span><ChevronRight className="size-3.5 shrink-0 text-faint" />
            </button>
          </li>
        ))}
      </ul>
      <form className="flex flex-wrap items-center gap-2 border-t border-line p-2" onSubmit={(e) => { e.preventDefault(); if (typed.trim()) setWhere(typed.trim()); }}>
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Or type a folder's path" aria-label="Folder path" spellCheck={false}
          className={cn(inputCls, "min-w-[200px] flex-1 font-mono text-[12px]")} />
        <Button type="button" variant="primary" size="sm" busy={choosing} disabled={!list?.path || !!list.refused} onClick={() => list?.path && void onChoose(list.path)}>
          <CheckIcon className="size-3.5" />{label}
        </Button>
      </form>
      {(error || list?.refused) && <p className="px-3 pb-2 text-[12px] text-err">{error ?? list?.refused}</p>}
      {list?.workspace && <p className="px-3 pb-2 text-[12px] text-muted">This folder is already one of your workspaces.</p>}
    </div>
  );
}

function Row({ w, mine, session, onChanged, onMove }: { w: Workspace; mine: boolean; session: Session | null; onChanged: () => void; onMove: (wid: string) => Promise<void> }) {
  const [edit, setEdit] = useState(false);
  const [name, setName] = useState(w.name);
  const [description, setDescription] = useState(w.description);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (what: string, fn: () => Promise<unknown>) => { setBusy(what); setError(null); try { await fn(); onChanged(); } catch (e) { setError(errText(e)); } finally { setBusy(null); } };
  const yours = w.layout === "folder";
  return (
    <li className={cn("rounded-xl border bg-surface p-3 transition-colors", w.default ? "border-accent/50" : "border-line")}>
      {!edit ? (
        <div className="flex items-start gap-2.5">
          <FolderOpen className="mt-0.5 size-4 shrink-0 text-accent" />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="truncate text-[13.5px] font-semibold text-fg">{w.name}</span>
              {w.default && <Badge tone="accent">default</Badge>}
              {mine && <Badge tone="accent">this conversation</Badge>}
              {yours ? <Badge>your folder</Badge> : w.main ? <Badge>main</Badge> : null}
              {w.read_only && <Badge><Lock className="mr-0.5 inline size-3" />read-only</Badge>}
              {!w.exists && <Badge tone="err">folder missing</Badge>}
            </div>
            {w.description && <p className="text-[12px] leading-snug text-muted">{w.description}</p>}
            <p className="mt-0.5 text-[11.5px] text-faint">
              {w.chats} conversation{w.chats === 1 ? "" : "s"}
              {w.usage && ` · ${w.usage.files}${w.usage.more ? "+" : ""} files, ${fmtBytes(w.usage.bytes) || "0 B"}`}
              {w.last_used ? ` · used ${fmtAge(w.last_used)}` : ""}
            </p>
            <p className="mt-0.5 select-all truncate font-mono text-[11px] text-faint" title={w.path}>{w.path}</p>
          </div>
          <div className="flex shrink-0 flex-wrap justify-end gap-0.5">
            {session && !mine && w.exists && <Button size="sm" variant="ghost" busy={busy === "move"} onClick={() => void run("move", () => onMove(w.id))} title="This conversation continues in that workspace. Files it already made stay where they are.">Move chat here</Button>}
            {!w.default && w.exists && <IconButton label={`Make ${w.name} the default: new conversations start there`} onClick={() => void run("default", () => api.updateWorkspace(w.id, { default: true }))}><Star className="size-3.5" /></IconButton>}
            {!w.main && <IconButton label={w.pinned ? `Unpin ${w.name}` : `Pin ${w.name} to the top`} onClick={() => void run("pin", () => api.updateWorkspace(w.id, { pinned: !w.pinned }))}>{w.pinned ? <PinOff className="size-3.5" /> : <Pin className="size-3.5" />}</IconButton>}
            <IconButton label={`Rename ${w.name}`} onClick={() => setEdit(true)}><Pencil className="size-3.5" /></IconButton>
            {!w.main && <IconButton label={yours ? `Forget ${w.name} (its files stay)` : `Delete ${w.name}`} onClick={() => setAsking(true)}><Trash2 className="size-3.5" /></IconButton>}
          </div>
        </div>
      ) : (
        <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); void run("save", async () => { await api.updateWorkspace(w.id, { name, description }); setEdit(false); }); }}>
          <input data-autofocus value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" className={inputCls} />
          <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What it is for (optional)" aria-label="Description" className={inputCls} />
          {yours && <Check checked={!!w.read_only} onChange={(v) => void run("ro", () => api.updateWorkspace(w.id, { read_only: v }))}
            hint="The analyst can read every file but only add new ones, in outputs/. Applies from the next message.">Open read-only</Check>}
          <div className="flex justify-end gap-1.5"><Button size="sm" variant="ghost" type="button" onClick={() => setEdit(false)}>Close</Button><Button size="sm" variant="primary" busy={busy === "save"} type="submit">Save</Button></div>
        </form>
      )}
      {asking && (yours ? (
        <div className="mt-2 rounded-lg border border-line bg-sunken p-2.5 text-[12.5px] text-fg">
          <p>Forget “{w.name}”? It leaves this list; <strong>every file in the folder stays</strong>, including what the analyst made there.{w.chats > 0 && ` It has ${w.chats} conversation${w.chats === 1 ? "" : "s"}.`}</p>
          <div className="mt-2 flex flex-wrap justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
            {w.chats > 0 && <Button size="sm" busy={busy === "keep"} onClick={() => void run("keep", () => api.deleteWorkspace(w.id, "keep"))}>Forget, keep the conversations</Button>}
            <Button size="sm" variant="danger" busy={busy === "delete"} onClick={() => void run("delete", () => api.deleteWorkspace(w.id, "delete"))}>{w.chats > 0 ? "Forget it and delete its conversations" : "Forget"}</Button>
          </div>
        </div>
      ) : (
        <div className="mt-2 rounded-lg border border-err/30 bg-err-soft p-2.5 text-[12.5px] text-fg">
          <p>Delete “{w.name}” and <strong>every file in it</strong>? This cannot be undone.{w.chats > 0 && ` It has ${w.chats} conversation${w.chats === 1 ? "" : "s"}.`}</p>
          <div className="mt-2 flex flex-wrap justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
            {w.chats > 0 && <Button size="sm" variant="danger" busy={busy === "keep"} onClick={() => void run("keep", () => api.deleteWorkspace(w.id, "keep"))} title="The conversations stay readable; their files are gone.">Delete the files, keep the conversations</Button>}
            <Button size="sm" variant="danger" busy={busy === "delete"} onClick={() => void run("delete", () => api.deleteWorkspace(w.id, "delete"))}>{w.chats > 0 ? "Delete files and conversations" : "Delete"}</Button>
          </div>
        </div>
      ))}
      {error && <p className="mt-1.5 text-[12px] text-err">{error}</p>}
    </li>
  );
}

export function WorkspacesDialog({ session, onClose, onChanged, onMove }: {
  session: Session | null; onClose: () => void; onChanged: () => void; onMove: (wid: string) => Promise<void>;
}) {
  const list = useLoad(() => api.workspaces(true), []);
  const [adding, setAdding] = useState<"folder" | "new" | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [copyFrom, setCopyFrom] = useState("");
  const [readOnly, setReadOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const changed = () => { list.reload(); onChanged(); };
  const act = async (fn: () => Promise<Workspace>, said: (w: Workspace) => string) => {
    setBusy(true); setError(null); setDone(null);
    try { const w = await fn(); setDone(said(w)); setAdding(null); setName(""); setDescription(""); setCopyFrom(""); changed(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const mine = session?.workspace ?? "main";
  return (
    <Modal title="Workspaces" onClose={onClose} wide>
      <p className="pb-2.5 text-[12.5px] leading-snug text-muted">
        A workspace is a folder the analyst works in. Open any folder of yours: its files are the data, wherever they are in it, and what the analyst
        makes goes in its outputs/ folder. In a conversation the analyst sees that one folder and nothing else. New conversations start in the default (★).
      </p>
      <div className="mb-3 flex flex-wrap gap-2">
        <Button variant={adding === "folder" ? "primary" : "outline"} onClick={() => setAdding(adding === "folder" ? null : "folder")}><FolderOpen className="size-4" />Open a folder</Button>
        <Button variant={adding === "new" ? "primary" : "outline"} onClick={() => setAdding(adding === "new" ? null : "new")}><FolderPlus className="size-4" />New empty workspace</Button>
      </div>
      {adding === "folder" && (
        <div className="mb-3 space-y-2">
          <FolderPicker choosing={busy} label="Open this folder" onChoose={(path) => act(() => api.createWorkspace({ path, read_only: readOnly }),
            (w) => `“${w.name}” is a workspace now. Choose it when you start a conversation, or make it the default.`)} />
          <Check checked={readOnly} onChange={setReadOnly} hint="The analyst can read every file but only add new ones, in outputs/.">Open read-only</Check>
        </div>
      )}
      {adding === "new" && (
        <form className="mb-3 rounded-xl border border-dashed border-line-strong p-3" onSubmit={(e) => { e.preventDefault(); void act(() => api.createWorkspace({ name, description, copy_data_from: copyFrom || undefined }), (w) => `“${w.name}” is ready.`); }}>
          <div className="grid gap-2 sm:grid-cols-2">
            <Field label="Name"><input data-autofocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Q2 board pack" className={inputCls} /></Field>
            <Field label="Start with"><select value={copyFrom} onChange={(e) => setCopyFrom(e.target.value)} className={inputCls}>
              <option value="">Nothing: an empty folder</option>
              {list.data?.map((w) => <option key={w.id} value={w.id}>A copy of the data files of “{w.name}”</option>)}
            </select></Field>
            <Field label="What it is for (optional)" className="sm:col-span-2"><input value={description} onChange={(e) => setDescription(e.target.value)} className={inputCls} /></Field>
          </div>
          <div className="mt-2 flex justify-end"><Button variant="primary" size="sm" type="submit" busy={busy} disabled={!name.trim()}>Create</Button></div>
        </form>
      )}
      {done && <p className="mb-2 flex items-center gap-1 text-[12.5px] text-ok"><CheckIcon className="size-3.5 shrink-0" />{done}</p>}
      {error && <div className="mb-2"><ErrorNote>{error}</ErrorNote></div>}
      {list.error && <ErrorNote>{list.error}</ErrorNote>}
      {!list.data && !list.error && <div className="flex justify-center py-6"><Spinner /></div>}
      <ul className="space-y-2">
        {list.data?.map((w) => <Row key={w.id} w={w} mine={!!session && w.id === mine} session={session} onChanged={changed} onMove={onMove} />)}
      </ul>
    </Modal>
  );
}
