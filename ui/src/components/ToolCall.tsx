import { AlertCircle, Bot, Check, ChevronRight, Database, FileDiff, FilePlus2, FileText, ListChecks, Search, Square, Terminal, Wrench } from "lucide-react";
import { memo, useEffect, useMemo, useState, type ReactNode } from "react";
import { parseDaChain, parseDaCommand, parseDaOutputs, type DaCommand, type DaOutput } from "../da";
import { partialArgs, toolState, type Block } from "../events";
import { cn, fmtDuration, Spinner, useDetail } from "../ui";
import { DataTable } from "./DataTable";
import { Code, languageFor, Markdown } from "./Markdown";

type State = ReturnType<typeof toolState>;
const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);
const pick = (a: Record<string, unknown>, ...keys: string[]) => keys.map((k) => str(a[k])).find((v) => v !== undefined);

function useElapsed(b: Block, running: boolean): number {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setNow(Date.now() / 1000), 500);
    return () => clearInterval(id);
  }, [running]);
  const end = b.result?.t ?? (running ? now : b.endedAt ?? b.startedAt);
  return Math.max(0, end - b.startedAt);
}

function StatusMark({ state }: { state: State }) {
  if (state === "writing" || state === "running") return <Spinner className="text-accent" />;
  if (state === "error") return <AlertCircle className="size-3.5 text-err" aria-label="Failed" />;
  if (state === "stopped") return <Square className="size-3 text-faint" aria-label="Stopped" />;
  return <Check className="size-3.5 text-ok" aria-label="Done" />;
}

/** Long output is clipped to a few lines with a control to show the rest. */
function Clip({ text, lines = 12, children }: { text: string; lines?: number; children: (shown: string) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const all = useMemo(() => text.replace(/\n+$/, "").split("\n"), [text]);
  const over = all.length > lines + 3;
  const shown = open || !over ? all.join("\n") : all.slice(0, lines).join("\n");
  return (
    <div>
      {children(shown)}
      {over && (
        <button type="button" onClick={() => setOpen(!open)} className="mt-1 text-[12px] font-medium text-accent hover:underline">
          {open ? "Show less" : `Show all ${all.length.toLocaleString()} lines`}
        </button>
      )}
    </div>
  );
}

function Output({ text, error }: { text: string; error?: boolean }) {
  if (!text.trim()) return <div className="text-[12px] italic text-faint">No output</div>;
  return (
    <Clip text={text}>
      {(shown) => (
        <pre className={cn("m-0 overflow-x-auto whitespace-pre-wrap break-words rounded-md border px-3 py-2 font-mono text-[12.5px] leading-[1.55]",
          error ? "border-err/30 bg-err-soft text-err" : "border-line bg-code text-fg")}>{shown}</pre>
      )}
    </Clip>
  );
}

function Chip({ children, onClick, title }: { children: ReactNode; onClick?: () => void; title?: string }) {
  const cls = "inline-flex max-w-full items-center gap-1 truncate rounded border border-line bg-sunken px-1.5 py-0.5 font-mono text-[11.5px] text-fg";
  return onClick
    ? <button type="button" title={title} onClick={onClick} className={cn(cls, "hover:border-accent hover:text-accent")}>{children}</button>
    : <span title={title} className={cls}>{children}</span>;
}

/** What a `da` call was asked: its query as code, or its arguments. */
function DaAsk({ cmd }: { cmd: DaCommand }) {
  if (cmd.sql) {
    return <Code code={cmd.sql} language={cmd.name === "pull" && cmd.sql.trim().startsWith("{") ? "json" : "sql"}
      label={cmd.name === "pull" ? `query sent to ${cmd.conn ?? "the source"}` : cmd.name === "pbi dax" ? "DAX" : "DuckDB SQL"} maxHeight={260} wrap />;
  }
  return cmd.args ? <div className="font-mono text-[12.5px] text-muted">{cmd.args}</div> : null;
}

/** What a `da` call answered: status line, table, text, notes, files, hint. */
function DaAnswer({ out, guide, onOpenFile }: { out: DaOutput; guide?: boolean; onOpenFile: (p: string) => void }) {
  return (
    <>
      <div className={cn("flex items-start gap-1.5 text-[12.5px]", out.ok ? "text-muted" : "text-err")}>
        {out.ok ? <Check className="mt-0.5 size-3.5 shrink-0 text-ok" /> : <AlertCircle className="mt-0.5 size-3.5 shrink-0" />}
        <span className="break-words">{out.summary}</span>
      </div>
      {out.table && <DataTable columns={out.table.columns} rows={out.table.rows} footer={out.table.more?.replace(/[()]/g, "")} dense />}
      {out.text && (guide ? <div className="rounded-md border border-line bg-surface px-3 py-2"><Markdown text={out.text} /></div> : <Output text={out.text} />)}
      {out.notes.map((n, i) => <div key={i} className="text-[12px] leading-snug text-muted"><span className="font-medium">Note:</span> {n}</div>)}
      {(out.saved.length > 0 || out.savedTable) && (
        <div className="flex flex-wrap items-center gap-1.5">
          {out.savedTable && <Chip title="Stored in the local cache"><Database className="size-3 text-accent" />{out.savedTable}</Chip>}
          {out.saved.map((p) => <Chip key={p} title="Open in Files" onClick={() => onOpenFile(p)}><FileText className="size-3 text-accent" />{p}</Chip>)}
        </div>
      )}
      {out.hint && <div className="rounded-md border border-info/25 bg-info-soft px-2.5 py-1.5 text-[12px] leading-snug text-info"><span className="font-semibold">Hint:</span> {out.hint}</div>}
      {out.attention.map((n, i) => (
        <div key={`a${i}`} className="rounded-md border border-warn/30 bg-warn-soft px-2.5 py-1.5 text-[12px] leading-snug text-warn">
          <span className="font-semibold">Told to the analyst:</span> {n}
        </div>
      ))}
    </>
  );
}

/** Output of a shell command that called `da` one or more times, part by part; raw when it is not `da` output. */
function DaAnswers({ text, error, onOpenFile }: { text: string; error?: boolean; onOpenFile: (p: string) => void }) {
  const outs = parseDaOutputs(text);
  if (!outs) return <Output text={text} error={error} />;
  return (
    <div className="space-y-3">
      {outs.lead && <Output text={outs.lead} />}
      {outs.parts.map((p, i) => <div key={i} className="space-y-2"><DaAnswer out={p} onOpenFile={onOpenFile} /></div>)}
      {outs.exit && <div className="text-[12px] text-faint">{outs.exit}</div>}
    </div>
  );
}

function DaBody({ cmd, command, block, onOpenFile }: { cmd: DaCommand; command: string; block: Block; onOpenFile: (p: string) => void }) {
  const outs = block.result ? parseDaOutputs(block.result.text) : null;
  const guide = /(^|\s)guide$/.test(cmd.name);
  return (
    <div className="space-y-2">
      <DaAsk cmd={cmd} />
      {block.result && !outs && <Output text={block.result.text} error={block.result.isError} />}
      {outs?.lead && <Output text={outs.lead} />}
      {outs?.parts.map((p, i) => <DaAnswer key={i} out={p} guide={guide} onOpenFile={onOpenFile} />)}
      {!block.result && command.includes("\n") && !cmd.sql && <Code code={command} language="bash" />}
    </div>
  );
}

/** Several `da` calls in one shell command: each call with its own answer. `&&` stops at the first failure, so
 *  answers pair with calls in order and later calls may have none. */
function DaChain({ cmds, block, onOpenFile }: { cmds: DaCommand[]; block: Block; onOpenFile: (p: string) => void }) {
  const outs = block.result ? parseDaOutputs(block.result.text) : null;
  return (
    <div className="space-y-3">
      {outs?.lead && <Output text={outs.lead} />}
      {cmds.map((cmd, i) => {
        const out = outs?.parts[i];
        return (
          <div key={i} className="space-y-2 border-l-2 border-line pl-3">
            <div className="font-mono text-[12px] font-medium text-fg"><span className="text-accent">da</span> {cmd.name}</div>
            <DaAsk cmd={cmd} />
            {out ? <DaAnswer out={out} guide={/(^|\s)guide$/.test(cmd.name)} onOpenFile={onOpenFile} />
              : block.result && outs && <div className="text-[12px] italic text-faint">Not run: an earlier call failed.</div>}
          </div>
        );
      })}
      {outs && outs.parts.slice(cmds.length).map((p, i) => <div key={`x${i}`} className="space-y-2"><DaAnswer out={p} onOpenFile={onOpenFile} /></div>)}
      {block.result && !outs && <Output text={block.result.text} error={block.result.isError} />}
    </div>
  );
}

function DiffView({ before, after }: { before: string; after: string }) {
  const rows = [...before.split("\n").map((l) => ["-", l] as const), ...after.split("\n").map((l) => ["+", l] as const)];
  return (
    <Clip text={rows.map(([s, l]) => s + l).join("\n")} lines={16}>
      {(shown) => (
        <pre className="m-0 overflow-x-auto rounded-md border border-line bg-code py-1.5 font-mono text-[12.5px] leading-[1.55]">
          {shown.split("\n").map((l, i) => (
            <div key={i} className={cn("px-3", l.startsWith("-") ? "bg-err-soft text-err" : "bg-ok-soft text-ok")}>
              <span className="mr-2 select-none opacity-60">{l[0]}</span>{l.slice(1) || " "}
            </div>
          ))}
        </pre>
      )}
    </Clip>
  );
}

/** `outcome` is the one line a collapsed call shows: what came back, without opening it. */
type View = { icon: ReactNode; title: ReactNode; subtitle?: string; body: ReactNode; isDa?: boolean; outcome?: string };

const oneLine = (s: string, max = 140) => { const t = s.replace(/\s+/g, " ").trim(); return t.length > max ? t.slice(0, max - 1) + "…" : t; };

/** The line of a command's output worth showing when the call is collapsed. */
function outcomeOf(text: string | undefined, isError?: boolean): string | undefined {
  if (text === undefined) return undefined;
  const outs = parseDaOutputs(text);
  if (outs && outs.parts.length) {
    const bad = outs.parts.filter((p) => !p.ok);
    if (outs.parts.length === 1) return oneLine(outs.parts[0]!.summary);
    return bad.length ? `${bad.length} of ${outs.parts.length} failed: ${oneLine(bad[0]!.summary, 90)}` : `${outs.parts.length} calls: ${oneLine(outs.parts[outs.parts.length - 1]!.summary, 90)}`;
  }
  const lines = text.split("\n").map((l) => l.trim()).filter((l) => l && !/^Command exited with code \d+$/.test(l));
  if (!lines.length) return "no output";
  const line = isError ? lines.find((l) => /error|exception|traceback|failed|denied|not found/i.test(l)) ?? lines[lines.length - 1]! : lines[lines.length - 1]!;
  return oneLine(line) + (lines.length > 1 ? `  (+${lines.length - 1} lines)` : "");
}

function describe(block: Block, args: Record<string, unknown>, onOpenFile: (p: string) => void): View {
  const name = (block.name ?? "tool").toLowerCase();
  const command = pick(args, "command", "cmd", "script");
  const path = pick(args, "path", "file_path", "filePath", "filename", "file", "absolute_path");
  const result = block.result;

  if (command !== undefined || /^(bash|shell|run_shell_command|execute_command|terminal)$/.test(name)) {
    const c = command ?? "";
    const outcome = outcomeOf(result?.text, result?.isError);
    const chain = parseDaChain(c);
    if (chain) {
      return { icon: <Database className="size-3.5" />, isDa: true, title: <><span className="text-accent">da</span> × {chain.length}</>, outcome,
               subtitle: chain.map((x) => x.name).join(" · "), body: <DaChain cmds={chain} block={block} onOpenFile={onOpenFile} /> };
    }
    const da = parseDaCommand(c);
    if (da) {
      return { icon: <Database className="size-3.5" />, isDa: true, title: <><span className="text-accent">da</span> {da.name}</>, outcome,
               subtitle: da.sql ? oneLine((da.conn ? `${da.conn}: ` : "") + da.sql, 200) : da.args, body: <DaBody cmd={da} command={c} block={block} onOpenFile={onOpenFile} /> };
    }
    const first = c.split("\n")[0] ?? "";
    const short = !c.includes("\n") && c.length <= 90;           // the header already shows a short command in full
    const callsDa = /(^|[\s;&|(])da\s/.test(c);                    // a loop or pipeline around `da`: its output is still `da` output
    return {
      icon: <Terminal className="size-3.5" />, title: "Shell", outcome, subtitle: first.length > 110 ? first.slice(0, 107) + "…" : first,
      body: !short || result ? (
        <div className="space-y-2">{!short && <Code code={c || "…"} language="bash" maxHeight={240} wrap />}
          {result && (callsDa ? <DaAnswers text={result.text} error={result.isError} onOpenFile={onOpenFile} /> : <Output text={result.text} error={result.isError} />)}</div>
      ) : null,
    };
  }
  const edits = Array.isArray(args.edits) ? (args.edits as Record<string, unknown>[]) : null;
  const oldText = pick(args, "oldText", "old_string", "old_str", "old", "search");
  const newText = pick(args, "newText", "new_string", "new_str", "new", "replace");
  if (edits || oldText !== undefined || /edit|replace|patch/.test(name)) {
    const pairs = edits ? edits.map((e) => [pick(e, "oldText", "old_string", "old") ?? "", pick(e, "newText", "new_string", "new") ?? ""] as const)
      : [[oldText ?? "", newText ?? ""] as const];
    return {
      icon: <FileDiff className="size-3.5" />, title: "Edit", subtitle: path,
      outcome: result ? (result.isError ? oneLine(result.text) : `${pairs.length} change${pairs.length === 1 ? "" : "s"}`) : undefined,
      body: <div className="space-y-2">{pairs.map(([a, b], i) => <DiffView key={i} before={a} after={b} />)}
        {result && (result.isError || /error|not found|failed/i.test(result.text.slice(0, 200))) && <Output text={result.text} error />}</div>,
    };
  }
  const content = pick(args, "content", "contents", "text", "file_text");
  if (content !== undefined && path !== undefined) {
    return {
      icon: <FilePlus2 className="size-3.5" />, title: "Write", subtitle: path,
      outcome: result ? (result.isError ? oneLine(result.text) : `${content.split("\n").length} lines`) : undefined,
      body: <div className="space-y-2">
        <Clip text={content} lines={18}>{(shown) => <Code code={shown} language={languageFor(path)} />}</Clip>
        {result && /error|failed|denied/i.test(result.text.slice(0, 200)) && <Output text={result.text} error />}
      </div>,
    };
  }
  if (/^(read|view|cat|read_file|read_many_files)$/.test(name) || (path !== undefined && Object.keys(args).length <= 3 && /read|view|open/.test(name))) {
    return { icon: <FileText className="size-3.5" />, title: "Read", subtitle: path,
             outcome: result ? (result.isError ? oneLine(result.text) : `${result.text.split("\n").length} lines`) : undefined,
             body: result ? <Clip text={result.text} lines={10}>{(shown) => <Code code={shown} language={path ? languageFor(path) : undefined} />}</Clip> : null };
  }
  if (/grep|glob|find|search|^ls$|list/.test(name)) {
    const what = pick(args, "pattern", "query", "glob", "regex") ?? path ?? "";
    return { icon: <Search className="size-3.5" />, title: block.name ?? "Search", subtitle: what, outcome: outcomeOf(result?.text, result?.isError),
             body: result ? <Output text={result.text} /> : null };
  }
  if (/todo/.test(name) && Array.isArray(args.todos)) {
    const todos = args.todos as Record<string, unknown>[];
    return { icon: <ListChecks className="size-3.5" />, title: "Plan", subtitle: `${todos.length} steps`,
      body: <ul className="space-y-1 text-[13px]">{todos.map((t, i) => {
        const st = str(t.status) ?? "pending";
        return <li key={i} className={cn("flex gap-2", st === "completed" && "text-muted line-through")}>
          <span className="mt-0.5 w-3 shrink-0 text-center text-faint">{st === "completed" ? "✓" : st === "in_progress" ? "▸" : "○"}</span>{str(t.content) ?? str(t.title) ?? ""}</li>;
      })}</ul> };
  }
  if (/^(task|agent|subagent|delegate)/.test(name)) {
    return { icon: <Bot className="size-3.5" />, title: "Sub-agent", subtitle: pick(args, "description", "subagent_type", "agent"),
      body: <div className="space-y-2">{pick(args, "prompt") && <Output text={pick(args, "prompt")!} />}{result && <Output text={result.text} error={result.isError} />}</div> };
  }
  return {
    icon: <Wrench className="size-3.5" />, title: block.name ?? "Tool", subtitle: undefined, outcome: outcomeOf(result?.text, result?.isError),
    body: <div className="space-y-2">
      <Code code={Object.keys(args).length ? JSON.stringify(args, null, 2) : block.text || "{}"} language="json" maxHeight={240} />
      {result && <Output text={result.text} error={result.isError} />}
    </div>,
  };
}

/** One step of the analyst's work as a single line: what was run and what came back. The command, the code and
 *  the full output are behind the line (closed until the reader opens it, or until "expand details" is on). */
export const ToolCall = memo(function ToolCall({ block, turnEnded, onOpenFile }: { block: Block; turnEnded: boolean; onOpenFile: (p: string) => void }) {
  const args = useMemo(() => partialArgs(block.text), [block.text]);
  const state = toolState(block, turnEnded);
  const busy = state === "writing" || state === "running";
  const elapsed = useElapsed(block, busy);
  const [open, toggle] = useDetail();
  const view = describe(block, args, onOpenFile);
  const canOpen = !!view.body;
  return (
    <div className={cn(open && "bg-surface")}>
      <button type="button" onClick={toggle} aria-expanded={open} disabled={!canOpen}
        className="flex w-full items-center gap-2 px-2.5 py-[5px] text-left hover:bg-sunken/70 disabled:cursor-default">
        <ChevronRight className={cn("size-3 shrink-0 text-faint transition-transform", open && "rotate-90", !canOpen && "invisible")} />
        <span className={cn("shrink-0", view.isDa ? "text-accent" : "text-muted")}>{view.icon}</span>
        <span className="shrink-0 font-mono text-[12.5px] font-medium text-fg">{view.title}</span>
        <span className="flex min-w-0 flex-1 items-baseline gap-2">
          {view.subtitle && <span className="min-w-0 shrink truncate font-mono text-[12px] text-muted">{view.subtitle}</span>}
          {!open && view.outcome && (
            <span className={cn("min-w-[30%] flex-1 truncate text-right text-[12px]", state === "error" ? "text-err" : "text-faint")} title={view.outcome}>{view.outcome}</span>
          )}
        </span>
        <span className="flex shrink-0 items-center gap-1.5">
          {state === "writing" && <span className="text-[11.5px] text-accent">writing</span>}
          {state === "stopped" && <span className="text-[11.5px] text-faint">stopped</span>}
          {elapsed >= 1 && <span className="font-mono text-[11.5px] tabular-nums text-faint">{fmtDuration(elapsed)}</span>}
          <StatusMark state={state} />
        </span>
      </button>
      {open && view.body && <div className="border-t border-line/70 px-3 pb-3 pt-2.5 pl-[30px]">{view.body}</div>}
    </div>
  );
});
