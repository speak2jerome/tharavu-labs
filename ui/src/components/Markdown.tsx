import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import css from "highlight.js/lib/languages/css";
import diff from "highlight.js/lib/languages/diff";
import ini from "highlight.js/lib/languages/ini";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import markdown from "highlight.js/lib/languages/markdown";
import python from "highlight.js/lib/languages/python";
import r from "highlight.js/lib/languages/r";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";
import { Check, Copy, FolderOpen, ImageOff } from "lucide-react";
import { Children, createContext, isValidElement, memo, useContext, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api } from "../api";
import { isNumeric } from "../da";
import { cn } from "../ui";

const LANGS: Record<string, Parameters<typeof hljs.registerLanguage>[1]> = {
  bash, css, diff, ini, javascript, json, markdown, python, r, sql, typescript, xml, yaml,
};
for (const [name, lang] of Object.entries(LANGS)) hljs.registerLanguage(name, lang);
const ALIAS: Record<string, string> = { sh: "bash", shell: "bash", zsh: "bash", py: "python", js: "javascript", ts: "typescript",
  tsx: "typescript", jsx: "javascript", html: "xml", yml: "yaml", toml: "ini", tsql: "sql", duckdb: "sql", cql: "sql", md: "markdown", text: "" };

export function languageFor(path: string): string {
  const ext = path.split(".").pop()?.toLowerCase() ?? "";
  return ({ py: "python", sql: "sql", json: "json", jsonl: "json", md: "markdown", sh: "bash", js: "javascript", ts: "typescript",
    tsx: "typescript", yaml: "yaml", yml: "yaml", toml: "ini", ini: "ini", html: "xml", xml: "xml", css: "css", r: "r", diff: "diff" } as Record<string, string>)[ext] ?? "";
}

export function highlight(code: string, language?: string): string | null {
  const lang = language ? (ALIAS[language.toLowerCase()] ?? language.toLowerCase()) : "";
  if (!lang || !hljs.getLanguage(lang) || code.length > 60_000) return null;
  try { return hljs.highlight(code, { language: lang, ignoreIllegals: true }).value; } catch { return null; }
}

export function CopyButton({ text, className }: { text: string; className?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      aria-label="Copy"
      title="Copy"
      onClick={() => { void navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1200); }); }}
      className={cn("inline-flex size-6 items-center justify-center rounded text-faint hover:bg-sunken hover:text-fg", className)}
    >
      {done ? <Check className="size-3.5 text-ok" /> : <Copy className="size-3.5" />}
    </button>
  );
}

/** A block of code: highlighted when the language is known, with a copy button. `wrap` is for prose-like output. */
export const Code = memo(function Code({ code, language, label, wrap, className, maxHeight }: {
  code: string; language?: string; label?: ReactNode; wrap?: boolean; className?: string; maxHeight?: number;
}) {
  const html = useMemo(() => highlight(code, language), [code, language]);
  return (
    <div className={cn("group/code relative overflow-hidden rounded-md border border-line bg-code", className)}>
      {label && <div className="border-b border-line px-3 py-1 font-mono text-[11px] text-faint">{label}</div>}
      <CopyButton text={code} className="touch-show absolute right-1.5 top-1.5 opacity-0 transition-opacity focus:opacity-100 group-hover/code:opacity-100" />
      <pre
        className={cn("m-0 overflow-auto px-3 py-2 font-mono text-[12.5px] leading-[1.55]", wrap ? "whitespace-pre-wrap break-words" : "whitespace-pre")}
        style={maxHeight ? { maxHeight } : undefined}
      >
        {html ? <code dangerouslySetInnerHTML={{ __html: html }} /> : <code>{code}</code>}
      </pre>
    </div>
  );
});

/** What a picture or a file link inside an answer can do: enlarge, or open in the Files panel. */
export const MarkdownActions = createContext<{ onZoom?: (path: string) => void; onOpenFile?: (path: string) => void }>({});

/** A path inside the workspace as the analyst writes it (`outputs/a.png`, `./outputs/a.png`, `/workspace/outputs/a.png`),
 *  or null for anything else. Pictures from elsewhere are never loaded: a URL in model output could carry data out. */
export function workspacePath(src: string | undefined): string | null {
  if (!src) return null;
  let s = src.trim();
  try { s = decodeURIComponent(s); } catch { /* keep as written */ }
  if (/^[a-z][a-z0-9+.-]*:/i.test(s) || s.startsWith("//")) return null;          // http:, data:, file: …
  s = s.replace(/^\/workspace\//, "").replace(/^\.\//, "").replace(/^\/+/, "");
  if (!s || s.split("/").includes("..")) return null;
  return s;
}

/** The workspace pictures an answer embeds, so they are not shown a second time under it. */
export function embeddedImages(markdown: string): string[] {
  const out: string[] = [];
  for (const m of markdown.matchAll(/!\[[^\]]*\]\(\s*<?([^)>\s]+)>?(?:\s+"[^"]*")?\s*\)/g)) {
    const p = workspacePath(m[1]);
    if (p) out.push(p);
  }
  return out;
}

function Figure({ src, alt }: { src?: string; alt?: string }) {
  const { onZoom, onOpenFile } = useContext(MarkdownActions);
  const [failed, setFailed] = useState(false);
  const path = workspacePath(src);
  if (!path) {
    return <span className="my-2 flex items-center gap-1.5 rounded-md border border-line bg-sunken px-2.5 py-1.5 text-[12.5px] text-muted">
      <ImageOff className="size-3.5 shrink-0" />A picture from outside the workspace is not loaded{alt ? `: ${alt}` : ""}</span>;
  }
  if (failed) {
    return <span className="my-2 flex items-center gap-1.5 rounded-md border border-line bg-sunken px-2.5 py-1.5 text-[12.5px] text-muted">
      <ImageOff className="size-3.5 shrink-0" />{alt || "Picture"}: <span className="font-mono">{path}</span> is not in the workspace</span>;
  }
  return (
    <span className="figure my-3 block overflow-hidden rounded-lg border border-line bg-surface">
      <button type="button" onClick={() => onZoom?.(path)} title="Enlarge" className="block w-full bg-white">
        <img src={api.rawUrl(path)} alt={alt ?? ""} loading="lazy" onError={() => setFailed(true)} className="mx-auto block max-h-[460px] w-auto max-w-full" />
      </button>
      <span className="flex items-center gap-2 border-t border-line px-3 py-1.5 text-[12.5px] leading-snug text-muted">
        <span className="min-w-0 flex-1">{alt || path}</span>
        {onOpenFile && <button type="button" onClick={() => onOpenFile(path)} title={`Open ${path} in Files`} aria-label={`Open ${path} in Files`}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded text-faint hover:bg-sunken hover:text-fg"><FolderOpen className="size-3.5" /></button>}
      </span>
    </span>
  );
}

/** A table the reader can take with them: one click copies it so that it pastes into a spreadsheet as cells.
 *  Columns that hold only numbers are right-aligned in tabular figures, whatever the Markdown said. */
function TableBlock({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLTableElement>(null);
  const [done, setDone] = useState(false);
  useLayoutEffect(() => {
    const t = ref.current;
    if (!t) return;
    const body = [...t.querySelectorAll("tbody tr")].map((r) => [...r.children] as HTMLElement[]);
    const cols = Math.max(0, ...body.map((r) => r.length));
    for (let c = 0; c < cols; c++) {
      const cells = body.map((r) => r[c]).filter((x): x is HTMLElement => !!x);
      const filled = cells.filter((x) => (x.textContent ?? "").trim() !== "" && !/^[-–—]$/.test((x.textContent ?? "").trim()));
      const num = filled.length > 0 && filled.every((x) => isNumeric((x.textContent ?? "").replace(/[₹$€£]|\s|pp$|x$/g, "")));
      const head = t.querySelector(`thead tr`)?.children[c] as HTMLElement | undefined;
      [...cells, ...(head ? [head] : [])].forEach((x) => x.classList.toggle("num", num));
    }
  });
  const copy = () => {
    const t = ref.current;
    if (!t) return;
    const rows = [...t.querySelectorAll("tr")].map((r) => [...r.children].map((c) => (c.textContent ?? "").replace(/\s+/g, " ").trim()).join("\t"));
    void navigator.clipboard.writeText(rows.join("\n")).then(() => { setDone(true); setTimeout(() => setDone(false), 1400); });
  };
  return (
    <div className="table-block group/table">
      <div className="table-wrap"><table ref={ref}>{children}</table></div>
      <button type="button" onClick={copy} title="Copy the table (pastes into a spreadsheet as cells)"
        className="table-copy touch-show opacity-0 transition-opacity focus:opacity-100 group-hover/table:opacity-100">
        {done ? <><Check className="size-3 text-ok" />Copied</> : <><Copy className="size-3" />Copy table</>}
      </button>
    </div>
  );
}

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement(node)) return textOf((node.props as { children?: ReactNode }).children);
  return "";
}

/** `> **Note:** …` reads as a callout; the first word picks its tone. */
function Callout({ children }: { children: ReactNode }) {
  const lead = textOf(Children.toArray(children)).trim().slice(0, 24).toLowerCase();
  const tone = /^(note|caveat|warning|caution|limit|assumption)/.test(lead) ? "warn" : /^(finding|insight|key|result|answer|takeaway|bottom line)/.test(lead) ? "accent" : "plain";
  return <blockquote className={`callout callout-${tone}`}>{children}</blockquote>;
}

/** Markdown from the agent. Raw HTML is not rendered (react-markdown's default), so model output cannot inject markup.
 *  `answer` gives the first paragraph the weight of a headline: the finding comes first. */
export const Markdown = memo(function Markdown({ text, streaming, answer }: { text: string; streaming?: boolean; answer?: boolean }) {
  return (
    <div className={cn("md", answer && "md-answer", streaming && "caret")}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          pre: ({ children }) => <>{children}</>,
          code({ className, children }) {
            const raw = String(children ?? "");
            const lang = /language-([\w-]+)/.exec(className ?? "")?.[1];
            if (!lang && !raw.includes("\n")) return <code>{children}</code>;
            return <Code code={raw.replace(/\n$/, "")} language={lang} label={lang} className="my-2.5" />;
          },
          table: ({ children }) => <TableBlock>{children}</TableBlock>,
          img: ({ src, alt }) => <Figure src={typeof src === "string" ? src : undefined} alt={alt} />,
          blockquote: ({ children }) => <Callout>{children}</Callout>,
          a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});
