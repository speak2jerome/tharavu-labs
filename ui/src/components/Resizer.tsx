// A side panel's width: dragged with the mouse, nudged with the arrow keys, remembered between visits.
import { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "../ui";

export function usePanelWidth(key: string, initial: number, min: number, max: number): [number, (w: number) => void] {
  const [w, setW] = useState(() => {
    const v = Number(localStorage.getItem(key));
    return v >= min && v <= max ? v : initial;
  });
  const set = useCallback((x: number) => {
    const c = Math.round(Math.min(max, Math.max(min, x)));
    setW(c);
    localStorage.setItem(key, String(c));
  }, [key, min, max]);
  // A window that is narrow for a moment shows the panel narrower; it does not overwrite the width that was chosen.
  return [Math.max(min, Math.min(w, max)), set];
}

const COLLAPSE_AT = 70;      // dragged this far below the smallest width, the panel closes

/** The handle between a side panel and the chat. `side` says where the panel is: a "left" panel grows when the
 *  handle moves right, a "right" panel when it moves left. Double-click restores the default width. */
export function Resizer({ side, width, setWidth, min, max, initial, onCollapse, label }: {
  side: "left" | "right"; width: number; setWidth: (w: number) => void; min: number; max: number; initial: number;
  onCollapse: () => void; label: string;
}) {
  const [drag, setDrag] = useState(false);
  const start = useRef({ x: 0, w: 0 });
  useEffect(() => {
    if (!drag) return;
    const { userSelect, cursor } = document.body.style;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    return () => { document.body.style.userSelect = userSelect; document.body.style.cursor = cursor; };
  }, [drag]);
  const sign = side === "left" ? 1 : -1;
  return (
    <div
      role="separator" aria-orientation="vertical" aria-label={label} aria-valuenow={width} aria-valuemin={min} aria-valuemax={max} tabIndex={0}
      title="Drag to resize · double-click to reset"
      onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); start.current = { x: e.clientX, w: width }; setDrag(true); }}
      onPointerMove={(e) => {
        if (!drag) return;
        const next = start.current.w + sign * (e.clientX - start.current.x);
        if (next < min - COLLAPSE_AT) { setDrag(false); onCollapse(); } else setWidth(next);
      }}
      onPointerUp={(e) => { e.currentTarget.releasePointerCapture(e.pointerId); setDrag(false); }}
      onPointerCancel={() => setDrag(false)}
      onDoubleClick={() => setWidth(initial)}
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft") { e.preventDefault(); setWidth(width - sign * 24); }
        else if (e.key === "ArrowRight") { e.preventDefault(); setWidth(width + sign * 24); }
        else if (e.key === "Home") { e.preventDefault(); setWidth(min); }
        else if (e.key === "End") { e.preventDefault(); setWidth(max); }
        else if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); onCollapse(); }
      }}
      className="group relative z-20 -mx-[3px] w-[7px] shrink-0 cursor-col-resize touch-none outline-none"
    >
      <span className={cn("absolute inset-y-0 left-[3px] w-px transition-[background-color,width,left] duration-100",
        drag ? "left-[2px] w-[3px] bg-accent" : "bg-line group-hover:left-[2px] group-hover:w-[3px] group-hover:bg-accent group-focus-visible:left-[2px] group-focus-visible:w-[3px] group-focus-visible:bg-accent")} />
    </div>
  );
}
