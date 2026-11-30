/**
 * A typed client for a running Tharavu Labs Studio, for scripts and services on the same computer.
 *
 *     import { Studio } from "tharavu-labs";
 *
 *     const studio = new Studio();                      // http://127.0.0.1:8790
 *     const chat = await studio.newChat({ title: "Fee income" });
 *     const answer = await studio.ask(chat.id, "What was fee income by region in June?");
 *     console.log(answer.text, answer.files);
 *
 * It talks to the Studio's own API, which answers on this computer only. It holds no credentials and can do
 * nothing the Studio's pages cannot: a source's secrets and a provider's key can be set through the API, never read.
 * No dependencies: `fetch`, `FormData` and (for `stream`) `WebSocket` are the platform's own (Node 22+, browsers).
 */

/** One entry of a chat's event stream. `seq` rises by one; `type` says what the other fields are. */
export interface StudioEvent {
  seq: number;
  type: string;
  [field: string]: unknown;
}

export interface Chat {
  id: string;
  title: string;
  status: "idle" | "running" | "error";
  workspace: string;
  /** The model this chat runs on (a profile's id), or null for the default model. */
  model: string | null;
  /** Knowledge-base collections the chat may search: ids, [] for none, null for those on by default. */
  kb: string[] | null;
  semantic: { spaces: string[]; domains: string[] | null } | null;
  /** What the chat has cost on cloud models so far, in US dollars. */
  cost_usd: number;
  created_at: number;
  updated_at: number;
  [field: string]: unknown;
}

export interface NewChat {
  title?: string;
  /** An existing workspace's id (default: the main one) … */
  workspace?: string;
  /** … or the name of a workspace to create for this chat. */
  new_workspace?: string;
  workspace_description?: string;
  /** With `new_workspace`: start with a copy of that workspace's data files. */
  copy_data_from?: string;
  /** A model's id or name; leave out for the default model. */
  model?: string;
  /** What the chat starts with from earlier chats. */
  memory?: "none" | "facts" | "recent";
  /** Whether this chat is itself remembered. */
  save_memory?: boolean;
  kb?: string[];
  semantic?: { spaces: string[]; domains?: string[] | null };
}

export interface ModelChoice {
  id: string;
  name: string;
  kind: "local" | "cloud";
  /** Served on this computer (a local model, or a cloud-style endpoint such as Ollama). */
  local: boolean;
  ctx: number | null;
  model: string | null;
  provider: string | null;
  default: boolean;
  /** US dollars per million tokens, when known. */
  price: { input?: number; output?: number; cached?: number };
}

export interface FileMade {
  path: string;
  kind: string;
  bytes: number;
}

export interface TurnStats {
  requests: number;
  tool_calls: number;
  output_tokens: number;
  context_tokens: number;
  context_limit: number;
  cost_usd: number;
}

export interface Answer {
  /** The last text the analyst wrote in the turn (Markdown). */
  text: string;
  status: "done" | "stopped" | "error";
  error?: string;
  /** What the turn made in the workspace. */
  files: FileMade[];
  stats: Partial<TurnStats>;
  /** Every event of the turn, in order. */
  events: StudioEvent[];
}

export interface MetricResult {
  columns: string[];
  rows: unknown[][];
  /** The SQL that produced the rows. */
  sql: string;
  notes?: string[];
}

export interface StudioOptions {
  /** Where the Studio answers. Default: http://127.0.0.1:8790 */
  url?: string;
  /** A `fetch` to use instead of the platform's. */
  fetch?: typeof fetch;
}

export interface AskOptions {
  /** Workspace paths under uploads/ (from `upload`) to send with the message. */
  attachments?: string[];
  /** Give up waiting after this long (default one hour). The analyst keeps working; `stop` ends it. */
  timeoutMs?: number;
  /** Called with each new event while waiting. */
  onEvent?: (event: StudioEvent) => void;
  /** How often to look for new events (default 1000 ms). */
  pollMs?: number;
}

export class StudioError extends Error {
  constructor(message: string, public readonly status?: number) {
    super(message);
    this.name = "StudioError";
  }
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** The answer in a turn's events: the last text of the main conversation, the files, the final status. */
export function answerOf(turn: StudioEvent[]): Answer {
  const end = [...turn].reverse().find((e) => e.type === "turn_end");
  const main = new Set(turn.filter((e) => e.type === "message_start" && !e.aux).map((e) => e.msg as string));
  const kinds = new Map<string, unknown>();
  for (const e of turn) if (e.type === "block_start") kinds.set(`${e.msg}|${e.index}`, e.kind);
  const texts = new Map<string, string>();
  for (const e of turn) {
    if (e.type === "block_delta" && main.has(e.msg as string) && kinds.get(`${e.msg}|${e.index}`) === "text") {
      texts.set(e.msg as string, (texts.get(e.msg as string) ?? "") + (e.text as string));
    }
  }
  const order = turn.filter((e) => e.type === "message_start").map((e) => e.msg as string).reverse();
  const last = order.map((m) => texts.get(m) ?? "").find((t) => t.trim()) ?? "";
  const files = turn
    .filter((e) => e.type === "artifact")
    .map((e) => ({ path: e.path as string, kind: e.kind as string, bytes: e.bytes as number }));
  return {
    text: last.trim(),
    status: ((end?.status as Answer["status"]) ?? "error"),
    error: end?.error as string | undefined,
    files,
    stats: (end?.stats as Partial<TurnStats>) ?? {},
    events: turn,
  };
}

export class Studio {
  readonly url: string;
  private readonly http: typeof fetch;

  constructor(options: StudioOptions = {}) {
    this.url = (options.url ?? "http://127.0.0.1:8790").replace(/\/+$/, "");
    this.http = options.fetch ?? globalThis.fetch.bind(globalThis);
  }

  /** Any call to the Studio's API (docs/api.md). Throws StudioError with the Studio's own message. */
  async call<T = unknown>(method: string, path: string, body?: unknown, query?: Record<string, unknown>): Promise<T> {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined && v !== null) qs.set(k, String(v));
    const init: RequestInit = { method };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined) {
      init.body = JSON.stringify(body);
      init.headers = { "content-type": "application/json" };
    }
    let r: Response;
    try {
      r = await this.http(this.url + path + (qs.size ? `?${qs}` : ""), init);
    } catch (e) {
      throw new StudioError(`the Studio did not answer at ${this.url} (${(e as Error).message}): is it running? (tharavu start)`);
    }
    const text = await r.text();
    let data: unknown = undefined;
    try {
      data = text ? JSON.parse(text) : undefined;
    } catch {
      data = text;
    }
    if (!r.ok) {
      const detail = (data as { detail?: unknown })?.detail ?? text.slice(0, 300);
      throw new StudioError(typeof detail === "string" ? detail : JSON.stringify(detail), r.status);
    }
    return data as T;
  }

  // ------------------------------------------------------------------ what there is
  status(): Promise<Record<string, unknown>> {
    return this.call("GET", "/api/status");
  }

  /** Start the analyst (the sandbox and the model) and, by default, wait until it is ready. */
  async startRuntime(options: { wait?: boolean; timeoutMs?: number } = {}): Promise<Record<string, unknown>> {
    await this.call("POST", "/api/runtime/start", {});
    const t0 = Date.now();
    while (options.wait !== false && Date.now() - t0 < (options.timeoutMs ?? 900_000)) {
      const s = await this.status();
      if (s.runtime === "running") return s;
      if (s.runtime === "error") throw new StudioError(`the analyst did not start: ${s.detail}`);
      await sleep(2000);
    }
    return this.status();
  }

  chats(): Promise<Chat[]> {
    return this.call("GET", "/api/sessions");
  }

  workspaces(): Promise<Record<string, unknown>[]> {
    return this.call("GET", "/api/workspaces");
  }

  /** The models a chat can run on. */
  models(): Promise<ModelChoice[]> {
    return this.call("GET", "/api/models/choices");
  }

  connections(): Promise<Record<string, unknown>[]> {
    return this.call("GET", "/api/connections");
  }

  // ------------------------------------------------------------------ chats
  newChat(chat: NewChat = {}): Promise<Chat> {
    return this.call("POST", "/api/sessions", chat);
  }

  /** Attach a file to a chat: it lands in the chat's workspace under uploads/. Returns what the Studio made of it. */
  upload(chatId: string, file: Blob, name: string): Promise<Record<string, unknown>> {
    const form = new FormData();
    form.set("session", chatId);
    form.set("file", file, name);
    return this.call("POST", "/api/uploads", form);
  }

  send(chatId: string, text: string, attachments: string[] = []): Promise<Record<string, unknown>> {
    return this.call("POST", `/api/sessions/${chatId}/messages`, { text, attachments });
  }

  async events(chatId: string): Promise<StudioEvent[]> {
    return (await this.call<{ events: StudioEvent[] }>("GET", `/api/sessions/${chatId}`)).events;
  }

  /** Send a message and wait for the analyst to finish. */
  async ask(chatId: string, text: string, options: AskOptions = {}): Promise<Answer> {
    const before = await this.events(chatId);
    const ended = before.filter((e) => e.type === "turn_end").length;
    let seen = before.length ? before[before.length - 1].seq : 0;
    await this.send(chatId, text, options.attachments ?? []);
    const t0 = Date.now();
    while (Date.now() - t0 < (options.timeoutMs ?? 3_600_000)) {
      const evs = await this.events(chatId);
      for (const e of evs) {
        if (e.seq > seen) {
          seen = e.seq;
          options.onEvent?.(e);
        }
      }
      if (evs.filter((e) => e.type === "turn_end").length > ended) {
        let start = 0;
        evs.forEach((e, i) => {
          if (e.type === "turn_start") start = i;
        });
        return answerOf(evs.slice(start));
      }
      await sleep(options.pollMs ?? 1000);
    }
    throw new StudioError("the analyst was still working when the wait ended (stop it with Studio.stop)");
  }

  /**
   * Follow a chat live over a WebSocket: every event from `after` on, then new ones as they happen.
   * Returns a function that stops following. Needs the platform's WebSocket (Node 22+, browsers).
   */
  stream(chatId: string, onEvent: (event: StudioEvent) => void, options: { after?: number; onClose?: () => void } = {}): () => void {
    const WS = (globalThis as { WebSocket?: typeof WebSocket }).WebSocket;
    if (!WS) throw new StudioError("this platform has no WebSocket: use ask() or events(), or Node 22 and newer");
    const ws = new WS(`${this.url.replace(/^http/, "ws")}/api/sessions/${chatId}/stream?after=${options.after ?? 0}`);
    ws.onmessage = (m: MessageEvent) => {
      const e = JSON.parse(String(m.data)) as StudioEvent;
      if (e.type !== "ping") onEvent(e);
    };
    ws.onclose = () => options.onClose?.();
    return () => ws.close();
  }

  async stop(chatId: string): Promise<boolean> {
    return Boolean((await this.call<{ ok: boolean }>("POST", `/api/sessions/${chatId}/stop`, {})).ok);
  }

  // ------------------------------------------------------------------ the semantic layer and the knowledge base
  /** Compute metrics from the semantic layer. */
  metric(metrics: string[], options: { by?: string[]; where?: string; limit?: number } = {}): Promise<MetricResult> {
    return this.call("POST", "/api/semantic/query", { metrics, ...options });
  }

  /** Search the knowledge base: all collections, or the ones named by id. */
  search(query: string, options: { collections?: string[]; k?: number } = {}): Promise<Record<string, unknown>> {
    return this.call("GET", "/api/kb/search", undefined, { q: query, collections: options.collections?.join(","), k: options.k });
  }
}

export default Studio;
