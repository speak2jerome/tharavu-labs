// Ctrl+K: reach anything by typing — a panel, a conversation, an action. For people who would rather not hunt for
// a button, and for every knob that simple mode keeps out of sight.
import { CornerDownLeft, Search } from "lucide-react";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { cn } from "../ui";
import { useFocusTrap } from "./dialog";

export type PaletteItem = { id: string; label: string; hint?: string; group: string; icon?: ReactNode; run: () => void; keywords?: string };

export function CommandPalette({ items, onClose }: { items: PaletteItem[]; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  useFocusTrap(box, onClose);
  const found = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((i) => words.every((w) => `${i.label} ${i.hint ?? ""} ${i.group} ${i.keywords ?? ""}`.toLowerCase().includes(w))).slice(0, 40);
  }, [q, items]);
  const pick = (i: PaletteItem | undefined) => { if (!i) return; onClose(); i.run(); };
  let lastGroup = "";
  return (
    <div className="anim-fade fixed inset-0 z-[60] flex items-start justify-center bg-black/25 p-4 pt-[12vh] backdrop-blur-[2px]" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={box} role="dialog" aria-modal="true" aria-label="Go to anything" className="glass-strong anim-rise w-full max-w-[560px] overflow-hidden rounded-3xl border border-line">
        <label className="flex items-center gap-2 border-b border-line px-4">
          <Search className="size-4 shrink-0 text-faint" />
          <input data-autofocus value={q} onChange={(e) => { setQ(e.target.value); setAt(0); }} placeholder="Go to a panel, a conversation, or do something…"
            aria-label="Search" aria-controls="palette-list" aria-activedescendant={found[at] ? `pal-${found[at]!.id}` : undefined}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setAt((a) => Math.min(found.length - 1, a + 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(0, a - 1)); }
              else if (e.key === "Enter") { e.preventDefault(); pick(found[at]); }
            }}
            className="h-14 min-w-0 flex-1 bg-transparent text-[15px] text-fg outline-none placeholder:text-faint" />
          <kbd className="rounded-md border border-line px-1.5 text-[11px] text-faint">Esc</kbd>
        </label>
        <ul id="palette-list" role="listbox" aria-label="Results" className="max-h-[52vh] overflow-auto p-2">
          {found.length === 0 && <li className="px-3 py-6 text-center text-[13px] text-muted">Nothing matches “{q}”.</li>}
          {found.map((i, n) => {
            const head = i.group !== lastGroup ? i.group : null;
            lastGroup = i.group;
            return (
              <li key={i.id} role="presentation">
                {head && <div className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-[0.06em] text-faint">{head}</div>}
                <button type="button" role="option" id={`pal-${i.id}`} aria-selected={n === at} onMouseMove={() => setAt(n)} onClick={() => pick(i)}
                  className={cn("flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-left text-[13.5px]", n === at ? "bg-accent-soft text-fg" : "text-fg")}>
                  <span className="flex size-5 shrink-0 items-center justify-center text-accent">{i.icon}</span>
                  <span className="min-w-0 flex-1 truncate">{i.label}{i.hint && <span className="ml-2 text-[12px] text-faint">{i.hint}</span>}</span>
                  {n === at && <CornerDownLeft className="size-3.5 shrink-0 text-faint" aria-hidden />}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
