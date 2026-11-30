// Workspaces: the folders the analyst works in. A chat belongs to one; the panels show the one of the open chat.
import { Check as CheckIcon, FolderOpen, FolderPlus, Pencil, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type Session, type Workspace } from "../api";
import { Badge, Button, ErrorNote, fmtAge, fmtBytes, IconButton, inputCls, Spinner } from "../ui";
import { Field, Modal } from "./dialog";
import { errText, useLoad } from "./panel";

/** In the header: which workspace the open chat works in. */
export function WorkspaceChip({ name, onClick }: { name: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} title="The workspace this conversation works in. Click to manage workspaces."
      className="flex h-7 max-w-[170px] shrink-0 items-center gap-1.5 rounded-md border border-line bg-surface px-2 text-[12px] text-muted hover:border-accent hover:text-fg">
      <FolderOpen className="size-3.5 shrink-0 text-accent" /><span className="truncate">{name}</span>
    </button>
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
  return (
    <li className="rounded-md border border-line bg-surface p-2.5">
      {!edit ? (
        <div className="flex items-start gap-2">
          <FolderOpen className="mt-0.5 size-4 shrink-0 text-accent" />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="truncate text-[13px] font-semibold text-fg">{w.name}</span>
              {w.main && <Badge>main</Badge>}
              {mine && <Badge tone="accent">this conversation</Badge>}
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
          <div className="flex shrink-0 gap-0.5">
            {session && !mine && w.exists && <Button size="sm" variant="ghost" busy={busy === "move"} onClick={() => void run("move", () => onMove(w.id))} title="This conversation continues in that workspace. Files it already made stay where they are.">Move chat here</Button>}
            <IconButton label={`Rename ${w.name}`} onClick={() => setEdit(true)}><Pencil className="size-3.5" /></IconButton>
            {!w.main && <IconButton label={`Delete ${w.name}`} onClick={() => setAsking(true)}><Trash2 className="size-3.5" /></IconButton>}
          </div>
        </div>
      ) : (
        <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); void run("save", async () => { await api.updateWorkspace(w.id, { name, description }); setEdit(false); }); }}>
          <input data-autofocus value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" className={inputCls} />
          <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What it is for (optional)" aria-label="Description" className={inputCls} />
          <div className="flex justify-end gap-1.5"><Button size="sm" variant="ghost" type="button" onClick={() => setEdit(false)}>Cancel</Button><Button size="sm" variant="primary" busy={busy === "save"} type="submit">Save</Button></div>
        </form>
      )}
      {asking && (
        <div className="mt-2 rounded-md border border-err/30 bg-err-soft p-2.5 text-[12.5px] text-fg">
          <p>Delete “{w.name}” and <strong>every file in it</strong>? This cannot be undone.{w.chats > 0 && ` It has ${w.chats} conversation${w.chats === 1 ? "" : "s"}.`}</p>
          <div className="mt-2 flex flex-wrap justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
            {w.chats > 0 && <Button size="sm" variant="danger" busy={busy === "keep"} onClick={() => void run("keep", () => api.deleteWorkspace(w.id, "keep"))} title="The conversations stay readable; their files are gone.">Delete the files, keep the conversations</Button>}
            <Button size="sm" variant="danger" busy={busy === "delete"} onClick={() => void run("delete", () => api.deleteWorkspace(w.id, "delete"))}>{w.chats > 0 ? "Delete files and conversations" : "Delete"}</Button>
          </div>
        </div>
      )}
      {error && <p className="mt-1.5 text-[12px] text-err">{error}</p>}
    </li>
  );
}

export function WorkspacesDialog({ session, onClose, onChanged, onMove }: {
  session: Session | null; onClose: () => void; onChanged: () => void; onMove: (wid: string) => Promise<void>;
}) {
  const list = useLoad(() => api.workspaces(true), []);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [copyFrom, setCopyFrom] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const changed = () => { list.reload(); onChanged(); };
  const create = async () => {
    setBusy(true); setError(null); setDone(null);
    try {
      const w = await api.createWorkspace({ name, description, copy_data_from: copyFrom || undefined });
      setName(""); setDescription(""); setCopyFrom(""); setDone(`“${w.name}” is ready. Choose it when you start a conversation.`); changed();
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const mine = session?.workspace ?? "main";
  return (
    <Modal title="Workspaces" onClose={onClose} wide>
      <p className="pb-2 text-[12.5px] leading-snug text-muted">
        A workspace is a folder the analyst works in: your data files, what was attached, and everything it makes. In a conversation it sees
        that one folder and nothing of the others. Sources, memory, the knowledge base and definitions are shared, and chosen per conversation.
      </p>
      {list.error && <ErrorNote>{list.error}</ErrorNote>}
      {!list.data && !list.error && <div className="flex justify-center py-6"><Spinner /></div>}
      <ul className="space-y-2">
        {list.data?.map((w) => <Row key={w.id} w={w} mine={!!session && w.id === mine} session={session} onChanged={changed} onMove={onMove} />)}
      </ul>
      <form className="mt-3 rounded-md border border-dashed border-line-strong p-2.5" onSubmit={(e) => { e.preventDefault(); void create(); }}>
        <h3 className="mb-1.5 flex items-center gap-1.5 text-[12.5px] font-semibold text-fg"><FolderPlus className="size-4 text-accent" />A new workspace</h3>
        <div className="grid gap-2 sm:grid-cols-2">
          <Field label="Name"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Q2 board pack" className={inputCls} /></Field>
          <Field label="Start with"><select value={copyFrom} onChange={(e) => setCopyFrom(e.target.value)} className={inputCls}>
            <option value="">Nothing: an empty folder</option>
            {list.data?.map((w) => <option key={w.id} value={w.id}>A copy of the data files of “{w.name}”</option>)}
          </select></Field>
          <Field label="What it is for (optional)" className="sm:col-span-2"><input value={description} onChange={(e) => setDescription(e.target.value)} className={inputCls} /></Field>
        </div>
        <div className="mt-2 flex items-center gap-2">
          {done && <span className="flex min-w-0 flex-1 items-center gap-1 text-[12px] text-ok"><CheckIcon className="size-3.5 shrink-0" />{done}</span>}
          {error && <span className="min-w-0 flex-1 text-[12px] text-err">{error}</span>}
          <Button variant="primary" size="sm" type="submit" busy={busy} disabled={!name.trim()} className="ml-auto">Create</Button>
        </div>
      </form>
    </Modal>
  );
}
