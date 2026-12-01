import { describe, expect, it } from "vitest";
import { moveOldStorage } from "../storage";

class Memory implements Storage {
  private m = new Map<string, string>();
  get length() { return this.m.size; }
  clear() { this.m.clear(); }
  getItem(k: string) { return this.m.has(k) ? this.m.get(k)! : null; }
  key(i: number) { return [...this.m.keys()][i] ?? null; }
  removeItem(k: string) { this.m.delete(k); }
  setItem(k: string, v: string) { this.m.set(k, String(v)); }
}

describe("what an older Studio remembered", () => {
  it("moves to the new names once, and leaves the rest alone", () => {
    const s = new Memory();
    s.setItem("localda.theme", "dark");
    s.setItem("localda.left", "300");
    s.setItem("tharavu.left", "280");          // already set by the new Studio: it wins
    s.setItem("other.thing", "x");
    expect(moveOldStorage(s)).toBe(1);
    expect(s.getItem("tharavu.theme")).toBe("dark");
    expect(s.getItem("tharavu.left")).toBe("280");
    expect(s.getItem("localda.theme")).toBeNull();
    expect(s.getItem("localda.left")).toBeNull();
    expect(s.getItem("other.thing")).toBe("x");
    expect(moveOldStorage(s)).toBe(0);
  });

  it("does nothing when the browser refuses storage", () => {
    const refusing = { get length(): number { throw new Error("denied"); } } as unknown as Storage;
    expect(moveOldStorage(refusing)).toBe(0);
  });
});
