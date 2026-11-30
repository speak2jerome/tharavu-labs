// A dialog over the page, a labelled checkbox, a labelled field: what the newer screens share.
import { X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { cn, IconButton } from "../ui";

export function Modal({ title, onClose, children, footer, wide }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    box.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/45 sm:items-center sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={box} role="dialog" aria-modal="true" aria-label={title}
        className={cn("flex max-h-[92vh] w-full flex-col overflow-hidden rounded-t-xl border border-line-strong bg-raised shadow-2xl sm:rounded-xl", wide ? "sm:max-w-[760px]" : "sm:max-w-[560px]")}>
        <div className="flex h-12 shrink-0 items-center gap-2 border-b border-line px-4">
          <h2 className="min-w-0 flex-1 truncate text-[14px] font-semibold text-fg">{title}</h2>
          <IconButton label="Close" onClick={onClose}><X className="size-4" /></IconButton>
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-4 py-3">{children}</div>
        {footer && <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-sunken/50 px-4 py-2.5">{footer}</div>}
      </div>
    </div>
  );
}

export function Check({ checked, onChange, children, hint, disabled, indent }: {
  checked: boolean; onChange: (v: boolean) => void; children: ReactNode; hint?: ReactNode; disabled?: boolean; indent?: boolean;
}) {
  return (
    <label className={cn("flex cursor-pointer items-start gap-2 rounded-md px-1.5 py-1 hover:bg-sunken", disabled && "cursor-default opacity-55", indent && "ml-6")}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="mt-[3px] size-3.5 shrink-0 accent-[var(--color-accent)]" />
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] leading-snug text-fg">{children}</span>
        {hint && <span className="block text-[11.5px] leading-snug text-faint">{hint}</span>}
      </span>
    </label>
  );
}

export function Radio({ checked, onChange, children, hint, name }: { checked: boolean; onChange: () => void; children: ReactNode; hint?: ReactNode; name: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 rounded-md px-1.5 py-1 hover:bg-sunken">
      <input type="radio" name={name} checked={checked} onChange={onChange} className="mt-[3px] size-3.5 shrink-0 accent-[var(--color-accent)]" />
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] leading-snug text-fg">{children}</span>
        {hint && <span className="block text-[11.5px] leading-snug text-faint">{hint}</span>}
      </span>
    </label>
  );
}

/** A label above a control, with an optional line of help under it. */
export function Field({ label, help, children, className }: { label: string; help?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={cn("block", className)}>
      <span className="mb-0.5 block text-[12px] font-medium text-muted">{label}</span>
      {children}
      {help && <span className="mt-0.5 block text-[11.5px] leading-snug text-faint">{help}</span>}
    </label>
  );
}

/** US dollars for reading: $0.0042, $1.27, $1,240. */
export function fmtUsd(n: number | null | undefined): string {
  if (n == null) return "";
  if (n === 0) return "$0";
  if (n < 0.01) return `$${n.toFixed(4)}`;
  if (n < 100) return `$${n.toFixed(2)}`;
  return `$${Math.round(n).toLocaleString("en-US")}`;
}
