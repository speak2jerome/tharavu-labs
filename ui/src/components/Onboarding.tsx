// The first run: a few short steps, each skippable, then off to chat. Who you are, this computer, what fits it, your
// choice of model and harness, your default folder, documents for the knowledge base, and whether to run the full
// benchmark. Everything chosen here can be changed later (Models, Workspaces, Knowledge, Settings).
import { ArrowLeft, ArrowRight, Check, CircleAlert, Cpu, FolderOpen, Gauge, HardDrive, Loader2, MessageSquare, Sparkles, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Checks, type HarnessChoice, type ModelsState, type Recommendation, type Workspace } from "../api";
import { Badge, Button, cn, ErrorNote, fmtBytes, inputCls } from "../ui";
import { useFocusTrap } from "./dialog";
import { errText } from "./panel";
import { FolderPicker } from "./Workspaces";

const STEPS = ["Welcome", "This computer", "What fits", "Your model", "Your folder", "Documents", "Benchmark", "Ready"] as const;

function Step({ title, lead, children }: { title: string; lead?: string; children?: React.ReactNode }) {
  const h = useRef<HTMLHeadingElement>(null);
  useEffect(() => { h.current?.focus(); }, [title]);
  return (
    <div className="anim-rise space-y-4">
      <div>
        <h2 ref={h} tabIndex={-1} className="text-[24px] font-semibold tracking-tight text-fg outline-none sm:text-[28px]">{title}</h2>
        {lead && <p className="mt-1.5 max-w-[560px] text-[14px] leading-relaxed text-muted">{lead}</p>}
      </div>
      {children}
    </div>
  );
}

export function Onboarding({ initialName, onDone }: { initialName: string; onDone: () => void }) {
  const [at, setAt] = useState(0);
  const [name, setName] = useState(initialName);
  const [checks, setChecks] = useState<Checks | null>(null);
  const [rec, setRec] = useState<Recommendation | null>(null);
  const [models, setModels] = useState<ModelsState | null>(null);
  const [harnesses, setHarnesses] = useState<HarnessChoice[]>([]);
  const [pick, setPick] = useState<string>("");             // "rec" | "profile:<id>" | "download:<repo>|<quant>" | "later"
  const [harness, setHarness] = useState("pi");
  const [folder, setFolder] = useState<"tharavu" | "choose" | "main">("tharavu");
  const [docs, setDocs] = useState<string | null>(null);
  const [bench, setBench] = useState<"now" | "later">("later");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<Workspace | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useFocusTrap(box);

  useEffect(() => { api.harnessChoices().then(setHarnesses, () => undefined); api.models().then(setModels, () => undefined); }, []);
  useEffect(() => {
    if (at === 1 && !checks) api.onboardingChecks().then(setChecks, (e) => setError(errText(e)));
    if (at === 2 && !rec) api.onboardingRecommend().then((r) => { setRec(r); if (!pick) setPick(r.model ? "rec" : "later"); }, (e) => setError(errText(e)));
  }, [at, checks, rec, pick]);

  const run = async (fn: () => Promise<void>) => { setBusy(true); setError(null); try { await fn(); setAt((a) => a + 1); } catch (e) { setError(errText(e)); } finally { setBusy(false); } };
  const local = models?.ok ? models.profiles.filter((p) => p.kind === "local" && p.model_status === "ready") : [];
  const chosenProfile = (): string | null => {
    if (pick === "rec" && rec?.model?.kind === "profile") return rec.model.profile;
    if (pick.startsWith("profile:")) return pick.slice(8);
    return null;
  };

  const next: Record<number, () => Promise<void>> = {
    0: async () => { await api.saveOnboarding({ user_name: name.trim() }); },
    3: async () => {
      const pid = chosenProfile();
      if (pid) await api.useModel(pid);
      const dl = pick === "rec" && rec?.model?.kind === "download" ? rec.model : pick.startsWith("download:") ? { repo: pick.slice(9).split("|")[0]!, quant: pick.slice(9).split("|")[1]! } : null;
      if (dl) await api.hubDownload(dl.repo, dl.quant);
      await api.saveSettings({ harness });
      await api.saveOnboarding({ choice: { model: pid ?? (dl ? `${dl.repo} ${dl.quant}` : null), harness, downloading: !!dl } });
    },
    4: async () => {
      if (folder === "tharavu") {
        const top = await api.folders(null);
        const documents = top.dirs.find((d) => /Documents$/i.test(d.path))?.path ?? top.dirs[0]?.path;
        if (!documents) throw new Error("no Documents folder was found: choose a folder instead");
        const all = await api.workspaces();
        const w = all.find((x) => x.path.replace(/\\/g, "/").toLowerCase() === `${documents}/Tharavu`.replace(/\\/g, "/").toLowerCase())
          ?? await api.createWorkspace({ name: "Tharavu", parent: documents });
        await api.updateWorkspace(w.id, { default: true });
        setMade(w);
      } else if (folder === "main") {
        await api.updateWorkspace("main", { default: true });
      }
    },
  };

  const title = STEPS[at]!;
  const canBenchmark = !!chosenProfile();
  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center overflow-auto p-3 sm:p-6" style={{ background: "var(--backdrop)" }}>
      <div ref={box} role="dialog" aria-modal="true" aria-label="Setting up Tharavu Labs" className="glass-strong w-full max-w-[760px] rounded-[28px] border border-line">
        <div className="flex items-center gap-3 border-b border-line px-5 py-3.5 sm:px-7">
          <img src="/logo.png" alt="" width={28} height={28} className="size-7 rounded-[8px]" />
          <span className="text-[14px] font-semibold tracking-tight">Tharavu <span className="font-normal text-muted">Labs</span></span>
          <ol aria-label="Steps" className="ml-auto flex items-center gap-1.5">
            {STEPS.map((s, i) => <li key={s} aria-current={i === at ? "step" : undefined} title={s}
              className={cn("h-1.5 rounded-full transition-all duration-300", i === at ? "w-6 bg-accent" : i < at ? "w-1.5 bg-accent/60" : "w-1.5 bg-line-strong")} />)}
          </ol>
          <span className="sr-only">Step {at + 1} of {STEPS.length}: {title}</span>
        </div>
        <div className="min-h-[380px] px-5 py-6 sm:px-7">
          {at === 0 && (
            <Step title="Welcome" lead="Tharavu Labs is a data analyst that runs on your computer. A few short questions and it is ready; each can be skipped and changed later.">
              <label className="block max-w-[420px]">
                <span className="mb-1 block text-[13px] font-medium text-fg">What should the analyst call you?</span>
                <input data-autofocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" autoComplete="given-name" className={inputCls}
                  onKeyDown={(e) => { if (e.key === "Enter") void run(next[0]!); }} />
              </label>
            </Step>
          )}
          {at === 1 && (
            <Step title={`This computer${name ? `, ${name.split(" ")[0]}` : ""}`} lead="What the Studio found, and whether everything it needs is here.">
              {!checks && <p className="flex items-center gap-2 text-[13px] text-muted"><Loader2 className="size-4 animate-spin" />Looking…</p>}
              {checks && (
                <>
                  <MachineLine m={checks.machine} />
                  <ul className="grid gap-2 sm:grid-cols-2">
                    {checks.items.map((c) => (
                      <li key={c.id} className="rounded-2xl border border-line bg-surface p-3">
                        <div className="flex items-center gap-2 text-[13px] font-medium text-fg">
                          {c.ok ? <Check className="size-4 text-ok" /> : <CircleAlert className="size-4 text-warn" />}{c.label}
                          {c.optional && <Badge>optional</Badge>}
                        </div>
                        <p className="mt-0.5 text-[12.5px] text-muted">{c.detail}</p>
                        {c.fix && <p className="mt-1 text-[12px] leading-snug text-faint">{c.fix}</p>}
                      </li>
                    ))}
                  </ul>
                  <Button size="sm" variant="ghost" onClick={() => { setChecks(null); api.onboardingChecks().then(setChecks, (e) => setError(errText(e))); }}>Check again</Button>
                </>
              )}
            </Step>
          )}
          {at === 2 && (
            <Step title="What fits" lead="A quick fit, from the model files' headers: nothing is downloaded and nothing is tested yet.">
              {!rec && <p className="flex items-center gap-2 text-[13px] text-muted"><Loader2 className="size-4 animate-spin" />Reading model headers and this graphics card… (a minute or two)</p>}
              {rec && (
                <>
                  {rec.model && (
                    <div className="rounded-2xl border border-accent/40 bg-accent-soft p-4">
                      <div className="flex items-center gap-2 text-[12px] font-semibold uppercase tracking-[0.06em] text-accent"><Sparkles className="size-4" />Recommended</div>
                      <div className="mt-1 text-[16px] font-semibold text-fg">{rec.model.name} · {harnesses.find((h) => h.id === rec.harness)?.name ?? rec.harness}</div>
                      <ul className="mt-1.5 space-y-1 text-[13px] leading-snug text-fg">{rec.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                    </div>
                  )}
                  {!rec.model && <ul className="text-[13px] text-muted">{rec.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
                  {rec.fit.note && <p className="text-[12px] text-faint">{rec.fit.note}</p>}
                  <ul className="space-y-1.5">
                    {rec.fit.candidates.map((c) => (
                      <li key={c.repo} className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2 text-[12.5px]">
                        <span className="min-w-0 flex-1 truncate font-medium text-fg">{c.family ?? c.repo}</span>
                        {c.best ? <><span className="text-faint">{c.best.quant} · {fmtBytes(c.best.size_bytes)}</span>
                          <Badge tone={c.best.verdict === "fits" ? "ok" : "warn"}>{c.best.verdict === "fits" ? "fits" : c.best.verdict ?? "?"}</Badge>
                          {c.best.decode_tps ? <span className="tabular-nums text-faint">~{Math.round(c.best.decode_tps)} tok/s</span> : null}
                          {c.best.llama_cpp_ok === false && <span title="The installed llama.cpp cannot load this model yet: llmdyno update-llama-cpp"><Badge tone="warn">llama.cpp too old</Badge></span>}</>
                          : <span className="text-faint">{c.error ?? "could not be estimated"}</span>}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </Step>
          )}
          {at === 3 && (
            <Step title="Your model and harness" lead="The recommendation is chosen; pick another if you prefer. Ollama and cloud models are set up under Models.">
              <div role="radiogroup" aria-label="Model" className="space-y-1.5">
                {rec?.model && <Choice on={pick === "rec"} onPick={() => setPick("rec")} title={`${rec.model.name} (recommended)`}
                  hint={rec.model.kind === "download" ? `Downloads ${fmtBytes(rec.model.size_bytes)} in the background.` : "Already on this computer."} />}
                {local.filter((p) => !(rec?.model?.kind === "profile" && rec.model.profile === p.id)).map((p) => (
                  <Choice key={p.id} on={pick === `profile:${p.id}`} onPick={() => setPick(`profile:${p.id}`)} title={p.name} hint="On this computer." />
                ))}
                {rec?.fit.candidates.filter((c) => c.best?.verdict === "fits" && c.best.llama_cpp_ok !== false && !c.downloaded && rec.model?.repo !== c.repo && !local.some((p) => p.repo === c.repo)).slice(0, 3).map((c) => (
                  <Choice key={c.repo} on={pick === `download:${c.repo}|${c.best!.quant}`} onPick={() => setPick(`download:${c.repo}|${c.best!.quant}`)}
                    title={`${c.family ?? c.repo} ${c.best!.quant}`} hint={`Download ${fmtBytes(c.best!.size_bytes)}.`} />
                ))}
                <Choice on={pick === "later"} onPick={() => setPick("later")} title="Choose later" hint="Ollama models, cloud providers and everything else are under Models." />
              </div>
              <div>
                <div className="mb-1 text-[13px] font-medium text-fg">Harness</div>
                <div role="radiogroup" aria-label="Harness" className="flex flex-wrap gap-1.5">
                  {harnesses.map((h) => (
                    <button key={h.id} type="button" role="radio" aria-checked={harness === h.id} onClick={() => setHarness(h.id)} title={h.hint}
                      className={cn("rounded-full border px-3 py-1.5 text-[13px]", harness === h.id ? "border-accent bg-accent-soft text-fg" : "border-line text-muted hover:text-fg")}>{h.name}</button>
                  ))}
                </div>
                <p className="mt-1 text-[12px] text-faint">{harnesses.find((h) => h.id === harness)?.hint} Each conversation can use another.</p>
              </div>
            </Step>
          )}
          {at === 4 && (
            <Step title="Your default folder" lead="Conversations start in this folder: the analyst reads the files in it and saves what it makes in its outputs folder. Like a project folder; you can open any other later.">
              <div role="radiogroup" aria-label="Default folder" className="space-y-1.5">
                <Choice on={folder === "tharavu"} onPick={() => setFolder("tharavu")} title="A new folder: Documents › Tharavu" hint="Made for you, with a place for your data files." />
                <Choice on={folder === "choose"} onPick={() => setFolder("choose")} title="A folder of yours" hint="Its files are the data, wherever they are in it." />
                <Choice on={folder === "main"} onPick={() => setFolder("main")} title="Keep the folder Tharavu Labs was installed with" />
              </div>
              {folder === "choose" && <FolderPicker label="Make this the default" choosing={busy} onChoose={(path) => run(async () => {
                const w = await api.createWorkspace({ path }); await api.updateWorkspace(w.id, { default: true }); setMade(w);
              })} />}
            </Step>
          )}
          {at === 5 && (
            <Step title="Documents to look things up in" lead="Policies, manuals, definitions, earlier reports: drop them here and the analyst can answer from them and say where it read it. Optional.">
              <Drop onDone={(n) => setDocs(n)} />
              {docs && <p className="flex items-center gap-1.5 text-[13px] text-ok"><Check className="size-4" />{docs}</p>}
            </Step>
          )}
          {at === 6 && (
            <Step title="A full benchmark?" lead="The quick fit read file headers. A full benchmark runs the model on the analyst's own tasks with each harness and scores the work: the best way to know what suits this computer. It takes a while, and the graphics card is busy meanwhile.">
              <div role="radiogroup" aria-label="Benchmark" className="space-y-1.5">
                <Choice on={bench === "later"} onPick={() => setBench("later")} title="Later" hint="Models › Benchmark, whenever you like." />
                <Choice on={bench === "now"} onPick={() => setBench("now")} title="Run it now, in the background" disabled={!canBenchmark}
                  hint={canBenchmark ? "The chosen model with Pi, OpenCode and Qwen Code on two tasks: about 25 minutes. You can chat once it ends." : "Needs a model on this computer first (one that is downloading can be benchmarked when it is done)."} />
              </div>
            </Step>
          )}
          {at === 7 && (
            <Step title={`Ready${name ? `, ${name.split(" ")[0]}` : ""}`} lead="Ask a question about your data, attach a file, or open a source under Sources. Ctrl+K reaches anything.">
              <ul className="grid gap-2 sm:grid-cols-3">
                <Summary icon={<Cpu className="size-4" />} label="Model" text={pick === "later" ? "choose under Models" : pick === "rec" ? rec?.model?.name ?? "" : pick.replace(/^profile:|^download:/, "").replace("|", " ")} />
                <Summary icon={<HardDrive className="size-4" />} label="Harness" text={harnesses.find((h) => h.id === harness)?.name ?? harness} />
                <Summary icon={<FolderOpen className="size-4" />} label="Folder" text={made?.path ?? (folder === "main" ? "the installation's folder" : "")} />
              </ul>
              {bench === "now" && <p className="flex items-center gap-1.5 text-[13px] text-muted"><Gauge className="size-4" />The benchmark is running; its results appear under Models › Benchmark.</p>}
            </Step>
          )}
          {error && <div className="mt-4"><ErrorNote>{error}</ErrorNote></div>}
        </div>
        <div className="flex items-center gap-2 border-t border-line px-5 py-3.5 sm:px-7">
          {at > 0 && at < 7 && <Button variant="ghost" onClick={() => { setError(null); setAt(at - 1); }}><ArrowLeft className="size-4" />Back</Button>}
          {at < 7 && <button type="button" onClick={() => void api.saveOnboarding({ done: true }).then(onDone)} className="text-[12.5px] text-muted underline-offset-2 hover:text-fg hover:underline">Skip setup</button>}
          <span className="flex-1" />
          {at < 6 && at !== 0 && <Button variant="ghost" onClick={() => setAt(at + 1)}>Skip this step</Button>}
          {at === 0 && <Button variant="primary" busy={busy} onClick={() => void run(next[0]!)}>Start<ArrowRight className="size-4" /></Button>}
          {at > 0 && at < 6 && <Button variant="primary" busy={busy} disabled={(at === 2 && !rec) || (at === 1 && !checks)} onClick={() => void run(next[at] ?? (async () => undefined))}>Continue<ArrowRight className="size-4" /></Button>}
          {at === 6 && <Button variant="primary" busy={busy} onClick={() => void run(async () => {
            const pid = chosenProfile();
            if (bench === "now" && pid) await api.benchStart({ profiles: [pid], harnesses: harnesses.map((h) => h.id) });
          })}>Continue<ArrowRight className="size-4" /></Button>}
          {at === 7 && <Button variant="primary" onClick={() => void api.saveOnboarding({ done: true }).then(onDone)}><MessageSquare className="size-4" />Start your first conversation</Button>}
        </div>
      </div>
    </div>
  );
}

function Choice({ on, onPick, title, hint, disabled }: { on: boolean; onPick: () => void; title: string; hint?: string; disabled?: boolean }) {
  return (
    <button type="button" role="radio" aria-checked={on} disabled={disabled} onClick={onPick}
      className={cn("flex w-full items-start gap-3 rounded-2xl border p-3 text-left disabled:opacity-50", on ? "border-accent bg-accent-soft" : "border-line bg-surface hover:border-accent/50")}>
      <span className={cn("mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border-2", on ? "border-accent" : "border-line-strong")}>{on && <span className="size-2 rounded-full bg-accent" />}</span>
      <span className="min-w-0"><span className="block text-[13.5px] font-medium text-fg">{title}</span>{hint && <span className="block text-[12.5px] leading-snug text-muted">{hint}</span>}</span>
    </button>
  );
}

function Summary({ icon, label, text }: { icon: React.ReactNode; label: string; text: string }) {
  return (
    <li className="rounded-2xl border border-line bg-surface p-3">
      <div className="flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-[0.06em] text-faint">{icon}{label}</div>
      <div className="mt-1 break-words text-[13px] font-medium text-fg">{text || "—"}</div>
    </li>
  );
}

function MachineLine({ m }: { m: Record<string, unknown> }) {
  const gpus = (m.gpus as { name: string; vram_gb?: number }[] | undefined) ?? [];
  const bits = [m.cpu as string | undefined, m.ram_gb ? `${Math.round(Number(m.ram_gb))} GB memory` : null,
    ...gpus.map((g) => `${g.name}${g.vram_gb ? `, ${Math.round(g.vram_gb)} GB` : ""}`)].filter(Boolean);
  return bits.length ? <p className="text-[13px] text-fg">{bits.join(" · ")}</p> : null;
}

function Drop({ onDone }: { onDone: (said: string) => void }) {
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const add = async (files: File[]) => {
    if (!files.length) return;
    setBusy(true); setError(null);
    try {
      const kb = await api.kb();
      const c = kb.collections.find((x) => x.name === "My documents") ?? await api.saveKbCollection({ name: "My documents", description: "Added while setting up" });
      const r = await api.kbAdd(c.id, files);
      onDone(`${r.added.length} document${r.added.length === 1 ? "" : "s"} read into “My documents”${r.errors.length ? `; ${r.errors.length} could not be read` : ""}.`);
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  return (
    <>
      <input ref={input} type="file" multiple hidden onChange={(e) => { void add([...(e.target.files ?? [])]); e.target.value = ""; }} />
      <button type="button" onClick={() => input.current?.click()} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void add([...e.dataTransfer.files]); }}
        className={cn("flex w-full flex-col items-center gap-2 rounded-3xl border-2 border-dashed px-4 py-10 text-center text-[14px]", over ? "border-accent bg-accent-soft text-fg" : "border-line-strong text-muted hover:border-accent hover:text-fg")}>
        {busy ? <Loader2 className="size-6 animate-spin text-accent" /> : <Upload className="size-6 text-accent" />}
        {busy ? "Reading and indexing…" : "Drop files here, or choose them"}
        <span className="text-[12px] text-faint">PDF, Word, PowerPoint, Markdown, HTML, text, CSV and Excel</span>
      </button>
      {error && <ErrorNote>{error}</ErrorNote>}
    </>
  );
}
