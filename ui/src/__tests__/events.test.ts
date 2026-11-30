import { describe, expect, it } from "vitest";
import { activity, currentPlan, emptyTranscript, isRunning, partialArgs, reduce, reduceAll, toolState, type Message, type StreamEvent } from "../events";
import { segments } from "../segments";

let seq = 0;
const ev = (e: Record<string, unknown>): StreamEvent => ({ seq: ++seq, t: seq, ...e }) as StreamEvent;
const fresh = () => { seq = 0; };

function basicTurn(): StreamEvent[] {
  fresh();
  return [
    ev({ type: "turn_start", turn: 1, text: "Which region earns the most?" }),
    ev({ type: "message_start", turn: 1, msg: "m1", conv: "c1", aux: false, main: true }),
    ev({ type: "block_start", msg: "m1", index: "think", kind: "thinking" }),
    ev({ type: "block_delta", msg: "m1", index: "think", text: "Look at " }),
    ev({ type: "block_delta", msg: "m1", index: "think", text: "the sources." }),
    ev({ type: "block_start", msg: "m1", index: "tool0", kind: "tool_call", id: "call_1" }),
    ev({ type: "block_meta", msg: "m1", index: "tool0", name: "bash" }),
    ev({ type: "block_delta", msg: "m1", index: "tool0", text: '{"command": "da ' }),
    ev({ type: "block_delta", msg: "m1", index: "tool0", text: 'conn list"}' }),
    ev({ type: "message_end", msg: "m1", finish: "tool_calls", usage: { input: 9000, cached: 0, output: 80 }, speed: { decode_tps: 64, ttft_s: 1, wall_s: 2 } }),
    ev({ type: "tool_result", turn: 1, id: "call_1", name: "bash", text: "ok: 4 connections", is_error: false }),
    ev({ type: "message_start", turn: 1, msg: "m2", conv: "c1", aux: false, main: true }),
    ev({ type: "block_start", msg: "m2", index: "text", kind: "text" }),
    ev({ type: "block_delta", msg: "m2", index: "text", text: "West." }),
    ev({ type: "message_end", msg: "m2", finish: "stop", usage: { input: 9400, cached: 9000, output: 12 }, speed: { decode_tps: 63, ttft_s: 0.3, wall_s: 1 } }),
    ev({ type: "artifact", turn: 1, path: "outputs/a.png", kind: "image", bytes: 10 }),
    ev({ type: "turn_end", turn: 1, status: "done", wall_s: 5, stats: { requests: 2, tool_calls: 1, output_tokens: 92, context_tokens: 9412, context_limit: 65536 } }),
  ];
}

describe("reduce", () => {
  it("builds turns, messages and blocks in order", () => {
    const s = reduceAll(basicTurn());
    expect(s.turns).toHaveLength(1);
    const t = s.turns[0]!;
    expect(t.text).toBe("Which region earns the most?");
    const msgs = t.items.filter((x): x is Message => x.type === "message");
    expect(msgs.map((m) => m.id)).toEqual(["m1", "m2"]);
    expect(msgs[0]!.blocks.map((b) => [b.kind, b.text])).toEqual([
      ["thinking", "Look at the sources."],
      ["tool_call", '{"command": "da conn list"}'],
    ]);
    expect(msgs[0]!.blocks[1]!.name).toBe("bash");
    expect(msgs[0]!.blocks[1]!.result).toEqual({ text: "ok: 4 connections", isError: false, t: 11 });
    expect(msgs[1]!.blocks[0]!.text).toBe("West.");
    expect(t.artifacts).toEqual([{ path: "outputs/a.png", kind: "image", title: undefined, bytes: 10 }]);
    expect(t.end?.status).toBe("done");
    expect(s.context).toEqual({ tokens: 9412, limit: 65536 });
    expect(s.speed).toBe(63);
    expect(isRunning(s)).toBe(false);
  });

  it("ignores duplicates, so a reconnect replay cannot double text", () => {
    const events = basicTurn();
    const once = reduceAll(events);
    const twice = reduceAll(events, once);
    expect(twice).toBe(once);
    const partial = reduceAll(events.slice(0, 9));
    const replayed = reduceAll(events.slice(4), partial);        // overlap of five events
    expect(replayed).toEqual(once);
  });

  it("keeps the identity of everything an event does not touch", () => {
    const events = basicTurn();
    const before = reduceAll(events.slice(0, 13));
    const after = reduce(before, events[13]!);                    // a delta into m2's text block
    const m1b = before.turns[0]!.items[0], m1a = after.turns[0]!.items[0];
    expect(m1a).toBe(m1b);                                        // m1 untouched: memoised components do not re-render
    expect(after.turns[0]!.items[1]).not.toBe(before.turns[0]!.items[1]);
  });

  it("closes a thinking block when the next block starts, and everything when the turn ends", () => {
    const events = basicTurn();
    const s = reduceAll(events.slice(0, 6));
    const m = s.turns[0]!.items[0] as Message;
    expect(m.blocks[0]!.endedAt).toBe(6);
    expect(m.blocks[1]!.endedAt).toBeUndefined();
    fresh();
    const stopped = reduceAll([
      ev({ type: "turn_start", turn: 1, text: "x" }),
      ev({ type: "message_start", turn: 1, msg: "m1", conv: "c", aux: false }),
      ev({ type: "block_start", msg: "m1", index: "tool0", kind: "tool_call", id: "c1", name: "bash" }),
      ev({ type: "block_delta", msg: "m1", index: "tool0", text: '{"command": "sleep 100"}' }),
      ev({ type: "message_end", msg: "m1", finish: "tool_calls", usage: { input: 1, cached: 0, output: 1 }, speed: { decode_tps: 1, ttft_s: 0, wall_s: 0 } }),
      ev({ type: "turn_end", turn: 1, status: "stopped", wall_s: 3, stats: { requests: 1, tool_calls: 1, output_tokens: 1, context_tokens: 2, context_limit: 10 } }),
    ]);
    const b = (stopped.turns[0]!.items[0] as Message).blocks[0]!;
    expect(toolState(b, true)).toBe("stopped");
    expect(isRunning(stopped)).toBe(false);
  });

  it("reports tool states through the life of a call", () => {
    const events = basicTurn();
    const call = (n: number) => (reduceAll(events.slice(0, n)).turns[0]!.items[0] as Message).blocks[1]!;
    expect(toolState(call(8), false)).toBe("writing");
    expect(toolState(call(10), false)).toBe("running");
    expect(toolState(call(11), false)).toBe("done");
    expect(toolState({ ...call(11), result: { text: "error: no such table\nhint: da tables", isError: false, t: 1 } }, false)).toBe("error");
  });

  it("marks sub-agent and housekeeping messages", () => {
    fresh();
    const s = reduceAll([
      ev({ type: "turn_start", turn: 1, text: "x" }),
      ev({ type: "message_start", turn: 1, msg: "t", conv: "title", aux: true }),
      ev({ type: "message_start", turn: 1, msg: "a", conv: "main", aux: false, main: true }),
      ev({ type: "message_start", turn: 1, msg: "b", conv: "sub", aux: false, main: false }),
    ]);
    const msgs = s.turns[0]!.items as Message[];
    expect(msgs.map((m) => [m.aux, m.main])).toEqual([[true, false], [false, true], [false, false]]);
  });

  it("attaches notices and approvals to their turn and updates an approval in place", () => {
    fresh();
    const s = reduceAll([
      ev({ type: "notice", level: "info", text: "model loading" }),
      ev({ type: "turn_start", turn: 1, text: "x" }),
      ev({ type: "notice", turn: 1, level: "warn", text: "compacted" }),
      ev({ type: "approval", turn: 1, id: "ap1", action: "write", detail: "UPDATE", state: "pending" }),
      ev({ type: "approval", turn: 1, id: "ap1", action: "write", detail: "UPDATE", state: "allowed" }),
    ]);
    expect(s.orphans.map((n) => n.text)).toEqual(["model loading"]);
    expect(s.turns[0]!.items.map((i) => i.type)).toEqual(["notice", "approval"]);
    expect(s.turns[0]!.items[1]).toMatchObject({ state: "allowed" });
  });

  it("tolerates events for things it has not seen", () => {
    fresh();
    const s = reduceAll([
      ev({ type: "block_delta", msg: "ghost", index: "text", text: "x" }),
      ev({ type: "tool_result", turn: 9, id: "nope", text: "x", is_error: false }),
      ev({ type: "turn_end", turn: 9, status: "done", wall_s: 1, stats: { requests: 0, tool_calls: 0, output_tokens: 0, context_tokens: 0, context_limit: 0 } }),
    ]);
    expect(s.turns).toEqual([]);
    expect(s.lastSeq).toBe(3);
  });

  it("starts from an empty transcript", () => {
    expect(emptyTranscript.turns).toEqual([]);
    expect(isRunning(emptyTranscript)).toBe(false);
  });

  it("keeps the task list, how the request was sized, and what kind of permission was asked", () => {
    fresh();
    const steps = (done: number) => ["Pull the data", "Join", "Chart"].map((text, i) => ({ text, status: i < done ? "completed" : i === done ? "in_progress" : "pending" }));
    const events = [
      ev({ type: "turn_start", turn: 1, text: "fees by region" }),
      ev({ type: "sized", turn: 1, size: "analysis", confidence: 0.9, by: "model" }),
      ev({ type: "plan", turn: 1, goal: "Fee income by region", steps: steps(0) }),
      ev({ type: "plan", turn: 1, goal: "Fee income by region", steps: steps(1) }),
      ev({ type: "approval", turn: 1, id: "ap1", kind: "schedule", action: "Run it daily", detail: "…", state: "pending" }),
    ];
    const s = reduceAll(events);
    expect(s.turns[0]!.size).toBe("analysis");
    expect(s.plan?.steps.map((x) => x.status)).toEqual(["completed", "in_progress", "pending"]);
    expect(currentPlan(s)?.goal).toBe("Fee income by region");
    expect(s.turns[0]!.items[0]).toMatchObject({ type: "approval", kind: "schedule" });
    expect(activity(s)).toEqual({ verb: "Waiting for your permission", detail: "Run it daily" });

    // a finished list stays visible for the turn that finished it, and goes when the next turn starts without one
    const done = reduceAll([
      ev({ type: "plan", turn: 1, goal: "Fee income by region", steps: steps(3) }),
      ev({ type: "turn_end", turn: 1, status: "done", wall_s: 1, stats: { requests: 1, tool_calls: 3, output_tokens: 1, context_tokens: 1, context_limit: 10 } }),
    ], s);
    expect(currentPlan(done)?.steps.every((x) => x.status === "completed")).toBe(true);
    const next = reduce(done, ev({ type: "turn_start", turn: 2, text: "thanks" }));
    expect(currentPlan(next)).toBeNull();
    // an unfinished one carries over to the next turn
    const carried = reduce(s, ev({ type: "turn_start", turn: 2, text: "go on" }));
    expect(currentPlan(carried)?.steps).toHaveLength(3);
  });
});

describe("what the analyst is doing", () => {
  it("names the step in progress", () => {
    const events = basicTurn();
    expect(activity(reduceAll(events.slice(0, 2)))).toEqual({ verb: "Thinking" });
    expect(activity(reduceAll(events.slice(0, 5)))).toEqual({ verb: "Thinking" });
    expect(activity(reduceAll(events.slice(0, 9)))).toEqual({ verb: "Writing a command", detail: "da conn list" });
    expect(activity(reduceAll(events.slice(0, 10)))).toEqual({ verb: "Running", detail: "da conn list" });
    expect(activity(reduceAll(events.slice(0, 11)))).toEqual({ verb: "Reading the result" });
    expect(activity(reduceAll(events.slice(0, 14)))).toEqual({ verb: "Writing the answer" });
    expect(activity(reduceAll(events))).toBeNull();
  });
});

describe("segments", () => {
  it("folds the work into one group and leaves the answer as prose", () => {
    const s = reduceAll(basicTurn());
    const segs = segments(s.turns[0]!, false);
    expect(segs.map((x) => x.kind)).toEqual(["work", "prose"]);
    const work = segs[0] as Extract<(typeof segs)[number], { kind: "work" }>;
    expect(work.steps.map((x) => x.kind)).toEqual(["thinking", "tool"]);
    expect((segs[1] as { text: string }).text).toBe("West.");
  });

  it("treats a short remark before a command as part of the work, and a long text as prose", () => {
    fresh();
    const long = "x".repeat(400);
    const s = reduceAll([
      ev({ type: "turn_start", turn: 1, text: "q" }),
      ev({ type: "message_start", turn: 1, msg: "m1", conv: "c", aux: false, main: true }),
      ev({ type: "block_start", msg: "m1", index: "t", kind: "text" }),
      ev({ type: "block_delta", msg: "m1", index: "t", text: "Let me check the schema." }),
      ev({ type: "block_start", msg: "m1", index: "tool0", kind: "tool_call", id: "c1", name: "bash" }),
      ev({ type: "message_end", msg: "m1", finish: "tool_calls", usage: { input: 1, cached: 0, output: 1 }, speed: { decode_tps: 1, ttft_s: 0, wall_s: 0 } }),
      ev({ type: "message_start", turn: 1, msg: "m2", conv: "c", aux: false, main: true }),
      ev({ type: "block_start", msg: "m2", index: "t", kind: "text" }),
      ev({ type: "block_delta", msg: "m2", index: "t", text: long }),
      ev({ type: "block_start", msg: "m2", index: "tool0", kind: "tool_call", id: "c2", name: "bash" }),
      ev({ type: "notice", turn: 1, level: "warn", text: "running long" }),
      ev({ type: "message_start", turn: 1, msg: "s1", conv: "sub", aux: false, main: false }),
      ev({ type: "block_start", msg: "s1", index: "t", kind: "text" }),
      ev({ type: "block_delta", msg: "s1", index: "t", text: "checked" }),
      ev({ type: "message_start", turn: 1, msg: "aux", conv: "title", aux: true }),
    ]);
    const segs = segments(s.turns[0]!, true);
    expect(segs.map((x) => (x.kind === "work" ? `work:${x.steps.map((p) => p.kind).join("+")}${x.sub ? ":sub" : ""}` : x.kind)))
      .toEqual(["work:say+tool", "prose", "work:tool", "notice", "work:say:sub"]);
  });
});

describe("partialArgs", () => {
  it("reads complete JSON", () => {
    expect(partialArgs('{"command": "ls", "timeout": 5}')).toEqual({ command: "ls", timeout: 5 });
  });
  it("recovers what has streamed so far", () => {
    expect(partialArgs('{"command": "da sql \\"SELECT 1')).toEqual({ command: 'da sql "SELECT 1' });
    expect(partialArgs('{"path": "notes/a.py", "content": "import pan')).toEqual({ path: "notes/a.py", content: "import pan" });
    expect(partialArgs('{"comm')).toEqual({});
    expect(partialArgs("")).toEqual({});
  });
  it("does not throw on a dangling escape", () => {
    expect(partialArgs('{"command": "echo \\')).toEqual({ command: "echo " });
  });
});
