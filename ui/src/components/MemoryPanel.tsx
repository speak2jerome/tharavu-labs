// Everything the analyst remembers between chats, in one place the user can read, edit and delete.
import { BookMarked, MessageSquare, Pin, PinOff, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type Fact, type MemoryMode } from "../api";
import { Button, cn, Empty, ErrorNote, fmtAge, IconButton, inputCls, SectionTitle, Spinner } from "../ui";
import { errText, PanelHeader, PanelNote, useLoad } from "./panel";

function FactRow({ f, onChanged }: { f: Fact; onChanged: () => void }) {
  const [edit, setEdit] = useState<string | null>(null);
  const save = async () => { if (edit !== null && edit.trim() && edit.trim() !== f.text) await api.updateFact(f.id, { text: edit.trim() }).catch(() => undefined); setEdit(null); onChanged(); };
  return (
    <li className="group flex items-start gap-1.5 border-b border-line/60 px-2.5 py-1.5 last:border-0">
      <IconButton label={f.pinned ? "Unpin: no longer always included" : "Pin: always include in every chat"} className="size-6"
        onClick={() => { void api.updateFact(f.id, { pinned: !f.pinned }).then(onChanged); }}>
        {f.pinned ? <Pin className="size-3 fill-current text-accent" /> : <PinOff className="touch-show size-3 opacity-0 group-hover:opacity-100" />}
      </IconButton>
      <div className="min-w-0 flex-1">
        {edit === null ? (
          <button type="button" onClick={() => setEdit(f.text)} title="Edit" className="block w-full text-left text-[12.5px] leading-snug text-fg hover:text-accent">{f.text}</button>
        ) : (
          <textarea autoFocus rows={2} value={edit} onChange={(e) => setEdit(e.target.value)} onBlur={() => void save()}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void save(); } if (e.key === "Escape") setEdit(null); }}
            className={cn(inputCls, "h-auto py-1.5")} aria-label="Edit the fact" />
        )}
        <div className="text-[11px] text-faint">{f.kind} · saved by {f.by === "user" ? "you" : "the analyst"} · {fmtAge(f.created_at)}</div>
      </div>
      <IconButton label="Delete this fact" className="touch-show size-6 opacity-0 focus:opacity-100 group-hover:opacity-100" onClick={() => { void api.deleteFact(f.id).then(onChanged); }}><Trash2 className="size-3" /></IconButton>
    </li>
  );
}

const MODE_HELP: Record<MemoryMode, string> = {
  none: "New chats start with nothing from earlier ones.",
  facts: "New chats start with the facts below.",
  recent: "New chats start with the facts below and short summaries of your latest chats.",
};

export function MemoryPanel({ refreshKey, onOpenSession }: { refreshKey: number; onOpenSession: (sid: string) => void }) {
  const mem = useLoad(() => api.memory(), [refreshKey]);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const add = async () => {
    setError(null);
    try { await api.addFact(text.trim(), true); setText(""); mem.reload(); } catch (e) { setError(errText(e)); }
  };
  const setDefault = async (m: MemoryMode) => { try { await api.saveSettings({ memory_default: m }); mem.reload(); } catch (e) { setError(errText(e)); } };
  const forgetAll = async () => {
    if (!confirm("Forget every saved fact and every chat summary? The chats themselves stay; the analyst just no longer remembers them.")) return;
    await api.forgetEverything().catch((e) => setError(errText(e)));
    mem.reload();
  };
  const d = mem.data;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="Memory" />
      <PanelNote icon={<BookMarked className="size-4 text-accent" />}>
        What the analyst carries from one chat to the next. It is kept on this computer only. Each chat can opt out, or start from a clean slate, with the Memory control under the message box.
      </PanelNote>
      <div className="min-h-0 flex-1 space-y-4 overflow-auto p-3">
        {(mem.error || error) && <ErrorNote>{mem.error ?? error}</ErrorNote>}
        {mem.loading && !d && <div className="flex justify-center py-8"><Spinner /></div>}
        {d && (
          <>
            <section>
              <SectionTitle>New chats</SectionTitle>
              <div className="grid grid-cols-3 gap-1 rounded-md border border-line bg-sunken p-0.5" role="radiogroup" aria-label="What a new chat starts with">
                {(["none", "facts", "recent"] as const).map((m) => (
                  <button key={m} type="button" role="radio" aria-checked={d.default === m} onClick={() => void setDefault(m)}
                    className={cn("rounded px-2 py-1 text-[12.5px] font-medium", d.default === m ? "bg-surface text-fg shadow-sm" : "text-muted hover:text-fg")}>
                    {m === "none" ? "Nothing" : m === "facts" ? "Facts" : "Facts + chats"}
                  </button>
                ))}
              </div>
              <p className="mt-1 text-[11.5px] text-faint">{MODE_HELP[d.default]}</p>
            </section>
            <section>
              <SectionTitle>Facts and preferences ({d.facts.length})</SectionTitle>
              <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) void add(); }} className="mb-2 flex gap-2">
                <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Our financial year starts in April" aria-label="New fact" className={inputCls} />
                <Button type="submit" disabled={text.trim().length < 8}>Add</Button>
              </form>
              {d.facts.length === 0
                ? <p className="text-[12px] leading-snug text-muted">Nothing saved yet. Add what you would otherwise repeat in every chat: definitions, conventions, how you like results presented. You can also say “remember that …” in a chat.</p>
                : <ul className="overflow-hidden rounded-md border border-line bg-surface">{d.facts.map((f) => <FactRow key={f.id} f={f} onChanged={mem.reload} />)}</ul>}
            </section>
            <section>
              <SectionTitle>Remembered chats ({d.chats.length})</SectionTitle>
              {d.chats.length === 0
                ? <Empty icon={<MessageSquare className="size-6" />} title="No chats remembered yet">After a chat produces an answer, a short summary of it is kept here.</Empty>
                : (
                  <ul className="space-y-1.5">
                    {d.chats.map((c) => (
                      <li key={c.session} className="group rounded-md border border-line bg-surface px-2.5 py-2">
                        <div className="flex items-center gap-1.5">
                          <button type="button" onClick={() => onOpenSession(c.session)} className="min-w-0 flex-1 truncate text-left text-[12.5px] font-medium text-fg hover:text-accent">{c.title}</button>
                          <span className="shrink-0 text-[11px] text-faint">{fmtAge(c.updated_at)}</span>
                          <IconButton label="Forget this chat" className="touch-show size-6 opacity-0 focus:opacity-100 group-hover:opacity-100"
                            onClick={() => { void api.forgetChat(c.session).then(mem.reload); }}><Trash2 className="size-3" /></IconButton>
                        </div>
                        <p className="mt-0.5 line-clamp-4 whitespace-pre-line text-[12px] leading-snug text-muted">{c.summary}</p>
                        {c.files.length > 0 && <p className="mt-1 truncate font-mono text-[11px] text-faint">{c.files.join("  ")}</p>}
                      </li>
                    ))}
                  </ul>
                )}
            </section>
            {(d.facts.length > 0 || d.chats.length > 0) && (
              <section className="border-t border-line pt-3">
                <Button variant="danger" size="sm" onClick={() => void forgetAll()}><Trash2 className="size-3.5" />Forget everything</Button>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}
