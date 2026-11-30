// `da` is the agent's gateway command. Its output has a fixed shape (da_client/da.py `render`):
//
//   ok: <summary>            or   error: <message>
//   <free text>                   (guides, status)
//   col | col | col               (header, then rows)
//   (showing n of N rows)
//   note: … / table: cache.x / saved: path / hint: …
//
// This parser turns a shell command and its output into something the transcript can render as a card.

export type DaCommand = { name: string; args: string; sql?: string; conn?: string };
export type DaOutput = {
  ok: boolean;
  summary: string;
  text: string;
  table?: { columns: string[]; rows: string[][]; more?: string };
  notes: string[];
  saved: string[];
  savedTable?: string;
  hint?: string;
  attention: string[];     // what the gateway told the analyst on top of the answer (running long, repeating itself)
};

const TWO_WORD = new Set(["conn", "pbi", "model", "deck", "plan", "web", "skill", "schedule"]);

/** Split a shell command line into words, honouring quotes. Good enough for display; it is not a shell. */
export function shellWords(cmd: string): string[] {
  const out: string[] = [];
  let cur = "", quote = "", has = false;
  for (let i = 0; i < cmd.length; i++) {
    const c = cmd[i]!;
    if (quote) {
      if (c === quote) quote = "";
      else if (c === "\\" && quote === '"' && i + 1 < cmd.length && '"\\$`'.includes(cmd[i + 1]!)) cur += cmd[++i];
      else cur += c;
    } else if (c === '"' || c === "'") { quote = c; has = true; }
    else if (/\s/.test(c)) { if (has || cur) { out.push(cur); cur = ""; has = false; } }
    else cur += c;
  }
  if (has || cur) out.push(cur);
  return out;
}

/** Recognise `da …` (also after `cd … &&`, and with a heredoc body). Returns null for anything else. */
export function parseDaCommand(command: string): DaCommand | null {
  let c = command.trim();
  const and = c.match(/^(?:cd\s+\S+\s*&&\s*)+(.*)$/s);
  if (and) c = and[1]!.trim();
  if (!/^da(\s|$)/.test(c)) return null;
  // a heredoc carries the query on the following lines:  da sql <<'SQL' \n … \n SQL
  const here = c.match(/^([^\n]*?)<<-?\s*['"]?(\w+)['"]?[^\n]*\n([\s\S]*?)\n?\2\s*$/);
  const head = here ? here[1]!.trim() : c.split("\n")[0]!.trim();
  const body = here ? here[3]! : undefined;
  if (!here && /[|;&]/.test(c.replace(/"[^"]*"|'[^']*'/g, ""))) {
    // piped or chained: still a da call, but the tail is not ours to interpret
  }
  const words = shellWords(head).slice(1);
  if (words.length === 0) return { name: "help", args: "" };
  const two = TWO_WORD.has(words[0]!) && words[1] && !words[1].startsWith("-");
  const name = two ? `${words[0]} ${words[1]}` : words[0]!;
  const rest = words.slice(two ? 2 : 1);
  const out: DaCommand = { name, args: rest.join(" ") };
  const positional = rest.filter((w, i) => !w.startsWith("-") && !(i > 0 && /^--(as|ttl|max-rows|save-as|out|rows|to|like)$/.test(rest[i - 1]!)));
  if (name === "sql") out.sql = body ?? positional[0];
  if (name === "pull") { out.conn = positional[0]; out.sql = body ?? positional[1]; }
  if (name === "pbi dax") out.sql = body ?? positional[0];
  return out;
}

/** Split a shell command into its top-level statements. Quotes may span lines; a heredoc stays with its command;
 *  newlines, `;`, `&&` and `||` separate. Good enough to tell `da a && da b` from one call; it is not a shell. */
export function splitShell(command: string): string[] {
  const s = command.replace(/\r/g, "");
  const out: string[] = [];
  let cur = "", quote = "", i = 0;
  const push = () => { if (cur.trim()) out.push(cur.trim()); cur = ""; };
  while (i < s.length) {
    const c = s[i]!;
    if (quote) {
      cur += c;
      if (c === "\\" && quote === '"' && i + 1 < s.length) cur += s[++i];
      else if (c === quote) quote = "";
      i++;
    } else if (c === '"' || c === "'") { quote = c; cur += c; i++; }
    else if (c === "<" && s[i + 1] === "<" && s[i + 2] !== "<") {
      const m = s.slice(i).match(/^<<-?\s*(['"]?)(\w+)\1[^\n]*\n/);
      if (!m) { cur += c; i++; continue; }
      const bodyStart = i + m[0].length;
      const end = s.slice(bodyStart).match(new RegExp(`^${m[2]}[ \\t]*$`, "m"));
      const stop = end ? bodyStart + end.index! + end[0].length : s.length;
      cur += s.slice(i, stop);
      i = stop;
      push();
    } else if (c === "\n" || c === ";") { push(); i++; }
    else if ((c === "&" || c === "|") && s[i + 1] === c) { push(); i += 2; }
    else { cur += c; i++; }
  }
  push();
  return out;
}

/** The `da` calls of a chained command (`da status && da conn list`, two heredocs in a row), or null when the
 *  command is anything else. Separators such as `echo ---` and `cd dir` between the calls are ignored. */
export function parseDaChain(command: string): DaCommand[] | null {
  const pieces = splitShell(command).filter((p) => !/^(echo|printf|cd|true|:)(\s|$)/.test(p));
  if (pieces.length < 2) return null;
  const cmds = pieces.map(parseDaCommand);
  return cmds.every((c) => c !== null) ? (cmds as DaCommand[]) : null;
}

const META = /^(note|saved|hint|table|attention): (.*)$/;

/** Output of one or more `da` calls: one part per `ok:` / `error:` line. `lead` is anything printed before the
 *  first of them, `exit` the shell's own last line when the harness adds one. */
export function parseDaOutputs(output: string): { parts: DaOutput[]; lead: string; exit?: string } | null {
  const lines = output.replace(/\r/g, "").split("\n");
  while (lines.length && lines[lines.length - 1]!.trim() === "") lines.pop();
  let exit: string | undefined;
  if (lines.length && /^Command exited with code \d+$/.test(lines[lines.length - 1]!.trim())) exit = lines.pop()!.trim();
  const starts: number[] = [];
  lines.forEach((l, i) => { if (/^(ok|error): /.test(l)) starts.push(i); });
  if (!starts.length) return null;
  const parts = starts.map((from, k) => {
    const seg = lines.slice(from, starts[k + 1] ?? lines.length);
    while (seg.length > 1 && /^[-=_*#\s]*$/.test(seg[seg.length - 1]!)) seg.pop();     // `echo ---` between calls
    return parseDaOutput(seg.join("\n"))!;
  });
  return { parts, lead: lines.slice(0, starts[0]).join("\n").trim(), exit };
}

export function parseDaOutput(output: string): DaOutput | null {
  const lines = output.replace(/\r/g, "").split("\n");
  const first = lines[0] ?? "";
  const head = first.match(/^(ok|error): (.*)$/);
  if (!head) return null;
  const res: DaOutput = { ok: head[1] === "ok", summary: head[2]!, text: "", notes: [], saved: [], attention: [] };
  const body: string[] = [];
  for (const line of lines.slice(1)) {
    const m = line.match(META);
    if (m) {
      if (m[1] === "note") res.notes.push(m[2]!);
      else if (m[1] === "saved") res.saved.push(m[2]!);
      else if (m[1] === "table") res.savedTable = m[2]!;
      else if (m[1] === "attention") res.attention.push(m[2]!);
      else res.hint = m[2]!;
    } else body.push(line);
  }
  // the table is the trailing run of pipe-separated lines (a guide's Markdown tables start with "|" and are text)
  let end = body.length;
  while (end > 0 && body[end - 1]!.trim() === "") end--;
  let more: string | undefined;
  if (end > 0 && /^\(showing \d+ of [\d,]+ rows\)$/.test(body[end - 1]!.trim())) more = body[--end]!.trim();
  let start = end;
  while (start > 0 && body[start - 1]!.includes(" | ") && !body[start - 1]!.trimStart().startsWith("|")) start--;
  const isTable = end - start >= 1 && body.slice(start, end).every((l) => l.split(" | ").length === body[start]!.split(" | ").length);
  if (isTable && !body.slice(0, start).some((l) => l.trim() !== "")) {
    const rows = body.slice(start, end).map((l) => l.split(" | ").map((c) => c.replace(/¦/g, "|")));
    res.table = { columns: rows[0]!, rows: rows.slice(1), more };
    res.text = "";
  } else {
    res.text = body.join("\n").trim();
    if (more) res.text += `\n${more}`;
  }
  return res;
}

export function isNumeric(s: string): boolean {
  return s !== "" && /^-?[\d,]*\.?\d+(?:[eE][-+]?\d+)?%?$/.test(s.trim());
}
