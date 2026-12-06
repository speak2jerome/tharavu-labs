// Models: what the analyst runs on. Cloud providers and their keys, cloud models with their limits and prices,
// models for this computer (search, will it fit, download, tune), and the limits on spend.
import { ArrowLeft, Check as CheckIcon, Cloud, Cpu, Download, HardDrive, KeyRound, Pencil, Plus, Search, Star, Trash2, Wallet, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import {
  api, type FitCheck, type HubRepo, type HubVariant, type ModelBody, type ModelPreset, type ModelProfile, type ModelProvider, type ModelsState, type Status,
} from "../api";
import { Badge, Button, cn, Empty, ErrorNote, fieldCls, fmtAge, fmtBytes, fmtInt, IconButton, inputCls, SectionTitle, Spinner } from "../ui";
import { Check, Field, fmtUsd } from "./dialog";
import { BenchView, OllamaView } from "./ModelsExtra";
import { errText, PanelHeader, PanelNote, useLoad } from "./panel";

type View = { kind: "home" } | { kind: "provider"; id?: string } | { kind: "cloud"; id?: string; provider?: string } | { kind: "local"; id?: string; modelId?: string } | { kind: "hub" }
  | { kind: "ollama" } | { kind: "bench" };
const num = (v: unknown) => (v === "" || v == null ? undefined : Number(v));
const CTX = [8192, 16384, 32768, 49152, 65536, 98304, 131072, 200000, 262144, 400000, 1000000];
// 65536 is "64k" (local models count in powers of two), 200000 is "200k" (providers count in thousands)
const fmtCtx = (n: number | null | undefined) => (n ? (n >= 1000000 ? `${(n / 1000000).toFixed(n % 1000000 ? 1 : 0)}M` : `${Math.round(n / (n % 1024 === 0 ? 1024 : 1000))}k`) : "");

function Back({ title, onBack }: { title: string; onBack: () => void }) {
  return <PanelHeader title={<span className="flex items-center gap-1.5"><IconButton label="Back to Models" onClick={onBack}><ArrowLeft className="size-4" /></IconButton><span className="truncate">{title}</span></span>} />;
}

// ---------------------------------------------------------------------------------------------- a provider
const headersText = (h?: Record<string, string>) => Object.entries(h ?? {}).map(([k, v]) => `${k}: ${v}`).join("\n");
export function parseHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n").map((l) => l.trim()).filter(Boolean)) {
    const i = line.search(/[:=]/);
    if (i > 0) out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

function ProviderForm({ state, id, onDone }: { state: ModelsState; id?: string; onDone: () => void }) {
  const old = state.providers.find((p) => p.id === id);
  const [pick, setPick] = useState(old ? old.vendor : "anthropic");
  const [values, setValues] = useState<Record<string, string>>({});
  const [name, setName] = useState(old?.name ?? "");
  const [key, setKey] = useState("");
  const [url, setUrl] = useState(old?.base_url ?? "");
  const [style, setStyle] = useState(old?.api_style ?? "openai-chat");
  const [budget, setBudget] = useState(String(old?.budget_usd ?? 5));
  const [headers, setHeaders] = useState(headersText(old?.headers));
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const preset: ModelPreset | undefined = state.presets.find((p) => p.id === pick);
  const vendor = state.vendors.find((v) => v.id === pick);
  const custom = pick === "custom" || pick === "litellm";
  const keyOptional = preset?.key_optional || vendor?.key_optional || custom;

  const save = async () => {
    setBusy("save"); setError(null);
    const extra = headers.trim() ? { headers: parseHeaders(headers) } : {};
    try {
      if (old) {
        await api.saveProvider({ name: name.trim() || undefined, budget_usd: num(budget), ...(old.vendor === "custom" && url.trim() !== (old.base_url ?? "") ? { base_url: url.trim() } : {}), ...(key ? { api_key: key } : {}),
          ...(headers.trim() !== headersText(old.headers) ? { headers: parseHeaders(headers) } : {}) }, old.id);
      } else if (preset) {
        await api.saveProvider({ preset: preset.id, values, name: name.trim() || undefined, api_key: key || undefined, budget_usd: num(budget), ...extra });
      } else {
        await api.saveProvider({ vendor: pick, name: name.trim() || undefined, api_key: key || undefined, budget_usd: num(budget), ...(custom ? { base_url: url.trim(), api_style: style } : {}), ...extra });
      }
      onDone();
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  };
  const run = async (what: string, fn: () => Promise<void>) => { setBusy(what); setError(null); try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(null); } };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <Back title={old ? old.name : "Add a provider"} onBack={onDone} />
      <form className="min-h-0 flex-1 space-y-3 overflow-auto p-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        {!old && (
          <Field label="Provider">
            <select value={pick} onChange={(e) => { setPick(e.target.value); setValues({}); }} className={inputCls}>
              <optgroup label="Model makers">{state.vendors.filter((v) => !["custom", "litellm", "openrouter"].includes(v.id)).map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</optgroup>
              <optgroup label="Cloud platforms">{state.presets.filter((p) => !p.local).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup>
              <optgroup label="Gateways and your own">{state.vendors.filter((v) => ["openrouter", "litellm", "custom"].includes(v.id)).map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</optgroup>
              <optgroup label="Already on this computer">{state.presets.filter((p) => p.local).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup>
            </select>
          </Field>
        )}
        {(preset?.notes || vendor?.notes) && !old && <p className="-mt-1 text-[12px] leading-snug text-muted">{preset?.notes ?? vendor?.notes}</p>}
        {!old && preset?.fields.map((f) => (
          <Field key={f.key} label={f.label} help={f.help}><input value={values[f.key] ?? ""} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} spellCheck={false} className={cn(inputCls, "font-mono text-[12.5px]")} /></Field>
        ))}
        {(custom && !old || old?.vendor === "custom") && (
          <Field label="Address" help="The endpoint's base URL, ending in /v1 for an OpenAI-compatible one. A server on this computer: http://localhost:<port>/v1">
            <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://llm.example.com/v1" spellCheck={false} className={cn(inputCls, "font-mono text-[12.5px]")} /></Field>
        )}
        {custom && !old && (
          <Field label="It speaks"><select value={style} onChange={(e) => setStyle(e.target.value)} className={inputCls}>
            <option value="openai-chat">OpenAI Chat Completions</option><option value="openai-responses">OpenAI Responses</option><option value="anthropic">Anthropic Messages</option></select></Field>
        )}
        <Field label={old ? (old.has_key ? "API key (leave empty to keep the saved one)" : "API key") : keyOptional ? "API key (if it needs one)" : "API key"}
          help={<>Stored encrypted on this computer and never shown again. The analyst never sees it: it is added to requests outside its sandbox.
            {(preset?.keys_url ?? vendor?.keys_url) && <> Get one at <span className="select-all font-mono text-[11px] text-muted">{preset?.keys_url ?? vendor?.keys_url}</span></>}</>}>
          <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder={old?.has_key ? "••••••••  saved" : ""} className={cn(inputCls, "font-mono text-[12.5px]")} /></Field>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Name"><input value={name} onChange={(e) => setName(e.target.value)} placeholder={preset?.name.split(" (")[0] ?? vendor?.name ?? ""} className={inputCls} /></Field>
          <Field label="Budget (US dollars)" help="Requests are refused once this much has been spent. 0: no limit."><input type="number" min={0} step="0.5" value={budget} onChange={(e) => setBudget(e.target.value)} className={inputCls} /></Field>
        </div>
        <Field label="Extra headers (rarely needed)"
          help={<>One per line, <span className="font-mono text-[11px]">name: value</span>. For what a provider needs besides the key and is not a secret: an Anthropic key that works across
            workspaces needs <span className="select-all font-mono text-[11px]">anthropic-workspace-id: wrkspc_…</span> (the Console shows the ID under Settings → Workspaces). A key is refused here.</>}>
          <textarea value={headers} onChange={(e) => setHeaders(e.target.value)} rows={headers.split("\n").length > 1 ? 3 : 1} spellCheck={false} aria-label="Extra headers"
            className={cn(inputCls, "h-auto resize-y py-1.5 font-mono text-[12.5px]")} /></Field>
        {error && <ErrorNote>{error}</ErrorNote>}
        {test && <p className={cn("text-[12px] leading-snug", test.ok ? "text-ok" : "text-err")}>{test.text}</p>}
        <div className="flex flex-wrap items-center gap-1.5">
          <Button variant="primary" type="submit" busy={busy === "save"}>{old ? "Save" : "Add"}</Button>
          <Button variant="ghost" type="button" onClick={onDone}>Cancel</Button>
          <span className="flex-1" />
          {old && <Button size="sm" type="button" busy={busy === "test"} onClick={() => void run("test", async () => { const r = await api.testProvider(old.id); setTest({ ok: r.ok, text: r.ok ? `It answers (${r.latency_ms ?? "?"} ms) and lists ${r.models.length} models.` : `It refused: ${r.error}` }); })}>Test</Button>}
          {old && old.spent_usd > 0 && <Button size="sm" type="button" busy={busy === "reset"} onClick={() => void run("reset", async () => { await api.resetProviderSpend(old.id); onDone(); })} title="Start counting from zero again">Reset spend</Button>}
          {old && old.has_key && <Button size="sm" type="button" onClick={() => void run("nokey", async () => { await api.saveProvider({ api_key: "" }, old.id); onDone(); })}>Forget the key</Button>}
          {old && <Button size="sm" variant="danger" type="button" onClick={() => { if (confirm(`Remove ${old.name}? Its models are removed with it.`)) void run("delete", async () => { await api.deleteProvider(old.id); onDone(); }); }}><Trash2 className="size-3.5" />Remove</Button>}
        </div>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- a cloud model
function CloudForm({ state, id, provider, onDone }: { state: ModelsState; id?: string; provider?: string; onDone: () => void }) {
  const old = state.profiles.find((p) => p.id === id);
  const [prov, setProv] = useState(old?.provider ?? provider ?? state.providers[0]?.id ?? "");
  const [model, setModel] = useState(old?.model ?? "");
  const [name, setName] = useState(old?.name ?? "");
  const p0 = (old?.params ?? {}) as Record<string, unknown>;
  const [ctx, setCtx] = useState(String(p0.ctx ?? 200000));
  const [out, setOut] = useState(String(p0.max_output_tokens ?? 16384));
  const [effort, setEffort] = useState(String(p0.reasoning_effort ?? "medium"));
  const [temp, setTemp] = useState(p0.temperature == null ? "" : String(p0.temperature));
  const [pin, setPin] = useState(old?.pricing.input == null ? "" : String(old.pricing.input));
  const [pout, setPout] = useState(old?.pricing.output == null ? "" : String(old.pricing.output));
  const [pcached, setPcached] = useState(old?.pricing.cached == null ? "" : String(old.pricing.cached));
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const p = state.providers.find((x) => x.id === prov);

  const lookup = async () => {
    if (!p || !model.trim()) return;
    setBusy("price"); setNote(null);
    try {
      const m = await api.modelPrice(p.vendor, model.trim());
      if (!m) { setNote("No public price was found for this model: enter what your provider charges, or leave the prices empty (then cost is not counted)."); return; }
      if (m.input != null) setPin(String(m.input));
      if (m.output != null) setPout(String(m.output));
      if (m.cached != null) setPcached(String(m.cached));
      if (m.context && !old) setCtx(String(m.context));
      setNote(`Found${m.name ? ` “${m.name}”` : ""}: check it against your provider's price list.`);
    } catch (e) { setNote(errText(e)); } finally { setBusy(null); }
  };
  const save = async () => {
    setBusy("save"); setError(null);
    const pricing = pin === "" && pout === "" ? (old ? {} : null) : { input: num(pin), output: num(pout), ...(pcached !== "" ? { cached: num(pcached) } : {}) };
    const body: ModelBody = { kind: "cloud", provider: prov, model: model.trim(), name: name.trim() || undefined, pricing,
      params: { ctx: num(ctx), max_output_tokens: num(out), reasoning_effort: effort, ...(temp !== "" ? { temperature: num(temp) } : {}) } };
    try { await api.saveModel(body, old?.id); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  };

  if (state.providers.length === 0) {
    return <div className="flex min-h-0 flex-1 flex-col"><Back title="Add a cloud model" onBack={onDone} /><Empty icon={<KeyRound className="size-7" />} title="Add a provider first">A cloud model needs the provider it is served by, and that provider's API key.</Empty></div>;
  }
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <Back title={old ? old.name : "Add a cloud model"} onBack={onDone} />
      <form className="min-h-0 flex-1 space-y-3 overflow-auto p-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <Field label="Provider">
          <select value={prov} disabled={!!old} onChange={(e) => setProv(e.target.value)} className={inputCls}>
            {state.providers.map((x) => <option key={x.id} value={x.id}>{x.name}{x.has_key || x.on_this_computer ? "" : " (no key yet)"}</option>)}
          </select>
        </Field>
        <Field label="Model" help={p?.models.length ? "As the provider names it. Pick from its list or type it." : "As the provider names it, for example claude-opus-5-5. Test the provider to load its list."}>
          <input value={model} onChange={(e) => setModel(e.target.value)} onBlur={() => { if (!old && pin === "" && pout === "") void lookup(); }} list="cloud-models" spellCheck={false} autoFocus={!old} className={cn(inputCls, "font-mono text-[12.5px]")} />
          <datalist id="cloud-models">{p?.models.map((m) => <option key={m} value={m} />)}</datalist>
        </Field>
        <Field label="Name in the Studio"><input value={name} onChange={(e) => setName(e.target.value)} placeholder={model ? `${model} · ${p?.name ?? ""}` : ""} className={inputCls} /></Field>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Context window (tokens)" help="How much the model can read at once. The analyst condenses its history before this fills.">
            <input type="number" min={4096} step={1024} value={ctx} onChange={(e) => setCtx(e.target.value)} list="ctx-sizes" className={inputCls} />
            <datalist id="ctx-sizes">{CTX.map((c) => <option key={c} value={c} />)}</datalist></Field>
          <Field label="Longest answer (tokens)" help="The limit on one response, thinking included."><input type="number" min={256} step={256} value={out} onChange={(e) => setOut(e.target.value)} className={inputCls} /></Field>
          <Field label="Reasoning effort" help="How long it may think before acting, where the model has such a setting.">
            <select value={effort} onChange={(e) => setEffort(e.target.value)} className={inputCls}>
              {(state.efforts ?? ["", "low", "medium", "high"]).map((x) => <option key={x} value={x}>{x === "" ? "The provider's default" : x}</option>)}</select></Field>
          <Field label="Temperature" help="Empty: the provider's default. Some models accept no other."><input type="number" min={0} max={2} step={0.1} value={temp} onChange={(e) => setTemp(e.target.value)} className={inputCls} /></Field>
        </div>
        <section>
          <SectionTitle action={<Button size="sm" variant="ghost" type="button" busy={busy === "price"} disabled={!model.trim()} onClick={() => void lookup()}>Look up</Button>}>Price per million tokens (US dollars)</SectionTitle>
          <div className="grid grid-cols-3 gap-2">
            <Field label="Read"><input type="number" min={0} step="0.01" value={pin} onChange={(e) => setPin(e.target.value)} className={inputCls} /></Field>
            <Field label="Written"><input type="number" min={0} step="0.01" value={pout} onChange={(e) => setPout(e.target.value)} className={inputCls} /></Field>
            <Field label="Read from cache"><input type="number" min={0} step="0.01" value={pcached} onChange={(e) => setPcached(e.target.value)} className={inputCls} /></Field>
          </div>
          <p className="mt-1 text-[11.5px] leading-snug text-faint">Used to count what each answer costs and to enforce the limits. Without prices nothing is counted and no limit applies.</p>
          {note && <p className="mt-1 text-[12px] leading-snug text-muted">{note}</p>}
        </section>
        {p && !p.on_this_computer && <p className="rounded-md border border-info/25 bg-info-soft px-2.5 py-1.5 text-[12px] leading-snug text-info">With this model the conversation, and the data the analyst reads to answer, are sent to {p.name}. Credentials of your data sources are never sent.</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex items-center gap-1.5">
          <Button variant="primary" type="submit" busy={busy === "save"} disabled={!model.trim()}>{old ? "Save" : "Add"}</Button>
          <Button variant="ghost" type="button" onClick={onDone}>Cancel</Button>
        </div>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- will it fit
const VERDICT: Record<string, { tone: "ok" | "warn" | "err"; text: string; short: string }> = {
  fits: { tone: "ok", text: "Fits on the graphics card", short: "fits" }, ok: { tone: "ok", text: "Fits on the graphics card", short: "fits" },
  likely: { tone: "ok", text: "Should fit", short: "should fit" }, tight: { tone: "warn", text: "Fits, with little room to spare", short: "a tight fit" },
  spill: { tone: "err", text: "Does not fit: it would spill into system memory and run slowly", short: "does not fit" },
  cpu: { tone: "warn", text: "Runs partly on the processor: slower", short: "partly on the processor" }, no: { tone: "err", text: "Too large for this computer", short: "too large" },
};
function Fit({ check, onFix }: { check: FitCheck; onFix?: (params: Record<string, unknown>) => void }) {
  const v = VERDICT[check.verdict] ?? { tone: "warn" as const, text: check.verdict, short: check.verdict };
  const memory = check.memory ?? { gpu_total: 0, cpu_total: 0, gpu_layers: 0, n_layer: 0 };      // an answer without it must not take the page down
  const total = check.gpu?.total_mib ?? 0, need = memory.gpu_total ?? 0;
  const pct = total ? Math.min(100, Math.round((need / total) * 100)) : 0;
  return (
    <div className={cn("rounded-md border p-2.5", v.tone === "ok" ? "border-ok/25 bg-ok-soft" : v.tone === "warn" ? "border-warn/30 bg-warn-soft" : "border-err/30 bg-err-soft")}>
      <div className={cn("text-[12.5px] font-semibold", v.tone === "ok" ? "text-ok" : v.tone === "warn" ? "text-warn" : "text-err")}>{v.text}</div>
      {total > 0 && (
        <>
          <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line"><div className={cn("h-full rounded-full", v.tone === "ok" ? "bg-ok" : v.tone === "warn" ? "bg-warn" : "bg-err")} style={{ width: `${pct}%` }} /></div>
          <div className="mt-1 text-[11.5px] text-muted">
            Needs {(need / 1024).toFixed(1)} GB of {(total / 1024).toFixed(1)} GB on {check.gpu?.name}
            {memory.cpu_total > 200 && `, and ${(memory.cpu_total / 1024).toFixed(1)} GB of system memory`}
            {memory.n_layer > 0 && memory.gpu_layers < memory.n_layer && ` · ${memory.gpu_layers} of ${memory.n_layer} layers on the card`}
            {check.decode_tps_estimate ? ` · about ${Math.round(check.decode_tps_estimate)} tokens a second` : ""}
          </div>
        </>
      )}
      {(check.warnings ?? []).map((w) => (
        <div key={w.code + w.text} className="mt-1.5 text-[12px] leading-snug text-fg">
          {w.text}
          {w.fix && onFix && <button type="button" onClick={() => onFix(w.fix!.params)} className="ml-1.5 font-medium text-accent hover:underline">{w.fix.label}</button>}
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- a local model
function LocalForm({ state, id, modelId, onDone }: { state: ModelsState; id?: string; modelId?: string; onDone: () => void }) {
  const old = state.profiles.find((p) => p.id === id);
  // a file downloaded a moment ago is not in the list this panel read when it opened: ask for the files as they are now
  const files = useLoad(() => (state.models.some((m) => m.id === (old?.model_id ?? modelId)) ? Promise.resolve(state.models) : api.modelFiles().then((r) => r.models)), [modelId]);
  const fileId = old?.model_id ?? modelId;
  const file = state.models.find((m) => m.id === fileId) ?? files.data?.find((m) => m.id === fileId);
  const p0 = (old?.params ?? {}) as Record<string, unknown>;
  const s0 = (p0.sampling ?? {}) as Record<string, unknown>;
  const [name, setName] = useState(old?.name ?? "");
  const [f, setF] = useState<Record<string, string>>({
    ctx: String(p0.ctx ?? 65536), gpu_layers: String(p0.gpu_layers ?? "all"), kv: String(p0.cache_k ?? "q8_0"), thinking: String(p0.thinking ?? "auto"),
    reasoning_budget: p0.reasoning_budget == null ? "" : String(p0.reasoning_budget), max_output_tokens: String(p0.max_output_tokens ?? 16384),
    temperature: s0.temperature == null ? "" : String(s0.temperature), top_p: s0.top_p == null ? "" : String(s0.top_p), top_k: s0.top_k == null ? "" : String(s0.top_k),
    n_cpu_moe: String(p0.n_cpu_moe ?? 0),
  });
  const [check, setCheck] = useState<FitCheck | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const set = (k: string, v: string) => { setF((x) => ({ ...x, [k]: v })); setCheck(null); };
  const params = (): Record<string, unknown> => ({
    ctx: num(f.ctx), gpu_layers: /^-?\d+$/.test(f.gpu_layers ?? "") ? Number(f.gpu_layers) : f.gpu_layers, cache_k: f.kv, cache_v: f.kv, thinking: f.thinking,
    max_output_tokens: num(f.max_output_tokens), ...(f.reasoning_budget !== "" ? { reasoning_budget: num(f.reasoning_budget) } : {}),
    ...(f.temperature !== "" ? { temperature: num(f.temperature) } : {}), ...(f.top_p !== "" ? { top_p: num(f.top_p) } : {}), ...(f.top_k !== "" ? { top_k: num(f.top_k) } : {}),
    ...(Number(f.n_cpu_moe) > 0 ? { n_cpu_moe: num(f.n_cpu_moe) } : {}),
  });
  const run = async (what: string, fn: () => Promise<void>) => { setBusy(what); setError(null); try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(null); } };
  // checked with the settings as they are in the form, saved or not
  const doCheck = () => run("check", async () => { setCheck(await api.checkModel({ model_id: fileId ?? undefined, params: params() })); });
  useEffect(() => { if (fileId) void doCheck(); /* once, on opening */ }, []);     // eslint-disable-line react-hooks/exhaustive-deps
  const save = () => run("save", async () => { await api.saveModel({ kind: "local", model_id: fileId, name: name.trim() || undefined, params: params() }, old?.id); onDone(); });

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <Back title={old ? old.name : `Set up ${file?.name ?? "a model"}`} onBack={onDone} />
      <form className="min-h-0 flex-1 space-y-3 overflow-auto p-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        {file && <p className="text-[12px] text-muted"><span className="font-mono text-fg">{file.name}</span>{file.size_bytes ? ` · ${fmtBytes(file.size_bytes)}` : ""}{file.repo ? ` · ${file.repo}` : ""}</p>}
        <Field label="Name in the Studio"><input value={name} onChange={(e) => setName(e.target.value)} placeholder={file ? `${file.name} · ${fmtCtx(Number(f.ctx))}` : ""} className={inputCls} /></Field>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Context size (tokens)" help="More lets it hold a longer analysis in mind and takes more video memory.">
            <select value={f.ctx} onChange={(e) => set("ctx", e.target.value)} className={inputCls}>
              {[...new Set([...CTX.filter((c) => c <= 262144), Number(f.ctx)])].sort((a, b) => a - b).map((c) => <option key={c} value={c}>{fmtInt(c)} ({fmtCtx(c)})</option>)}</select></Field>
          <Field label="Layers on the graphics card" help="“all” is fastest. A number keeps the rest on the processor when the card is too small.">
            <input value={f.gpu_layers} onChange={(e) => set("gpu_layers", e.target.value)} className={inputCls} /></Field>
          <Field label="Memory of the conversation" help="How precisely what it has read is kept. 8-bit halves the memory with no visible loss.">
            <select value={f.kv} onChange={(e) => set("kv", e.target.value)} className={inputCls}>
              <option value="f16">Full precision (f16)</option><option value="q8_0">8-bit (q8_0)</option><option value="q4_0">4-bit (q4_0): smallest</option></select></Field>
          <Field label="Longest answer (tokens)"><input type="number" min={256} step={256} value={f.max_output_tokens} onChange={(e) => set("max_output_tokens", e.target.value)} className={inputCls} /></Field>
          <Field label="Thinking" help="Whether the model reasons before it answers, where it can.">
            <select value={f.thinking} onChange={(e) => set("thinking", e.target.value)} className={inputCls}><option value="auto">As the model decides</option><option value="on">On</option><option value="off">Off</option></select></Field>
          <Field label="Expert layers on the processor" help="For mixture-of-experts models that do not fit: 0 for none."><input type="number" min={0} value={f.n_cpu_moe} onChange={(e) => set("n_cpu_moe", e.target.value)} className={inputCls} /></Field>
        </div>
        <section>
          <SectionTitle>Sampling</SectionTitle>
          <div className="grid grid-cols-3 gap-2">
            <Field label="Temperature"><input type="number" min={0} max={2} step={0.05} value={f.temperature} onChange={(e) => set("temperature", e.target.value)} className={inputCls} /></Field>
            <Field label="Top-p"><input type="number" min={0} max={1} step={0.01} value={f.top_p} onChange={(e) => set("top_p", e.target.value)} className={inputCls} /></Field>
            <Field label="Top-k"><input type="number" min={0} step={1} value={f.top_k} onChange={(e) => set("top_k", e.target.value)} className={inputCls} /></Field>
          </div>
          <p className="mt-1 text-[11.5px] text-faint">Empty: what the model's makers recommend.</p>
        </section>
        {check ? <Fit check={check} onFix={(fix) => { setF((x) => ({ ...x, ...Object.fromEntries(Object.entries(fix).map(([k, v]) => [k, String(v)])) })); setCheck(null); }} />
          : <Button size="sm" type="button" busy={busy === "check"} onClick={() => void doCheck()}><Zap className="size-3.5" />Will it fit with these settings?</Button>}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex items-center gap-1.5">
          <Button variant="primary" type="submit" busy={busy === "save"}>{old ? "Save" : "Add"}</Button>
          <Button variant="ghost" type="button" onClick={onDone}>Cancel</Button>
          {old && <span className="ml-auto text-[11.5px] text-faint">Changes apply with the next message: the model is loaded again.</span>}
        </div>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- models to download
function Hub({ state, onDone, onSetup }: { state: ModelsState; onDone: () => void; onSetup: (modelId: string) => void }) {
  const [q, setQ] = useState("");
  const [found, setFound] = useState<HubRepo[] | null>(null);
  const [repo, setRepo] = useState<string | null>(null);
  const [variants, setVariants] = useState<HubVariant[] | null>(null);
  const [est, setEst] = useState<Record<string, FitCheck>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rec = useLoad(() => api.hubRecommended(), []);
  const machine = useLoad(() => api.machine(), []);
  const files = useLoad(() => api.modelFiles(), []);
  const running = files.data?.models.some((m) => m.status !== "ready" && m.status !== "error") || files.data?.downloads.some((d) => d.state === "running");
  useEffect(() => { if (!running) return; const t = setInterval(files.reload, 2500); return () => clearInterval(t); }, [running, files.reload]);

  const run = async (what: string, fn: () => Promise<void>) => { setBusy(what); setError(null); try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(null); } };
  const search = () => run("search", async () => { setRepo(null); setFound(await api.hubSearch(q.trim())); });
  const open = (r: string) => run(`open:${r}`, async () => { setRepo(r); setVariants(null); setEst({}); const info = await api.hubRepo(r); setVariants(info.variants.filter((v) => !v.mmproj && v.quant !== "other" && v.size_bytes > 500_000_000)); });
  const have = (v: HubVariant) => (files.data?.models ?? state.models).find((m) => m.repo === repo && m.quant === v.quant);
  const gb = (n: number) => `${(n / 1024 ** 3).toFixed(1)} GB`;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <Back title="Models for this computer" onBack={onDone} />
      <PanelNote icon={<HardDrive className="size-3.5" />}>
        {machine.data ? <>This computer: {machine.data.gpus.map((g) => `${g.name}${g.vram_gb ? ` (${g.vram_gb} GB)` : ""}`).join(", ") || "no graphics card found"} · {machine.data.ram_gb} GB of memory. </> : null}
        Models are free files from Hugging Face in the GGUF format; a file of the same model is smaller and less exact the lower its number (Q4 is a good middle).
      </PanelNote>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
        {error && <ErrorNote>{error}</ErrorNote>}
        {(files.data?.models.length ?? 0) > 0 && (
          <section>
            <SectionTitle>On this computer</SectionTitle>
            <ul className="overflow-hidden rounded-md border border-line bg-surface">
              {files.data!.models.map((m) => {
                const used = state.profiles.filter((p) => p.model_id === m.id).length;
                return (
                  <li key={m.id} className="flex items-center gap-2 border-b border-line/60 px-2.5 py-1.5 last:border-0">
                    <HardDrive className="size-3.5 shrink-0 text-accent" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-mono text-[12px] text-fg">{m.name}</span>
                      <span className="block text-[11.5px] text-faint">
                        {m.status === "ready" ? <>{fmtBytes(m.size_bytes)}{used ? ` · set up ${used === 1 ? "once" : `${used} times`}` : " · not set up yet"}</>
                          : m.status === "error" ? <span className="text-err">{m.error || "the download failed"}</span>
                          : <>downloading {Math.round((m.progress ?? 0) * 100)}%{m.size_bytes ? ` of ${fmtBytes(m.size_bytes)}` : ""}</>}
                      </span>
                      {m.status !== "ready" && m.status !== "error" && <span className="mt-1 block h-1 overflow-hidden rounded-full bg-line"><span className="block h-full rounded-full bg-accent" style={{ width: `${Math.round((m.progress ?? 0) * 100)}%` }} /></span>}
                    </span>
                    {m.status === "ready" && <Button size="sm" onClick={() => onSetup(m.id)}>Set up</Button>}
                    {m.status === "ready" && used === 0 && <IconButton label={`Delete the file of ${m.name}`} className="size-6" onClick={() => { if (confirm(`Delete ${m.name} (${fmtBytes(m.size_bytes)}) from this computer?`)) void run("rm", async () => { await api.deleteModelFile(m.id); files.reload(); }); }}><Trash2 className="size-3" /></IconButton>}
                  </li>
                );
              })}
            </ul>
          </section>
        )}
        <form onSubmit={(e) => { e.preventDefault(); void search(); }} className="flex gap-1.5">
          <label className="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-md border border-line-strong bg-surface px-2 focus-within:border-accent">
            <Search className="size-3.5 shrink-0 text-faint" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search Hugging Face: qwen, gemma, llama…" aria-label="Search for a model" className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-faint" />
          </label>
          <Button type="submit" busy={busy === "search"}>Search</Button>
        </form>
        {!repo && !found && (rec.data?.length ?? 0) > 0 && (
          <section>
            <SectionTitle>Good places to start</SectionTitle>
            <ul className="space-y-1.5">
              {rec.data!.map((r) => (
                <li key={r.repo}><button type="button" onClick={() => void open(r.repo)} className="block w-full rounded-md border border-line bg-surface p-2 text-left hover:border-accent">
                  <span className="flex items-center gap-1.5 text-[12.5px] font-medium text-fg"><Star className="size-3.5 text-warn" />{r.family}{r.downloaded && <Badge tone="ok">here</Badge>}</span>
                  <span className="block text-[12px] leading-snug text-muted">{r.why}</span>
                </button></li>
              ))}
            </ul>
          </section>
        )}
        {!repo && found && (
          <ul className="overflow-hidden rounded-md border border-line bg-surface">
            {found.length === 0 && <li className="px-2.5 py-3 text-[12.5px] text-muted">Nothing found.</li>}
            {found.map((r) => (
              <li key={r.repo} className="border-b border-line/60 last:border-0"><button type="button" onClick={() => void open(r.repo)} className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left hover:bg-sunken">
                <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-fg">{r.repo}</span>
                {r.gated && <Badge tone="warn">needs sign-in</Badge>}
                <span className="shrink-0 text-[11.5px] text-faint">{fmtInt(r.downloads)} downloads</span>
                {busy === `open:${r.repo}` && <Spinner />}
              </button></li>
            ))}
          </ul>
        )}
        {repo && (
          <section>
            <SectionTitle action={<Button size="sm" variant="ghost" onClick={() => setRepo(null)}>Other models</Button>}><span className="normal-case tracking-normal">{repo}</span></SectionTitle>
            {!variants && <div className="flex justify-center py-5"><Spinner /></div>}
            <ul className="space-y-1.5">
              {variants?.map((v) => {
                const mine = have(v), e = est[v.quant];
                const hint = VERDICT[v.fits_hint] ?? null;
                return (
                  <li key={v.id} className="rounded-md border border-line bg-surface p-2">
                    <div className="flex items-center gap-2">
                      <span className="min-w-0 flex-1 truncate whitespace-nowrap"><span className="font-mono text-[12.5px] font-medium text-fg">{v.quant}</span><span className="ml-2 text-[11.5px] text-faint">{gb(v.size_bytes)}</span></span>
                      {hint && !e && <Badge tone={hint.tone} className="shrink-0 whitespace-nowrap">{hint.short}</Badge>}
                      {!e && <Button size="sm" variant="ghost" busy={busy === `est:${v.quant}`} onClick={() => void run(`est:${v.quant}`, async () => { const r = await api.hubEstimate(repo, v.quant); setEst((x) => ({ ...x, [v.quant]: r })); })}>Check</Button>}
                      {mine?.status === "ready" ? <Button size="sm" onClick={() => onSetup(mine.id)}>Set up</Button>
                        : mine ? <span className="text-[11.5px] text-muted">{Math.round((mine.progress ?? 0) * 100)}%</span>
                        : <Button size="sm" variant="primary" busy={busy === `dl:${v.quant}`} onClick={() => void run(`dl:${v.quant}`, async () => { await api.hubDownload(repo, v.quant); files.reload(); })}><Download className="size-3.5" />Download</Button>}
                    </div>
                    {e && <div className="mt-1.5"><Fit check={e} /></div>}
                  </li>
                );
              })}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- the overview
function Money({ label, k, value, help, onSaved }: { label: string; k: string; value: number | undefined; help: string; onSaved: () => void }) {
  const [draft, setDraft] = useState(String(value ?? 0));
  const [state, setState] = useState<"idle" | "saved" | string>("idle");
  useEffect(() => setDraft(String(value ?? 0)), [value]);
  const commit = () => {
    if (Number(draft) === Number(value ?? 0)) return;
    api.saveSettings({ [k]: Number(draft) }).then(() => { setState("saved"); setTimeout(() => setState("idle"), 1400); onSaved(); }, (e) => setState(errText(e)));
  };
  return (
    <div className="py-1.5">
      <div className="flex items-center gap-2">
        <label htmlFor={`m-${k}`} className="min-w-0 flex-1 text-[12.5px] text-fg">{label}</label>
        {state === "saved" && <CheckIcon className="size-3.5 text-ok" aria-label="Saved" />}
        <input id={`m-${k}`} type="number" min={0} step={k === "turn_max_tokens" ? 1000 : 0.5} value={draft} onChange={(e) => setDraft(e.target.value)} onBlur={commit}
          onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} className={cn(fieldCls, "h-7 w-24 text-right tabular-nums")} />
        <span className="w-12 text-[11.5px] text-faint">{k === "turn_max_tokens" ? "tokens" : "dollars"}</span>
      </div>
      <p className="mt-0.5 text-[11.5px] leading-snug text-faint">{help}</p>
      {state !== "idle" && state !== "saved" && <p className="mt-0.5 text-[11.5px] text-err">{state}</p>}
    </div>
  );
}

function ModelRow({ p, inUse, onEdit, onChanged }: { p: ModelProfile; inUse: boolean; onEdit: () => void; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [withFiles, setWithFiles] = useState(false);
  const act = (fn: () => Promise<unknown>) => { setBusy(true); setError(null); fn().then(onChanged, (e) => setError(errText(e))).finally(() => setBusy(false)); };
  const missing = p.kind === "local" && p.model_status != null && p.model_status !== "ready";
  const ollamaBase = p.notes?.startsWith("ollama:") ? p.notes.slice(7).split(/\s/)[0] : null;
  const filesLabel = p.kind === "local" ? `Also delete its file from this computer${p.size_bytes ? ` (${fmtBytes(p.size_bytes)})` : ""}`
    : ollamaBase ? `Also delete ${ollamaBase} from Ollama` : null;
  return (
    <li className="group border-b border-line/60 px-2.5 py-1.5 last:border-0">
      <div className="flex items-center gap-2">
        {p.kind === "cloud" && !p.on_this_computer ? <Cloud className="size-3.5 shrink-0 text-info" /> : <Cpu className="size-3.5 shrink-0 text-accent" />}
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5">
            <span className="truncate text-[12.5px] font-medium text-fg">{p.name}</span>
            {p.active && <Badge tone="accent">new chats</Badge>}
            {inUse && !p.active && <Badge tone="ok">loaded</Badge>}
            {missing && <Badge tone="warn">file missing</Badge>}
          </span>
          <span className="block truncate text-[11.5px] text-faint">
            {p.kind === "cloud" ? <>{p.provider_name} · {fmtCtx(p.ctx)} context{p.pricing.input != null ? ` · ${fmtUsd(p.pricing.input)} / ${fmtUsd(p.pricing.output ?? 0)} per 1M` : " · no price set"}</>
              : <>{fmtCtx(p.ctx)} context · {fmtBytes(p.size_bytes)}{p.smoke?.decode_tps ? ` · ${Math.round(p.smoke.decode_tps)} tok/s` : ""}{p.smoke?.spill_detected ? " · spilled when tested" : ""}</>}
          </span>
        </span>
        {!p.active && !missing && <Button size="sm" variant="ghost" busy={busy} onClick={() => act(() => api.useModel(p.id))} title="New conversations run on this model">Use</Button>}
        <IconButton label={`Settings of ${p.name}`} className="size-6" onClick={onEdit}><Pencil className="size-3" /></IconButton>
        {!p.active && <IconButton label={`Remove ${p.name}`} className="size-6" onClick={() => setRemoving(true)}><Trash2 className="size-3" /></IconButton>}
      </div>
      {removing && (
        <div className="mt-1.5 rounded-lg border border-line bg-sunken p-2 text-[12.5px] text-fg">
          Remove “{p.name}” from the Studio? Conversations that ran on it go back to the default model.
          {filesLabel && <Check checked={withFiles} onChange={setWithFiles} hint={withFiles ? "This cannot be undone: it would have to be downloaded again." : undefined}>{filesLabel}</Check>}
          <div className="mt-1 flex justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setRemoving(false)}>Cancel</Button>
            <Button size="sm" variant="danger" busy={busy} onClick={() => act(() => api.deleteModel(p.id, withFiles))}>{withFiles ? "Remove and delete" : "Remove"}</Button>
          </div>
        </div>
      )}
      {error && <p className="mt-1 text-[12px] text-err">{error}</p>}
    </li>
  );
}

export function ModelsPanel({ status, refreshKey }: { status: Status | null; refreshKey: number }) {
  const m = useLoad(() => api.models(), [refreshKey]);
  const [view, setView] = useState<View>({ kind: "home" });
  const servers = useLoad(() => api.localServers().catch(() => []), []);
  const home = () => { setView({ kind: "home" }); m.reload(); };
  const s = m.data;

  if (s?.ok && view.kind === "provider") return <ProviderForm state={s} id={view.id} onDone={home} />;
  if (s?.ok && view.kind === "cloud") return <CloudForm state={s} id={view.id} provider={view.provider} onDone={home} />;
  if (s?.ok && view.kind === "local") return <LocalForm state={s} id={view.id} modelId={view.modelId} onDone={home} />;
  if (s?.ok && view.kind === "hub") return <Hub state={s} onDone={home} onSetup={(mid) => setView({ kind: "local", modelId: mid })} />;
  if (s?.ok && view.kind === "ollama") return <OllamaView onDone={home} />;
  if (s?.ok && view.kind === "bench") return <BenchView state={s} onDone={home} />;

  const local = s?.profiles.filter((p) => p.kind === "local") ?? [];
  const cloud = s?.profiles.filter((p) => p.kind === "cloud") ?? [];
  const pct = s && s.spend.daily_limit_usd > 0 ? Math.min(100, Math.round((s.spend.today_usd / s.spend.daily_limit_usd) * 100)) : 0;
  const known = new Set(s?.providers.map((p) => (p.base_url ?? "").replace("host.docker.internal", "localhost")));
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PanelHeader title="Models" />
      <PanelNote icon={<Cpu className="size-3.5" />}>
        What the analyst runs on. A model on this computer keeps everything here. A cloud model is faster and stronger, costs money per answer, and is sent the conversation and the data the analyst reads.
      </PanelNote>
      <div className="min-h-0 flex-1 space-y-4 overflow-auto p-3">
        {m.error && <ErrorNote>{m.error}</ErrorNote>}
        {!s && !m.error && <div className="flex justify-center py-8"><Spinner /></div>}
        {s && !s.ok && <ErrorNote>{s.error}</ErrorNote>}
        {s?.ok && (
          <>
            {status?.runtime === "running" && status.model.profile && (
              <p className="rounded-md border border-line bg-surface px-2.5 py-1.5 text-[12.5px] text-fg">
                Loaded now: <span className="font-medium">{status.model.profile}</span>
                {status.model.kind === "cloud" ? <span className="text-muted"> · {status.model.provider}</span> : status.model.decode_tps ? <span className="text-muted"> · {Math.round(status.model.decode_tps)} tokens a second</span> : null}
              </p>
            )}
            <section>
              <SectionTitle action={<Button size="sm" variant="ghost" onClick={() => setView({ kind: "hub" })}><Plus className="size-3.5" />Find or download</Button>}>On this computer</SectionTitle>
              {local.length === 0 && <p className="text-[12.5px] leading-snug text-muted">No local model is set up. Download one that fits this computer, or use a cloud model.</p>}
              <ul className="overflow-hidden rounded-md border border-line bg-surface empty:hidden">
                {local.map((p) => <ModelRow key={p.id} p={p} inUse={s.in_use === p.id} onEdit={() => setView({ kind: "local", id: p.id })} onChanged={m.reload} />)}
              </ul>
              {(servers.data ?? []).filter((x) => !known.has((x.base_url ?? x.url ?? "").replace(/\/$/, ""))).map((x) => (
                <p key={x.base_url ?? x.url} className="mt-1.5 text-[12px] leading-snug text-muted">
                  {x.name ?? "A model server"} is running here ({(x.models ?? []).slice(0, 3).join(", ") || "no models listed"}).{" "}
                  <button type="button" className="font-medium text-accent hover:underline" onClick={() => setView({ kind: "provider" })}>Add it as a provider</button> to use its models.
                </p>
              ))}
            </section>

            <div className="grid grid-cols-2 gap-2">
              <button type="button" onClick={() => setView({ kind: "ollama" })} className="rounded-lg border border-line bg-surface p-2.5 text-left hover:border-accent">
                <span className="flex items-center gap-1.5 text-[12.5px] font-semibold text-fg"><HardDrive className="size-3.5 text-accent" />Ollama</span>
                <span className="mt-0.5 block text-[11.5px] leading-snug text-muted">Search its library, pull a model, and use it here.</span>
              </button>
              <button type="button" onClick={() => setView({ kind: "bench" })} className="rounded-lg border border-line bg-surface p-2.5 text-left hover:border-accent">
                <span className="flex items-center gap-1.5 text-[12.5px] font-semibold text-fg"><Zap className="size-3.5 text-accent" />Benchmark</span>
                <span className="mt-0.5 block text-[11.5px] leading-snug text-muted">Which model and harness do the analyst's work best here.</span>
              </button>
            </div>

            <section>
              <SectionTitle action={<Button size="sm" variant="ghost" onClick={() => setView({ kind: "cloud" })}><Plus className="size-3.5" />Add a model</Button>}>Cloud models</SectionTitle>
              {cloud.length === 0 && <p className="text-[12.5px] leading-snug text-muted">None yet. Add a provider below, then the models of it you want to use.</p>}
              <ul className="overflow-hidden rounded-md border border-line bg-surface empty:hidden">
                {cloud.map((p) => <ModelRow key={p.id} p={p} inUse={s.in_use === p.id} onEdit={() => setView({ kind: "cloud", id: p.id })} onChanged={m.reload} />)}
              </ul>
            </section>

            <section>
              <SectionTitle action={<Button size="sm" variant="ghost" onClick={() => setView({ kind: "provider" })}><Plus className="size-3.5" />Add a provider</Button>}>Providers and keys</SectionTitle>
              {s.providers.length === 0 && <p className="text-[12.5px] leading-snug text-muted">Anthropic, OpenAI, Google Gemini, Amazon Bedrock, Microsoft Foundry, Google Vertex AI, DeepSeek, Kimi, Qwen and others, each with your own API key.</p>}
              <ul className="overflow-hidden rounded-md border border-line bg-surface empty:hidden">
                {s.providers.map((p: ModelProvider) => {
                  const over = p.budget_usd > 0 && p.spent_usd >= p.budget_usd;
                  return (
                    <li key={p.id} className="border-b border-line/60 last:border-0">
                      <button type="button" onClick={() => setView({ kind: "provider", id: p.id })} className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left hover:bg-sunken">
                        <KeyRound className={cn("size-3.5 shrink-0", p.has_key || p.on_this_computer ? "text-ok" : "text-warn")} />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-[12.5px] font-medium text-fg">{p.name}</span>
                          <span className="block truncate text-[11.5px] text-faint">
                            {p.on_this_computer ? "on this computer" : p.has_key ? "key saved" : "no key yet"}
                            {p.budget_usd > 0 || p.spent_usd > 0 ? ` · ${fmtUsd(p.spent_usd)} of ${p.budget_usd > 0 ? fmtUsd(p.budget_usd) : "no limit"}` : ""}
                            {p.last_test ? (p.last_test.ok ? ` · answered ${p.last_test.at ? fmtAge(p.last_test.at) : ""}` : " · last test failed") : ""}
                          </span>
                        </span>
                        {over && <Badge tone="err">budget used up</Badge>}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>

            <section>
              <SectionTitle>Spend on cloud models</SectionTitle>
              <div className="rounded-md border border-line bg-surface p-2.5">
                <div className="flex items-baseline gap-2">
                  <Wallet className="size-3.5 shrink-0 self-center text-accent" />
                  <span className="text-[15px] font-semibold tabular-nums text-fg">{fmtUsd(s.spend.today_usd)}</span>
                  <span className="text-[12px] text-muted">today{s.spend.daily_limit_usd > 0 ? ` of ${fmtUsd(s.spend.daily_limit_usd)}` : ""}</span>
                </div>
                {s.spend.daily_limit_usd > 0 && <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line"><div className={cn("h-full rounded-full", pct >= 100 ? "bg-err" : pct > 75 ? "bg-warn" : "bg-accent")} style={{ width: `${pct}%` }} /></div>}
              </div>
              <div className="mt-1 divide-y divide-line/60">
                <Money label="Most in one day" k="daily_max_cost_usd" value={s.limits.daily_max_cost_usd} onSaved={m.reload} help="Across every cloud model. Once reached, requests are refused until tomorrow or until you raise it. 0: no limit." />
                <Money label="Most for one request" k="turn_max_cost_usd" value={s.limits.turn_max_cost_usd} onSaved={m.reload} help="The analyst is told to wrap up when one of your questions has cost this much. 0: no limit." />
                <Money label="Most written for one request" k="turn_max_tokens" value={s.limits.turn_max_tokens} onSaved={m.reload} help="Output tokens, on any model. 0: no limit." />
              </div>
            </section>
            <p className="text-[11.5px] leading-snug text-faint">Models, keys and budgets are kept by LLMDyno {s.llmdyno} on this computer. Keys are stored encrypted and are never shown here or to the analyst.</p>
          </>
        )}
      </div>
    </div>
  );
}
