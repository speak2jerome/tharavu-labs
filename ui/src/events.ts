// The event stream (docs/api.md §3) and the reducer that folds it into what the transcript renders.
//
// The reducer is immutable and structural: an event replaces only the turn, message and block it touches, so
// React.memo on those components keeps a long conversation cheap to update while text streams in.

export type Usage = { input: number; cached: number; output: number };
export type Speed = { decode_tps: number | null; prompt_tps?: number | null; ttft_s: number | null; wall_s: number | null };
export type TurnStats = { requests: number; tool_calls: number; output_tokens: number; context_tokens: number; context_limit: number; cost_usd?: number };
/** A file that went with a message. */
export type Attached = { path: string; name: string; kind: string; mode: string; detail?: string };
/** The model that answered a turn. */
export type TurnModel = { name: string; kind: "local" | "cloud"; provider: string | null; harness?: string };
export type BlockKind = "thinking" | "text" | "tool_call";
export type ArtifactKind = "image" | "table" | "deck" | "pdf" | "report" | "notebook" | "file";

type Base = { seq: number; t: number };
export type StreamEvent =
  | (Base & { type: "turn_start"; turn: number; text: string; attachments?: Attached[] })
  | (Base & { type: "model"; turn: number; name: string; kind: "local" | "cloud"; provider: string | null; harness?: string })
  | (Base & { type: "message_start"; turn: number; msg: string; conv: string; aux: boolean; main?: boolean })
  | (Base & { type: "block_start"; msg: string; index: string; kind: BlockKind; name?: string; id?: string })
  | (Base & { type: "block_meta"; msg: string; index: string; name: string })
  | (Base & { type: "block_delta"; msg: string; index: string; text: string })
  | (Base & { type: "message_end"; msg: string; finish: string | null; usage: Usage; speed: Speed; error?: string; cost_usd?: number })
  | (Base & { type: "tool_result"; turn: number; id: string; name?: string | null; text: string; is_error: boolean })
  | (Base & { type: "artifact"; turn: number; path: string; kind: ArtifactKind; title?: string; bytes: number })
  | (Base & { type: "notice"; turn?: number; level: "info" | "warn" | "error"; text: string })
  | (Base & { type: "approval"; turn: number; id: string; kind?: string; action: string; detail: string; state: ApprovalState })
  | (Base & { type: "plan"; turn: number; goal: string | null; steps: PlanStep[] })
  | (Base & { type: "sized"; turn: number; size: RequestSize; confidence: number; by: string })
  | (Base & { type: "turn_end"; turn: number; status: "done" | "stopped" | "error"; wall_s: number; error?: string; stats: TurnStats });

export type ApprovalState = "pending" | "allowed" | "denied" | "expired";
export type RequestSize = "quick" | "analysis" | "build";
export type PlanStep = { text: string; status: "pending" | "in_progress" | "completed" | "dropped"; note?: string };
/** The analyst's task list (`da plan`). `turn` is the turn that last changed it. */
export type Plan = { turn: number; goal: string | null; steps: PlanStep[] };

export type Block = {
  index: string;
  kind: BlockKind;
  text: string;
  name?: string;
  id?: string;
  startedAt: number;
  endedAt?: number;
  result?: { text: string; isError: boolean; t: number };
};

export type Message = {
  type: "message";
  id: string;
  conv: string;
  aux: boolean;
  main: boolean;
  blocks: Block[];
  done: boolean;
  startedAt: number;
  usage?: Usage;
  speed?: Speed;
  finish?: string | null;
  error?: string;
};
export type Notice = { type: "notice"; seq: number; level: "info" | "warn" | "error"; text: string };
export type Approval = { type: "approval"; id: string; kind?: string; action: string; detail: string; state: ApprovalState };
export type Item = Message | Notice | Approval;
export type Artifact = { path: string; kind: ArtifactKind; title?: string; bytes: number };

export type Turn = {
  number: number;
  text: string;
  startedAt: number;
  items: Item[];
  artifacts: Artifact[];
  size?: RequestSize;                // how the request was sized before work began (quick / analysis / build)
  attachments?: Attached[];          // files that went with the message
  model?: TurnModel;                 // the model that answered
  end?: { status: "done" | "stopped" | "error"; wall_s: number; error?: string; stats: TurnStats };
};

export type Transcript = {
  turns: Turn[];
  lastSeq: number;
  msgTurn: Record<string, number>;   // message id -> turn number
  orphans: Notice[];                 // notices that arrived outside any turn
  context?: { tokens: number; limit: number };
  speed?: number;
  plan?: Plan;
};

export const emptyTranscript: Transcript = { turns: [], lastSeq: 0, msgTurn: {}, orphans: [] };

function patchTurn(s: Transcript, number: number, fn: (t: Turn) => Turn): Transcript {
  const i = s.turns.findIndex((t) => t.number === number);
  if (i < 0) return s;
  const turns = s.turns.slice();
  turns[i] = fn(turns[i]!);
  return { ...s, turns };
}

function patchMessage(s: Transcript, msg: string, fn: (m: Message) => Message): Transcript {
  const number = s.msgTurn[msg];
  if (number === undefined) return s;
  return patchTurn(s, number, (t) => {
    const i = t.items.findIndex((x) => x.type === "message" && x.id === msg);
    if (i < 0) return t;
    const items = t.items.slice();
    items[i] = fn(items[i] as Message);
    return { ...t, items };
  });
}

function patchBlock(s: Transcript, msg: string, index: string, fn: (b: Block) => Block): Transcript {
  return patchMessage(s, msg, (m) => {
    const i = m.blocks.findIndex((b) => b.index === index);
    if (i < 0) return m;
    const blocks = m.blocks.slice();
    blocks[i] = fn(blocks[i]!);
    return { ...m, blocks };
  });
}

/** Fold one event into the transcript. Events at or below `lastSeq` are duplicates (reconnect replay) and ignored. */
export function reduce(s: Transcript, e: StreamEvent): Transcript {
  if (e.seq <= s.lastSeq) return s;
  s = { ...s, lastSeq: e.seq };
  switch (e.type) {
    case "turn_start":
      if (s.turns.some((t) => t.number === e.turn)) return s;
      return { ...s, turns: [...s.turns, { number: e.turn, text: e.text, startedAt: e.t, items: [], artifacts: [], attachments: e.attachments }] };

    case "model":
      return patchTurn(s, e.turn, (t) => ({ ...t, model: { name: e.name, kind: e.kind, provider: e.provider, harness: e.harness } }));

    case "message_start": {
      const msg: Message = { type: "message", id: e.msg, conv: e.conv, aux: e.aux, main: e.main ?? !e.aux, blocks: [],
                             done: false, startedAt: e.t };
      const next = patchTurn(s, e.turn, (t) => ({ ...t, items: [...t.items, msg] }));
      return { ...next, msgTurn: { ...next.msgTurn, [e.msg]: e.turn } };
    }

    case "block_start":
      return patchMessage(s, e.msg, (m) => {
        if (m.blocks.some((b) => b.index === e.index)) return m;
        // a new block closes the previous one of this message (thinking ends when text or a tool call begins)
        const blocks = m.blocks.map((b) => (b.endedAt === undefined ? { ...b, endedAt: e.t } : b));
        return { ...m, blocks: [...blocks, { index: e.index, kind: e.kind, text: "", name: e.name, id: e.id, startedAt: e.t }] };
      });

    case "block_meta":
      return patchBlock(s, e.msg, e.index, (b) => ({ ...b, name: e.name }));

    case "block_delta":
      return patchBlock(s, e.msg, e.index, (b) => ({ ...b, text: b.text + e.text }));

    case "message_end": {
      let next = patchMessage(s, e.msg, (m) => ({
        ...m, done: true, usage: e.usage, speed: e.speed, finish: e.finish, error: e.error,
        blocks: m.blocks.map((b) => (b.endedAt === undefined ? { ...b, endedAt: e.t } : b)),
      }));
      const number = next.msgTurn[e.msg];
      const turn = next.turns.find((t) => t.number === number);
      const m = turn?.items.find((x) => x.type === "message" && x.id === e.msg) as Message | undefined;
      if (m && m.main && !m.aux && e.usage) {
        next = { ...next, context: { tokens: e.usage.input + e.usage.output, limit: next.context?.limit ?? 0 } };
      }
      if (e.speed?.decode_tps) next = { ...next, speed: e.speed.decode_tps };
      return next;
    }

    case "tool_result":
      return patchTurn(s, e.turn, (t) => {
        let hit = false;
        const items = t.items.map((x) => {
          if (x.type !== "message" || hit) return x;
          const i = x.blocks.findIndex((b) => b.kind === "tool_call" && b.id === e.id);
          if (i < 0) return x;
          hit = true;
          const blocks = x.blocks.slice();
          blocks[i] = { ...blocks[i]!, result: { text: e.text, isError: e.is_error, t: e.t }, endedAt: blocks[i]!.endedAt ?? e.t };
          return { ...x, blocks };
        });
        return hit ? { ...t, items } : t;
      });

    case "artifact":
      return patchTurn(s, e.turn, (t) =>
        t.artifacts.some((a) => a.path === e.path)
          ? { ...t, artifacts: t.artifacts.map((a) => (a.path === e.path ? { path: e.path, kind: e.kind, title: e.title, bytes: e.bytes } : a)) }
          : { ...t, artifacts: [...t.artifacts, { path: e.path, kind: e.kind, title: e.title, bytes: e.bytes }] });

    case "notice": {
      const n: Notice = { type: "notice", seq: e.seq, level: e.level, text: e.text };
      const number = e.turn ?? s.turns[s.turns.length - 1]?.number;
      if (number === undefined || !s.turns.some((t) => t.number === number)) return { ...s, orphans: [...s.orphans, n] };
      return patchTurn(s, number, (t) => ({ ...t, items: [...t.items, n] }));
    }

    case "approval":
      return patchTurn(s, e.turn, (t) => {
        const a: Approval = { type: "approval", id: e.id, kind: e.kind, action: e.action, detail: e.detail, state: e.state };
        const i = t.items.findIndex((x) => x.type === "approval" && x.id === e.id);
        if (i < 0) return { ...t, items: [...t.items, a] };
        const items = t.items.slice();
        items[i] = a;
        return { ...t, items };
      });

    case "plan":
      return { ...s, plan: { turn: e.turn, goal: e.goal ?? null, steps: e.steps ?? [] } };

    case "sized":
      return patchTurn(s, e.turn, (t) => ({ ...t, size: e.size }));

    case "turn_end": {
      const next = patchTurn(s, e.turn, (t) => ({
        ...t,
        end: { status: e.status, wall_s: e.wall_s, error: e.error, stats: e.stats },
        // whatever was still open when the turn ended is closed now (a stopped tool never gets a result)
        items: t.items.map((x) =>
          x.type === "message" && (!x.done || x.blocks.some((b) => b.endedAt === undefined))
            ? { ...x, done: true, blocks: x.blocks.map((b) => (b.endedAt === undefined ? { ...b, endedAt: e.t } : b)) }
            : x),
      }));
      return e.stats ? { ...next, context: { tokens: e.stats.context_tokens, limit: e.stats.context_limit } } : next;
    }

    default:
      return s;        // an event from a newer server that this page does not know: skipped, never fatal
  }
}

export function reduceAll(events: StreamEvent[], from: Transcript = emptyTranscript): Transcript {
  return events.reduce(reduce, from);
}

export function isRunning(s: Transcript): boolean {
  const last = s.turns[s.turns.length - 1];
  return !!last && !last.end;
}

/** The task list worth showing: the one the latest turn worked on, or an older one that still has open steps. */
export function currentPlan(s: Transcript): Plan | null {
  const p = s.plan;
  if (!p || p.steps.length === 0) return null;
  const last = s.turns[s.turns.length - 1];
  const open = p.steps.some((x) => x.status === "pending" || x.status === "in_progress");
  return (last && p.turn === last.number) || open ? p : null;
}

/** What the analyst is doing right now, in a few words, for the task dock. */
export function activity(s: Transcript): { verb: string; detail?: string } | null {
  const turn = s.turns[s.turns.length - 1];
  if (!turn || turn.end) return null;
  for (let i = turn.items.length - 1; i >= 0; i--) {
    const it = turn.items[i]!;
    if (it.type === "approval" && it.state === "pending") return { verb: "Waiting for your permission", detail: it.action };
    if (it.type !== "message" || it.aux) continue;
    const b = it.blocks[it.blocks.length - 1];
    if (!b) return { verb: "Thinking" };
    if (b.kind === "tool_call") {
      if (b.result) return { verb: "Reading the result" };
      const args = partialArgs(b.text);
      const cmd = typeof args.command === "string" ? args.command : typeof args.path === "string" ? args.path : "";
      const first = cmd.split("\n")[0]!.trim();
      return { verb: b.endedAt === undefined ? "Writing a command" : "Running", detail: first.length > 90 ? first.slice(0, 87) + "…" : first || b.name };
    }
    if (b.kind === "thinking") return { verb: b.endedAt === undefined ? "Thinking" : "Deciding the next step" };
    return { verb: it.done ? "Deciding the next step" : "Writing the answer" };
  }
  return { verb: "Starting" };
}

/** A tool call is running when the model has finished writing it and no result has arrived yet. */
export function toolState(b: Block, turnEnded: boolean): "writing" | "running" | "done" | "error" | "stopped" {
  if (b.result) return b.result.isError || /^error: /m.test(b.result.text.slice(0, 400)) ? "error" : "done";
  if (turnEnded) return "stopped";
  return b.endedAt === undefined ? "writing" : "running";
}

/** Parse tool arguments that may still be streaming: returns what can be read so far. */
export function partialArgs(text: string): Record<string, unknown> {
  if (!text.trim()) return {};
  try {
    const v: unknown = JSON.parse(text);
    return v && typeof v === "object" ? (v as Record<string, unknown>) : { value: v };
  } catch {
    // incomplete JSON: recover string fields seen so far, including the one still being written
    const out: Record<string, unknown> = {};
    const re = /"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)("?)/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(text)) !== null) {
      const raw = m[2] ?? "";
      try {
        out[m[1] ?? ""] = JSON.parse(`"${raw.replace(/\\$/, "")}"`);
      } catch {
        out[m[1] ?? ""] = raw;
      }
    }
    return out;
  }
}
