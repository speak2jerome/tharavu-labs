// WCAG AA for the design tokens (R-023): every text colour on every surface it is used on, in both themes. Surfaces are
// translucent, so each is composited over the backdrop: its plain colour and each of its tints.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

type RGBA = [number, number, number, number];
const css = readFileSync(resolve(__dirname, "../index.css"), "utf8");

function block(selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  const body = css.slice(start, css.indexOf("\n}", start));
  const out: Record<string, string> = {};
  for (const m of body.matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)) out[m[1]!] = m[2]!.trim();
  return out;
}

function parse(v: string): RGBA {
  const hex = v.match(/^#([0-9a-f]{6})$/i);
  if (hex) return [parseInt(hex[1]!.slice(0, 2), 16), parseInt(hex[1]!.slice(2, 4), 16), parseInt(hex[1]!.slice(4, 6), 16), 1];
  const rgb = v.match(/^rgb\((\d+) (\d+) (\d+)(?: \/ ([\d.]+))?\)$/);
  if (rgb) return [Number(rgb[1]), Number(rgb[2]), Number(rgb[3]), rgb[4] ? Number(rgb[4]) : 1];
  throw new Error(`not a colour: ${v}`);
}

const over = (top: RGBA, under: RGBA): RGBA => [0, 1, 2].map((i) => top[i]! * top[3] + under[i]! * (1 - top[3])).concat(1) as RGBA;

function luminance([r, g, b]: RGBA): number {
  const ch = (c: number) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b);
}
const ratio = (a: RGBA, b: RGBA) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x! + 0.05) / (y! + 0.05); };

function bases(t: Record<string, string>): RGBA[] {
  const bg = parse(t.bg!);
  const tints = [...(t.backdrop ?? "").matchAll(/rgb\(\d+ \d+ \d+ \/ [\d.]+\)/g)].map((m) => parse(m[0]));
  return [bg, ...tints.map((c) => over(c, bg))];
}

describe.each([["light", ":root"], ["dark", ".dark"]])("contrast, %s theme", (_name, sel) => {
  const t = block(sel);
  const texts = ["fg", "muted", "faint", "accent", "ok", "warn", "err", "info"];
  const surfaces = ["surface", "sunken", "raised", "glass", "glass-strong"];
  it.each(surfaces.flatMap((s) => texts.map((x) => [x, s])))("%s on %s is at least 4.5:1", (text, surface) => {
    for (const base of bases(t)) {
      const ground = over(parse(t[surface]!), base);
      const r = ratio(over(parse(t[text]!), ground), ground);
      expect(r, `${text} on ${surface} over ${base.slice(0, 3).join(",")}`).toBeGreaterThanOrEqual(4.5);
    }
  });
  it("the label on an accent button is at least 4.5:1", () => {
    expect(ratio(parse(t["accent-fg"]!), parse(t.accent!))).toBeGreaterThanOrEqual(4.5);
  });
});
