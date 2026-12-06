// Mock mode (?mock=1): the whole backend in memory, with a scripted turn that exercises every event type and
// renderer. It exists so the UI can be developed and looked at without the model, Docker or a database.
import { mockMore } from "./mockMore";
import type { ApprovalRequest, Backend, CatalogEntry, Connection, ConnectionType, Decision, Fact, FileEntry, Grant, Knowledge, MemoryState, NewChat, Preview, Schedule, Session, Settings, Status, StreamState, TableProfile } from "./api";
import type { StreamEvent } from "./events";

type Loose = Record<string, unknown> & { type: string };
const now = () => Date.now() / 1000;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

const TYPES: ConnectionType[] = [
  { type: "postgres", label: "PostgreSQL", category: "Database", icon: "postgres", query_language: "SQL", fields: [
    { key: "host", label: "Host", kind: "text", required: true, default: "localhost" }, { key: "port", label: "Port", kind: "number", required: true, default: 5432 },
    { key: "database", label: "Database", kind: "text", required: true }, { key: "user", label: "User", kind: "text", required: true },
    { key: "password", label: "Password", kind: "password", secret: true }, { key: "sslmode", label: "SSL mode", kind: "select", options: ["prefer", "require", "disable"], default: "prefer" }] },
  { type: "sqlserver", label: "SQL Server", category: "Database", icon: "sqlserver", query_language: "SQL", fields: [
    { key: "host", label: "Host", kind: "text", required: true }, { key: "port", label: "Port", kind: "number", required: true, default: 1433 },
    { key: "database", label: "Database", kind: "text", required: true }, { key: "user", label: "User (SQL login)", kind: "text", required: true },
    { key: "password", label: "Password", kind: "password", secret: true }] },
  { type: "mongodb", label: "MongoDB", category: "NoSQL", icon: "mongodb", query_language: "JSON", fields: [
    { key: "host", label: "Host", kind: "text", required: true }, { key: "database", label: "Database", kind: "text", required: true },
    { key: "tls", label: "Use TLS", kind: "bool", default: false }] },
  { type: "rest", label: "REST / JSON API (incl. PostgREST)", category: "API", icon: "api", query_language: "path", fields: [
    { key: "base_url", label: "Base URL", kind: "text", required: true, help: "For example https://api.example.com/v1" },
    { key: "token", label: "Token / API key / password", kind: "password", secret: true },
    { key: "endpoints", label: "Known endpoints", kind: "textarea", help: "Optional, one path per line" }] },
  { type: "files", label: "Files or folder", category: "File", icon: "folder", query_language: "name", fields: [
    { key: "path", label: "File or folder", kind: "path", required: true }, { key: "recursive", label: "Include sub-folders", kind: "bool", default: true }] },
  { type: "smtp", label: "E-mail (SMTP)", category: "Delivery", icon: "mail", query_language: "none", fields: [
    { key: "host", label: "Mail server", kind: "text", required: true }, { key: "port", label: "Port", kind: "number", default: 587 },
    { key: "user", label: "Login", kind: "text" }, { key: "password", label: "Password", kind: "password", secret: true },
    { key: "sender", label: "From address", kind: "text", required: true },
    { key: "recipients", label: "Addresses it may send to", kind: "textarea", required: true, help: "One per line. Schedules can only send to these." }] },
];

// ---- fixtures for the panels added with memory, schedules, knowledge and settings
let settings: Settings = { ui_expand_details: false, size_requests: true, thinking_budget_tokens: 2048, turn_checkin_minutes: 8, turn_max_minutes: 30,
  tool_max_seconds: 600, stall_seconds: 300, nudge_tool_calls: 45, max_tool_calls: 150, loop_repeat_limit: 4, web_access: "on", web_allow_domains: [],
  web_search_engine: "auto", web_max_requests_per_turn: 30, vision: "auto", schema_ttl_hours: 24, profile_ttl_hours: 168, memory_default: "facts",
  memory_auto_summary: true, decision_endpoint: "", decision_model: "", profile_on_start: true, remote_access: "off" };
let facts: Fact[] = [
  { id: 1, text: "The financial year starts in April; H1 is April to September.", kind: "definition", by: "user", session: null, created_at: now() - 5 * 86400, pinned: true },
  { id: 2, text: "Charts: horizontal bars, the finding as the title, no gridlines.", kind: "preference", by: "analyst", session: "s_x", created_at: now() - 86400, pinned: false },
];
let chats: MemoryState["chats"] = [
  { session: "s_old", title: "Fee income by region", summary: "West earns the most fee income (768,609 in 2026 H1). Three branch codes are missing from the branch master.", asked: "Which regions earn the most fee income?", files: ["outputs/fee_by_region.png"], turns: 2, updated_at: now() - 86400, by_model: true },
];
const KNOW: Knowledge = {
  sources: [{ conn: "erp", listed_at: now() - 3 * 3600 }, { conn: "crm", listed_at: null }, { conn: "files", listed_at: now() - 600 }],
  objects: [
    { conn: "erp", schema: "core", name: "accounts", kind: "table", rows: 7583, approx: false, columns: [{ name: "account_id", type: "varchar" }, { name: "branch_code", type: "varchar" }, { name: "status", type: "varchar" }], fetched_at: now() - 3 * 3600, ref: "erp.core.accounts", profiled_at: now() - 7200 },
    { conn: "erp", schema: "core", name: "transactions", kind: "table", rows: 300276, approx: true, columns: [{ name: "txn_id", type: "bigint" }, { name: "amount", type: "decimal(18,2)" }, { name: "txn_ts", type: "datetime" }, { name: "status", type: "varchar" }], fetched_at: now() - 3 * 3600, ref: "erp.core.transactions", profiled_at: null },
    { conn: "files", schema: null, name: "branch_master", kind: "csv", rows: 66, approx: false, columns: [{ name: "branch_code", type: "VARCHAR" }, { name: "region", type: "VARCHAR" }], fetched_at: now() - 600, ref: "files.branch_master", profiled_at: now() - 500 },
  ],
  notes: [{ id: 1, ref: "erp.core.transactions", column: "status", text: "status = 'reversed' rows must be left out of income.", by: "user", at: now() - 86400 }],
  map: "",
};
const PROFILE: TableProfile = {
  profile: { rows_profiled: 66, keys: [], more_columns: 0, sample: [], columns: [
    { name: "branch_code", type: "VARCHAR", nulls_pct: 0, distinct: 63, flags: ["9 value(s) with leading or trailing spaces", "6 value(s) differ only by case or spaces"], length: [5, 8] },
    { name: "region", type: "VARCHAR", nulls_pct: 3.03, distinct: 9, top: [["West", 18], ["North", 14], ["NORTH", 4], ["East", 12]], flags: ["4 value(s) differ only by case or spaces"] },
    { name: "opened_on", type: "DATE", nulls_pct: 0, distinct: 61, min: "2009-03-02", max: "2025-11-14" },
    { name: "headcount", type: "INTEGER", nulls_pct: 0, distinct: 34, min: 4, max: 61, mean: 18.4 },
  ] },
  rows: 66, sampled: false, profiled_at: now() - 500, fresh: false, stale_reason: null,
};
let schedules: Schedule[] = [
  { id: "sch_1", name: "Daily fee report", prompt: "Fee income by region for yesterday against the same weekday last week, with a chart and three lines on what changed.", at: "09:00",
    days: ["mon", "tue", "wed", "thu", "fri"], channel: "mail", to: ["ops@example.com"], attach: null, memory: "facts", state: "active", enabled: true, created_by: "user",
    created_at: now() - 6 * 86400, next_run: now() + 9 * 3600, when: "on weekdays at 09:00",
    last_run: null, runs: [
      { at: now() - 15 * 3600, reason: "due", status: "done", session: null, folder: "outputs/scheduled/daily_fee_report/2026-11-29_0900", files: ["outputs/scheduled/daily_fee_report/2026-11-29_0900/summary.md"], summary: "Fee income was 41,200, up 6% on last Friday; West drove the rise.", error: null, delivered: { ok: true }, seconds: 96 },
      { at: now() - 39 * 3600, reason: "due", status: "missed", session: null, files: [], summary: "", error: "the model did not finish loading in time", delivered: null, seconds: 1800 },
    ] },
  { id: "sch_2", name: "Monthly dormant accounts", prompt: "List accounts with no posted transaction in 180 days, by branch, as an Excel file.", at: "07:30", days: ["monthly:1"], channel: null, to: null, attach: null,
    memory: "facts", state: "pending", enabled: true, created_by: "analyst", created_at: now() - 3600, next_run: null, when: "on day 1 of each month at 07:30", last_run: null, runs: [] },
];
let decisions: Decision[] = [
  { name: "request_size", mode: "record", question: "How large is this request?", answers: ["quick", "analysis", "build"], teacher: "loaded model", recorded: 38,
    counts: { shadow_n: 0, shadow_agree: 0 }, model: null, shadow_agreement: null, blockers: ["112 more recorded answers needed (38 of 150)"], ready: false, gates: { min_examples: 150 } },
  { name: "complaint_topic", mode: "shadow", question: "What is this complaint about?", answers: ["fees", "service", "fraud", "other"], teacher: "loaded model", recorded: 412,
    counts: { shadow_n: 55, shadow_agree: 52 }, model: { candidate: "tfidf-word+char / logreg", threshold: 0.71, coverage: 0.83, trained_at: now() - 7200, examples: 398 }, shadow_agreement: 0.945, blockers: [], ready: true, gates: { min_examples: 150 } },
];
let grants: Grant[] = [{ kind: "pbi_report", key: "abc", at: now() - 86400, note: "HR Analytics.pbip" }];
const approvals = new Map<string, { req: ApprovalRequest; sess: Sess }>();

let connections: Connection[] = [
  { name: "erp", type: "sqlserver", label: "SQL Server", category: "Database", mode: "read", params: { host: "127.0.0.1", port: 14331, database: "meridian", user: "da_reader" },
    secrets_set: ["password"], created_at: now() - 86400, updated_at: now() - 86400, last_test: { ok: true, at: now() - 600, latency_ms: 38, detail: "Microsoft SQL Server 2022", error: null } },
  { name: "crm", type: "postgres", label: "PostgreSQL", category: "Database", mode: "read", params: { host: "127.0.0.1", port: 54321, database: "crm", user: "da_reader", sslmode: "prefer" },
    secrets_set: ["password"], created_at: now() - 86400, updated_at: now() - 86400, last_test: { ok: false, at: now() - 300, latency_ms: 2011, detail: null, error: "OperationalError: connection refused" } },
];
let catalog: CatalogEntry[] = [
  { name: "fees_h1", source: "erp", kind: "pull", query: "SELECT branch_code, amount, txn_ts\nFROM core.transactions\nWHERE status = 'posted' AND txn_type = 'fee' AND txn_ts >= '2026-01-01'", rows: 9842,
    columns: [{ name: "branch_code", type: "VARCHAR" }, { name: "amount", type: "DECIMAL(18,2)" }, { name: "txn_ts", type: "TIMESTAMP" }], bytes: 412000, created_at: now() - 900, expires_at: now() + 85500, stale: false },
  { name: "fee_by_region", source: null, kind: "derived", query: "SELECT region, sum(amount) AS fee_income FROM cache.fees_h1 JOIN files.branch_master USING (branch_code) GROUP BY 1", rows: 5,
    columns: [{ name: "region", type: "VARCHAR" }, { name: "fee_income", type: "DECIMAL(38,2)" }], bytes: 300, created_at: now() - 100000, expires_at: null, stale: true },
];
const REGION_ROWS: unknown[][] = [["West", 768608.67], ["East", 362186.67], ["North", 322167.0], ["South", 287144.2], ["Central", 59288.24]];
const FILES: Record<string, FileEntry[]> = {
  "": ["data", "cache", "outputs", "pbi", "notes"].map((n) => ({ name: n, path: n, dir: true, bytes: 0, modified: now() - 3600, kind: "dir" as const })),
  data: [
    { name: "branch_master.csv", path: "data/branch_master.csv", dir: false, bytes: 6120, modified: now() - 7200, kind: "table" },
    { name: "product_master.xlsx", path: "data/product_master.xlsx", dir: false, bytes: 6400, modified: now() - 7200, kind: "table" },
    { name: "branch_operations_memo.pdf", path: "data/branch_operations_memo.pdf", dir: false, bytes: 21800, modified: now() - 7200, kind: "pdf" },
  ],
  outputs: [
    { name: "fee_by_region.png", path: "outputs/fee_by_region.png", dir: false, bytes: 48211, modified: now() - 60, kind: "image" },
    { name: "fee_review.pptx", path: "outputs/fee_review.pptx", dir: false, bytes: 182400, modified: now() - 30, kind: "deck" },
  ],
  notes: [{ name: "fee_chart.py", path: "notes/fee_chart.py", dir: false, bytes: 612, modified: now() - 90, kind: "file" }],
  cache: [], pbi: [],
};
const PY = `import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, seaborn as sns
import da

df = da.sql("SELECT region, fee_income FROM cache.fee_by_region ORDER BY fee_income")
sns.set_theme(style="whitegrid", context="talk")
fig, ax = plt.subplots(figsize=(10, 5.5))
ax.barh(df.region, df.fee_income / 1e3, color=["#cfc9bf"] * 4 + ["#b9571f"])
ax.set_title("West earns twice the fee income of any other region (2026 H1)")
ax.set_xlabel("Fee income (thousands)")
fig.tight_layout(); fig.savefig("outputs/fee_by_region.png", dpi=150)
print("saved outputs/fee_by_region.png")
`;
const SQL = `SELECT m.region, round(sum(f.amount), 2) AS fee_income
FROM cache.fees_h1 f
JOIN (SELECT upper(trim(branch_code)) AS branch_code, region FROM files.branch_master
      QUALIFY row_number() OVER (PARTITION BY upper(trim(branch_code)) ORDER BY updated_on DESC) = 1) m
  USING (branch_code)
GROUP BY ALL ORDER BY fee_income DESC`;
const ANSWER = `**West earned 768,609 in fee income in 2026 H1: 43% of the total, and more than twice any other region.**

| Region | Fee income | Share | Branches |
|---|---|---|---|
| West | 768,609 | 42.7% | 12 |
| East | 362,187 | 20.1% | 11 |
| North | 322,167 | 17.9% | 14 |
| South | 287,144 | 16.0% | 13 |
| Central | 59,288 | 3.3% | 7 |

![Fee income by region, 2026 H1: West stands apart](outputs/fee_by_region.png)

West's bar is longer than East's and North's together; Central is barely visible at this scale.

## What it means

- **West carries the fee line.** 43% of income comes from 21% of the branches, so a slip in West moves the bank's total more than anything else.
- **Central is not a small version of the others.** It earns 8,470 per branch against 64,051 in West: a different business, not a weaker quarter.
- **The middle three are close.** East, North and South sit within 75,000 of each other, so their order can change in one good month.

> **Note:** three branch codes in the transactions (BR035, BR052, BR054) are missing from the branch master, so 11,204 of fee income is in no region. Posted fee transactions only, January to June 2026.

I can split West by branch to see whether a few branches drive it.`;

function chunks(s: string, n: number): string[] {
  const out: string[] = [];
  for (let i = 0; i < s.length; i += n) out.push(s.slice(i, i + n));
  return out;
}

type Step = [number, Loose];
function script(turn: number, text: string): Step[] {
  const s: Step[] = [];
  let m = 0, c = 0;
  const msg = (extra: Loose = { type: "" }) => { const id = `t${turn}m${++m}`; s.push([250, { ...extra, type: "message_start", turn, msg: id, conv: extra.conv ?? "main", aux: extra.aux ?? false, main: extra.main ?? true }]); return id; };
  const end = (id: string, finish: string, input: number, output: number) => s.push([80, { type: "message_end", msg: id, finish, usage: { input, cached: Math.round(input * 0.9), output }, speed: { decode_tps: 63.5, ttft_s: 0.4, wall_s: 2 } }]);
  const stream = (id: string, index: string, kind: string, body: string, extra: Loose = { type: "" }, size = 22, gap = 25) => {
    s.push([40, { ...extra, type: "block_start", msg: id, index, kind }]);
    for (const part of chunks(body, size)) s.push([gap, { type: "block_delta", msg: id, index, text: part }]);
  };
  const tool = (id: string, name: string, args: Record<string, unknown>, result: string, ms = 600, isError = false) => {
    const call = `call_${turn}_${++c}`;
    s.push([40, { type: "block_start", msg: id, index: `tool${c}`, kind: "tool_call", id: call }]);
    s.push([30, { type: "block_meta", msg: id, index: `tool${c}`, name }]);
    for (const part of chunks(JSON.stringify(args), 26)) s.push([18, { type: "block_delta", msg: id, index: `tool${c}`, text: part }]);
    return () => s.push([ms, { type: "tool_result", turn, id: call, name, text: result, is_error: isError }]);
  };

  const STEPS = ["See which sources exist", "Pull posted fee transactions for H1", "Join to the branch master and total by region", "Chart and deck"];
  const plan = (doneCount: number) => s.push([60, { type: "plan", turn, goal: "Fee income by region, 2026 H1", steps: STEPS.map((t, i) => ({
    text: t, status: i < doneCount ? "completed" : i === doneCount ? "in_progress" : "pending" })) }]);
  s.push([150, { type: "sized", turn, size: /\bstop\b|\bslow\b/i.test(text) ? "build" : "analysis", confidence: 0.86, by: "model" }]);

  if (/\bstop\b|\bslow\b/i.test(text)) {
    const a = msg();
    stream(a, "think", "thinking", "This needs a long-running job. I will start it and wait.");
    const r = tool(a, "bash", { command: "python notes/train_model.py --folds 10" }, "…", 600000);
    end(a, "tool_calls", 9000, 60);
    r();
    return s;
  }

  let a = msg({ type: "", conv: "title", aux: true, main: false });
  stream(a, "text", "text", "Fee income by region");
  end(a, "stop", 200, 6);

  a = msg();
  stream(a, "think", "thinking", "The user wants fee income by region. I should see which sources exist first, then pull only posted fee transactions for the period and join them to the branch master, which is a CSV.");
  let r = tool(a, "bash", { command: "da conn list" }, "ok: 2 connection(s)\nname | type | mode | query language | last test\nerp | SQL Server | read | SQL | ok 10 min ago\ncrm | PostgreSQL | read | SQL | FAILED\nhint: da schema <name> lists what a connection holds");
  end(a, "tool_calls", 9100, 70);
  r();
  plan(1);

  a = msg();
  r = tool(a, "bash", { command: `da pull erp "SELECT branch_code, amount, txn_ts FROM core.transactions WHERE status = 'posted' AND txn_type = 'fee' AND txn_ts >= '2026-01-01' AND txn_ts < '2026-07-01'" --as fees_h1` },
    "ok: cache.fees_h1: 9,842 rows × 3 columns pulled from erp\nbranch_code | amount | txn_ts\nBR006 | 412.5 | 2026-01-01 09:14:02\nBR019 | 96 | 2026-01-01 09:20:45\nBR039 | 1280.75 | 2026-01-01 10:02:11\n(showing 3 of 9,842 rows)\ntable: cache.fees_h1\nhint: query it with: da sql \"SELECT … FROM cache.fees_h1\"", 1400);
  end(a, "tool_calls", 9900, 110);
  r();
  plan(2);

  a = msg();
  stream(a, "think", "thinking", "The branch master has stale duplicates and mixed-case codes. Clean it inside the join.");
  stream(a, "say", "text", "The branch codes need cleaning before the join.");
  r = tool(a, "bash", { command: `da sql --save-as fee_by_region <<'SQL'\n${SQL}\nSQL` },
    "ok: 5 row(s) × 2 column(s) · 61 ms\nregion | fee_income\nWest | 768608.67\nEast | 362186.67\nNorth | 322167\nSouth | 287144.2\nCentral | 59288.24\nnote: files.branch_master: 66 rows read, 57 after de-duplication\ntable: cache.fee_by_region", 900);
  end(a, "tool_calls", 11200, 190);
  r();
  plan(3);

  a = msg();
  r = tool(a, "write", { path: "notes/fee_chart.py", content: PY }, "Wrote 612 bytes to notes/fee_chart.py", 300);
  const r2 = tool(a, "bash", { command: "python notes/fee_chart.py" }, "saved outputs/fee_by_region.png", 1800);
  end(a, "tool_calls", 12400, 260);
  r(); r2();

  a = msg();
  r = tool(a, "bash", { command: `da sql "SELECT * FROM crm.crm.customers LIMIT 5"` },
    "error: cannot read crm.crm.customers: OperationalError: connection to server at \"127.0.0.1\", port 54321 failed: Connection refused\nhint: check the name with: da schema crm", 700);
  end(a, "tool_calls", 12900, 60);
  r();
  s.push([100, { type: "notice", turn, level: "warn", text: "The crm source is unreachable, so the customer-segment breakdown was skipped." }]);

  a = msg({ type: "", conv: "sub1", main: false });
  stream(a, "text", "text", "Checked the deck spec: 6 slides, every chart slide has a takeaway title.", { type: "" }, 30, 15);
  end(a, "stop", 3100, 30);

  a = msg();
  r = tool(a, "edit", { path: "notes/analysis_log.md", oldText: "## Open questions\n- segment split?", newText: "## Open questions\n- segment split: blocked, crm is down" }, "Edited notes/analysis_log.md", 250);
  const r3 = tool(a, "bash", { command: "da deck build outputs/fee_review.json --pdf" }, "ok: 6 slides\nsaved: outputs/fee_review.pptx\nsaved: outputs/fee_review.pdf", 2200);
  end(a, "tool_calls", 14200, 150);
  r(); r3();
  // the turn waits here (up to 12 s) for the user's answer; see play()
  s.push([100, { type: "approval", turn, id: `ap${turn}`, kind: "schedule", action: "Run “Daily fee report” on weekdays at 09:00",
    detail: "The analyst proposes a scheduled run.\n\nRequest it will run:\nFee income by region for yesterday, with a chart.", state: "pending" }]);
  plan(4);

  a = msg();
  stream(a, "text", "text", ANSWER, { type: "" }, 9, 14);
  end(a, "stop", 15100, 420);
  s.push([150, { type: "artifact", turn, path: "outputs/fee_by_region.png", kind: "image", bytes: 48211 }]);
  s.push([20, { type: "artifact", turn, path: "outputs/fee_review.pptx", kind: "deck", bytes: 182400 }]);
  s.push([20, { type: "artifact", turn, path: "outputs/fee_review.pdf", kind: "pdf", bytes: 96100 }]);
  s.push([20, { type: "artifact", turn, path: "notes/fee_chart.py", kind: "file", bytes: 612 }]);
  return s;
}

type Sess = { meta: Session; events: StreamEvent[]; subs: Set<(e: StreamEvent) => void>; running: boolean; stop: boolean;
  startedAt: number; calls: number; toolAt: number | null; command: string; skip?: boolean };
const sessions = new Map<string, Sess>();
let runtime: Status["runtime"] = "running";
let busy: string | null = null;
let queue: { id: string; session: string; text: string; at: number }[] = [];

function emit(s: Sess, e: Loose) {
  const ev = { ...e, seq: s.events.length + 1, t: now() } as unknown as StreamEvent;
  s.events.push(ev);
  s.subs.forEach((f) => f(ev));
}

async function play(s: Sess, turn: number, text: string) {
  const t0 = now();
  let calls = 0, reqs = 0, ctx = 0, out = 0, status: "done" | "stopped" = "done";
  for (const [ms, e] of script(turn, text)) {
    let left = ms;
    while (left > 0 && !s.stop && !s.skip) { await wait(Math.min(left, 120)); left -= 120; }
    s.skip = false;                                    // "End" on a running command: its wait is cut short, the turn goes on
    if (s.stop) { status = "stopped"; break; }
    if (e.type === "block_start" && e.kind === "tool_call") { calls++; s.calls = calls; s.toolAt = now(); s.command = ""; }
    if (e.type === "block_delta" && typeof e.text === "string" && String(e.index).startsWith("tool")) s.command += e.text;
    if (e.type === "tool_result") s.toolAt = null;
    if (e.type === "message_end") { reqs++; const u = e.usage as { input: number; output: number }; ctx = u.input + u.output; out += u.output; }
    emit(s, e);
    if (e.type === "approval" && e.state === "pending") {
      const req: ApprovalRequest = { id: String(e.id), kind: String(e.kind ?? ""), action: String(e.action), detail: String(e.detail), state: "pending", session: s.meta.id, turn, created_at: now() };
      approvals.set(req.id, { req, sess: s });
      for (let i = 0; i < 100 && req.state === "pending" && !s.stop; i++) await wait(120);
      if (req.state === "pending") { req.state = "expired"; emit(s, { ...e, state: "expired" }); }
      approvals.delete(req.id);
    }
  }
  emit(s, { type: "turn_end", turn, status, wall_s: now() - t0, stats: { requests: reqs, tool_calls: calls, output_tokens: out, context_tokens: ctx, context_limit: 65536 } });
  s.running = false; s.stop = false; s.toolAt = null; busy = null;
  s.meta = { ...s.meta, status: "idle", turns: turn, updated_at: now(), last_text: "West earns the most fee income…" };
  const next = queue.shift();                          // whoever has been waiting goes next
  if (next && sessions.has(next.session)) begin(sessions.get(next.session)!, next.text);
}

function begin(s: Sess, text: string, attachments: string[] = []): number {
  const turn = s.meta.turns + 1;
  if (s.meta.turns === 0) s.meta = { ...s.meta, title: text.slice(0, 60) };
  s.meta = { ...s.meta, status: "running", turns: turn, updated_at: now() };
  s.running = true; s.startedAt = now(); s.calls = 0; busy = s.meta.id;
  emit(s, { type: "turn_start", turn, text, attachments: attachments.map((p) => ({ path: p, name: p.split("/").pop() ?? p, kind: "document", mode: /\.(csv|xlsx)$/.test(p) ? "table" : "indexed" })) });
  emit(s, { type: "model", turn, name: s.meta.model === "prof_opus" ? "Claude Opus 5.5" : "Qwen3.8-27B · 64k", kind: s.meta.model === "prof_opus" ? "cloud" : "local", provider: s.meta.model === "prof_opus" ? "Anthropic" : null,
    harness: s.meta.harness === "opencode" ? "OpenCode" : s.meta.harness === "qwen-code" ? "Qwen Code" : "Pi" });
  void play(s, turn, text);
  return turn;
}

function make(init?: NewChat): Sess {
  const id = `s_${Math.random().toString(16).slice(2, 10)}`;
  const s: Sess = { meta: { id, title: init?.title ?? "New conversation", created_at: now(), updated_at: now(), status: "idle", turns: 0, last_text: "",
    memory: init?.memory ?? null, save_memory: init?.save_memory !== false, continue_from: init?.continue_from || null, origin: null,
    workspace: init?.new_workspace ? init.new_workspace.trim().toLowerCase().replace(/\W+/g, "-") : init?.workspace ?? "main", kb: init?.kb ?? null,
    semantic: init?.semantic ?? null, model: init?.model ?? null, harness: init?.harness ?? null, cost_usd: 0 },
    events: [], subs: new Set(), running: false, stop: false, startedAt: 0, calls: 0, toolAt: null, command: "" };
  sessions.set(id, s);
  return s;
}

export const mockBackend: Backend = {
  mock: true,
  async status() {
    return { ready: runtime === "running", runtime, runtime_detail: runtime === "starting" ? "loading the model (4 s)" : "",
      model: { name: "Qwen3.8-27B-UD-Q2_K_XL", profile: "DA Qwen3.8-27B Q2_K_XL 64k", ctx: 65536, loaded: runtime === "running", decode_tps: 63.5 },
      harness: { id: "pi", name: "Pi", version: "1.4.0" },
      services: [{ id: "docker", label: "Docker", state: "up", detail: "29.6.1" }, { id: "llama", label: "Model server", state: runtime === "running" ? "up" : "down", detail: "127.0.0.1:18180" },
        { id: "sandbox", label: "Agent sandbox", state: runtime === "running" ? "up" : "down", detail: "offline network, workspace only" }, { id: "powerbi", label: "Power BI Desktop", state: "idle", detail: "no report open" }],
      gpu: { name: "NVIDIA GeForce RTX 5080", vram_used_mib: 14250, vram_total_mib: 16303, util_pct: busy ? 97 : 3 },
      workspace: "H:/Python/Local DA/workspace", busy_session: busy, queue, version: "mock", vision: runtime === "running",
      turn: (() => {
        const s = busy ? sessions.get(busy) : undefined;
        if (!s) return null;
        let command = "";
        try { command = String((JSON.parse(s.command) as { command?: string }).command ?? ""); } catch { /* still streaming */ }
        const age = s.toolAt ? now() - s.toolAt : 0;
        return { elapsed_s: Math.round(now() - s.startedAt), tool_calls: s.calls, wrapping_up: false, reason: null,
          processes: s.toolAt && command ? [{ pgid: 4242, command, seconds: Math.round(age), cpu: 97, mem_mb: 412, processes: 2 }] : [],
          limits: { turn_max_s: 1800, tool_max_s: 600, max_tool_calls: 150 } };
      })() };
  },
  async startRuntime() { runtime = "starting"; setTimeout(() => { runtime = "running"; }, 2500); },
  async stopRuntime() { runtime = "stopped"; },
  async sessions() { return [...sessions.values()].map((s) => s.meta).sort((a, b) => b.updated_at - a.updated_at); },
  async createSession(init) {
    if (init?.new_workspace) await mockMore.createWorkspace({ name: init.new_workspace, description: init.workspace_description, copy_data_from: init.copy_data_from });
    return make(init).meta;
  },
  async updateSession(id, patch) {
    const s = sessions.get(id)!;
    s.meta = { ...s.meta, ...patch, continue_from: patch.continue_from === undefined ? s.meta.continue_from : patch.continue_from || null };
    return s.meta;
  },
  async deleteSession(id) { sessions.delete(id); },
  async approvals() { return [...approvals.values()].map((a) => a.req); },
  async decideApproval(id, decision) {
    const a = approvals.get(id);
    if (!a) throw new Error("no such approval");
    a.req.state = decision === "allow" ? "allowed" : "denied";
    emit(a.sess, { type: "approval", turn: a.req.turn ?? 1, id, kind: a.req.kind, action: a.req.action, detail: a.req.detail, state: a.req.state });
    if (decision === "allow") {
      grants = [...grants, { kind: a.req.kind, key: id, at: now(), note: a.req.action }];
      schedules = schedules.map((s) => (s.state === "pending" ? { ...s, state: "active", next_run: now() + 86400 } : s));
    }
  },
  async grants() { return grants; },
  async revokeGrant(kind, key) { grants = grants.filter((g) => !(g.kind === kind && g.key === key)); },
  async stopProcess() { const s = busy ? sessions.get(busy) : undefined; if (s) s.skip = true; },
  async knowledge() { return KNOW; },
  async refreshKnowledge() { await wait(900); KNOW.sources.forEach((s) => { s.listed_at = now(); }); },
  async profile(_ref, refresh) { await wait(refresh ? 1200 : 300); return { ...PROFILE, profiled_at: refresh ? now() : PROFILE.profiled_at, fresh: !!refresh }; },
  async addNote(ref, text, column) { KNOW.notes = [...KNOW.notes, { id: Date.now(), ref: ref.toLowerCase(), column: column ?? null, text, by: "user", at: now() }]; },
  async deleteNote(id) { KNOW.notes = KNOW.notes.filter((n) => n.id !== id); },
  async memory() { return { facts, chats, default: settings.memory_default as MemoryState["default"] }; },
  async addFact(text, pinned) { if (text.length < 8) throw new Error("a fact is a full sentence"); facts = [{ id: Date.now(), text, kind: "context", by: "user", session: null, created_at: now(), pinned: !!pinned }, ...facts]; },
  async updateFact(id, patch) { facts = facts.map((f) => (f.id === id ? { ...f, ...patch } : f)); },
  async deleteFact(id) { facts = facts.filter((f) => f.id !== id); },
  async forgetChat(sid) { chats = chats.filter((c) => c.session !== sid); },
  async forgetEverything() { facts = []; chats = []; },
  async schedules() { return { schedules, channels: connections.filter((c) => c.type === "smtp").map((c) => ({ name: c.name, recipients: String(c.params.recipients ?? "").split(/[\n,]+/).map((x) => x.trim()).filter(Boolean) })) }; },
  async saveSchedule(body, id) {
    const days = Array.isArray(body.days) ? body.days : body.days === "daily" ? ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] : body.days === "weekdays" ? ["mon", "tue", "wed", "thu", "fri"] : body.days ? [body.days] : undefined;
    const old = schedules.find((s) => s.id === id);
    const rec: Schedule = { id: id ?? `sch_${Date.now()}`, name: "", prompt: "", at: "09:00", days: ["mon"], channel: null, to: null, attach: null, memory: "facts", state: "active",
      enabled: true, created_by: "user", created_at: now(), next_run: now() + 3600, last_run: null, when: "", runs: [], ...old,
      ...Object.fromEntries(Object.entries(body).filter(([k, v]) => v !== undefined && k !== "days")), ...(days ? { days } : {}) } as Schedule;
    rec.when = `${rec.days.length === 7 ? "every day" : rec.days.length === 5 && !rec.days.includes("sat") ? "on weekdays" : "on " + rec.days.join(", ")} at ${rec.at}`;
    schedules = old ? schedules.map((s) => (s.id === id ? rec : s)) : [...schedules, rec];
    return rec;
  },
  async deleteSchedule(id) { schedules = schedules.filter((s) => s.id !== id); },
  async runSchedule(id) {
    schedules = schedules.map((s) => (s.id === id ? { ...s, runs: [{ at: now(), reason: "run now", status: "done", session: null, files: [], summary: "Run by hand in the mock.", error: null, delivered: null, seconds: 3 }, ...s.runs] } : s));
  },
  async decisions() { return decisions; },
  async decisionReport(name) { return `# Decision \`${name}\`: audit report\n\n| Candidate | Accuracy | Macro F1 |\n|---|---|---|\n| tfidf-word+char / logreg (chosen) | 94.2% | 0.931 |\n| tfidf-word / logreg | 92.0% | 0.902 |\n\nThreshold 0.71 for a target precision of 95%: answers 83% of cases by itself.`; },
  async decisionAction(name, action) {
    await wait(500);
    decisions = decisions.map((d) => (d.name !== name ? d : action === "train" ? { ...d, mode: "shadow", model: d.model ?? { candidate: "tfidf / logreg", threshold: 0.7, coverage: 0.8, trained_at: now(), examples: d.recorded } }
      : { ...d, mode: action }));
  },
  async settings() { return settings; },
  async remote() {
    const on = settings.remote_access === "tailscale";
    return { enabled: on, tailscale: "running", urls: on ? ["http://my-pc.tail1234.ts.net:8790", "http://my-pc:8790"] : [], account: "you@example.com",
      ip: "100.64.0.7", port: 8790, serve: "tailscale serve --bg --http=8790 http://127.0.0.1:8790" };
  },
  async saveSettings(patch) {
    if ("web_access" in patch && !["on", "off", "allowlist"].includes(String(patch.web_access))) throw new Error("web_access must be one of: off, on, allowlist");
    settings = { ...settings, ...patch };
    return settings;
  },
  async sendMessage(id, text, attachments) {
    const s = sessions.get(id)!;
    if (busy) {
      const item = { id: `q_${Math.random().toString(16).slice(2, 10)}`, session: id, text, at: now() };
      queue.push(item);
      return { queued: item.id, position: queue.length };
    }
    return { turn: begin(s, text, attachments) };
  },
  async cancelQueued(id) { queue = queue.filter((q) => q.id !== id); },
  async stopTurn(id) { const s = sessions.get(id); if (s?.running) s.stop = true; },
  stream(id, after, onEvent, onState: (s: StreamState) => void) {
    const s = sessions.get(id);
    onState("open");
    if (!s) return () => undefined;
    s.events.filter((e) => e.seq > after).forEach(onEvent);
    s.subs.add(onEvent);
    return () => { s.subs.delete(onEvent); };
  },
  async connectionTypes() { return TYPES; },
  async connections() { return connections; },
  async saveConnection(body, create) {
    const t = TYPES.find((x) => x.type === body.type)!;
    const old = connections.find((c) => c.name === body.name);
    if (create && old) throw new Error(`a connection named '${body.name}' already exists`);
    const rec: Connection = { name: body.name, type: body.type, label: t.label, category: t.category, mode: body.mode, params: body.params as Connection["params"],
      secrets_set: [...new Set([...(old?.secrets_set ?? []), ...Object.keys(body.secrets)])], created_at: old?.created_at ?? now(), updated_at: now(), last_test: null };
    connections = [...connections.filter((c) => c.name !== body.name), rec];
    return rec;
  },
  async deleteConnection(name) { connections = connections.filter((c) => c.name !== name); },
  async testConnection(name) { await wait(700); return name === "crm" ? { ok: false, latency_ms: 2008, detail: null, error: "OperationalError: connection refused" } : { ok: true, latency_ms: 41, detail: "Microsoft SQL Server 2022 (RTM)", error: null }; },
  async connectionSchema(name) {
    await wait(300);
    return name === "crm" ? { ok: false, error: "OperationalError: connection refused" }
      : { ok: true, objects: [{ schema: "core", name: "accounts", kind: "table", rows: 7583 }, { schema: "core", name: "transactions", kind: "table", rows: 300276 }] };
  },
  async catalog() { return catalog; },
  async catalogPreview(name) { return name === "fee_by_region" ? { columns: ["region", "fee_income"], rows: REGION_ROWS, total_rows: 5 }
    : { columns: ["branch_code", "amount", "txn_ts"], rows: [["BR006", 412.5, "2026-01-01 09:14:02"], ["BR019", 96, "2026-01-01 09:20:45"], ["BR039", 1280.75, "2026-01-01 10:02:11"]], total_rows: 9842 }; },
  async dropCatalog(name) { catalog = catalog.filter((c) => c.name !== name); },
  async files(path) { return { path, entries: FILES[path] ?? [] }; },
  async preview(path, sheet): Promise<Preview> {
    if (path.endsWith(".py")) return { kind: "text", text: PY, language: "python", truncated: false };
    if (path.endsWith(".md")) return { kind: "text", text: ANSWER, language: "markdown", truncated: false };
    if (path.endsWith(".xlsx")) return sheet === "FeeSchedule" ? { kind: "table", columns: ["Channel", "Fee Per Txn"], rows: [["ATM", 21], ["UPI", 0]], total_rows: 5, sheets: ["Products", "FeeSchedule"] }
      : { kind: "table", columns: ["Product", "Category", "Min Balance"], rows: [["Savings", "Deposits", 5000], ["Current", "Deposits", 25000]], total_rows: 4, sheets: ["Products", "FeeSchedule"] };
    if (path.endsWith(".csv")) return { kind: "table", columns: ["branch_code", "region", "tier", "updated_on"], rows: [[" br012 ", "NORTH", "Urban", "2026-05-14"], ["BR007", "West", "Metro", "2026-05-02"], ["Br031  ", "East", "Rural", "2024-11-20"]], total_rows: 66 };
    return { kind: "binary", bytes: 182400 };
  },
  async upload(files, dir) { return files.map((f) => `${dir}/${f.name}`); },
  async deleteFile() { /* nothing to delete in the mock */ },
  rawUrl(path) { return /\.(png|jpg|svg)$/.test(path) ? "/mock-chart.svg" : "#"; },
  ...mockMore,
};
