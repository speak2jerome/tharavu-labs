// The backend contract (docs/api.md) as types, and the HTTP / WebSocket client. `mock.ts` implements the same
// interface in memory; `api` picks one at start-up.
import type { ArtifactKind, StreamEvent } from "./events";
import { mockBackend } from "./mock";

export type ServiceState = "up" | "down" | "idle" | "starting" | "error";
export type Status = {
  ready: boolean;
  runtime: "stopped" | "starting" | "running" | "stopping" | "error";
  runtime_detail: string;
  model: { name: string | null; profile: string | null; ctx: number | null; loaded: boolean; decode_tps: number | null;
           profile_id?: string | null; kind?: "local" | "cloud"; provider?: string | null };
  harness: { id: string | null; name: string | null; version: string | null };
  services: { id: string; label: string; state: ServiceState; detail: string; mode?: string; note?: string }[];
  gpu: { name: string; vram_used_mib: number; vram_total_mib: number; util_pct: number } | null;
  workspace: string;
  busy_session: string | null;
  queue?: QueuedMessage[];        // messages waiting for the running turn to end, oldest first
  turn?: TurnWatch | null;        // the running turn's clock, its commands, and whether it is being wound down
  vision?: boolean;
  version?: string;
};
export type QueuedMessage = { id: string; session: string; text: string; at: number };
export type Process = { pgid: number; command: string; seconds: number; cpu: number; mem_mb: number; processes: number };
export type TurnWatch = {
  elapsed_s: number; tool_calls: number; processes: Process[]; wrapping_up: boolean; reason: string | null;
  limits: { turn_max_s: number; tool_max_s: number; max_tool_calls: number; max_cost_usd?: number; max_tokens?: number };
  cost_usd?: number; output_tokens?: number;
};
export type MemoryMode = "none" | "facts" | "recent";
export type Session = {
  id: string; title: string; created_at: number; updated_at: number; status: "idle" | "running" | "error";
  turns: number; last_text: string;
  memory?: MemoryMode | null;     // what the chat starts with (null: the default in Settings)
  save_memory?: boolean;          // whether this chat is itself remembered
  continue_from?: string | null;
  origin?: string | null;         // "schedule:<id>" for a scheduled run
  workspace?: string;             // the workspace its files live in ("main" unless chosen otherwise)
  kb?: string[] | null;           // knowledge-base collections it may search: ids, [] for none, null for those on by default
  semantic?: SemanticScope | null;        // which definitions it sees; null: all
  model?: string | null;          // the model it runs on (a profile's id); null: the default model
  harness?: string | null;        // the agent harness it runs on (an id); null: the default harness
  cost_usd?: number;            // what it has cost on cloud models so far
};
export type SemanticScope = { spaces: SemSpace[]; domains: string[] | null };
export type SessionPatch = {
  title?: string; memory?: MemoryMode; save_memory?: boolean; continue_from?: string;
  workspace?: string; kb?: string[] | null; semantic?: SemanticScope | null; model?: string | null; harness?: string | null;
};
/** What a chat carries over, chosen when it starts. */
export type NewChat = SessionPatch & { new_workspace?: string; workspace_description?: string; copy_data_from?: string };

// ---------------------------------------------------------------------------------------------- workspaces
export type Workspace = {
  id: string; name: string; description: string; created_at: number | null; main: boolean; exists: boolean; path: string;
  chats: number; last_used: number | null; mounted: boolean; usage?: { files: number; bytes: number; more: boolean };
  layout?: "standard" | "folder";   // made by Tharavu, or a folder of yours opened as a workspace
  pinned?: boolean; read_only?: boolean; default?: boolean;
};
/** The folders in a folder, for picking a workspace (names only). */
export type FolderListing = { path: string | null; parent: string | null; dirs: { name: string; path: string }[]; refused: string | null; workspace: string | null };

// ---------------------------------------------------------------------------------------------- attachments
export type Attachment = {
  path: string; name: string; bytes: number; kind: "table" | "document" | "image" | "file";
  /** How the analyst gets it: a table to query, text given with the message, text indexed for searching, a picture to look at, or just a file. */
  mode: "table" | "inline" | "indexed" | "image" | "file";
  detail: string; pages: number | null; parts: number | null; chars: number | null; tables: string[]; at?: number;
};
export type AttachResult = { ok: boolean; attached: Attachment[]; errors: { name: string; error: string }[]; workspace: string };

// ---------------------------------------------------------------------------------------------- the knowledge base
export type KbChunking = { strategy: string; size: number | null; overlap: number | null };
export type KbRetrieval = { mode: "hybrid" | "meaning" | "words"; k: number | null; neighbors: number; min_similarity: number };
export type KbSettings = { chunking: KbChunking; retrieval: KbRetrieval };
export type KbOptions = { strategies: Record<string, string>; modes: string[]; defaults: KbSettings; size_for_embedder: number; embedder: string };
export type KbPreview = { total: number; strategy: KbChunking; kind: string | null; sizes: { min: number; median: number; max: number };
  parts: { n: number; page: number | null; heading: string; text: string; chars: number }[] };
export type KbCollection = {
  id: string; name: string; description: string; kind: "kb"; default_on: boolean; embedder: string; store: string;
  created_at: number; updated_at: number; documents: number; parts: number; chars: number; settings?: KbSettings;
};
export type KbDocument = {
  id: string; collection: string; name: string; title: string; kind: string; bytes: number; chars: number; pages: number | null;
  parts: number; status: "ready" | "error" | "indexing"; error: string | null; added_at: number; added_by: string; chunking?: KbChunking | null;
};
export type KbHit = {
  doc: string; name: string; collection: string; collection_name: string; n: number; page: number | null; heading: string | null;
  text: string; score: number; similarity: number | null; by: "meaning" | "words" | "both"; span?: [number, number];
};
export type KbState = { collections: KbCollection[]; engine: { store: string; embedder: { name: string; dim: number }; minilm_problem: string | null } };

// ---------------------------------------------------------------------------------------------- the semantic layer
export type SemSpace = "user" | "model";
export type SemKind = "metric" | "dimension" | "dataset" | "calc" | "rule";
export type SemBody = Record<string, unknown>;
export type SemDefinition = {
  space: SemSpace; name: string; kind: SemKind; domain: string; version: number; status: "active" | "deprecated";
  label: string; description: string; body: SemBody; updated_at: number; updated_by: string; shadowed?: boolean;
};
export type SemVersion = { version: number; kind: SemKind; domain: string; status: string; body: SemBody; at: number; by: string; note: string; changes: string[] };
export type SemState = {
  definitions: SemDefinition[]; domains: { domain: string; user: number; model: number }[]; kinds: SemKind[]; spaces: SemSpace[];
  fields: Record<SemKind, string[]>; formats: string[];
};
export type SemDetail = { definition: SemDefinition; history: SemVersion[]; sql: string | null; problems: string[] };
export type SemQuery = { metrics: string[]; by?: string[]; where?: string; grain?: string; limit?: number };
export type SemResult = TableData & { sql: string | null; dax: string | null; notes: string[]; by: string };

// ---------------------------------------------------------------------------------------------- extensions
export type Plugin = {
  id: string; name: string; version: string; description: string; author: string; source: "folder" | "package"; path: string;
  /** `changed`: its code is not what was enabled, so it is held back until enabled again. */
  enabled: boolean; loaded: boolean; changed: boolean; error: string | null;
  provides: { connectors: string[]; commands: string[]; skills: string[]; guides: string[]; themes: string[]; hooks: string[] };
};

// ---------------------------------------------------------------------------------------------- Ollama and benchmarks
export type OllamaModel = { name: string; size: number | null; params: string | null; quant: string | null; family: string | null; tharavu_copy: boolean; profiles: { id: string; name: string }[] };
export type OllamaPull = { name: string; state: "pulling" | "done" | "failed" | "cancelled"; status: string; total: number | null; done: number; progress: number | null; error: string | null; started: number };
export type OllamaState = { running: boolean; version: string | null; url: string; models: OllamaModel[]; loaded: { name: string; size_vram: number | null }[]; pulls: OllamaPull[] };
export type OllamaHit = { name: string; description: string; capabilities: string[]; sizes: string[]; pulls: number | null; updated: string | null; tools: boolean };
export type OllamaFit = { verdict: "fits" | "partly" | "cpu" | "unknown"; need_gb: number; vram_gb: number; model_gb: number; kv_gb: number; tools: boolean; native_ctx: number | null; why: string | null };
export type BenchRun = { id: string; status: string; stage: string | null; profile_id: string; harness_id: string; benchmark_id: string; tests_passed: number | null; tests_total: number | null; wall_s: number | null; decode_tps: number | null };
export type BenchRow = { rank: number; profile: string; harness: string; final: number; correctness: number; quality: number; efficiency: number; decode_tps: number | null; wall_s_total: number | null; peak_vram_mib: number | null };
export type BenchJob = {
  state: "running" | "done" | "failed" | "cancelled" | "unknown"; started: number; ended?: number | null; plan_id: string | null; error: string | null;
  request: { profiles: string[]; harnesses: string[]; benchmarks: string[]; iterations: number; name: string };
  plan?: { status: string; counts: Record<string, number>; runs: BenchRun[]; leaderboard?: BenchRow[] };
};
export type QuickFitCandidate = { repo: string; family: string | null; kind: string | null; why: string | null; downloaded: boolean | null; error?: string;
  best: { quant: string; size_bytes: number | null; verdict: string | null; decode_tps: number | null; headroom_mib: number | null; warnings: string[];
    /** false when the installed llama.cpp cannot load the model's architecture (LLMDyno 0.7's check) */
    llama_cpp_ok?: boolean } | null };
export type OnboardingState = { done: boolean; existing: boolean; user_name: string; onboarding: { done_at?: number | null; skipped?: string[]; choice?: Record<string, unknown> } };
export type CheckItem = { id: string; label: string; ok: boolean; detail: string; fix: string | null; optional?: boolean };
export type Checks = { machine: Record<string, unknown>; items: CheckItem[]; ready: boolean };
export type Recommendation = { fit: QuickFit; harness: string; reasons: string[];
  model: { kind: "profile"; profile: string; name: string; repo: string; quant: string | null } | { kind: "download"; repo: string; quant: string; name: string; size_bytes: number | null; decode_tps: number | null } | null };
export type QuickFit = { specs: Record<string, unknown>; candidates: QuickFitCandidate[]; note: string | null; ctx: number };

// ---------------------------------------------------------------------------------------------- models
export type ModelProfile = {
  id: string; name: string; kind: "local" | "cloud"; params: Record<string, unknown>; ctx: number | null; max_output_tokens: number | null;
  pricing: { input?: number; output?: number; cached?: number }; notes: string; active: boolean; on_this_computer: boolean;
  model: string | null;
  // cloud
  provider?: string | null; provider_name?: string | null; vendor?: string | null;
  // local
  quant?: string | null; size_bytes?: number | null; model_id?: string | null; model_status?: string | null; repo?: string | null;
  smoke?: { ok?: boolean; decode_tps?: number; vram_used_mib?: number; spill_detected?: boolean };
};
export type ModelProvider = {
  id: string; name: string; vendor: string; base_url: string | null; api_style: string | null; budget_usd: number; spent_usd: number;
  has_key: boolean; models: string[]; last_test: { ok?: boolean; error?: string | null; at?: number } | null; on_this_computer: boolean; preset: string | null;
  headers?: Record<string, string>;      // sent with every request besides the key: a workspace id, an API version (not secrets)
};
export type ModelVendor = { id: string; name: string; base_url: string | null; api_style: string | null; keys_url: string | null; notes: string | null; key_optional: boolean | null };
export type ModelPreset = {
  id: string; name: string; base_url: string; api_style: string; keys_url: string; notes: string; key_optional?: boolean; local?: boolean;
  fields: { key: string; label: string; help?: string }[];
};
export type ModelFile = { id: string; name: string; repo: string | null; quant: string | null; status: string; size_bytes: number | null; progress: number | null; error: string | null };
export type ModelChoice = {
  id: string; name: string; kind: "local" | "cloud"; local: boolean; ctx: number | null; model: string | null; provider: string | null;
  default: boolean; price: { input?: number; output?: number; cached?: number };
};
/** An agent harness a chat can run on. */
export type HarnessChoice = { id: string; name: string; version: string | null; default: boolean; hint: string };
export type ModelsState = {
  ok: boolean; error?: string; llmdyno?: string; profiles: ModelProfile[]; providers: ModelProvider[]; vendors: ModelVendor[]; presets: ModelPreset[];
  models: ModelFile[]; harnesses: { id: string; name: string; version: string }[]; active?: string | null; harness?: string | null; in_use?: string | null;
  downloads: { key: string; repo: string; quant: string; started: number; state: "running" | "done" | "failed" }[]; efforts?: string[];
  limits: { turn_max_cost_usd?: number; daily_max_cost_usd?: number; turn_max_tokens?: number };
  spend: { today_usd: number; daily_limit_usd: number; providers: { id: string; name: string; spent_usd: number; budget_usd: number }[] };
};
export type Machine = { cpu: string | null; threads: number | null; ram_gb: number | null; gpus: { name: string; vram_gb: number | null }[] };
export type FitWarning = { level: "danger" | "warn" | "info"; code: string; text: string; fix?: { label: string; params: Record<string, unknown> } };
export type FitCheck = {
  verdict: "fits" | "tight" | "spill" | "no" | string; memory: { gpu_total: number; cpu_total: number; gpu_layers: number; n_layer: number };
  gpu: { name: string; total_mib: number; free_mib: number } | null; headroom_mib: number | null; decode_tps_estimate: number | null;
  warnings: FitWarning[]; contexts?: { ctx: number; gpu_total: number }[];
};
export type HubRepo = { repo: string; downloads: number; likes: number; updated: string; gated: boolean };
export type HubVariant = { id: string; quant: string; size_bytes: number; mmproj: boolean; fits_hint: string };
export type ProviderBody = { vendor?: string; preset?: string; values?: Record<string, string>; name?: string; api_key?: string; base_url?: string; api_style?: string; budget_usd?: number; headers?: Record<string, string> };
export type ModelBody = {
  kind?: "local" | "cloud"; name?: string; notes?: string; params?: Record<string, unknown>; provider?: string; model?: string;
  pricing?: { input?: number; output?: number; cached?: number } | null; model_id?: string; repo?: string; quant?: string; path?: string; exact?: boolean;
};
export type ApprovalRequest = {
  id: string; kind: string; action: string; detail: string; state: "pending" | "allowed" | "denied" | "expired";
  session: string | null; turn: number | null; created_at: number;
};
export type Grant = { kind: string; key: string; at: number; note: string };
export type KnownColumn = { name: string; type: string };
export type KnownObject = {
  conn: string; schema: string | null; name: string; kind: string; rows: number | null; approx: boolean;
  columns: KnownColumn[] | null; fetched_at: number; ref: string; profiled_at: number | null;
};
export type KnowledgeNote = { id: number; ref: string; column: string | null; text: string; by: string; at: number };
export type Knowledge = { sources: { conn: string; listed_at: number | null }[]; objects: KnownObject[]; notes: KnowledgeNote[]; map: string };
export type ProfileColumn = {
  name: string; type: string; nulls_pct: number; distinct: number; min?: unknown; max?: unknown; mean?: number;
  top?: [string, number][]; flags?: string[]; unique?: boolean; length?: [number | null, number | null];
};
export type TableProfile = {
  profile: { rows_profiled: number; columns: ProfileColumn[]; keys: string[]; sample: unknown[][]; more_columns: number };
  rows: number | null; sampled: boolean; profiled_at: number; fresh: boolean; stale_reason: string | null;
};
export type Fact = { id: number; text: string; kind: string; by: string; session: string | null; created_at: number; pinned: boolean };
export type ChatSummary = { session: string; title: string; summary: string; asked: string; files: string[]; turns: number; updated_at: number; by_model: boolean };
export type MemoryState = { facts: Fact[]; chats: ChatSummary[]; default: MemoryMode };
export type ScheduleRun = {
  at: number; reason: string; status: "done" | "error" | "missed" | "stopped"; session: string | null; folder?: string;
  files: string[]; summary: string; error: string | null; delivered: unknown; seconds?: number;
};
export type Schedule = {
  id: string; name: string; prompt: string; at: string; days: string[]; channel: string | null; to: string[] | null;
  attach: string | null; memory: MemoryMode; state: "active" | "pending"; enabled: boolean; created_by: string; created_at: number;
  next_run: number | null; last_run: ScheduleRun | null; when: string; runs: ScheduleRun[];
};
export type ScheduleBody = { name: string; prompt: string; at: string; days: string | string[]; channel?: string | null; to?: string[] | null; memory?: MemoryMode; attach?: string | null; enabled?: boolean };
export type Channel = { name: string; recipients: string[] };
export type Decision = {
  name: string; mode: "record" | "shadow" | "live"; question: string; answers: string[]; teacher: string; recorded: number;
  counts: Record<string, number>; model: { candidate?: string; threshold?: number; coverage?: number; trained_at?: number; examples?: number } | null;
  shadow_agreement: number | null; blockers: string[]; ready: boolean; gates: Record<string, number>; demoted?: unknown;
};
export type Settings = Record<string, string | number | boolean | string[] | null>;
/** Where the Studio can be opened from another device (through Tailscale), if the user switched that on. */
export type RemoteStatus = { enabled: boolean; tailscale: "running" | "not connected" | "not installed"; urls: string[];
  account: string | null; ip: string | null; port: number; serve: string;
  lan?: { enabled: boolean; port: number; addresses: string[]; urls: string[] } };
export type FieldSpec = {
  key: string; label: string; kind: "text" | "number" | "password" | "select" | "bool" | "path" | "textarea";
  required?: boolean; default?: string | number | boolean; secret?: boolean; options?: string[]; help?: string;
};
export type ConnectionType = { type: string; label: string; category: string; icon: string; query_language: string; fields: FieldSpec[] };
export type TestResult = { ok: boolean; latency_ms: number; detail: string | null; error: string | null; at?: number };
export type Connection = {
  name: string; type: string; label: string; category: string; mode: "read" | "write";
  params: Record<string, string | number | boolean>; secrets_set: string[];
  created_at: number; updated_at: number; last_test: TestResult | null;
};
export type ConnectionBody = { name: string; type: string; mode: "read" | "write"; params: Record<string, unknown>; secrets: Record<string, string> };
export type SchemaObject = { schema: string | null; name: string; kind: string; rows: number | null };
export type CatalogEntry = {
  name: string; source: string | null; kind: string; query: string | null; rows: number;
  columns: { name: string; type: string }[]; bytes: number | null; created_at: number; expires_at: number | null; stale: boolean;
};
export type TableData = { columns: string[]; rows: unknown[][]; total_rows: number };
export type FileEntry = { name: string; path: string; dir: boolean; bytes: number; modified: number; kind: ArtifactKind | "dir" };
export type Preview =
  | ({ kind: "table"; sheets?: string[] } & TableData)
  | { kind: "text"; text: string; language: string; truncated: boolean }
  | { kind: "binary"; bytes: number; error?: string };
export type StreamState = "connecting" | "open" | "closed";

export interface Backend {
  mock: boolean;
  status(): Promise<Status>;
  startRuntime(): Promise<void>;
  stopRuntime(): Promise<void>;
  sessions(): Promise<Session[]>;
  createSession(init?: NewChat): Promise<Session>;
  updateSession(id: string, patch: SessionPatch): Promise<Session>;
  deleteSession(id: string): Promise<void>;
  approvals(): Promise<ApprovalRequest[]>;
  decideApproval(id: string, decision: "allow" | "deny"): Promise<void>;
  grants(): Promise<Grant[]>;
  revokeGrant(kind: string, key: string): Promise<void>;
  stopProcess(pgid: number): Promise<void>;
  knowledge(): Promise<Knowledge>;
  refreshKnowledge(conn?: string): Promise<void>;
  profile(ref: string, refresh?: boolean): Promise<TableProfile>;
  addNote(ref: string, text: string, column?: string): Promise<void>;
  deleteNote(id: number): Promise<void>;
  memory(): Promise<MemoryState>;
  addFact(text: string, pinned?: boolean): Promise<void>;
  updateFact(id: number, patch: { text?: string; pinned?: boolean }): Promise<void>;
  deleteFact(id: number): Promise<void>;
  forgetChat(sid: string): Promise<void>;
  forgetEverything(): Promise<void>;
  schedules(): Promise<{ schedules: Schedule[]; channels: Channel[] }>;
  saveSchedule(body: Partial<ScheduleBody>, id?: string): Promise<Schedule>;
  deleteSchedule(id: string): Promise<void>;
  runSchedule(id: string): Promise<void>;
  decisions(): Promise<Decision[]>;
  decisionReport(name: string): Promise<string>;
  decisionAction(name: string, action: "train" | "live" | "shadow" | "record"): Promise<void>;
  settings(): Promise<Settings>;
  remote(): Promise<RemoteStatus>;
  saveSettings(patch: Settings): Promise<Settings>;
  /** Starts the turn, or queues the message when another turn is running (then `queued` is its id).
   *  `attachments`: workspace paths of files attached to the chat (see `attach`) that go with this message. */
  sendMessage(id: string, text: string, attachments?: string[]): Promise<{ turn?: number; queued?: string; position?: number }>;
  cancelQueued(id: string): Promise<void>;
  stopTurn(id: string): Promise<void>;
  stream(id: string, after: number, onEvent: (e: StreamEvent) => void, onState: (s: StreamState) => void): () => void;
  connectionTypes(): Promise<ConnectionType[]>;
  connections(): Promise<Connection[]>;
  saveConnection(body: ConnectionBody, create: boolean): Promise<Connection>;
  deleteConnection(name: string): Promise<void>;
  testConnection(name: string): Promise<TestResult>;
  connectionSchema(name: string): Promise<{ ok: boolean; objects?: SchemaObject[]; error?: string }>;
  catalog(): Promise<CatalogEntry[]>;
  catalogPreview(name: string, limit?: number): Promise<TableData>;
  dropCatalog(name: string): Promise<void>;
  files(path: string): Promise<{ path: string; entries: FileEntry[] }>;
  preview(path: string, sheet?: string): Promise<Preview>;
  upload(files: File[], dir: string): Promise<string[]>;
  deleteFile(path: string): Promise<void>;
  rawUrl(path: string, download?: boolean): string;
  // --- workspaces: which one the file, data and upload calls above are about
  /** The workspace the panels look at (a chat's own calls need none: a chat knows its workspace). */
  setWorkspace(id: string | null): void;
  workspace(): string;
  workspaces(usage?: boolean): Promise<Workspace[]>;
  createWorkspace(body: { name?: string; description?: string; copy_data_from?: string; path?: string; parent?: string; read_only?: boolean }): Promise<Workspace>;
  updateWorkspace(id: string, body: { name?: string; description?: string; pinned?: boolean; read_only?: boolean; default?: boolean }): Promise<Workspace>;
  deleteWorkspace(id: string, chats: "keep" | "delete"): Promise<{ files_deleted: boolean }>;
  folders(path?: string | null): Promise<FolderListing>;
  // --- attachments
  attach(session: string | null, files: File[]): Promise<AttachResult>;
  attachments(): Promise<Attachment[]>;
  removeAttachment(path: string, session?: string | null): Promise<void>;
  // --- the knowledge base
  kb(): Promise<KbState>;
  saveKbCollection(body: { name?: string; description?: string; default_on?: boolean; settings?: Partial<{ chunking: Partial<KbChunking>; retrieval: Partial<KbRetrieval> }> }, id?: string): Promise<KbCollection>;
  deleteKbCollection(id: string): Promise<void>;
  kbDocuments(id: string): Promise<KbDocument[]>;
  kbAdd(id: string, files: File[], chunking?: Partial<KbChunking> | null): Promise<{ ok: boolean; added: KbDocument[]; errors: { name: string; error: string }[] }>;
  kbOptions(): Promise<KbOptions>;
  kbPreview(id: string, from: { file?: File; document?: string }, chunking?: Partial<KbChunking> | null): Promise<KbPreview>;
  kbAddNote(id: string, name: string, text: string): Promise<KbDocument>;
  kbRemove(doc: string): Promise<void>;
  kbText(doc: string, part?: number): Promise<{ text: string; parts: number[]; of: number }>;
  kbSearch(q: string, collections?: string[], k?: number): Promise<{ hits: KbHit[] }>;
  kbReindex(id: string): Promise<void>;
  // --- the semantic layer
  semantic(): Promise<SemState>;
  semanticGet(space: SemSpace, name: string): Promise<SemDetail>;
  semanticSave(space: SemSpace, name: string, body: { kind: SemKind; body: SemBody; domain?: string; note?: string; status?: string }): Promise<{ definition: SemDefinition; problems: string[] }>;
  semanticDelete(space: SemSpace, name: string): Promise<void>;
  semanticRevert(space: SemSpace, name: string, version: number): Promise<void>;
  semanticPromote(name: string): Promise<void>;
  semanticQuery(q: SemQuery): Promise<SemResult>;
  semanticImportPbi(path: string | null, space: SemSpace): Promise<Record<string, unknown>>;
  semanticExport(): Promise<unknown>;
  semanticImport(data: unknown, space: SemSpace): Promise<Record<string, unknown>>;
  // --- extensions
  plugins(): Promise<{ plugins: Plugin[]; folder: string }>;
  pluginAction(id: string, action: "enable" | "disable"): Promise<{ ok: boolean; plugin?: Plugin }>;
  reloadPlugins(): Promise<void>;
  // --- models
  models(fresh?: boolean): Promise<ModelsState>;
  modelChoices(): Promise<ModelChoice[]>;
  harnessChoices(): Promise<HarnessChoice[]>;
  machine(): Promise<Machine>;
  saveProvider(body: ProviderBody, id?: string): Promise<ModelProvider>;
  deleteProvider(id: string): Promise<void>;
  testProvider(id: string): Promise<{ ok: boolean; error: string | null; latency_ms: number | null; models: string[] }>;
  resetProviderSpend(id: string): Promise<void>;
  modelPrice(vendor: string, model: string): Promise<{ input?: number; output?: number; cached?: number; context?: number; name?: string } | null>;
  localServers(): Promise<{ name?: string; url?: string; base_url?: string; models?: string[] }[]>;
  saveModel(body: ModelBody, id?: string): Promise<ModelProfile>;
  deleteModel(id: string, files?: boolean): Promise<{ removed?: string[] } | void>;
  ollama(): Promise<OllamaState>;
  ollamaSearch(q: string): Promise<{ models: OllamaHit[]; note: string | null }>;
  ollamaTags(model: string): Promise<{ tags: { tag: string; size: string | null; context: string | null }[]; note: string | null }>;
  ollamaFit(name: string, ctx: number): Promise<OllamaFit>;
  ollamaPull(name: string): Promise<OllamaPull>;
  ollamaCancelPull(name: string): Promise<void>;
  ollamaAdd(name: string, ctx: number): Promise<ModelProfile>;
  ollamaDelete(name: string): Promise<void>;
  onboarding(): Promise<OnboardingState>;
  saveOnboarding(patch: { user_name?: string; done?: boolean; skipped?: string[]; choice?: Record<string, unknown> }): Promise<OnboardingState>;
  onboardingChecks(): Promise<Checks>;
  onboardingRecommend(): Promise<Recommendation>;
  bench(): Promise<{ job: BenchJob | null; benchmarks: string[] }>;
  benchQuickFit(body?: { ctx?: number; limit?: number }): Promise<QuickFit>;
  benchStart(body: { profiles: string[]; harnesses: string[]; benchmarks?: string[]; iterations?: number }): Promise<BenchJob>;
  benchCancel(): Promise<void>;
  useModel(id: string): Promise<void>;
  checkModel(body: ModelBody): Promise<FitCheck>;
  modelDefaults(kind: "local" | "cloud", modelId?: string): Promise<Record<string, unknown>>;
  hubSearch(q: string): Promise<HubRepo[]>;
  hubRecommended(): Promise<{ repo: string; family: string; kind: string; why: string; downloaded: boolean }[]>;
  hubRepo(repo: string): Promise<{ repo: string; variants: HubVariant[] }>;
  hubEstimate(repo: string, quant: string, params?: Record<string, unknown>): Promise<FitCheck>;
  hubDownload(repo: string, quant: string): Promise<void>;
  modelFiles(): Promise<{ models: ModelFile[]; downloads: ModelsState["downloads"] }>;
  deleteModelFile(id: string): Promise<void>;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

/** The workspace the panels look at. A header on every call; "main" needs none. */
let workspace = "main";

async function http<T>(method: string, url: string, body?: unknown): Promise<T> {
  let r: Response;
  const headers: Record<string, string> = {};
  if (body !== undefined && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (workspace !== "main") headers["X-Workspace"] = workspace;
  try {
    r = await fetch(url, {
      method,
      headers,
      body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "The Tharavu Labs server is not reachable. Is it running?");
  }
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = ((await r.json()) as { detail?: string }).detail ?? detail; } catch { /* not JSON */ }
    throw new ApiError(r.status, detail);
  }
  return (await r.json()) as T;
}

const q = (params: Record<string, string | number | boolean | undefined | null>) =>
  Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");
const form = (files: File[], fields: Record<string, string | null | undefined> = {}) => {
  const fd = new FormData();
  files.forEach((f) => fd.append("file", f));
  for (const [k, v] of Object.entries(fields)) if (v) fd.append(k, v);
  return fd;
};

const httpBackend: Backend = {
  mock: false,
  status: () => http("GET", "/api/status"),
  startRuntime: async () => { await http("POST", "/api/runtime/start"); },
  stopRuntime: async () => { await http("POST", "/api/runtime/stop"); },
  sessions: () => http("GET", "/api/sessions"),
  createSession: (init) => http("POST", "/api/sessions", init ?? {}),
  updateSession: (id, patch) => http("PATCH", `/api/sessions/${id}`, patch),
  deleteSession: async (id) => { await http("DELETE", `/api/sessions/${id}`); },
  approvals: () => http("GET", "/api/approvals"),
  decideApproval: async (id, decision) => { await http("POST", `/api/approvals/${id}`, { decision }); },
  grants: () => http("GET", "/api/grants"),
  revokeGrant: async (kind, key) => { await http("DELETE", `/api/grants?${q({ kind, key })}`); },
  stopProcess: async (pgid) => { await http("POST", `/api/processes/${pgid}/stop`); },
  knowledge: () => http("GET", "/api/knowledge"),
  refreshKnowledge: async (conn) => { await http("POST", "/api/knowledge/refresh", conn ? { conn } : {}); },
  profile: (ref, refresh) => http("GET", `/api/knowledge/profile?${q({ ref, refresh: refresh ? "true" : undefined })}`),
  addNote: async (ref, text, column) => { await http("POST", "/api/knowledge/notes", { ref, text, column: column ?? null }); },
  deleteNote: async (id) => { await http("DELETE", `/api/knowledge/notes/${id}`); },
  memory: () => http("GET", "/api/memory"),
  addFact: async (text, pinned) => { await http("POST", "/api/memory/facts", { text, pinned: !!pinned }); },
  updateFact: async (id, patch) => { await http("PUT", `/api/memory/facts/${id}`, patch); },
  deleteFact: async (id) => { await http("DELETE", `/api/memory/facts/${id}`); },
  forgetChat: async (sid) => { await http("DELETE", `/api/memory/chats/${sid}`); },
  forgetEverything: async () => { await http("DELETE", "/api/memory"); },
  schedules: () => http("GET", "/api/schedules"),
  saveSchedule: (body, id) => (id ? http("PUT", `/api/schedules/${id}`, body) : http("POST", "/api/schedules", body)),
  deleteSchedule: async (id) => { await http("DELETE", `/api/schedules/${id}`); },
  runSchedule: async (id) => { await http("POST", `/api/schedules/${id}/run`); },
  decisions: () => http("GET", "/api/decisions"),
  decisionReport: async (name) => (await http<{ markdown: string }>("GET", `/api/decisions/${name}/report`)).markdown,
  decisionAction: async (name, action) => { await http("POST", `/api/decisions/${name}/${action}`); },
  settings: () => http("GET", "/api/settings"),
  remote: () => http("GET", "/api/remote"),
  saveSettings: (patch) => http("PUT", "/api/settings", patch),
  sendMessage: (id, text, attachments) => http("POST", `/api/sessions/${id}/messages`, { text, attachments: attachments ?? [] }),
  cancelQueued: async (id) => { await http("DELETE", `/api/queue/${id}`); },
  stopTurn: async (id) => { await http("POST", `/api/sessions/${id}/stop`); },
  stream(id, after, onEvent, onState) {
    let closed = false, ws: WebSocket | null = null, last = after, retry = 0, timer: ReturnType<typeof setTimeout> | undefined;
    const open = () => {
      if (closed) return;
      onState("connecting");
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/api/sessions/${id}/stream?after=${last}`);
      ws.onopen = () => { retry = 0; onState("open"); };
      ws.onmessage = (m) => {
        const e = JSON.parse(m.data as string) as StreamEvent | { type: "ping" };
        if (e.type === "ping") return;
        if (e.seq > last) { last = e.seq; onEvent(e); }
      };
      ws.onclose = () => {
        if (closed) return;
        onState("closed");
        timer = setTimeout(open, Math.min(5000, 400 * 2 ** retry++));     // resumes after the last event seen
      };
    };
    open();
    return () => { closed = true; clearTimeout(timer); ws?.close(); };
  },
  connectionTypes: () => http("GET", "/api/connection-types"),
  connections: () => http("GET", "/api/connections"),
  saveConnection: (body, create) => create ? http("POST", "/api/connections", body) : http("PUT", `/api/connections/${body.name}`, body),
  deleteConnection: async (name) => { await http("DELETE", `/api/connections/${name}`); },
  testConnection: (name) => http("POST", `/api/connections/${name}/test`),
  connectionSchema: (name) => http("GET", `/api/connections/${name}/schema`),
  catalog: () => http("GET", "/api/catalog"),
  catalogPreview: (name, limit = 100) => http("GET", `/api/catalog/${name}/preview?limit=${limit}`),
  dropCatalog: async (name) => { await http("DELETE", `/api/catalog/${name}`); },
  files: (path) => http("GET", `/api/files?${q({ path })}`),
  preview: (path, sheet) => http("GET", `/api/files/preview?${q({ path, sheet })}`),
  upload: async (files, dir) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("file", f));
    fd.append("dir", dir);
    return (await http<{ saved: string[] }>("POST", "/api/files/upload", fd)).saved;
  },
  deleteFile: async (path) => { await http("DELETE", `/api/files?${q({ path })}`); },
  // a plain link (an image, a download) cannot carry a header: the workspace goes in the address
  rawUrl: (path, download) => `/api/files/raw?${q({ path, download: download ? 1 : undefined, ws: workspace !== "main" ? workspace : undefined })}`,
  setWorkspace: (id) => { workspace = id || "main"; },
  workspace: () => workspace,
  workspaces: (usage) => http("GET", `/api/workspaces?${q({ usage })}`),
  createWorkspace: (body) => http("POST", "/api/workspaces", body),
  updateWorkspace: (id, body) => http("PUT", `/api/workspaces/${id}`, body),
  deleteWorkspace: (id, chats) => http("DELETE", `/api/workspaces/${id}?${q({ chats })}`),
  folders: (path) => http("GET", `/api/fs/dirs?${q({ path: path ?? undefined })}`),
  attach: (session, files) => http("POST", "/api/uploads", form(files, { session })),
  attachments: () => http("GET", "/api/uploads"),
  removeAttachment: async (path, session) => { await http("DELETE", `/api/uploads?${q({ path, session })}`); },
  kb: () => http("GET", "/api/kb"),
  saveKbCollection: (body, id) => (id ? http("PUT", `/api/kb/${id}`, body) : http("POST", "/api/kb", body)),
  deleteKbCollection: async (id) => { await http("DELETE", `/api/kb/${id}`); },
  kbDocuments: (id) => http("GET", `/api/kb/${id}/documents`),
  kbAdd: (id, files, chunking) => http("POST", `/api/kb/${id}/documents`, form(files, { chunking: chunking ? JSON.stringify(chunking) : null })),
  kbOptions: () => http("GET", "/api/kb-options"),
  kbPreview: (id, from, chunking) => http("POST", `/api/kb/${id}/preview`, form(from.file ? [from.file] : [], { document: from.document ?? null, chunking: chunking ? JSON.stringify(chunking) : null })),
  kbAddNote: (id, name, text) => http("POST", `/api/kb/${id}/notes`, { name, text }),
  kbRemove: async (doc) => { await http("DELETE", `/api/kb/documents/${doc}`); },
  kbText: (doc, part) => http("GET", `/api/kb/documents/${doc}/text?${q({ part })}`),
  kbSearch: (text, collections, k) => http("GET", `/api/kb/search?${q({ q: text, collections: collections?.join(","), k })}`),
  kbReindex: async (id) => { await http("POST", `/api/kb/${id}/reindex`); },
  semantic: () => http("GET", "/api/semantic"),
  semanticGet: (space, name) => http("GET", `/api/semantic/${space}/${encodeURIComponent(name)}`),
  semanticSave: (space, name, body) => http("PUT", `/api/semantic/${space}/${encodeURIComponent(name)}`, body),
  semanticDelete: async (space, name) => { await http("DELETE", `/api/semantic/${space}/${encodeURIComponent(name)}`); },
  semanticRevert: async (space, name, version) => { await http("POST", `/api/semantic/${space}/${encodeURIComponent(name)}/revert`, { version }); },
  semanticPromote: async (name) => { await http("POST", `/api/semantic/model/${encodeURIComponent(name)}/promote`, {}); },
  semanticQuery: (body) => http("POST", "/api/semantic/query", body),
  semanticImportPbi: (path, space) => http("POST", "/api/semantic/import-pbi", { path, space }),
  semanticExport: () => http("GET", "/api/semantic/export"),
  semanticImport: (data, space) => http("POST", "/api/semantic/import", { data, space }),
  plugins: () => http("GET", "/api/plugins"),
  pluginAction: (id, action) => http("POST", `/api/plugins/${id}/${action}`),
  reloadPlugins: async () => { await http("POST", "/api/plugins/reload"); },
  models: (fresh) => http("GET", `/api/models?${q({ fresh })}`),
  modelChoices: () => http("GET", "/api/models/choices"),
  harnessChoices: () => http("GET", "/api/harnesses/choices"),
  machine:() => http("GET", "/api/models/machine"),
  saveProvider: (body, id) => (id ? http("PUT", `/api/models/providers/${id}`, body) : http("POST", "/api/models/providers", body)),
  deleteProvider: async (id) => { await http("DELETE", `/api/models/providers/${id}`); },
  testProvider: (id) => http("POST", `/api/models/providers/${id}/test`),
  resetProviderSpend: async (id) => { await http("POST", `/api/models/providers/${id}/reset-spend`); },
  modelPrice: async (vendor, model) => (await http<{ match: Record<string, number> | null }>("GET", `/api/models/price?${q({ vendor, model })}`)).match,
  localServers: () => http("GET", "/api/models/local-servers"),
  saveModel: (body, id) => (id ? http("PUT", `/api/models/profiles/${id}`, body) : http("POST", "/api/models/profiles", body)),
  deleteModel: (id, files) => http("DELETE", `/api/models/profiles/${id}?${q({ files: files || undefined })}`),
  ollama: () => http("GET", "/api/ollama"),
  ollamaSearch: (query) => http("GET", `/api/ollama/search?${q({ q: query })}`),
  ollamaTags: (model) => http("GET", `/api/ollama/tags?${q({ model })}`),
  ollamaFit: (name, ctx) => http("GET", `/api/ollama/fit?${q({ name, ctx })}`),
  ollamaPull: (name) => http("POST", "/api/ollama/pull", { name }),
  ollamaCancelPull: async (name) => { await http("DELETE", `/api/ollama/pull?${q({ name })}`); },
  ollamaAdd: (name, ctx) => http("POST", "/api/ollama/add", { name, ctx }),
  ollamaDelete: async (name) => { await http("DELETE", `/api/ollama/models?${q({ name })}`); },
  onboarding: () => http("GET", "/api/onboarding"),
  saveOnboarding: (patch) => http("PUT", "/api/onboarding", patch),
  onboardingChecks: () => http("GET", "/api/onboarding/checks"),
  onboardingRecommend: () => http("POST", "/api/onboarding/recommend", {}),
  bench: () => http("GET", "/api/bench"),
  benchQuickFit: (body) => http("POST", "/api/bench/quick-fit", body ?? {}),
  benchStart: (body) => http("POST", "/api/bench", body),
  benchCancel: async () => { await http("POST", "/api/bench/cancel"); },
  useModel: async (id) => { await http("POST", `/api/models/profiles/${id}/use`); },
  checkModel: (body) => http("POST", "/api/models/profiles/check", body),
  modelDefaults: (kind, modelId) => http("GET", `/api/models/defaults?${q({ kind, model_id: modelId })}`),
  hubSearch: (text) => http("GET", `/api/models/hub/search?${q({ q: text })}`),
  hubRecommended: () => http("GET", "/api/models/hub/recommended"),
  hubRepo: (repo) => http("GET", `/api/models/hub/repo?${q({ repo })}`),
  hubEstimate: (repo, quant, params) => http("POST", "/api/models/hub/estimate", { repo, quant, params: params ?? {} }),
  hubDownload: async (repo, quant) => { await http("POST", "/api/models/hub/download", { repo, quant }); },
  modelFiles: () => http("GET", "/api/models/files"),
  deleteModelFile: async (id) => { await http("DELETE", `/api/models/files/${id}`); },
};

export const isMock =
  typeof location !== "undefined" && (new URLSearchParams(location.search).has("mock") || import.meta.env?.VITE_MOCK === "1");
export const api: Backend = isMock ? mockBackend : httpBackend;
