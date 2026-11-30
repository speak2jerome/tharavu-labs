// How a turn is laid out. A turn reads as: what was asked, the work (folded away), and the answer. The work is
// every thought, command and short remark between two pieces of prose; it is one group that shows a line per step
// and opens on demand.
import type { Approval, Block, Notice, Turn } from "./events";

export type Step = { kind: "thinking" | "tool" | "say"; block: Block; live: boolean };
export type Segment =
  | { kind: "work"; key: string; steps: Step[]; sub: boolean }
  | { kind: "prose"; key: string; text: string; streaming: boolean }
  | { kind: "notice"; key: string; n: Notice }
  | { kind: "approval"; key: string; a: Approval }
  | { kind: "error"; key: string; text: string };

export const SHORT_REMARK = 280;      // text this short, followed by a command, is a remark on the way, not the answer

export function segments(turn: Turn, live: boolean): Segment[] {
  const out: Segment[] = [];
  const work = (key: string, sub: boolean): Step[] => {
    const last = out[out.length - 1];
    if (last?.kind === "work" && last.sub === sub) return last.steps;
    const seg: Segment = { kind: "work", key, steps: [], sub };
    out.push(seg);
    return seg.steps;
  };
  for (const it of turn.items) {
    if (it.type === "notice") { out.push({ kind: "notice", key: `n${it.seq}`, n: it }); continue; }
    if (it.type === "approval") { out.push({ kind: "approval", key: `a${it.id}`, a: it }); continue; }
    if (it.aux) continue;
    const open = live && !it.done;
    it.blocks.forEach((b, i) => {
      const key = `${it.id}:${b.index}`;
      if (b.kind === "thinking") {
        if (b.text.trim() || (open && b.endedAt === undefined)) work(key, !it.main).push({ kind: "thinking", block: b, live: open && b.endedAt === undefined });
      } else if (b.kind === "tool_call") {
        work(key, !it.main).push({ kind: "tool", block: b, live: open });
      } else if (b.text.trim()) {
        const followed = it.blocks.slice(i + 1).some((x) => x.kind === "tool_call");
        if (!it.main || (followed && b.text.trim().length <= SHORT_REMARK)) work(key, !it.main).push({ kind: "say", block: b, live: false });
        else out.push({ kind: "prose", key, text: b.text, streaming: open && b.endedAt === undefined });
      }
    });
    if (it.error) out.push({ kind: "error", key: `e${it.id}`, text: it.error });
    if (it.finish === "length") out.push({ kind: "notice", key: `l${it.id}`, n: { type: "notice", seq: 0, level: "warn", text: "The model reached its output limit and was cut off." } });
  }
  return out;
}
