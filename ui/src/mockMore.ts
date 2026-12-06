// The mock backend's part for workspaces, attachments, the knowledge base, the semantic layer, extensions and models.
// In memory, deterministic enough to design and test the screens against (open the Studio with ?mock=1).
import type {
  Attachment, Backend, BenchJob, FitCheck, KbCollection, KbDocument, KbSettings, ModelFile, ModelProfile, ModelProvider, ModelsState, OllamaHit, OllamaModel, OllamaPull,
  OnboardingState, Plugin, SemDefinition, SemDetail, SemKind, SemState, Workspace,
} from "./api";

const now = () => Date.now() / 1000;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const id = (p: string) => `${p}_${Math.random().toString(16).slice(2, 10)}`;

let current = "main";
let workspaces: Workspace[] = [
  { id: "main", name: "Main", description: "", created_at: null, main: true, exists: true, path: "H:/Python/Local DA/workspace", chats: 3, last_used: now() - 600, mounted: true, usage: { files: 42, bytes: 18_400_000, more: false }, layout: "standard", default: true, pinned: true },
  { id: "q2-review", name: "Q2 review", description: "Board pack for the second quarter", created_at: now() - 86400 * 3, main: false, exists: true, path: "H:/Python/Local DA/workspaces/q2-review", chats: 1, last_used: now() - 86400, mounted: false, usage: { files: 9, bytes: 2_150_000, more: false } },
];
let uploads: Attachment[] = [];
let collections: KbCollection[] = [
  { id: "kb_policies", name: "Policies", description: "Credit, HR and fee policies", kind: "kb", default_on: true, embedder: "minilm-l6-v2", store: "chroma", created_at: now() - 86400 * 9, updated_at: now() - 3600, documents: 2, parts: 61, chars: 48200 },
  { id: "kb_regulator", name: "Regulator circulars", description: "", kind: "kb", default_on: false, embedder: "minilm-l6-v2", store: "chroma", created_at: now() - 86400 * 2, updated_at: now() - 86400, documents: 1, parts: 118, chars: 96400 },
];
let documents: KbDocument[] = [
  { id: "d_fee", collection: "kb_policies", name: "Fee schedule 2026.pdf", title: "Fee schedule 2026", kind: "pdf", bytes: 412_000, chars: 31200, pages: 14, parts: 39, status: "ready", error: null, added_at: now() - 86400 * 9, added_by: "user" },
  { id: "d_leave", collection: "kb_policies", name: "Leave policy.md", title: "Leave policy", kind: "markdown", bytes: 17_400, chars: 17000, pages: null, parts: 22, status: "ready", error: null, added_at: now() - 3600, added_by: "user" },
  { id: "d_circ", collection: "kb_regulator", name: "Master circular on fees.docx", title: "Master circular on fees", kind: "docx", bytes: 208_000, chars: 96400, pages: null, parts: 118, status: "ready", error: null, added_at: now() - 86400, added_by: "user" },
];

const def = (space: SemDefinition["space"], name: string, kind: SemKind, label: string, body: Record<string, unknown>, domain = "", extra: Partial<SemDefinition> = {}): SemDefinition => ({
  space, name, kind, domain, version: 1, status: "active", label, description: String(body.description ?? ""), body: { label, ...body }, updated_at: now() - 86400, updated_by: space === "user" ? "user" : "model", ...extra,
});
let definitions: SemDefinition[] = [
  def("user", "txns", "dataset", "Transactions", { source: "erp.core.transactions", time: "txn_ts", joins: [{ to: "branches", on: "{this}.branch_code = {to}.branch_code" }] }, "finance"),
  def("user", "branches", "dataset", "Branches", { source: "files.branch_master", key: "branch_code" }, "finance"),
  def("user", "region", "dimension", "Region", { dataset: "branches", expr: "upper(trim(region))" }, "finance"),
  def("user", "fee_income", "metric", "Fee income", { dataset: "txns", expr: "SUM(amount)", filter: "txn_type = 'fee'", format: "currency", description: "Fees earned from customers, before waivers" }, "finance", { version: 3 }),
  def("user", "txn_count", "metric", "Transactions", { dataset: "txns", expr: "COUNT(*)", format: "count" }, "finance"),
  def("user", "fee_per_txn", "metric", "Fee per transaction", { formula: "{fee_income} / NULLIF({txn_count}, 0)", format: "currency", decimals: 2 }, "finance"),
  def("user", "active_customer", "rule", "Active customer", { text: "A customer with at least one transaction in the last 90 days.", applies_to: "txns" }, "customers"),
  def("model", "waived_fees", "metric", "Waived fees", { dataset: "txns", expr: "SUM(amount)", filter: "txn_type = 'fee_waiver'", format: "currency", description: "Proposed while analysing June: fees reversed as goodwill" }, "finance"),
  def("model", "fee_income", "metric", "Fee income", { dataset: "txns", expr: "SUM(amount)", filter: "txn_type IN ('fee', 'charge')", format: "currency" }, "finance", { shadowed: true }),
];

let plugins: Plugin[] = [
  { id: "tharavu_experiments", name: "Experiments", version: "0.1.0", description: "A/B test read-outs and a cohort recipe", author: "", source: "package", path: "site-packages/tharavu_experiments", enabled: true, loaded: true, changed: false, error: null,
    provides: { connectors: [], commands: ["abtest"], skills: ["cohort"], guides: ["experiments"], themes: ["lab"], hooks: [] } },
  { id: "duckdb_file", name: "DuckDB file", version: "0.1.0", description: "A .duckdb database file as a read-only source", author: "", source: "folder", path: "plugins/duckdb_file", enabled: false, loaded: false, changed: false, error: null,
    provides: { connectors: [], commands: [], skills: [], guides: [], themes: [], hooks: [] } },
];

let providers: ModelProvider[] = [
  { id: "prov_anthropic", name: "Anthropic", vendor: "anthropic", base_url: "https://api.anthropic.com", api_style: "anthropic", budget_usd: 25, spent_usd: 3.4182, has_key: true, models: ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"], last_test: { ok: true, at: now() - 7200 }, on_this_computer: false, preset: null },
  { id: "prov_azure", name: "Microsoft Foundry", vendor: "custom", base_url: "https://contoso.openai.azure.com/openai/v1", api_style: "openai-chat", budget_usd: 10, spent_usd: 0, has_key: false, models: [], last_test: null, on_this_computer: false, preset: "azure" },
];
let profiles: ModelProfile[] = [
  { id: "prof_local", name: "Qwen3.8-27B · 64k", kind: "local", params: { ctx: 65536, gpu_layers: "all", cache_k: "q8_0", cache_v: "q8_0", thinking: "auto", max_output_tokens: 16384, sampling: { temperature: 1.0, top_p: 0.95, top_k: 20 } }, ctx: 65536, max_output_tokens: 16384,
    pricing: {}, notes: "", active: true, on_this_computer: true, model: "Qwen3.8-27B-UD-IQ3_XXS", quant: "UD-IQ3_XXS", size_bytes: 10_934_860_704, model_id: "mdl_qwen", model_status: "ready", repo: "unsloth/Qwen3.8-27B-GGUF", smoke: { ok: true, decode_tps: 63.5, vram_used_mib: 12785 } },
  { id: "prof_opus", name: "Claude Opus 5.5", kind: "cloud", params: { ctx: 200000, max_output_tokens: 16384, reasoning_effort: "medium" }, ctx: 200000, max_output_tokens: 16384, pricing: { input: 5, output: 25, cached: 0.5 },
    notes: "", active: false, on_this_computer: false, model: "claude-opus-5-5", provider: "prov_anthropic", provider_name: "Anthropic", vendor: "anthropic" },
];
let files: ModelFile[] = [
  { id: "mdl_qwen", name: "Qwen3.8-27B-UD-IQ3_XXS", repo: "unsloth/Qwen3.8-27B-GGUF", quant: "UD-IQ3_XXS", status: "ready", size_bytes: 10_934_860_704, progress: 1, error: null },
];
let downloads: ModelsState["downloads"] = [];
const limits = { turn_max_cost_usd: 2, daily_max_cost_usd: 20, turn_max_tokens: 0 };

const FIT: FitCheck = {
  verdict: "fits", memory: { gpu_total: 12848, cpu_total: 979, gpu_layers: 65, n_layer: 65 }, gpu: { name: "NVIDIA GeForce RTX 5080", total_mib: 16303, free_mib: 15100 },
  headroom_mib: 2252, decode_tps_estimate: 56.6, warnings: [], contexts: [{ ctx: 32768, gpu_total: 11728 }, { ctx: 65536, gpu_total: 12848 }, { ctx: 131072, gpu_total: 15133 }],
};

function semState(): SemState {
  const domains = new Map<string, { domain: string; user: number; model: number }>();
  for (const d of definitions) {
    const e = domains.get(d.domain) ?? { domain: d.domain, user: 0, model: 0 };
    e[d.space] += 1;
    domains.set(d.domain, e);
  }
  return { definitions, domains: [...domains.values()], kinds: ["metric", "dimension", "dataset", "calc", "rule"], spaces: ["user", "model"], formats: ["number", "currency", "percent", "ratio", "count"],
    fields: { metric: ["dataset", "expr", "filter", "formula", "format", "unit", "decimals", "description", "label", "synonyms"], dimension: ["dataset", "expr", "type", "description", "label", "synonyms"],
      dataset: ["source", "sql", "time", "key", "joins", "filter", "description", "label"], calc: ["params", "expr", "returns", "description", "label"], rule: ["text", "applies_to", "sql", "description", "label"] } };
}

function attachment(f: File): Attachment {
  const ext = f.name.toLowerCase().split(".").pop() ?? "";
  const base = { path: `uploads/${f.name}`, name: f.name, bytes: f.size, pages: null, parts: null, chars: null, tables: [] as string[], at: now() };
  if (["csv", "xlsx", "parquet", "json"].includes(ext)) return { ...base, kind: "table", mode: "table", detail: "", tables: [`files.${f.name.replace(/\.[^.]+$/, "").toLowerCase().replace(/\W+/g, "_")}`] };
  if (["png", "jpg", "jpeg", "webp"].includes(ext)) return { ...base, kind: "image", mode: "image", detail: "picture" };
  if (f.size > 6000) return { ...base, kind: "document", mode: "indexed", detail: `${ext.toUpperCase()}, ${f.size.toLocaleString()} characters`, parts: Math.ceil(f.size / 900), chars: f.size, pages: ext === "pdf" ? Math.ceil(f.size / 3000) : null };
  return { ...base, kind: "document", mode: "inline", detail: `text, ${f.size} characters`, chars: f.size };
}

type More = Pick<Backend, "setWorkspace" | "workspace" | "workspaces" | "createWorkspace" | "updateWorkspace" | "deleteWorkspace" | "attach" | "attachments" | "removeAttachment"
  | "kb" | "saveKbCollection" | "deleteKbCollection" | "kbDocuments" | "kbAdd" | "kbAddNote" | "kbRemove" | "kbText" | "kbSearch" | "kbReindex" | "kbOptions" | "kbPreview"
  | "semantic" | "semanticGet" | "semanticSave" | "semanticDelete" | "semanticRevert" | "semanticPromote" | "semanticQuery" | "semanticImportPbi" | "semanticExport" | "semanticImport"
  | "plugins" | "pluginAction" | "reloadPlugins" | "models" | "modelChoices" | "harnessChoices" | "machine" | "folders" | "saveProvider" | "deleteProvider" | "testProvider" | "resetProviderSpend" | "modelPrice"
  | "localServers" | "saveModel" | "deleteModel" | "useModel" | "checkModel" | "modelDefaults" | "hubSearch" | "hubRecommended" | "hubRepo" | "hubEstimate" | "hubDownload" | "modelFiles" | "deleteModelFile"
  | "onboarding" | "saveOnboarding" | "onboardingChecks" | "onboardingRecommend" | "ollama" | "ollamaSearch" | "ollamaTags" | "ollamaFit" | "ollamaPull" | "ollamaCancelPull" | "ollamaAdd" | "ollamaDelete" | "bench" | "benchQuickFit" | "benchStart" | "benchCancel">;

const KB_STRATEGIES: Record<string, string> = {
  auto: "Optimal: by the document's own structure (sections, pages, paragraphs), sized for the embedder",
  fixed: "Fixed size: windows of the same length, overlapping, whatever the structure",
  paragraphs: "Paragraphs: one part per paragraph, short ones joined",
  headings: "Sections: one part per heading and what follows it",
  pages: "Pages: one part per page or slide",
  sentences: "Sentences: a few sentences per part, overlapping by one",
};
const KB_DEFAULTS: KbSettings = { chunking: { strategy: "auto", size: null, overlap: null }, retrieval: { mode: "hybrid", k: null, neighbors: 0, min_similarity: 0 } };

let ollamaModels: OllamaModel[] = [
  { name: "gpt-oss:latest", size: 13_793_441_244, params: "20.9B", quant: "MXFP4", family: "gptoss", tharavu_copy: false, profiles: [] },
  { name: "gemma3:12b", size: 8_149_190_253, params: "12.2B", quant: "Q4_K_M", family: "gemma3", tharavu_copy: false, profiles: [] },
];
let ollamaPulls: OllamaPull[] = [];
let benchJob: BenchJob | null = null;
// ?mock&onboard shows the first run
let onb: OnboardingState = { done: typeof location === "undefined" || !new URLSearchParams(location.search).has("onboard"), existing: false, user_name: "", onboarding: {} };

export const mockMore: More = {
  setWorkspace(w) { current = w || "main"; },
  workspace: () => current,
  async workspaces() { return workspaces; },
  async createWorkspace(body) {
    if (body.path) {
      const known = workspaces.find((x) => x.path === body.path);
      if (known) return known;
      const w: Workspace = { id: `f-${Math.random().toString(16).slice(2, 10)}`, name: body.name || body.path.split(/[\\/]/).filter(Boolean).pop() || "Folder", description: "", created_at: now(), main: false,
        exists: true, path: body.path, chats: 0, last_used: now(), mounted: false, layout: "folder", read_only: !!body.read_only, usage: { files: 37, bytes: 9_800_000, more: false } };
      workspaces = [...workspaces, w];
      return w;
    }
    const name = (body.name ?? "").trim();
    if (!name) throw new Error("give the workspace a name");
    const w: Workspace = { id: name.toLowerCase().replace(/\W+/g, "-"), name, description: body.description ?? "", created_at: now(), main: false, exists: true, layout: "standard",
      path: body.parent ? `${body.parent}\\${name}` : `H:/Python/Local DA/workspaces/${name.toLowerCase().replace(/\W+/g, "-")}`, chats: 0, last_used: null, mounted: false, usage: { files: body.copy_data_from ? 6 : 0, bytes: 0, more: false } };
    if (workspaces.some((x) => x.id === w.id)) throw new Error(`there is already a workspace named '${w.name}'`);
    workspaces = [...workspaces, w];
    return w;
  },
  async updateWorkspace(wid, body) {
    const { default: makeDefault, ...rest } = body;
    workspaces = workspaces.map((w) => ({ ...w, ...(w.id === wid ? rest : {}), default: makeDefault ? w.id === wid : w.default }));
    return workspaces.find((w) => w.id === wid)!;
  },
  async deleteWorkspace(wid) {
    if (wid === "main") throw new Error("the main workspace cannot be deleted");
    const w = workspaces.find((x) => x.id === wid);
    workspaces = workspaces.filter((x) => x.id !== wid);
    if (current === wid) current = "main";
    return { files_deleted: w?.layout !== "folder" };
  },
  async folders(path) {
    const tree: Record<string, string[]> = { "C:\\Users\\you\\Documents": ["Analysis", "Board packs", "Tharavu"], "C:\\Users\\you\\Documents\\Analysis": ["2025", "2026"], "C:\\": ["Users", "Windows"], "D:\\": ["Data"] };
    if (!path) return { path: null, parent: null, refused: null, workspace: null, dirs: ["C:\\Users\\you\\Documents", "C:\\Users\\you\\Desktop", "C:\\", "D:\\"].map((p) => ({ name: p, path: p })) };
    const parent = path.replace(/\\[^\\]+$/, "") || null;
    return { path, parent: parent === path ? null : parent, workspace: workspaces.find((w) => w.path === path)?.id ?? null,
      refused: /^[A-Z]:\\?$/.test(path) ? `${path} is the whole drive: choose a folder in it` : null,
      dirs: (tree[path] ?? []).map((n) => ({ name: n, path: `${path.replace(/\\$/, "")}\\${n}` })) };
  },
  async attach(_session, list) {
    await wait(500);
    const made = list.map(attachment);
    uploads = [...made, ...uploads.filter((u) => !made.some((m) => m.path === u.path))];
    return { ok: true, attached: made, errors: [], workspace: current };
  },
  async attachments() { return uploads; },
  async removeAttachment(path) { uploads = uploads.filter((u) => u.path !== path); },

  async kb() { return { collections, engine: { store: "chroma", embedder: { name: "minilm-l6-v2", dim: 384 }, minilm_problem: null } }; },
  async kbOptions() {
    return { strategies: KB_STRATEGIES, modes: ["hybrid", "meaning", "words"], defaults: KB_DEFAULTS, size_for_embedder: 900, embedder: "minilm-l6-v2" };
  },
  async kbPreview(_cid, from, chunking) {
    await wait(300);
    const size = chunking?.size ?? 900;
    const n = chunking?.strategy === "pages" ? 14 : chunking?.strategy === "headings" ? 9 : Math.max(3, Math.round(31200 / size));
    return { total: n, strategy: { strategy: chunking?.strategy ?? "auto", size: chunking?.size ?? null, overlap: chunking?.overlap ?? null }, kind: "pdf",
      sizes: { min: Math.round(size * 0.3), median: Math.round(size * 0.85), max: size },
      parts: Array.from({ length: Math.min(n, 6) }, (_, i) => ({ n: i, page: i + 1, heading: i === 0 ? "Fee schedule 2026" : `Fee schedule 2026 › Section ${i}`, chars: Math.round(size * 0.85),
        text: `${from.file?.name ?? "Fee schedule 2026.pdf"}, part ${i + 1}: charges for account maintenance, cards, cash handling and statements, with the waivers that apply to each segment…` })) };
  },
  async saveKbCollection(body, cid) {
    if (cid) {
      collections = collections.map((c) => (c.id === cid ? { ...c, ...body, settings: body.settings ? { chunking: { ...(c.settings ?? KB_DEFAULTS).chunking, ...body.settings.chunking }, retrieval: { ...(c.settings ?? KB_DEFAULTS).retrieval, ...body.settings.retrieval } } : c.settings, updated_at: now() } as KbCollection : c));
      return collections.find((c) => c.id === cid)!;
    }
    if (!body.name?.trim()) throw new Error("give the collection a name");
    const c: KbCollection = { id: id("kb"), name: body.name.trim(), description: body.description ?? "", kind: "kb", default_on: body.default_on !== false, embedder: "minilm-l6-v2", store: "chroma", created_at: now(), updated_at: now(), documents: 0, parts: 0, chars: 0 };
    collections = [...collections, c];
    return c;
  },
  async deleteKbCollection(cid) { collections = collections.filter((c) => c.id !== cid); documents = documents.filter((d) => d.collection !== cid); },
  async kbDocuments(cid) { return documents.filter((d) => d.collection === cid); },
  async kbAdd(cid, list) {
    await wait(700);
    const added = list.map((f): KbDocument => ({ id: id("d"), collection: cid, name: f.name, title: f.name.replace(/\.[^.]+$/, ""), kind: f.name.split(".").pop() ?? "text", bytes: f.size, chars: f.size, pages: null, parts: Math.max(1, Math.ceil(f.size / 900)), status: "ready", error: null, added_at: now(), added_by: "user" }));
    documents = [...documents, ...added];
    collections = collections.map((c) => (c.id === cid ? { ...c, documents: c.documents + added.length, parts: c.parts + added.reduce((n, d) => n + d.parts, 0), updated_at: now() } : c));
    return { ok: true, added, errors: [] };
  },
  async kbAddNote(cid, name, text) {
    if (!text.trim()) throw new Error("the note is empty");
    const d: KbDocument = { id: id("d"), collection: cid, name: `${name}.md`, title: name, kind: "markdown", bytes: text.length, chars: text.length, pages: null, parts: Math.max(1, Math.ceil(text.length / 900)), status: "ready", error: null, added_at: now(), added_by: "user" };
    documents = [...documents, d];
    collections = collections.map((c) => (c.id === cid ? { ...c, documents: c.documents + 1, parts: c.parts + d.parts } : c));
    return d;
  },
  async kbRemove(doc) { documents = documents.filter((d) => d.id !== doc); },
  async kbText(doc) { const d = documents.find((x) => x.id === doc); return { text: `[part 0]\n## ${d?.title ?? "Document"}\n\nThe text of the document as it was indexed appears here, a few parts at a time.`, parts: [0, 1, 2], of: d?.parts ?? 3 }; },
  async kbSearch(text, cids) {
    await wait(350);
    const pool = documents.filter((d) => !cids || cids.includes(d.collection));
    return { hits: pool.slice(0, 3).map((d, i) => ({ doc: d.id, name: d.name, collection: d.collection, collection_name: collections.find((c) => c.id === d.collection)?.name ?? "", n: 4 + i, page: d.pages ? 3 + i : null,
      heading: i === 0 ? "Fees for non-home branch transactions" : "Scope", text: `…a passage of ${d.title} that answers “${text}”: charges apply per transaction above the free limit of five in a calendar month, and are waived for accounts under the basic savings scheme…`,
      score: 0.033 - i * 0.004, similarity: 0.71 - i * 0.09, by: i === 0 ? "both" : "meaning" })) };
  },
  async kbReindex() { await wait(900); },

  async semantic() { return semState(); },
  async semanticGet(space, name): Promise<SemDetail> {
    const d = definitions.find((x) => x.space === space && x.name === name);
    if (!d) throw new Error("no such definition");
    const history = Array.from({ length: d.version }, (_, i) => d.version - i).map((v) => ({ version: v, kind: d.kind, domain: d.domain, status: "active", body: d.body, at: now() - (d.version - v) * 86400 * 4 - 3600, by: d.updated_by, note: v === d.version && v > 1 ? "tighter filter" : "",
      changes: v === 1 ? ["created"] : ["filter: txn_type IN ('fee', 'charge') → txn_type = 'fee'"] }));
    return { definition: d, history, problems: d.name === "fee_per_txn" ? [] : [], sql: d.kind === "metric" ? `WITH "ds_0" AS (SELECT d.* FROM (SELECT * FROM erp.core.transactions) AS d),\n"m_0" AS (SELECT ${String(d.body.expr ?? "…")} AS "${d.name}" FROM "ds_0"${d.body.filter ? ` WHERE (${String(d.body.filter)})` : ""})\nSELECT "${d.name}" FROM "m_0"` : null };
  },
  async semanticSave(space, name, body) {
    if (!/^[a-z][a-z0-9_]*$/.test(name)) throw new Error("a name is lower case letters, digits and _ (for example fee_income)");
    const old = definitions.find((x) => x.space === space && x.name === name);
    const d: SemDefinition = { space, name, kind: body.kind, domain: body.domain ?? old?.domain ?? "", version: (old?.version ?? 0) + 1, status: "active", label: String(body.body.label ?? name), description: String(body.body.description ?? ""), body: body.body, updated_at: now(), updated_by: "user" };
    definitions = [...definitions.filter((x) => !(x.space === space && x.name === name)), d];
    const problems = body.kind === "metric" && !body.body.expr && !body.body.formula ? ["a metric needs an expression or a formula"] : [];
    return { definition: d, problems };
  },
  async semanticDelete(space, name) { definitions = definitions.filter((x) => !(x.space === space && x.name === name)); },
  async semanticRevert() { await wait(200); },
  async semanticPromote(name) { definitions = definitions.filter((x) => !(x.space === "user" && x.name === name)).map((x) => (x.space === "model" && x.name === name ? { ...x, space: "user", shadowed: false, updated_by: "user" } : x)); },
  async semanticQuery(body) {
    await wait(400);
    const by = body.by ?? [];
    if (body.metrics.includes("nope")) throw new Error("there is no metric 'nope' (da sem list)");
    return { columns: [...by, ...body.metrics], rows: by.length ? [["WEST", 768608.67], ["EAST", 362186.67], ["NORTH", 322167.0], ["SOUTH", 287144.2]].map((r) => [r[0], ...body.metrics.map((_, i) => Number(r[1]) / (i + 1))]) : [body.metrics.map((_, i) => 1740106.54 / (i + 1))],
      total_rows: by.length ? 4 : 1, sql: `WITH "ds_0" AS (…)\nSELECT ${[...by, ...body.metrics].join(", ")} FROM "m_0"`, dax: null, notes: [], by: "sql" };
  },
  async semanticImportPbi() { await wait(900); return { ok: true, domain: "pbi:FeeIncome", dataset: 3, dimension: 14, metric: 6, untranslated: ["Fee Income YTD"] }; },
  async semanticExport() { return { version: 1, definitions }; },
  async semanticImport() { return { ok: true, created: 0, changed: 0 }; },

  async plugins() { return { plugins, folder: "H:/Python/Local DA/plugins" }; },
  async pluginAction(pid, action) { plugins = plugins.map((p) => (p.id === pid ? { ...p, enabled: action === "enable", loaded: action === "enable" } : p)); return { ok: true, plugin: plugins.find((p) => p.id === pid) }; },
  async reloadPlugins() { await wait(400); },

  async models(): Promise<ModelsState> {
    return { ok: true, llmdyno: "0.6.3", profiles, providers, models: files, downloads, active: profiles.find((p) => p.active)?.name ?? null, harness: "pi", in_use: profiles.find((p) => p.active)?.id ?? null,
      harnesses: [{ id: "pi", name: "Pi", version: "1.4.0" }, { id: "opencode", name: "OpenCode", version: "1.19.4" }], efforts: ["", "minimal", "low", "medium", "high", "xhigh", "max"],
      vendors: [["openai", "OpenAI"], ["anthropic", "Anthropic (Claude)"], ["google", "Google Gemini"], ["deepseek", "DeepSeek"], ["moonshot", "Moonshot (Kimi)"], ["zai", "Z.ai (GLM)"], ["qwen", "Alibaba Qwen"], ["minimax", "MiniMax"],
        ["xai", "xAI"], ["mistral", "Mistral"], ["openrouter", "OpenRouter"], ["groq", "Groq"], ["litellm", "LiteLLM proxy"], ["custom", "Another OpenAI-compatible endpoint"]].map(([vid, name]) => (
        { id: vid!, name: name!, base_url: vid === "custom" || vid === "litellm" ? null : `https://api.${vid}.com/v1`, api_style: vid === "anthropic" ? "anthropic" : "openai-chat", keys_url: `https://${vid}.com/keys`, notes: null, key_optional: vid === "litellm" })),
      presets: [
        { id: "azure", name: "Microsoft Foundry / Azure OpenAI", base_url: "https://<resource>.openai.azure.com/openai/v1", api_style: "openai-chat", keys_url: "https://ai.azure.com/", notes: "The v1 endpoint of your resource. The model is your deployment's name.", fields: [{ key: "resource", label: "Resource name" }] },
        { id: "bedrock", name: "Amazon Bedrock", base_url: "https://bedrock-mantle.<region>.api.aws/v1", api_style: "openai-chat", keys_url: "https://console.aws.amazon.com/bedrock/", notes: "Bedrock's OpenAI-compatible endpoint with an Amazon Bedrock API key.", fields: [{ key: "region", label: "AWS region", help: "For example us-east-1" }] },
        { id: "vertex", name: "Google Vertex AI", base_url: "https://<location->aiplatform.googleapis.com/v1/projects/<project>/locations/<location>/endpoints/openapi", api_style: "openai-chat", keys_url: "https://console.cloud.google.com/vertex-ai", notes: "Models are named google/<model>. Takes a short-lived access token as the key.", fields: [{ key: "project", label: "Google Cloud project id" }, { key: "location", label: "Location", help: "For example global" }] },
        { id: "ollama", name: "Ollama (on this computer)", base_url: "http://host.docker.internal:11434/v1", api_style: "openai-chat", keys_url: "https://ollama.com/", notes: "A model Ollama already serves here. Nothing leaves the computer.", key_optional: true, local: true, fields: [] },
      ],
      limits, spend: { today_usd: 1.2731, daily_limit_usd: limits.daily_max_cost_usd, providers: providers.map((p) => ({ id: p.id, name: p.name, spent_usd: p.spent_usd, budget_usd: p.budget_usd })) } };
  },
  async modelChoices() {
    return profiles.map((p) => ({ id: p.id, name: p.name, kind: p.kind, local: p.on_this_computer, ctx: p.ctx, model: p.model, provider: p.provider_name ?? null, default: p.active, price: p.pricing }));
  },
  async harnessChoices() {
    return [
      { id: "pi", name: "Pi", version: "1.4.0", default: true, hint: "Fast and to the point. The harness the Studio is tuned and tested on." },
      { id: "opencode", name: "OpenCode", version: "1.19.4", default: false, hint: "Steady; a little slower than Pi." },
      { id: "qwen-code", name: "Qwen Code", version: "0.26.1", default: false, hint: "The most thorough write-ups in the benchmarks, and the slowest." },
    ];
  },
  async machine() { return { cpu: "AMD Ryzen 9 9900X3D 12-Core Processor", threads: 24, ram_gb: 61.6, gpus: [{ name: "NVIDIA GeForce RTX 5080", vram_gb: 15.9 }] }; },
  async saveProvider(body, pid) {
    if (pid) {
      providers = providers.map((p) => (p.id === pid ? { ...p, name: body.name ?? p.name, budget_usd: body.budget_usd ?? p.budget_usd, base_url: body.base_url ?? p.base_url, has_key: body.api_key === undefined ? p.has_key : !!body.api_key } : p));
      return providers.find((p) => p.id === pid)!;
    }
    const vendor = body.preset ? "custom" : body.vendor ?? "custom";
    if (!body.api_key && !["ollama", "lmstudio"].includes(body.preset ?? "") && vendor !== "litellm") throw new Error("an API key is needed");
    const p: ModelProvider = { id: id("prov"), name: body.name || (body.preset ?? vendor), vendor, base_url: body.base_url ?? `https://api.${vendor}.com/v1`, api_style: vendor === "anthropic" ? "anthropic" : "openai-chat", budget_usd: body.budget_usd ?? 5, spent_usd: 0,
      has_key: !!body.api_key, models: [], last_test: null, on_this_computer: body.preset === "ollama", preset: body.preset ?? null };
    providers = [...providers, p];
    return p;
  },
  async deleteProvider(pid) { providers = providers.filter((p) => p.id !== pid); profiles = profiles.filter((p) => p.provider !== pid); },
  async testProvider(pid) {
    await wait(700);
    const p = providers.find((x) => x.id === pid)!;
    if (!p.has_key) return { ok: false, error: "401: no API key is saved for this provider", latency_ms: 180, models: [] };
    providers = providers.map((x) => (x.id === pid ? { ...x, last_test: { ok: true, at: now() } } : x));
    return { ok: true, error: null, latency_ms: 240, models: p.models };
  },
  async resetProviderSpend(pid) { providers = providers.map((p) => (p.id === pid ? { ...p, spent_usd: 0 } : p)); },
  async modelPrice(_vendor, model) { await wait(300); return /opus/.test(model) ? { input: 5, output: 25, cached: 0.5, context: 200000 } : /mini|haiku|flash/.test(model) ? { input: 0.25, output: 1.25, cached: 0.03, context: 200000 } : { input: 2.5, output: 10, cached: 1.25, context: 128000 }; },
  async localServers() { return [{ name: "Ollama", base_url: "http://localhost:11434/v1", models: ["qwen3.8:27b", "gemma4:12b"] }]; },
  async saveModel(body, pid) {
    if (pid) {
      profiles = profiles.map((p) => (p.id === pid ? { ...p, name: body.name ?? p.name, model: body.model ?? p.model, pricing: body.pricing ?? p.pricing, params: { ...p.params, ...body.params },
        ctx: Number(body.params?.ctx ?? p.ctx), max_output_tokens: Number(body.params?.max_output_tokens ?? p.max_output_tokens) } : p));
      return profiles.find((p) => p.id === pid)!;
    }
    if (body.kind === "cloud" && !body.model?.trim()) throw new Error("choose the model");
    const prov = providers.find((p) => p.id === body.provider);
    const file = files.find((f) => f.id === body.model_id);
    const p: ModelProfile = body.kind === "cloud"
      ? { id: id("prof"), name: body.name || `${body.model} · ${prov?.name ?? ""}`, kind: "cloud", params: body.params ?? {}, ctx: Number(body.params?.ctx ?? 200000), max_output_tokens: Number(body.params?.max_output_tokens ?? 16384), pricing: body.pricing ?? {}, notes: "", active: false,
          on_this_computer: !!prov?.on_this_computer, model: body.model ?? null, provider: prov?.id, provider_name: prov?.name, vendor: prov?.vendor }
      : { id: id("prof"), name: body.name || `${file?.name ?? "model"} · ${Math.round(Number(body.params?.ctx ?? 65536) / 1024)}k`, kind: "local", params: body.params ?? {}, ctx: Number(body.params?.ctx ?? 65536), max_output_tokens: 16384, pricing: {}, notes: "", active: false,
          on_this_computer: true, model: file?.name ?? null, quant: file?.quant, size_bytes: file?.size_bytes, model_id: file?.id, model_status: "ready", repo: file?.repo };
    profiles = [...profiles, p];
    return p;
  },
  async deleteModel(pid, withFiles) {
    if (profiles.find((p) => p.id === pid)?.active) throw new Error("this is the model in use: choose another one first");
    profiles = profiles.filter((p) => p.id !== pid);
    ollamaModels = ollamaModels.map((m) => ({ ...m, profiles: m.profiles.filter((x) => x.id !== pid) }));
    return { removed: withFiles ? ["(its file)"] : [] };
  },
  async ollama() {
    for (const p of ollamaPulls) if (p.state === "pulling") { p.done = Math.min(p.total ?? 0, p.done + 600_000_000); p.progress = p.total ? p.done / p.total : null; if (p.done >= (p.total ?? 0)) { p.state = "done"; p.status = "success"; ollamaModels = [...ollamaModels, { name: p.name, size: p.total, params: "8B", quant: "Q4_K_M", family: "qwen3", tharavu_copy: false, profiles: [] }]; } }
    return { running: true, version: "0.40.21", url: "http://127.0.0.1:11434", models: ollamaModels, loaded: [], pulls: ollamaPulls };
  },
  async ollamaSearch(q) {
    await wait(300);
    const all: OllamaHit[] = [
      { name: "qwen3.8", description: "Qwen3.8 delivers substantial gains across coding, professional work, research, and long-horizon agentic tasks.", capabilities: ["vision", "tools", "thinking"], sizes: ["27b"], pulls: 8_431_445, updated: "December 2, 2026", tools: true },
      { name: "qwen3", description: "The latest generation of Qwen models.", capabilities: ["tools", "thinking"], sizes: ["0.6b", "1.7b", "4b", "8b", "14b", "30b", "32b"], pulls: 21_000_000, updated: "July 2026", tools: true },
      { name: "gemma3", description: "The current, most capable model that runs on a single GPU.", capabilities: ["vision"], sizes: ["270m", "1b", "4b", "12b", "27b"], pulls: 42_415_858, updated: "October 9, 2026", tools: false },
    ];
    const found = all.filter((m) => !q || m.name.includes(q.toLowerCase()) || m.description.toLowerCase().includes(q.toLowerCase()));
    return { models: found, note: found.length ? null : "nothing found in Ollama's library" };
  },
  async ollamaTags(model) { return { tags: ["latest", "4b", "8b", "14b"].map((t, i) => ({ tag: `${model}:${t}`, size: ["5.2GB", "2.5GB", "5.2GB", "9.3GB"][i] ?? null, context: "40K" as string | null })), note: null as string | null }; },
  async ollamaFit(name) { const m = ollamaModels.find((x) => x.name === name); const g = (m?.size ?? 0) / 1e9; return { verdict: g < 14 ? "fits" : "partly", need_gb: +(g + 2.4).toFixed(1), vram_gb: 17.1, model_gb: +g.toFixed(1), kv_gb: 1.6, tools: !name.startsWith("gemma3"), native_ctx: 131072, why: name.startsWith("gemma3") ? "this model does not call tools, so it cannot work as the analyst" : null }; },
  async ollamaPull(name) { const p: OllamaPull = { name, state: "pulling", status: "pulling manifest", total: 5_200_000_000, done: 0, progress: 0, error: null, started: now() }; ollamaPulls = [...ollamaPulls.filter((x) => x.name !== name), p]; return p; },
  async ollamaCancelPull(name) { ollamaPulls = ollamaPulls.map((p) => (p.name === name ? { ...p, state: "cancelled", status: "cancelled" } : p)); },
  async ollamaAdd(name, ctx) {
    if (name.startsWith("gemma3")) throw new Error(`${name} does not call tools, so it cannot work as the analyst`);
    const p: ModelProfile = { ...profiles[0]!, id: id("prof"), name: `${name} · Ollama · ${ctx / 1024}k`, kind: "cloud", active: false, on_this_computer: true, model: `tharavu/${name.replace(":", "-")}-${ctx / 1024}k`, ctx, provider_name: "Ollama", notes: `ollama:${name}` };
    profiles = [...profiles, p];
    ollamaModels = ollamaModels.map((m) => (m.name === name ? { ...m, profiles: [...m.profiles, { id: p.id, name: p.name }] } : m));
    return p;
  },
  async ollamaDelete(name) { const m = ollamaModels.find((x) => x.name === name); if (m?.profiles.length) throw new Error(`the Studio still runs on it (${m.profiles[0]!.name}): remove that model under Models first`); ollamaModels = ollamaModels.filter((x) => x.name !== name); },
  async onboarding() { return onb; },
  async saveOnboarding(patch) {
    onb = { ...onb, user_name: patch.user_name ?? onb.user_name, done: patch.done ?? onb.done, onboarding: { ...onb.onboarding, ...(patch.done !== undefined ? { done_at: patch.done ? now() : null } : {}), ...(patch.choice ? { choice: patch.choice } : {}) } };
    return onb;
  },
  async onboardingChecks() {
    await wait(500);
    return { ready: true, machine: { cpu: "AMD Ryzen 9 9900X3D 12-Core Processor", threads: 24, ram_gb: 61.6, gpus: [{ name: "NVIDIA GeForce RTX 5080", vram_gb: 15.9 }] }, items: [
      { id: "docker", label: "Docker", ok: true, detail: "29.1.3", fix: null }, { id: "llmdyno", label: "LLMDyno", ok: true, detail: "installed", fix: null },
      { id: "gpu", label: "Graphics card", ok: true, detail: "NVIDIA GeForce RTX 5080, 16 GB", fix: null }, { id: "disk", label: "Free disk space", ok: true, detail: "412 GB free", fix: null },
      { id: "sandbox", label: "The analyst's sandbox", ok: true, detail: "ready", fix: null }, { id: "ollama", label: "Ollama", ok: true, optional: true, detail: "version 0.40.21", fix: null }] };
  },
  async onboardingRecommend() {
    const fit = await mockMore.benchQuickFit!();
    return { fit, harness: "pi", model: { kind: "profile", profile: profiles[0]!.id, name: profiles[0]!.name, repo: "unsloth/Qwen3.8-27B-GGUF", quant: "UD-IQ3_XXS" },
      reasons: [`${profiles[0]!.name} is already on this computer and fits the graphics card.`, "Harness: Pi, the fastest in the benchmarks and the one the Studio is tuned and tested on. OpenCode and Qwen Code can be chosen per chat."] };
  },
  async bench() {
    if (benchJob?.state === "running" && benchJob.plan) {
      const next = benchJob.plan.runs.findIndex((r) => r.status !== "done");          // one more run finishes each time it is asked
      const runs = benchJob.plan.runs.map((r, i) => (i === next ? { ...r, status: "done", tests_passed: 14, tests_total: 15, wall_s: 180 + i * 7 } : r));
      const done = runs.filter((r) => r.status === "done").length;
      benchJob = { ...benchJob, plan: { ...benchJob.plan, runs, counts: { done, queued: runs.length - done } } };
      if (done >= runs.length) benchJob = { ...benchJob, state: "done", ended: now(), plan: { ...benchJob.plan!, status: "done", leaderboard: benchJob.request.harnesses.map((h, i) => ({ rank: i + 1, profile: profiles[0]!.name, harness: h === "pi" ? "Pi" : h, final: 92 - i * 3, correctness: 97 - i, quality: 80 - i * 4, efficiency: 99, decode_tps: 58 - i * 4, wall_s_total: 420 + i * 60, peak_vram_mib: 14_300 })) } };
    }
    return { job: benchJob, benchmarks: ["da_branch_analytics", "t4_data_ml"] };
  },
  async benchQuickFit() {
    await wait(900);
    return { ctx: 65536, note: null, specs: { gpus: [{ name: "NVIDIA GeForce RTX 5080", vram_mib: 16303 }], ram_gb: 61.6, cpu: "AMD Ryzen 9 9900X3D" }, candidates: [
      // what the live quick fit found on the RTX 5080 (2026-12-06), so that the screens show what a user sees
      { repo: "unsloth/Qwen3.8-27B-GGUF", family: "Qwen3.8 27B", kind: "dense", why: "Best local analyst in the benchmarks here.", downloaded: true, best: { quant: "UD-IQ3_XXS", size_bytes: 10_934_860_704, verdict: "fits", decode_tps: 56.6, headroom_mib: 1400, warnings: [] } },
      { repo: "unsloth/Qwen3.6-35B-A3B-GGUF", family: "Qwen3.6 35B-A3B", kind: "MoE", why: null, downloaded: false, best: { quant: "UD-Q2_K_XL", size_bytes: 12_290_628_576, verdict: "fits", decode_tps: null, headroom_mib: 2600, warnings: [], speed_note: "LLMDyno projected 344 tokens a second, more than this card can do (at most about 200); the full benchmark measures it" } },
      { repo: "unsloth/gemma-4-26B-A4B-it-GGUF", family: "Gemma 4 26B-A4B", kind: "MoE", why: null, downloaded: false, best: { quant: "UD-Q3_K_M", size_bytes: 12_728_497_888, verdict: "tight", decode_tps: null, headroom_mib: 600, warnings: [], speed_note: "LLMDyno projected 244 tokens a second, more than this card can do (at most about 200); the full benchmark measures it" } },
      { repo: "unsloth/gemma-4-12b-it-GGUF", family: "Gemma 4 12B", kind: "dense", why: null, downloaded: false, best: { quant: "Q8_0", size_bytes: 12_669_647_680, verdict: "fits", decode_tps: null, headroom_mib: 2100, warnings: [], speed_note: "LLMDyno projected 3626 tokens a second, more than this card can do (at most about 83); the full benchmark measures it" } },
      { repo: "unsloth/Qwen3.5-9B-GGUF", family: "Qwen3.5 9B", kind: "dense", why: null, downloaded: false, best: { quant: "UD-Q8_K_XL", size_bytes: 12_974_040_288, verdict: "fits", decode_tps: 54.5, headroom_mib: 1800, warnings: [] } },
      { repo: "ggml-org/gpt-oss-20b-GGUF", family: "gpt-oss 20B", kind: "MoE", why: null, downloaded: false, best: { quant: "MXFP4", size_bytes: 12_109_566_624, verdict: "fits", decode_tps: null, headroom_mib: 2400, warnings: [], speed_note: "LLMDyno projected 231 tokens a second, more than this card can do (at most about 200); the full benchmark measures it" } },
    ] };
  },
  async benchStart(body) {
    const runs = body.profiles.flatMap((p) => body.harnesses.flatMap((h) => (body.benchmarks ?? ["da_branch_analytics", "t4_data_ml"]).map((b, i) => ({ id: id("run"), status: "queued", stage: null, profile_id: p, harness_id: h, benchmark_id: b, tests_passed: null, tests_total: null, wall_s: null, decode_tps: null, i }))));
    benchJob = { state: "running", started: now(), plan_id: "plan_mock", error: null, request: { profiles: body.profiles, harnesses: body.harnesses, benchmarks: body.benchmarks ?? ["da_branch_analytics", "t4_data_ml"], iterations: 1, name: "Tharavu Labs" }, plan: { status: "running", counts: { queued: runs.length }, runs } };
    return benchJob;
  },
  async benchCancel() { if (benchJob) benchJob = { ...benchJob, state: "cancelled" }; },
  async useModel(pid) { profiles = profiles.map((p) => ({ ...p, active: p.id === pid })); },
  async checkModel(body) {
    await wait(500);
    const ctx = Number(body.params?.ctx ?? 65536);
    if (ctx > 131072) return { ...FIT, verdict: "spill", headroom_mib: -1115, memory: { ...FIT.memory, gpu_total: 17418 },
      warnings: [{ level: "danger", code: "spill", text: "Needs 17.0 GB on the GPU but the card has 15.9 GB. The rest spills into system memory and decoding can be 5 to 20 times slower.", fix: { label: "Use a 128k context", params: { ctx: 131072 } } }] };
    return { ...FIT, memory: { ...FIT.memory, gpu_total: Math.round(10500 + ctx / 28) }, headroom_mib: Math.round(16303 - 10500 - ctx / 28 - 1200) };
  },
  async modelDefaults(kind) { return kind === "cloud" ? { ctx: 200000, max_output_tokens: 16384, reasoning_effort: "medium" } : { ctx: 65536, gpu_layers: "all", cache_k: "q8_0", cache_v: "q8_0", thinking: "auto", max_output_tokens: 16384 }; },
  async hubSearch(text) { await wait(500); return [{ repo: "unsloth/Qwen3.8-27B-GGUF", downloads: 8547607, likes: 7254, updated: "2026-11-12", gated: false }, { repo: `bartowski/${text || "gemma-4-12b-it"}-GGUF`, downloads: 912340, likes: 310, updated: "2026-10-02", gated: false }]; },
  async hubRecommended() { return [{ repo: "unsloth/Qwen3.8-27B-GGUF", family: "Qwen3.8 27B", kind: "dense", why: "A strong all-round analyst that fits a 16 GB card at 64k context.", downloaded: true },
    { repo: "unsloth/Qwen3.6-35B-A3B-GGUF", family: "Qwen3.6 35B-A3B", kind: "MoE", why: "Very fast: 3B active parameters.", downloaded: false }]; },
  async hubRepo(repo) { await wait(500); return { repo, variants: [["UD-IQ3_XXS", 10.9, "likely"], ["UD-Q2_K_XL", 9.9, "likely"], ["Q4_K_M", 16.4, "tight"], ["Q6_K", 22.1, "no"]].map(([q, gb, hint]) => (
    { id: `${repo.split("/")[1]?.replace("-GGUF", "")}-${q}.gguf`, quant: String(q), size_bytes: Number(gb) * 1024 ** 3, mmproj: false, fits_hint: String(hint) })) }; },
  async hubEstimate(_repo, quant) { await wait(600); return /Q6/.test(quant) ? { ...FIT, verdict: "no", headroom_mib: -7200, warnings: [{ level: "danger", code: "too_big", text: "This file alone is larger than the card's memory." }] } : FIT; },
  async hubDownload(repo, quant) {
    const key = `${repo}:${quant}`.toLowerCase();
    downloads = [...downloads.filter((d) => d.key !== key), { key, repo, quant, started: now(), state: "running" }];
    const f: ModelFile = { id: id("mdl"), name: `${repo.split("/")[1]?.replace("-GGUF", "")}-${quant}`, repo, quant, status: "downloading", size_bytes: 10.9 * 1024 ** 3, progress: 0, error: null };
    files = [...files, f];
    const tick = setInterval(() => {
      files = files.map((x) => (x.id === f.id ? { ...x, progress: Math.min(1, (x.progress ?? 0) + 0.12), status: (x.progress ?? 0) + 0.12 >= 1 ? "ready" : "downloading" } : x));
      if (files.find((x) => x.id === f.id)?.status === "ready") { clearInterval(tick); downloads = downloads.map((d) => (d.key === key ? { ...d, state: "done" } : d)); }
    }, 900);
  },
  async modelFiles() { return { models: files, downloads }; },
  async deleteModelFile(mid) { files = files.filter((f) => f.id !== mid); },
};

export const mockLimits = limits;
