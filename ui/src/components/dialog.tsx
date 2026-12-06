// A dialog over the page, a labelled checkbox, a labelled field: what the newer screens share.
import { X } from "lucide-react";
import React, { useEffect, useRef, type ReactNode } from "react";
import { cn, IconButton } from "../ui";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Keep Tab inside `box` while it is open, and give focus back to what had it when it closes (WCAG 2.4.3). */
export function useFocusTrap(box: React.RefObject<HTMLElement | null>, onClose?: () => void) {
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const el = box.current;
    (el?.querySelector<HTMLElement>("[data-autofocus]") ?? el?.querySelector<HTMLElement>(FOCUSABLE) ?? el)?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && onClose) { e.stopPropagation(); onClose(); return; }
      if (e.key !== "Tab" || !el) return;
      const items = [...el.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
      if (!items.length) return;
      const first = items[0]!, last = items[items.length - 1]!;
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("keydown", key); before?.focus?.(); };
  }, [box, onClose]);
}

export function Modal({ title, onClose, children, footer, wide }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  useFocusTrap(box, onClose);
  return (
    <div className="anim-fade fixed inset-0 z-50 flex items-end justify-center bg-black/30 backdrop-blur-[3px] sm:items-center sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={box} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}
        className={cn("glass-strong anim-rise flex max-h-[92vh] w-full flex-col overflow-hidden rounded-t-3xl border border-line outline-none sm:rounded-3xl", wide ? "sm:max-w-[780px]" : "sm:max-w-[580px]")}>
        <div className="flex h-14 shrink-0 items-center gap-2 border-b border-line px-5">
          <h2 className="min-w-0 flex-1 truncate text-[15px] font-semibold tracking-tight text-fg">{title}</h2>
          <IconButton label="Close" onClick={onClose}><X className="size-4" /></IconButton>
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-5 py-4">{children}</div>
        {footer && <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>}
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
