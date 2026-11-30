// A phone, or a very narrow window. There the Studio is one column: the conversations list and the panels lie
// over the chat, and the phone's Back button closes them instead of leaving the page.
import { useEffect, useRef, useState } from "react";

export const NARROW = 760;      // px; below this width the layout is one column

const query = `(max-width: ${NARROW - 1}px)`;

export function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => typeof matchMedia === "function" && matchMedia(query).matches);
  useEffect(() => {
    if (typeof matchMedia !== "function") return;
    const mq = matchMedia(query);
    const on = () => setNarrow(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return narrow;
}

// One history entry is pushed while something lies over the chat. Back pops it and closes the layer; closing the
// layer on screen pops the entry ourselves, and that pop must not be taken for a Back press.
let ownPops = 0;
const closers = new Set<() => void>();
if (typeof window !== "undefined") {
  window.addEventListener("popstate", () => {
    if (ownPops > 0) { ownPops--; return; }
    [...closers].forEach((close) => close());
  });
}

export function useBackCloses(open: boolean, close: () => void): void {
  const latest = useRef(close);
  latest.current = close;
  useEffect(() => {
    if (!open) return;
    let byBack = false;
    const closer = () => { byBack = true; latest.current(); };
    history.pushState({ layer: true }, "");
    closers.add(closer);
    return () => {
      closers.delete(closer);
      if (!byBack) { ownPops++; history.back(); }
    };
  }, [open]);
}
