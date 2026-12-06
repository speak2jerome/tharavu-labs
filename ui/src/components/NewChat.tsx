// Starting a chat: what it carries over. A workspace (an existing one or a new, empty one), memory, the knowledge
// base, the semantic layer, and the model it runs on: each a choice the user ticks before the first message.
import { BookMarked, BookOpen, Cpu, FolderOpen, Ruler } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type HarnessChoice, type KbCollection, type MemoryMode, type ModelChoice, type NewChat, type SemSpace, type SemState, type Workspace } from "../api";
import { Button, ErrorNote, inputCls, Spinner } from "../ui";
import { Check, Field, fmtUsd, Modal, Radio } from "./dialog";
import { errText } from "./panel";
import { FolderPicker } from "./Workspaces";

const KEY = "tharavu.newchat";
type Saved = { memoryOn: boolean; memory: MemoryMode; save: boolean; kbOn: boolean; semOn: boolean };
const saved = (): Partial<Saved> => { try { return JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Saved>; } catch { return {}; } };

function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="border-b border-line/70 py-2.5 last:border-0">
      <h3 className="mb-1 flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-faint">{icon}{title}</h3>
      {children}
    </section>
  );
}

export function modelLabel(m: ModelChoice): string {
  const price = m.price.input != null || m.price.output != null ? ` · ${fmtUsd(m.price.input ?? 0)} in / ${fmtUsd(m.price.output ?? 0)} out per 1M` : "";
  return `${m.name}${m.kind === "cloud" ? ` · ${m.local ? "on this computer" : m.provider ?? "cloud"}` : " · on this computer"}${price}`;
}

export function NewChatDialog({ currentWorkspace, memoryDefault, onClose, onCreate }: {
  currentWorkspace: string; memoryDefault: MemoryMode; onClose: () => void; onCreate: (init: NewChat) => Promise<void>;
}) {
  const s = useMemo(saved, []);
  const [spaces, setSpaces] = useState<Workspace[] | null>(null);
  const [kb, setKb] = useState<KbCollection[] | null>(null);
  const [sem, setSem] = useState<SemState | null>(null);
  const [models, setModels] = useState<ModelChoice[] | null>(null);
  const [harnesses, setHarnesses] = useState<HarnessChoice[]>([]);
  const [harness, setHarness] = useState("");

  const [wsMode, setWsMode] = useState<"existing" | "folder" | "new">("existing");
  const [opening, setOpening] = useState(false);
  const [ws, setWs] = useState(currentWorkspace);
  const [wsName, setWsName] = useState("");
  const [copyFrom, setCopyFrom] = useState("");
  const [memoryOn, setMemoryOn] = useState(s.memoryOn ?? memoryDefault !== "none");
  const [memory, setMemory] = useState<MemoryMode>(s.memory && s.memory !== "none" ? s.memory : memoryDefault === "none" ? "facts" : memoryDefault);
  const [save, setSave] = useState(s.save ?? true);
  const [kbOn, setKbOn] = useState(s.kbOn ?? true);
  const [kbPick, setKbPick] = useState<Set<string>>(new Set());
  const [semOn, setSemOn] = useState(s.semOn ?? true);
  const [semSpaces, setSemSpaces] = useState<Set<SemSpace>>(new Set(["user", "model"]));
  const [domains, setDomains] = useState<Set<string> | null>(null);       // null: every domain
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.workspaces().then(setSpaces, () => setSpaces([]));
    api.kb().then((k) => { setKb(k.collections); setKbPick(new Set(k.collections.filter((c) => c.default_on).map((c) => c.id))); }, () => setKb([]));
    api.semantic().then(setSem, () => setSem(null));
    api.modelChoices().then(setModels, () => setModels([]));
    api.harnessChoices().then(setHarnesses, () => setHarnesses([]));
  }, []);

  const counts = useMemo(() => {
    const n = { user: 0, model: 0 };
    for (const d of sem?.definitions ?? []) if (d.status === "active") n[d.space] += 1;
    return n;
  }, [sem]);
  const domainList = (sem?.domains ?? []).filter((d) => d.domain);
  const hasSem = counts.user + counts.model > 0;
  const hasKb = (kb?.length ?? 0) > 0;
  const loading = !spaces || !kb || !models;

  const start = async () => {
    setError(null);
    if (wsMode === "new" && !wsName.trim()) { setError("Give the new workspace a name."); return; }
    if (wsMode === "folder") { setError("Choose the folder first (Work in this folder)."); return; }
    const init: NewChat = {
      memory: memoryOn ? memory : "none", save_memory: save,
      kb: kbOn && hasKb ? [...kbPick] : [],
      semantic: semOn && hasSem ? { spaces: [...semSpaces], domains: domains ? [...domains] : null } : { spaces: [], domains: null },
      model: model || null,
      harness: harness || null,
    };
    if (wsMode === "new") { init.new_workspace = wsName.trim(); if (copyFrom) init.copy_data_from = copyFrom; } else init.workspace = ws;
    localStorage.setItem(KEY, JSON.stringify({ memoryOn, memory, save, kbOn, semOn } satisfies Saved));
    setBusy(true);
    try { await onCreate(init); onClose(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const toggle = <T,>(set: Set<T>, v: T, on: boolean) => { const next = new Set(set); if (on) next.add(v); else next.delete(v); return next; };

  return (
    <Modal title="New conversation" onClose={onClose}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" busy={busy} disabled={loading} onClick={() => void start()}>Start</Button></>}>
      <p className="pb-1 text-[12.5px] leading-snug text-muted">Choose what this conversation starts with. Everything here can be changed later, except the workspace's files.</p>
      {loading && <div className="flex justify-center py-6"><Spinner /></div>}
      {!loading && (
        <form onSubmit={(e) => { e.preventDefault(); void start(); }}>
          <Section icon={<FolderOpen className="size-3.5" />} title="Workspace">
            <Radio name="ws" checked={wsMode === "existing"} onChange={() => setWsMode("existing")} hint="The analyst sees the files that are already there: data, earlier outputs, notes.">
              Continue in an existing workspace
            </Radio>
            {wsMode === "existing" && (
              <div className="ml-7 mt-1">
                <select value={ws} onChange={(e) => setWs(e.target.value)} aria-label="Workspace" className={inputCls}>
                  {spaces!.map((w) => <option key={w.id} value={w.id}>{w.default ? "★ " : ""}{w.name}{w.layout === "folder" ? " · your folder" : ""}{w.chats ? ` · ${w.chats} chat${w.chats === 1 ? "" : "s"}` : ""}{w.usage ? ` · ${w.usage.files} files` : ""}</option>)}
                </select>
              </div>
            )}
            <Radio name="ws" checked={wsMode === "folder"} onChange={() => setWsMode("folder")} hint="Any folder on this computer: its files are the data, and what the analyst makes goes in its outputs/ folder.">
              A folder of yours
            </Radio>
            {wsMode === "folder" && (
              <div className="ml-7 mt-1">
                <FolderPicker choosing={opening} label="Work in this folder" onChoose={async (path) => {
                  setOpening(true); setError(null);
                  try {
                    const w = await api.createWorkspace({ path });
                    setSpaces((list) => (list?.some((x) => x.id === w.id) ? list : [...(list ?? []), w]));
                    setWs(w.id); setWsMode("existing");
                  } catch (e) { setError(errText(e)); } finally { setOpening(false); }
                }} />
              </div>
            )}
            <Radio name="ws" checked={wsMode === "new"} onChange={() => setWsMode("new")} hint="An empty folder of its own. Nothing from other workspaces is visible to the analyst in this chat.">
              Start with a new workspace
            </Radio>
            {wsMode === "new" && (
              <div className="ml-7 mt-1 space-y-1.5">
                <input data-autofocus value={wsName} onChange={(e) => setWsName(e.target.value)} placeholder="Name, for example: Q2 board pack" aria-label="Name of the new workspace" className={inputCls} />
                <select value={copyFrom} onChange={(e) => setCopyFrom(e.target.value)} aria-label="Copy data files from" className={inputCls}>
                  <option value="">Start empty</option>
                  {spaces!.map((w) => <option key={w.id} value={w.id}>Copy the data files of “{w.name}”</option>)}
                </select>
              </div>
            )}
          </Section>

          <Section icon={<BookMarked className="size-3.5" />} title="Memory">
            <Check checked={memoryOn} onChange={setMemoryOn} hint="Off: a clean slate. Nothing from earlier chats is given to the analyst.">Carry over memory</Check>
            {memoryOn && (
              <div className="ml-6">
                <Radio name="mem" checked={memory === "facts"} onChange={() => setMemory("facts")}>Saved facts and preferences</Radio>
                <Radio name="mem" checked={memory === "recent"} onChange={() => setMemory("recent")}>Saved facts, and short summaries of recent chats</Radio>
              </div>
            )}
            <Check checked={save} onChange={setSave}>Remember this chat in later ones</Check>
          </Section>

          <Section icon={<BookOpen className="size-3.5" />} title="Knowledge base">
            {!hasKb && <p className="px-1.5 text-[12.5px] text-muted">No collections yet. Add documents under Knowledge and they can be chosen here.</p>}
            {hasKb && <Check checked={kbOn} onChange={setKbOn} hint="The analyst can search these documents. Off: it cannot.">Carry over the knowledge base</Check>}
            {hasKb && kbOn && kb!.map((c) => (
              <Check key={c.id} indent checked={kbPick.has(c.id)} onChange={(v) => setKbPick(toggle(kbPick, c.id, v))}
                hint={`${c.documents} document${c.documents === 1 ? "" : "s"}${c.description ? ` · ${c.description}` : ""}`}>{c.name}</Check>
            ))}
          </Section>

          <Section icon={<Ruler className="size-3.5" />} title="Semantic layer">
            {!hasSem && <p className="px-1.5 text-[12.5px] text-muted">No definitions yet. Metrics and business rules added under Definitions can be chosen here.</p>}
            {hasSem && <Check checked={semOn} onChange={setSemOn} hint="Metrics, dimensions and rules the analyst uses instead of working them out again.">Carry over the semantic layer</Check>}
            {hasSem && semOn && (
              <>
                <Check indent checked={semSpaces.has("user")} disabled={counts.user === 0} onChange={(v) => setSemSpaces(toggle(semSpaces, "user", v))} hint={`${counts.user} definition${counts.user === 1 ? "" : "s"} you wrote or adopted`}>Your definitions</Check>
                <Check indent checked={semSpaces.has("model")} disabled={counts.model === 0} onChange={(v) => setSemSpaces(toggle(semSpaces, "model", v))} hint={`${counts.model} the analyst proposed. Yours win where the names are the same.`}>The analyst's definitions</Check>
                {domainList.length > 1 && (
                  <div className="ml-6 mt-1">
                    <Check checked={domains === null} onChange={(v) => setDomains(v ? null : new Set(domainList.map((d) => d.domain)))}>Every subject area</Check>
                    {domains !== null && domainList.map((d) => (
                      <Check key={d.domain} indent checked={domains.has(d.domain)} onChange={(v) => setDomains(toggle(domains, d.domain, v))} hint={`${d.user + d.model} definitions`}>{d.domain}</Check>
                    ))}
                  </div>
                )}
              </>
            )}
          </Section>

          <Section icon={<Cpu className="size-3.5" />} title="Model">
            <Field label="This conversation runs on" help={(() => {
              const m = models!.find((x) => x.id === model) ?? models!.find((x) => x.default);
              if (!m) return "No model is set up yet: add one under Models.";
              return m.kind === "cloud" && !m.local ? "A cloud model: the conversation and the data the analyst reads are sent to that provider." : "Runs on this computer: nothing leaves it.";
            })()}>
              <select value={model} onChange={(e) => setModel(e.target.value)} className={inputCls}>
                <option value="">The default model{models!.find((m) => m.default) ? ` (${models!.find((m) => m.default)!.name})` : ""}</option>
                {models!.map((m) => <option key={m.id} value={m.id}>{modelLabel(m)}</option>)}
              </select>
            </Field>
            {harnesses.length > 0 && (
              <Field label="Harness" help={`${(harnesses.find((h) => h.id === harness) ?? harnesses.find((h) => h.default))?.hint ?? ""} The program that runs the analyst's steps.`}>
                <select value={harness} onChange={(e) => setHarness(e.target.value)} aria-label="Harness" className={inputCls}>
                  <option value="">The default harness{harnesses.find((h) => h.default) ? ` (${harnesses.find((h) => h.default)!.name})` : ""}</option>
                  {harnesses.map((h) => <option key={h.id} value={h.id}>{h.name}{h.version ? ` ${h.version}` : ""}</option>)}
                </select>
              </Field>
            )}
          </Section>
          {error && <div className="pt-2"><ErrorNote>{error}</ErrorNote></div>}
          <button type="submit" hidden />
        </form>
      )}
    </Modal>
  );
}
