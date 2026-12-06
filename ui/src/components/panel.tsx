// What every side panel shares: loading data, the header strip, error text.
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ApiError } from "../api";

export const errText = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; error: string | null; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setLoading(true);
    fn().then((d) => { if (live) { setData(d); setError(null); } }, (e) => { if (live) setError(errText(e)); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, error, loading, reload: useCallback(() => setTick((t) => t + 1), []) };
}

export function PanelHeader({ title, children }: { title: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex h-12 shrink-0 items-center gap-1 border-b border-line px-3.5">
      <h2 className="min-w-0 flex-1 truncate text-[14px] font-semibold tracking-tight text-fg">{title}</h2>
      {children}
    </div>
  );
}

/** A short explanation at the top of a panel: what this is and why it matters. */
export function PanelNote({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-3 mt-3 flex items-start gap-2 rounded-xl border border-line bg-sunken px-3 py-2 text-[12px] leading-snug text-muted">
      {icon && <span className="mt-0.5 shrink-0 text-accent">{icon}</span>}
      <span className="min-w-0">{children}</span>
    </div>
  );
}
