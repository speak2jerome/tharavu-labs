// Small shared pieces: class joining, formatters, buttons, badges, spinner, and the open/closed state of details.
import { Loader2 } from "lucide-react";
import { createContext, useContext, useState, type ButtonHTMLAttributes, type ReactNode } from "react";

export const cn = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

/** Whether details (thinking, commands, output) start open. `version` changes on "expand all" / "collapse all",
 *  which resets what the reader opened or closed by hand. */
export type DetailMode = { open: boolean; version: number };
export const DetailContext = createContext<DetailMode>({ open: false, version: 0 });

/** Open/closed state of one detail: follows the default until the reader toggles it. */
export function useDetail(): [boolean, () => void] {
  const mode = useContext(DetailContext);
  const [own, setOwn] = useState<{ v: number; open: boolean } | null>(null);
  const open = own && own.v === mode.version ? own.open : mode.open;
  return [open, () => setOwn({ v: mode.version, open: !open })];
}

/** 75 -> "1:15", 3725 -> "1:02:05". For a running clock. */
export function fmtClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds)), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  const two = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

/** A moment for reading: "today 09:00", "tomorrow 09:00", "Mon 7 Dec 09:00". */
export function fmtWhen(epoch: number | null | undefined): string {
  if (!epoch) return "";
  const d = new Date(epoch * 1000), now = new Date();
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(d) - day(now)) / 86400000);
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (diff === 0) return `today ${time}`;
  if (diff === 1) return `tomorrow ${time}`;
  if (diff === -1) return `yesterday ${time}`;
  return `${d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} ${time}`;
}

/** A text field without a width (give it one), and the usual full-width one. */
export const fieldCls = "h-9 rounded-xl border border-line-strong bg-surface px-3 text-[13px] text-fg shadow-[inset_0_1px_2px_rgb(0_0_0/0.04)] outline-none placeholder:text-faint focus:border-accent focus:ring-4 focus:ring-accent/15 disabled:opacity-60";
export const inputCls = `${fieldCls} w-full`;

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-1.5 flex items-center gap-2">
      <h3 className="min-w-0 flex-1 text-[11.5px] font-semibold uppercase tracking-[0.06em] text-faint">{children}</h3>
      {action}
    </div>
  );
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)}
      className={cn("relative h-6 w-10 shrink-0 rounded-full transition-colors disabled:opacity-50", checked ? "bg-accent" : "bg-line-strong")}>
      <span className={cn("absolute top-0.5 size-5 rounded-full bg-white shadow-md transition-all duration-200", checked ? "left-[18px]" : "left-0.5")} />
    </button>
  );
}

export function fmtBytes(n: number | null | undefined): string {
  if (n == null) return "";
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB"];
  let v = n / 1024, i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
}

export function fmtDuration(seconds: number): string {
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  const m = Math.floor(seconds / 60), s = Math.round(seconds % 60);
  return m < 60 ? `${m} min ${s} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

export function fmtAge(epoch: number): string {
  const s = Date.now() / 1000 - epoch;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export const fmtInt = (n: number | null | undefined) => (n == null ? "" : n.toLocaleString("en-US"));

export function fmtTokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "outline" | "danger"; size?: "sm" | "md"; busy?: boolean };

export function Button({ variant = "outline", size = "md", busy, className, children, disabled, ...rest }: BtnProps) {
  return (
    <button
      {...rest}
      disabled={disabled || busy}
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-xl font-medium whitespace-nowrap active:scale-[0.98] disabled:opacity-50 disabled:active:scale-100",
        size === "sm" ? "h-8 px-3 text-[12.5px]" : "h-9 px-3.5 text-[13px]",
        variant === "primary" && "bg-accent text-accent-fg shadow-[0_1px_2px_rgb(0_0_0/0.12),inset_0_1px_0_rgb(255_255_255/0.18)] hover:brightness-110",
        variant === "outline" && "border border-line-strong bg-surface text-fg shadow-[0_1px_2px_rgb(0_0_0/0.04)] hover:border-accent/50 hover:bg-raised",
        variant === "ghost" && "text-muted hover:bg-sunken hover:text-fg",
        variant === "danger" && "border border-err/40 text-err hover:bg-err-soft",
        className,
      )}
    >
      {busy && <Loader2 className="size-3.5 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function IconButton({ label, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      {...rest}
      aria-label={label}
      title={label}
      className={cn("inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-sunken hover:text-fg active:scale-95 disabled:opacity-40", className)}
    >
      {children}
    </button>
  );
}

const TONES = {
  neutral: "bg-sunken text-muted border-line",
  ok: "bg-ok-soft text-ok border-ok/25",
  warn: "bg-warn-soft text-warn border-warn/25",
  err: "bg-err-soft text-err border-err/25",
  info: "bg-info-soft text-info border-info/25",
  accent: "bg-accent-soft text-accent border-accent/25",
} as const;

export function Badge({ tone = "neutral", children, className }: { tone?: keyof typeof TONES; children: ReactNode; className?: string }) {
  return <span className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-px text-[11px] font-medium leading-4", TONES[tone], className)}>{children}</span>;
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("size-3.5 animate-spin text-muted", className)} aria-label="Working" />;
}

export function Dot({ tone }: { tone: "ok" | "warn" | "err" | "idle" | "busy" }) {
  return (
    <span
      aria-hidden
      className={cn(
        "inline-block size-2 shrink-0 rounded-full",
        tone === "ok" && "bg-ok",
        tone === "warn" && "bg-warn",
        tone === "err" && "bg-err",
        tone === "idle" && "bg-faint",
        tone === "busy" && "animate-pulse bg-accent",
      )}
    />
  );
}

export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
      {icon && <div className="text-faint">{icon}</div>}
      <div className="text-[13px] font-medium text-fg">{title}</div>
      {children && <div className="max-w-xs text-[12.5px] leading-relaxed text-muted">{children}</div>}
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return <div role="alert" className="anim-fade rounded-xl border border-err/30 bg-err-soft px-3 py-2 text-[12.5px] text-err">{children}</div>;
}
