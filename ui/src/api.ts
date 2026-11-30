// The backend contract (docs/api.md) as types, and the HTTP / WebSocket client. `mock.ts` implements the same
// interface in memory; `api` picks one at start-up.
import type { ArtifactKind, StreamEvent } from "./events";
import { mockBackend } from "./mock";

export type ServiceState = "up" | "down" | "idle" | "starting" | "error";
export type Status = {
  ready: boolean;
  runtime: "stopped" | "starting" | "running" | "stopping" | "error";
  runtime_detail: string;
  model: { name: string | null; profile: string | null; ctx: number | null; loaded: boolean; decode_tps: number | null };
  harness: { id: string | null; name: string | null; version: string | null };
  services: { id: string; label: string; state: ServiceState; detail: string }[];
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
  limits: { turn_max_s: number; tool_max_s: number; max_tool_calls: number };
};
export type MemoryMode = "none" | "facts" | "recent";
export type Session = {
  id: string; title: string; created_at: number; updated_at: number; status: "idle" | "running" | "error";
  turns: number; last_text: string;
  memory?: MemoryMode | null;     // what the chat starts with (null: the default in Settings)
  save_memory?: boolean;          // whether this chat is itself remembered
  continue_from?: string | null;
  origin?: string | null;         // "schedule:<id>" for a scheduled run
};
export type SessionPatch = { title?: string; memory?: MemoryMode; save_memory?: boolean; continue_from?: string };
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
  account: string | null; ip: string | null; port: number; serve: string };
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
  createSession(init?: SessionPatch): Promise<Session>;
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
  /** Starts the turn, or queues the message when another turn is running (then `queued` is its id). */
  sendMessage(id: string, text: string): Promise<{ turn?: number; queued?: string; position?: number }>;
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
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function http<T>(method: string, url: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(url, {
      method,
      headers: body !== undefined && !(body instanceof FormData) ? { "Content-Type": "application/json" } : undefined,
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

const q = (params: Record<string, string | number | undefined>) =>
  Object.entries(params).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");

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
  sendMessage: (id, text) => http("POST", `/api/sessions/${id}/messages`, { text }),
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
  rawUrl: (path, download) => `/api/files/raw?${q({ path, download: download ? 1 : undefined })}`,
};

export const isMock =
  typeof location !== "undefined" && (new URLSearchParams(location.search).has("mock") || import.meta.env?.VITE_MOCK === "1");
export const api: Backend = isMock ? mockBackend : httpBackend;
