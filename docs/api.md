# Tharavu Labs — backend API contract

The backend is FastAPI. Two apps, both bound to 127.0.0.1:

| App | Port | Used by | Notes |
|---|---|---|---|
| UI API | 8790 | the Studio UI (browser) | also serves the built UI at `/` |
| Agent API | 8791 | the sandboxed agent, through the edge proxy | never returns a secret; not described here |

**Who is answered.** A request must name the server as `localhost` or `127.0.0.1` (with the port), and a
request that carries an `Origin` must carry the server's own: anything else gets `403` with the reason in
`detail`. This is what stands in for a login. With the setting `remote_access` = `tailscale` (off by default,
ledger D-040) the UI API also answers under this machine's own Tailscale names, to requests that Tailscale's
forwarder marked with the owner's login (`Tailscale-User-Login`); see `GET /api/remote`. The WebSocket follows the
same rule (it closes with code 4403). The agent API is never forwarded.

All UI API routes are under `/api`. JSON in, JSON out. Errors: HTTP 4xx/5xx with `{"detail": "<message>"}`.
Times are Unix seconds (float). Paths are workspace-relative with forward slashes (`outputs/chart.png`).

---

## 1. Status and runtime

### `GET /api/status`
```json
{
  "ready": true,
  "runtime": "running",                    // "stopped" | "starting" | "running" | "stopping" | "error"
  "runtime_detail": "",                    // human-readable, e.g. "loading model (12 s)" or the error
  "model": {"name": "Qwen3.8-27B UD-Q2_K_XL", "profile": "DA Qwen3.8-27B Q2_K_XL 64k", "ctx": 65536,
            "loaded": true, "decode_tps": 64.2},
  "harness": {"id": "pi", "name": "Pi", "version": "1.4.0"},
  "services": [
    {"id": "docker", "label": "Docker", "state": "up", "detail": "29.6.1"},
    {"id": "llama", "label": "Model server", "state": "up", "detail": "127.0.0.1:18180"},
    {"id": "sandbox", "label": "Agent sandbox", "state": "up", "detail": "offline network"},
    {"id": "powerbi", "label": "Power BI Desktop", "state": "idle", "detail": "no report open"}
  ],                                        // state: "up" | "down" | "idle" | "starting" | "error"
  "gpu": {"name": "NVIDIA GeForce RTX 5080", "vram_used_mib": 12950, "vram_total_mib": 16303, "util_pct": 97},
  "workspace": "H:/Python/Local DA/workspace",
  "busy_session": "s_ab12cd",               // id of the session with a running turn, or null
  "queue": [{"id": "q_1a2b3c4d", "session": "s_ef56ab", "text": "And by segment?", "at": 1795990000.2}],
                                            // messages waiting for the running turn to end, oldest first
  "vision": true,                           // the model was started with its image projector (da look can see)
  "turn": {                                 // the running turn as its watchdog sees it, or null
    "elapsed_s": 212, "tool_calls": 14,
    "processes": [{"pgid": 4242, "command": "python notes/fit.py", "seconds": 61, "cpu": 97.0, "mem_mb": 412, "processes": 2}],
    "wrapping_up": false, "reason": null,   // true once a hard limit was hit and the analyst was told to finish
    "limits": {"turn_max_s": 1800, "tool_max_s": 600, "max_tool_calls": 150}
  }
}
```
`POST /api/processes/{pgid}/stop` ends one of those commands (the turn goes on; the analyst is told).

### `POST /api/runtime/start` · `POST /api/runtime/stop`
Start or stop the model server and the sandbox. Returns `{"ok": true}` immediately; progress shows in
`/api/status` (`runtime`, `runtime_detail`). Only one turn runs at a time (one GPU); others wait in the queue.
Stopping the runtime empties the queue.

---

## 2. Sessions and turns

A session is one conversation. A turn is one user message and everything the agent does in response.

### `GET /api/sessions`
```json
[{"id": "s_ab12cd", "title": "Fee income by region", "created_at": 1795960000.1, "updated_at": 1795960300.5,
  "status": "idle", "turns": 3, "last_text": "West earns the most fee income…"}]
```
`status`: `"idle" | "running" | "error"`. Newest first.

A session also carries what it remembers: `memory` (`"none" | "facts" | "recent"`, or `null` for the default in
the settings), `save_memory` (whether this chat is itself remembered), `continue_from` (an earlier session id or
`null`) and `origin` (`"schedule:<id>"` for a scheduled run, else `null`).

### `POST /api/sessions` — body `{"title"?, "memory"?, "save_memory"?, "continue_from"?}` → the session object.
### `PATCH /api/sessions/{id}` — any of the same fields → the session object. Memory changes apply from the next message; `"continue_from": ""` clears it.
### `DELETE /api/sessions/{id}` → `{"ok": true}` — also removes what was remembered of it.
### `GET /api/sessions/{id}` → `{"session": {…}, "events": [ …every event so far, in order… ], "plan": {…} | null}`
### `GET /api/sessions/{id}/plan` → `{"goal": "…", "steps": [{"text": "…", "status": "pending" | "in_progress" | "completed" | "dropped", "note"?}]}`

### `POST /api/sessions/{id}/messages` — body `{"text": "…"}`
Starts a turn → `{"ok": true, "turn": 4}`. If a turn is already running, in this chat or another, the message
is queued instead → `{"ok": true, "queued": "q_1a2b3c4d", "position": 2}` and starts by itself when its turn
comes (first come, first served). There is no event for a waiting message: read it from `queue` in
`GET /api/status`; its `turn_start` arrives on the session's stream when it starts. `409` when 20 messages are
already waiting; `503` if the runtime is not running (the UI should offer to start it).

### `DELETE /api/queue/{id}` → `{"ok": true}` — takes a waiting message out of the queue (`404` if it has started or gone).

### `POST /api/sessions/{id}/stop` → `{"ok": true}` — stops the running turn.

### `WS /api/sessions/{id}/stream?after=<seq>`
The server sends one JSON event per message. On connect it first replays every event with `seq > after`
(`after` defaults to 0), then streams live. The client never sends anything (pings aside).

---

## 3. Events

Every event has `seq` (integer, increasing per session, starts at 1), `t` (time) and `type`.

| type | fields | meaning |
|---|---|---|
| `turn_start` | `turn`, `text` | the user's message; a turn begins |
| `message_start` | `turn`, `msg`, `conv`, `aux` | the model starts a response. `msg` is a string id. `conv` identifies the conversation: the main agent's is the same across the session; a sub-agent has its own. `aux: true` marks housekeeping calls (title generation and similar) — hide them. |
| `block_start` | `msg`, `index`, `kind`, `name?`, `id?` | a block opens inside message `msg`. `kind`: `"thinking" | "text" | "tool_call"`. `index` is a string key unique within the message (`"think"`, `"text"`, `"tool0"`, …). Tool calls carry `name` (may arrive later via `block_meta`) and `id`. |
| `block_meta` | `msg`, `index`, `name` | the tool name of a `tool_call` block, when it was not known at `block_start` |
| `block_delta` | `msg`, `index`, `text` | text to append to that block. For `tool_call` blocks the text is the arguments JSON, streamed in pieces. |
| `message_end` | `msg`, `finish`, `usage`, `speed`, `error?` | the response is complete. `usage`: `{"input": 18450, "cached": 17900, "output": 412}` (tokens; `input` is the whole prompt = context in use). `speed`: `{"decode_tps": 63.1, "ttft_s": 0.8, "wall_s": 7.4}`. `finish`: `"stop" | "tool_calls" | "length" | …`. |
| `tool_result` | `turn`, `id`, `name?`, `text`, `is_error` | the result of the tool call with that `id` (the output the model sees). Arrives when the tool has finished. |
| `artifact` | `turn`, `path`, `kind`, `title?`, `bytes` | a file the agent created or changed under the workspace during this turn. `kind`: `"image" | "table" | "deck" | "pdf" | "report" | "notebook" | "file"`. Show images inline; offer the rest as cards. |
| `notice` | `turn?`, `level`, `text` | runtime information: `"info" | "warn" | "error"` — model loading, context compacted, tool blocked, and so on |
| `approval` | `turn`, `id`, `kind`, `action`, `detail`, `state` | something needs the user's decision. `kind`: `"pbi_report" | "pbi_attach" | "schedule" | "decision_live"`. `state`: `"pending" | "allowed" | "denied"`. Re-sent with the new state when resolved. |
| `sized` | `turn`, `size`, `confidence`, `by` | how the request was sized before work began: `"quick" | "analysis" | "build"`. It sets the turn's soft limits. |
| `plan` | `turn`, `goal`, `steps` | the analyst's task list changed (`da plan`). `steps`: `[{"text", "status", "note"?}]`, status as in `GET …/plan`. The latest event is the whole list. |
| `turn_end` | `turn`, `status`, `wall_s`, `error?`, `stats` | the turn is over. `status`: `"done" | "stopped" | "error"`. `stats`: `{"requests": 9, "tool_calls": 12, "output_tokens": 3120, "context_tokens": 21400, "context_limit": 65536}` |

Rules the UI can rely on

- Blocks belong to the message named by `msg`; messages belong to the turn named at `message_start`.
- Within a message, blocks appear in the order of their `block_start`.
- A `tool_call` block's arguments are complete at `message_end`. Its result is the `tool_result` with the same `id`.
  Until that arrives the tool is running.
- The agent works in a Linux sandbox. Its tools depend on the harness, but the usual ones are a shell tool
  (`bash`, arguments `{"command": "…"}`), `read`, `write`, `edit` (file path and content or a diff), and
  search tools. Unknown tools must still render (name + pretty-printed arguments + result).
- Shell commands that start with `da ` are calls to the analytics gateway (`da sql "…"`, `da pull …`,
  `da pbi shot …`, `da deck build …`). Their output starts with a status line, then usually a table in
  pipe-separated form, and names the file the full result was saved to. Render these specially when you can.
- A `text` block is Markdown. An answer embeds its charts as `![caption](outputs/name.png)`: a path inside the
  workspace (also written `./outputs/…` or `/workspace/outputs/…`), to be shown through `/api/files/raw`. A
  picture with any other address (`http:`, `data:`, `file:`, `..`) must not be loaded: the address of an image
  is a way to send data out.
- Sub-agent conversations (`conv` different from the session's main conversation, `aux: false`) should render
  nested under the tool call that started them when that can be determined, otherwise as a labelled group.

Example (abridged)
```json
{"seq":1,"t":1.0,"type":"turn_start","turn":1,"text":"Which region earns the most fee income in 2026 H1?"}
{"seq":2,"t":1.4,"type":"message_start","turn":1,"msg":"m1","conv":"c9f1","aux":false}
{"seq":3,"t":1.5,"type":"block_start","msg":"m1","index":"think","kind":"thinking"}
{"seq":4,"t":1.6,"type":"block_delta","msg":"m1","index":"think","text":"I should look at the sources first"}
{"seq":5,"t":2.9,"type":"block_start","msg":"m1","index":"tool0","kind":"tool_call","name":"bash","id":"call_1"}
{"seq":6,"t":3.0,"type":"block_delta","msg":"m1","index":"tool0","text":"{\"command\": \"da conn list\"}"}
{"seq":7,"t":3.1,"type":"message_end","msg":"m1","finish":"tool_calls","usage":{"input":9120,"cached":0,"output":88},"speed":{"decode_tps":64.0,"ttft_s":1.2,"wall_s":2.6}}
{"seq":8,"t":3.6,"type":"tool_result","turn":1,"id":"call_1","name":"bash","text":"ok: 4 connections\nname | type | mode\n…","is_error":false}
{"seq":9,"t":3.7,"type":"message_start","turn":1,"msg":"m2","conv":"c9f1","aux":false}
{"seq":10,"t":4.0,"type":"block_start","msg":"m2","index":"text","kind":"text"}
{"seq":11,"t":4.1,"type":"block_delta","msg":"m2","index":"text","text":"West earns the most: **768,609**."}
{"seq":12,"t":4.9,"type":"message_end","msg":"m2","finish":"stop","usage":{"input":9480,"cached":9120,"output":40},"speed":{"decode_tps":63.0,"ttft_s":0.3,"wall_s":1.2}}
{"seq":13,"t":5.0,"type":"artifact","turn":1,"path":"outputs/fee_by_region.png","kind":"image","bytes":48211}
{"seq":14,"t":5.0,"type":"turn_end","turn":1,"status":"done","wall_s":4.0,"stats":{"requests":2,"tool_calls":1,"output_tokens":128,"context_tokens":9480,"context_limit":65536}}
```

---

## 4. Connections (the vault)

Secrets are write-only: the API accepts them and never returns them.

### `GET /api/connection-types`
Drives the "add connection" form.
```json
[{"type": "postgres", "label": "PostgreSQL", "category": "Database", "icon": "postgres",
  "fields": [
    {"key": "host", "label": "Host", "kind": "text", "required": true, "default": "localhost"},
    {"key": "port", "label": "Port", "kind": "number", "required": true, "default": 5432},
    {"key": "database", "label": "Database", "kind": "text", "required": true},
    {"key": "user", "label": "User", "kind": "text", "required": true},
    {"key": "password", "label": "Password", "kind": "password", "required": true, "secret": true},
    {"key": "sslmode", "label": "SSL mode", "kind": "select", "options": ["prefer", "require", "disable"], "default": "prefer"}
  ]}]
```
`kind`: `"text" | "number" | "password" | "select" | "bool" | "path" | "textarea"`. `category`:
`"Database" | "NoSQL" | "File" | "API" | "Power BI"`. Fields with `"secret": true` are stored encrypted.

### `GET /api/connections`
```json
[{"name": "erp_sqlserver", "type": "sqlserver", "label": "SQL Server", "category": "Database", "mode": "read",
  "params": {"host": "localhost", "port": 14331, "database": "meridian", "user": "da_reader"},
  "secrets_set": ["password"],
  "created_at": 1795960000.0, "updated_at": 1795960000.0,
  "last_test": {"ok": true, "at": 1795960100.0, "latency_ms": 42, "detail": "Microsoft SQL Server 2022", "error": null}}]
```
`mode`: `"read"` (default; only read-only statements) or `"write"`.

### `POST /api/connections` — body `{"name", "type", "mode", "params": {…}, "secrets": {…}}` → the connection object.
`name`: lowercase letters, digits, underscores; it becomes the schema name in SQL (`erp_sqlserver.dbo.transactions`).
### `PUT /api/connections/{name}` — same body; omitted secrets keep their stored value.
### `DELETE /api/connections/{name}` → `{"ok": true}`
### `POST /api/connections/{name}/test` → `{"ok": true, "latency_ms": 42, "detail": "…", "error": null}`
### `GET /api/connections/{name}/schema` → `{"ok": true, "objects": [{"schema": "dbo", "name": "transactions", "kind": "table", "rows": 300270, "columns": [{"name": "txn_id", "type": "bigint"}]}]}`

---

## 5. Data catalog (the local cache)

### `GET /api/catalog`
```json
[{"name": "txns_2026", "source": "erp_sqlserver", "query": "SELECT … WHERE txn_ts >= '2026-01-01'",
  "rows": 98211, "columns": [{"name": "txn_id", "type": "BIGINT"}], "bytes": 10485760,
  "created_at": 1795960000.0, "expires_at": 1796046400.0, "stale": false}]
```
### `GET /api/catalog/{name}/preview?limit=100` → `{"columns": ["txn_id", …], "rows": [[1, …], …], "total_rows": 98211}`
### `DELETE /api/catalog/{name}` → `{"ok": true}`

---

## 6. Workspace files

### `GET /api/files?path=outputs`
```json
{"path": "outputs", "entries": [
  {"name": "fee_by_region.png", "path": "outputs/fee_by_region.png", "dir": false, "bytes": 48211,
   "modified": 1795960200.0, "kind": "image"}]}
```
`kind` as in `artifact` events, plus `"dir"`.

### `GET /api/files/raw?path=outputs/fee_by_region.png[&download=1]` → the file (inline, or as a download).
### `GET /api/files/preview?path=…&limit=200`
- tables (csv, tsv, parquet, xlsx, json, sqlite) → `{"kind": "table", "columns": […], "rows": [[…]], "total_rows": n, "sheets": ["Sheet1"]?}`
- text and code → `{"kind": "text", "text": "…", "language": "python", "truncated": false}`
- everything else → `{"kind": "binary", "bytes": n}`
### `POST /api/files/upload` — multipart `file` (repeatable), optional `dir` (default `data`) → `{"ok": true, "saved": ["data/branch_master.csv"]}`
### `DELETE /api/files?path=…` → `{"ok": true}`

---

## 7. Approvals and grants

The analyst asks; only the user answers. A request waits about 75 s inside the command that raised it; after
that the command fails with a message telling the analyst to say what it needs and end its turn. An allowed
request leaves a *grant* (remembered permission) keyed by what was approved, for example a hash of a report's
queries, so a changed file asks again.

### `GET /api/approvals[?all=true]` → pending requests (or the latest 100): `[{"id": "ap_1f2e3d4c", "kind": "pbi_report", "session": "s_ab12cd", "turn": 2, "action": "Open your Power BI project “HR Analytics.pbip”", "detail": "…", "state": "pending", "created_at": …}]`
### `POST /api/approvals/{id}` — body `{"decision": "allow" | "deny"}` → `{"ok": true, "state": "allowed"}`
### `GET /api/grants` → `[{"kind": "pbi_report", "key": "…", "at": …, "note": "…"}]`
### `DELETE /api/grants?kind=…&key=…` → `{"ok": true}` — takes a permission back.

---

## 8. Settings

### `GET /api/settings` → every setting with its value (defaults in `da_server/config.py`, `DEFAULT_SETTINGS`).
### `PUT /api/settings` — partial body → the full settings object. `400` with the reason when a value is not accepted (`web_access`, `vision`, `memory_default`, `web_search_engine`, `theme`, `remote_access` take listed values; numbers must be whole numbers).
### `GET /api/remote` → `{"enabled": true, "tailscale": "running" | "not connected" | "not installed", "urls": ["http://my-pc.tail1234.ts.net:8790", "http://my-pc:8790"], "account": "owner@example.com", "ip": "100.64.0.7", "port": 8790, "serve": "tailscale serve --bg --http=8790 http://127.0.0.1:8790"}`
Where the Studio can be opened from another device. `urls` is empty unless `remote_access` is `tailscale` and Tailscale is connected; they are names, not the IP, because Tailscale's forwarder routes by name. `serve` is the command that sets the forwarder up (run once on this computer; the Studio does not run it).

---

## 9. What is known about the sources

### `GET /api/knowledge`
```json
{"sources": [{"conn": "erp", "listed_at": 1795960000.0}],
 "objects": [{"conn": "erp", "schema": "core", "name": "accounts", "kind": "table", "rows": 7583, "approx": false,
              "columns": [{"name": "account_id", "type": "varchar"}], "fetched_at": …, "ref": "erp.core.accounts",
              "profiled_at": 1795961000.0}],
 "notes": [{"id": 3, "ref": "erp.core.transactions", "column": "status", "text": "…", "by": "user", "at": …}],
 "map": "…the data map as it appears in the analyst's standing instructions…"}
```
### `POST /api/knowledge/refresh` — body `{"conn": "erp"}` or `{}` for every source → `{"ok": true, "results": […]}`
### `GET /api/knowledge/profile?ref=erp.core.accounts[&refresh=true]` → `{"profile": {"rows_profiled", "columns": [{"name", "type", "nulls_pct", "distinct", "min"?, "max"?, "mean"?, "top"?: [[value, count]], "flags"?: […], "unique"?}], "keys": […], "sample": […], "more_columns"}, "rows", "sampled", "profiled_at", "fresh", "stale_reason"}`. Built on first use (reads the table), then served from the store.
### `POST /api/knowledge/notes` — body `{"ref", "text", "column"?}` → `{"ok": true, "id": 4}` · `DELETE /api/knowledge/notes/{id}`

---

## 10. Memory

### `GET /api/memory` → `{"facts": [{"id", "text", "kind", "by": "user" | "analyst", "session", "created_at", "pinned"}], "chats": [{"session", "title", "summary", "asked", "files": […], "turns", "updated_at", "by_model"}], "default": "facts"}`
### `POST /api/memory/facts` — body `{"text", "kind"?, "pinned"?}` · `PUT /api/memory/facts/{id}` — `{"text"?, "kind"?, "pinned"?}` · `DELETE /api/memory/facts/{id}`
### `DELETE /api/memory/chats/{session}` — forget one chat · `DELETE /api/memory` — forget everything

---

## 11. Schedules

### `GET /api/schedules`
```json
{"schedules": [{"id": "sch_1a2b3c4d", "name": "Daily fee report", "prompt": "…", "at": "09:00",
                "days": ["mon", "tue", "wed", "thu", "fri"],          // or ["monthly:1"], or ["2026-12-24"] for one run
                "channel": "mail", "to": ["ops@example.com"], "attach": null, "memory": "facts",
                "state": "active",                                     // "pending": proposed by the analyst, waits for approval
                "enabled": true, "created_by": "user", "created_at": …, "next_run": …, "when": "on weekdays at 09:00",
                "last_run": {…}, "runs": [{"at", "reason": "due" | "late" | "run now", "status": "done" | "error" | "missed" | "stopped",
                                           "session", "folder", "files": […], "summary", "error", "delivered": {"ok": true} | null, "seconds"}]}],
 "channels": [{"name": "mail", "recipients": ["ops@example.com"]}]}   // connections of type smtp and whom each may write to
```
### `POST /api/schedules` — body `{"name", "prompt", "at": "HH:MM", "days": "daily" | "weekdays" | ["mon", …] | "monthly:N" | "YYYY-MM-DD", "channel"?, "to"?, "memory"?, "attach"?}` → the schedule
### `PUT /api/schedules/{id}` — any of those, or `{"enabled": false}` to pause · `DELETE /api/schedules/{id}`
### `POST /api/schedules/{id}/run` → `{"ok": true}` — runs it now, in the background, as a chat of its own.

---

## 12. Decision models

### `GET /api/decisions` → `[{"name", "mode": "record" | "shadow" | "live", "question", "answers": […], "teacher", "recorded", "counts", "model": {"candidate", "threshold", "coverage", "trained_at", "examples"} | null, "shadow_agreement", "blockers": […], "ready", "gates"}]`
### `GET /api/decisions/{name}/report` → `{"markdown": "…"}` — the audit report of the last training.
### `POST /api/decisions/{name}/{train | live | shadow | record}` → `{"ok": true, …}`. `live` is refused (`400`) until the gates are met.
