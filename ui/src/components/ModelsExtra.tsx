// Models from Ollama (search its library, pull, use with a context fit for an analyst, remove) and benchmarks of models ×
// harnesses on the analyst's own tasks. Both are views of the Models panel.
import { ArrowLeft, Check as CheckIcon, Download, Gauge, Play, Search, Square, Trash2, Wrench, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type BenchJob, type HarnessChoice, type ModelsState, type OllamaFit, type OllamaHit, type OllamaModel } from "../api";
import { Badge, Button, cn, ErrorNote, fmtBytes, IconButton, inputCls, SectionTitle, Spinner } from "../ui";
import { Check } from "./dialog";
import { errText, PanelHeader, useLoad } from "./panel";

function Back({ title, onBack }: { title: string; onBack: () => void }) {
  return <PanelHeader title={<span className="flex items-center gap-1.5"><IconButton label="Back to Models" onClick={onBack}><ArrowLeft className="size-4" /></IconButton><span className="truncate">{title}</span></span>} />;
}

const CTX = [32768, 65536, 131072];
const fmtCtx = (n: number) => `${Math.round(n / 1024)}k`;

function FitLine({ fit }: { fit: OllamaFit }) {
  const tone = fit.why ? "err" : fit.verdict === "fits" ? "ok" : fit.verdict === "partly" ? "warn" : "neutral";
  const text = fit.why ?? (fit.verdict === "fits" ? `fits the graphics card: ${fit.need_gb} of ${fit.vram_gb} GB`
    : fit.verdict === "partly" ? `partly on the CPU (needs ${fit.need_gb} of ${fit.vram_gb} GB): it works, more slowly`
      : fit.verdict === "cpu" ? "mostly on the CPU: slow" : "the fit could not be worked out");
  return <Badge tone={tone}>{text}</Badge>;
}

function InstalledRow({ m, onChanged }: { m: OllamaModel; onChanged: () => void }) {
  const [ctx, setCtx] = useState(65536);
  const [fit, setFit] = useState<OllamaFit | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  useEffect(() => { let live = true; setFit(null); api.ollamaFit(m.name, ctx).then((f) => { if (live) setFit(f); }, () => undefined); return () => { live = false; }; }, [m.name, ctx]);
  const run = async (what: string, fn: () => Promise<unknown>) => { setBusy(what); setError(null); try { await fn(); onChanged(); } catch (e) { setError(errText(e)); } finally { setBusy(null); } };
  return (
    <li className="border-b border-line/60 px-2.5 py-2 last:border-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[12.5px] font-medium text-fg">{m.name}</span>
          <span className="block text-[11.5px] text-faint">{fmtBytes(m.size)}{m.params ? ` · ${m.params}` : ""}{m.quant ? ` · ${m.quant}` : ""}{m.profiles.length ? ` · in the Studio as ${m.profiles.map((p) => p.name).join(", ")}` : ""}</span>
        </span>
        <select value={ctx} onChange={(e) => setCtx(Number(e.target.value))} aria-label={`Context for ${m.name}`} className="h-7 rounded-md border border-line-strong bg-surface px-1.5 text-[12px] text-fg">
          {CTX.map((c) => <option key={c} value={c}>{fmtCtx(c)} context</option>)}
        </select>
        <Button size="sm" variant="primary" busy={busy === "add"} disabled={!!fit?.why} onClick={() => void run("add", () => api.ollamaAdd(m.name, ctx))}
          title="Make it a model of the Studio: a copy of it with this context is made in Ollama (it shares the same files, nothing is downloaded)">Use in the Studio</Button>
        <IconButton label={`Delete ${m.name} from Ollama`} className="size-7" onClick={() => setAsking(true)}><Trash2 className="size-3.5" /></IconButton>
      </div>
      {fit && <div className="mt-1"><FitLine fit={fit} /></div>}
      {asking && (
        <div className="mt-2 rounded-lg border border-err/30 bg-err-soft p-2 text-[12.5px]">
          Delete {m.name} from Ollama ({fmtBytes(m.size)})? Pulling it again downloads it again.
          <div className="mt-1.5 flex justify-end gap-1.5"><Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
            <Button size="sm" variant="danger" busy={busy === "rm"} onClick={() => void run("rm", () => api.ollamaDelete(m.name))}>Delete</Button></div>
        </div>
      )}
      {error && <p className="mt-1 text-[12px] text-err">{error}</p>}
    </li>
  );
}

function Library({ onPulled }: { onPulled: () => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<OllamaHit[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [tags, setTags] = useState<{ tag: string; size: string | null; context: string | null }[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const search = async () => { setBusy(true); setError(null); try { const r = await api.ollamaSearch(q.trim()); setHits(r.models); setNote(r.note); setOpen(null); } catch (e) { setError(errText(e)); } finally { setBusy(false); } };
  useEffect(() => { if (!open) return; setTags(null); api.ollamaTags(open).then((t) => setTags(t.tags), (e) => setError(errText(e))); }, [open]);
  return (
    <section>
      <SectionTitle>Ollama's library</SectionTitle>
      <form className="flex gap-1.5" onSubmit={(e) => { e.preventDefault(); void search(); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search, for example qwen3 or gemma" aria-label="Search Ollama's library" className={inputCls} />
        <Button type="submit" busy={busy}><Search className="size-3.5" />Search</Button>
      </form>
      {note && <p className="mt-1.5 text-[12px] text-muted">{note}</p>}
      {error && <p className="mt-1.5 text-[12px] text-err">{error}</p>}
      <ul className="mt-2 space-y-1.5">
        {hits?.map((h) => (
          <li key={h.name} className="rounded-lg border border-line bg-surface">
            <button type="button" onClick={() => setOpen(open === h.name ? null : h.name)} aria-expanded={open === h.name} className="block w-full px-2.5 py-2 text-left hover:bg-sunken">
              <span className="flex flex-wrap items-center gap-1.5">
                <span className="text-[13px] font-semibold text-fg">{h.name}</span>
                {h.capabilities.map((c) => <Badge key={c} tone={c === "tools" ? "ok" : "neutral"}>{c}</Badge>)}
                {!h.tools && <Badge tone="warn">no tools: cannot be the analyst</Badge>}
              </span>
              <span className="mt-0.5 block text-[12px] leading-snug text-muted">{h.description}</span>
              <span className="mt-0.5 block text-[11.5px] text-faint">{h.sizes.join(" · ")}{h.pulls ? ` · ${h.pulls.toLocaleString()} downloads` : ""}{h.updated ? ` · updated ${h.updated}` : ""}</span>
            </button>
            {open === h.name && (
              <div className="border-t border-line px-2.5 py-2">
                {!tags && <Spinner />}
                <ul className="divide-y divide-line/60">
                  {tags?.slice(0, 24).map((t) => (
                    <li key={t.tag} className="flex items-center gap-2 py-1 text-[12.5px]">
                      <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-fg">{t.tag}</span>
                      <span className="text-faint">{t.size ?? ""}{t.context ? ` · ${t.context} context` : ""}</span>
                      <Button size="sm" onClick={() => void api.ollamaPull(t.tag).then(onPulled, (e) => setError(errText(e)))}><Download className="size-3.5" />Pull</Button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function OllamaView({ onDone }: { onDone: () => void }) {
  const st = useLoad(() => api.ollama(), []);
  const pulling = st.data?.pulls.some((p) => p.state === "pulling");
  useEffect(() => { if (!pulling) return; const id = setInterval(st.reload, 1500); return () => clearInterval(id); }, [pulling, st.reload]);
  const s = st.data;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <Back title="Ollama" onBack={onDone} />
      <div className="min-h-0 flex-1 space-y-4 overflow-auto p-3">
        {st.error && <ErrorNote>{st.error}</ErrorNote>}
        {!s && !st.error && <div className="flex justify-center py-8"><Spinner /></div>}
        {s && !s.running && (
          <div className="rounded-lg border border-line bg-surface p-3 text-[12.5px] leading-snug text-fg">
            Ollama is not running on this computer. Start it, or install it from <a className="text-accent underline" href="https://ollama.com/download" target="_blank" rel="noreferrer">ollama.com/download</a>; its models then appear here.
          </div>
        )}
        {s?.running && (
          <>
            <p className="text-[12.5px] leading-snug text-muted">
              Ollama {s.version} is running here. A model of it runs in the Studio through a copy with the context you choose (Ollama serves 4k
              unless told; the copy shares the same files). Only one model is on the graphics card at a time: the Studio puts the other away.
            </p>
            {s.pulls.length > 0 && (
              <section>
                <SectionTitle>Pulling</SectionTitle>
                <ul className="space-y-1.5">
                  {s.pulls.map((p) => (
                    <li key={p.name} className="rounded-lg border border-line bg-surface px-2.5 py-2">
                      <div className="flex items-center gap-2 text-[12.5px]">
                        <span className="min-w-0 flex-1 truncate font-mono text-fg">{p.name}</span>
                        <span className="text-faint">{p.state === "pulling" ? `${p.status}${p.total ? ` · ${fmtBytes(p.done)} of ${fmtBytes(p.total)}` : ""}` : p.state === "done" ? "pulled" : p.error ?? p.state}</span>
                        {p.state === "pulling" && <IconButton label={`Stop pulling ${p.name}`} className="size-6" onClick={() => void api.ollamaCancelPull(p.name).then(st.reload)}><X className="size-3.5" /></IconButton>}
                      </div>
                      {p.progress != null && p.state === "pulling" && <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${Math.round(p.progress * 100)}%` }} /></div>}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <section>
              <SectionTitle>Pulled</SectionTitle>
              {s.models.filter((m) => !m.tharavu_copy).length === 0 && <p className="text-[12.5px] text-muted">No models yet: search the library below and pull one.</p>}
              <ul className="overflow-hidden rounded-lg border border-line bg-surface empty:hidden">
                {s.models.filter((m) => !m.tharavu_copy).map((m) => <InstalledRow key={m.name} m={m} onChanged={st.reload} />)}
              </ul>
            </section>
            <Library onPulled={st.reload} />
          </>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- benchmarks
const BENCH_NAMES: Record<string, string> = { da_branch_analytics: "Branch analytics: several sources, SQL and Python, a chart and findings",
  t4_data_ml: "A churn model: features, a model, and what drives it" };

export function BenchView({ state, onDone }: { state: ModelsState; onDone: () => void }) {
  const b = useLoad(() => api.bench(), []);
  const [harnesses, setHarnesses] = useState<HarnessChoice[]>([]);
  const [models, setModels] = useState<Set<string>>(new Set(state.profiles.filter((p) => p.active).map((p) => p.id)));
  const [hs, setHs] = useState<Set<string>>(new Set(["pi"]));
  const [benches, setBenches] = useState<Set<string>>(new Set(["da_branch_analytics", "t4_data_ml"]));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.harnessChoices().then(setHarnesses, () => undefined); }, []);
  const job: BenchJob | null = b.data?.job ?? null;
  const running = job?.state === "running";
  useEffect(() => { if (!running) return; const id = setInterval(b.reload, 4000); return () => clearInterval(id); }, [running, b.reload]);
  const toggle = (set: Set<string>, v: string, on: boolean) => { const n = new Set(set); if (on) n.add(v); else n.delete(v); return n; };
  const runs = models.size * hs.size * benches.size;
  const start = async () => {
    setBusy(true); setError(null);
    try { await api.benchStart({ profiles: [...models], harnesses: [...hs], benchmarks: [...benches] }); b.reload(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const total = job?.plan?.runs.length ?? 0;
  const done = job?.plan?.runs.filter((r) => ["done", "failed", "cancelled"].includes(r.status)).length ?? 0;
  const name = (pid: string) => state.profiles.find((p) => p.id === pid)?.name ?? pid;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <Back title="Benchmark" onBack={onDone} />
      <div className="min-h-0 flex-1 space-y-4 overflow-auto p-3">
        <p className="text-[12.5px] leading-snug text-muted">
          Run models on the analyst's own tasks, scored by hidden tests and by a reviewer, to see which fits this computer best. While it runs
          the Studio's model is put away (one model on the graphics card) and comes back when it ends. Each run takes a few minutes.
        </p>
        {job && (
          <section>
            <SectionTitle action={running ? <Button size="sm" variant="ghost" onClick={() => void api.benchCancel().then(b.reload)}><Square className="size-3" />Stop</Button> : undefined}>
              {running ? "Running" : job.state === "done" ? "Last benchmark" : `Last benchmark: ${job.state}`}
            </SectionTitle>
            {total > 0 && (
              <div className="mb-2">
                <div className="flex justify-between text-[12px] text-muted"><span>{done} of {total} runs</span>{running && <Spinner className="size-3.5" />}</div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${total ? Math.round((done / total) * 100) : 0}%` }} /></div>
              </div>
            )}
            {job.error && <p className="text-[12px] text-err">{job.error}</p>}
            {job.plan?.leaderboard && job.plan.leaderboard.length > 0 && (
              <div className="overflow-x-auto rounded-lg border border-line">
                <table className="w-full text-[12px]">
                  <thead className="bg-sunken text-left text-muted"><tr><th className="px-2 py-1">#</th><th className="px-2 py-1">Model and harness</th><th className="px-2 py-1 text-right">Score</th><th className="px-2 py-1 text-right">Correct</th><th className="px-2 py-1 text-right">Speed</th><th className="px-2 py-1 text-right">Time</th></tr></thead>
                  <tbody>
                    {job.plan.leaderboard.map((r) => (
                      <tr key={`${r.profile}-${r.harness}`} className="border-t border-line/60">
                        <td className="px-2 py-1 tabular-nums">{r.rank}</td><td className="px-2 py-1">{r.profile} · {r.harness}</td>
                        <td className="px-2 py-1 text-right font-semibold tabular-nums">{r.final.toFixed(1)}</td><td className="px-2 py-1 text-right tabular-nums">{r.correctness.toFixed(0)}%</td>
                        <td className="px-2 py-1 text-right tabular-nums">{r.decode_tps ? `${Math.round(r.decode_tps)} tok/s` : ""}</td><td className="px-2 py-1 text-right tabular-nums">{r.wall_s_total ? `${Math.round(r.wall_s_total / 60)} min` : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {running && job.plan && (
              <ul className="mt-1 max-h-48 space-y-0.5 overflow-auto text-[11.5px]">
                {job.plan.runs.map((r) => (
                  <li key={r.id} className="flex gap-2"><span className={cn("w-16 shrink-0", r.status === "done" ? "text-ok" : r.status === "running" ? "text-accent" : "text-faint")}>{r.status}</span>
                    <span className="min-w-0 flex-1 truncate text-muted">{name(r.profile_id)} · {r.harness_id} · {r.benchmark_id}{r.tests_total ? ` · ${r.tests_passed}/${r.tests_total} tests` : ""}</span></li>
                ))}
              </ul>
            )}
          </section>
        )}
        {!running && (
          <section className="space-y-3">
            <div>
              <SectionTitle>Models</SectionTitle>
              {state.profiles.map((p) => <Check key={p.id} checked={models.has(p.id)} onChange={(v) => setModels(toggle(models, p.id, v))} hint={p.kind === "cloud" && !p.on_this_computer ? "a cloud model: costs money per run" : undefined}>{p.name}</Check>)}
            </div>
            <div>
              <SectionTitle>Harnesses</SectionTitle>
              {harnesses.map((h) => <Check key={h.id} checked={hs.has(h.id)} onChange={(v) => setHs(toggle(hs, h.id, v))} hint={h.hint}>{h.name}</Check>)}
            </div>
            <div>
              <SectionTitle>Tasks</SectionTitle>
              {(b.data?.benchmarks ?? Object.keys(BENCH_NAMES)).map((x) => <Check key={x} checked={benches.has(x)} onChange={(v) => setBenches(toggle(benches, x, v))} hint={BENCH_NAMES[x]}>{x}</Check>)}
            </div>
            {error && <ErrorNote>{error}</ErrorNote>}
            <div className="flex items-center gap-2">
              <span className="flex-1 text-[12px] text-muted"><Gauge className="mr-1 inline size-3.5" />{runs} run{runs === 1 ? "" : "s"}, about {Math.max(1, Math.round(runs * 4))} minutes</span>
              <Button variant="primary" busy={busy} disabled={runs === 0} onClick={() => void start()}><Play className="size-3.5" />Start the benchmark</Button>
            </div>
          </section>
        )}
        <p className="text-[11.5px] leading-snug text-faint"><Wrench className="mr-1 inline size-3" />Run by LLMDyno; every run, with its files and transcript, is in LLMDyno's dashboard.</p>
        {job?.state === "done" && <p className="flex items-center gap-1 text-[12px] text-ok"><CheckIcon className="size-3.5" />Done. The model new chats run on is chosen under Models (Use).</p>}
      </div>
    </div>
  );
}
