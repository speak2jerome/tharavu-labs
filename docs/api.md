# Tharavu Labs — backend API contract

The backend is FastAPI. Two apps, both bound to 127.0.0.1:

| App | Port | Used by | Notes |
|---|---|---|---|
| UI API | 8790 | the Studio UI (browser), `tharavu_labs.client`, the TypeScript client in `js/` | also serves the built UI at `/` |
| Agent API | 8791 | the sandboxed agent, through the edge proxy | never returns a secret; not described here |

(With Docker Engine on Linux the agent API listens on the Docker bridge's gateway instead of the loopback, so
that the sandbox's proxy can reach it and the network cannot: `hostos.sandbox_host`.)

Two typed clients wrap this API: `tharavu_labs.client.Studio` (Python) and `Studio` from the package
`tharavu-labs` in `js/` (TypeScript; not on npm yet). Both expose `call(method, path, …)` for anything they do not name.

**Who is answered.** A request must name the server as `localhost` or `127.0.0.1` (with the port), and a
request that carries an `Origin` must carry the server's own: anything else gets `403` with the reason in
`detail`. This is what stands in for a login. With the setting `remote_access` = `tailscale` (off by default,
ledger D-040) the UI API also answers under this machine's own Tailscale names, to requests that Tailscale's
forwarder marked with the owner's login (`Tailscale-User-Login`); see `GET /api/remote`. The WebSocket follows the
same rule (it closes with code 4403). The agent API is never forwarded.

All UI API routes are under `/api`. JSON in, JSON out. Errors: HTTP 4xx/5xx with `{"detail": "<message>"}`.
Times are Unix seconds (float). Paths are workspace-relative with forward slashes (`outputs/chart.png`).

**Which workspace.** File, data and attachment routes (§5, §6, §14) act on one workspace: the one named by the
header `X-Workspace: <id>`, or by `?ws=<id>` on a plain link (an image, a download), else `main`. `404` when
there is no such workspace. Routes about one chat (`/api/sessions/<id>/…`) need neither: a chat knows its
workspace.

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
  "workspace": "/home/you/TharavuLabs/workspace",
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

And what it works with, chosen when it starts and changeable later (from the next message):

| Field | Meaning |
|---|---|
| `workspace` | the id of the workspace its files live in (`"main"` unless chosen) |
| `kb` | knowledge-base collections it may search: a list of ids, `[]` for none, `null` for those ticked by default |
| `semantic` | `{"spaces": ["user", "model"], "domains": ["finance"] | null}`: whose definitions it sees; `null` for all |
| `model` | the model it runs on (a profile's id), `null` for the default model |
| `harness` | the agent harness it runs on (`"pi"`, `"opencode"`, `"qwen-code"`), `null` for the default harness (since 0.6) |
| `cost_usd` | what it has cost on cloud models so far |

### `POST /api/sessions` — body `{"title"?, "memory"?, "save_memory"?, "continue_from"?, "workspace"?, "new_workspace"?, "workspace_description"?, "copy_data_from"?, "kb"?, "semantic"?, "model"?, "harness"?}` → the session object.
`new_workspace` is the name of a workspace to create for this chat (with `copy_data_from`: starting with a copy
of that workspace's `data/` files); otherwise `workspace` names an existing one. `model` is a profile's id or
name; `harness` one of `GET /api/harnesses/choices`. `400` for an unknown model or harness or an invalid workspace
name, `404` for an unknown workspace.
### `PATCH /api/sessions/{id}` — any of `title`, `memory`, `save_memory`, `continue_from`, `workspace`, `kb`, `semantic`, `model`, `harness` → the session object. Changes apply from the next message; `"continue_from": ""` clears it; `"model": null` puts the chat back on the default model, `"harness": null` on the default harness. Each harness keeps its own history of a chat: one that joins a chat part-way gets the questions and answers of the turns it did not run with its first message (not the commands and their output), and a `notice` says so. Moving a chat to another workspace (`409` while its turn runs) leaves the files it made where they are.
### `DELETE /api/sessions/{id}` → `{"ok": true}` — also removes what was remembered of it.
### `GET /api/sessions/{id}` → `{"session": {…}, "events": [ …every event so far, in order… ], "plan": {…} | null}`
### `GET /api/sessions/{id}/plan` → `{"goal": "…", "steps": [{"text": "…", "status": "pending" | "in_progress" | "completed" | "dropped", "note"?}]}`

### `POST /api/sessions/{id}/messages` — body `{"text": "…", "attachments"?: ["uploads/report.pdf", …]}`
`attachments` are files attached to this chat's workspace beforehand (§14); the analyst is told what each is and
how to read it. A message may be attachments alone. Starts a turn → `{"ok": true, "turn": 4}`. If a turn is already running, in this chat or another, the message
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

**Since 0.4.** `turn_start` may carry `attachments`: `[{"path", "name", "kind", "mode", "detail"}]`, the files that
went with the message. A `model` event follows it: `{"type": "model", "turn", "name", "kind": "local" | "cloud",
"provider": "Anthropic" | null, "harness": "Pi"}`, the model that answers this turn and the harness that runs it
(`harness` since 0.6). `message_end` carries `cost_usd` when the
response was priced (a cloud model with prices set); `turn_end.stats` carries `cost_usd`, the sum for the turn.
A client must skip event types it does not know.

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

---

## 13. Workspaces

A workspace is a folder the analyst works in. A chat belongs to one.

### `GET /api/workspaces[?usage=true]`
```json
[{"id": "main", "name": "Main", "description": "", "created_at": null, "main": true, "exists": true,
  "path": "…/workspace", "chats": 12, "last_used": 1796040000.0, "mounted": true,
  "usage": {"files": 42, "bytes": 18400000, "more": false}}]
```
`mounted`: the sandbox is running on it now. `usage` only with `?usage=true` (it walks the folder).

### `POST /api/workspaces` — body `{"name", "description"?, "copy_data_from"?}` → the workspace. `400` for an empty or taken name.
### `PUT /api/workspaces/{id}` — body `{"name"?, "description"?}` → the workspace.
### `DELETE /api/workspaces/{id}?chats=keep|delete` → `{"ok": true}`
Deletes the folder and every file in it. `keep` (the default) leaves its conversations readable until they are
moved to another workspace; `delete` removes them too. `400` for the main workspace; `409` while a turn runs in it.

---

## 14. Attachments

Files attached to a chat land in `uploads/` of its workspace and are examined at once.

### `POST /api/uploads` — multipart `file` (repeatable), optional `session` (a chat's id; without it, the workspace of the request)
```json
{"ok": true, "workspace": "main", "errors": [],
 "attached": [{"path": "uploads/policy.pdf", "name": "policy.pdf", "bytes": 412000, "kind": "document",
               "mode": "indexed", "detail": "PDF, 14 pages", "pages": 14, "parts": 39, "chars": 31200, "tables": []}]}
```
`mode` says how the analyst gets it: `table` (queryable as `tables[0]`, e.g. `files.sales`), `inline` (a short
text, given in full with the message), `indexed` (a long document, cut into `parts` and made searchable), `image`
(looked at), `file` (anything else). A long document is indexed before the call returns. Pass the `path`s in
`attachments` of the message they belong to.

### `GET /api/uploads` → the attachments of the request's workspace, newest first (the same objects, with `at`).
### `DELETE /api/uploads?path=uploads/policy.pdf[&session=<id>]` → `{"ok": true}` — removes the file and its index.

---

## 15. The knowledge base

Collections of documents the analyst can search (`da kb search`). Which collections a chat may search is the
chat's `kb` field.

### `GET /api/kb`
```json
{"collections": [{"id": "kb_d403eae4", "name": "Policies", "description": "HR and credit policies", "kind": "kb",
                  "default_on": true, "embedder": "minilm-l6-v2", "store": "chroma", "created_at": …, "updated_at": …,
                  "documents": 2, "parts": 61, "chars": 48200}],
 "engine": {"store": "chroma", "embedder": {"name": "minilm-l6-v2", "dim": 384}, "minilm_problem": null}}
```
### `POST /api/kb` — body `{"name", "description"?, "default_on"?}` → the collection · `PUT /api/kb/{id}` — any of those · `DELETE /api/kb/{id}`
### `GET /api/kb/{id}/documents` → `[{"id", "collection", "name", "title", "kind", "bytes", "chars", "pages", "parts", "status": "ready" | "error", "error", "added_at", "added_by"}]`
### `POST /api/kb/{id}/documents` — multipart `file` (repeatable) → `{"ok", "added": [document…], "errors": [{"name", "error"}]}`. PDF, Word, PowerPoint, Markdown, HTML, text; each is read, cut into parts and indexed before the call returns.
### `POST /api/kb/{id}/notes` — body `{"name", "text"}` → the document (a note written in the Studio).
### `DELETE /api/kb/documents/{doc}` → `{"ok": true}`
### `GET /api/kb/documents/{doc}/text?part=0&around=2` → `{"text", "parts": [0, 1, 2], "of": 39, "document": {…}}` — the text as it was indexed.
### `GET /api/kb/search?q=…[&collections=id,id][&k=8]`
```json
{"hits": [{"doc": "d_bb23de32b2", "name": "Leave policy.md", "collection": "kb_d403eae4", "collection_name": "Policies",
           "n": 4, "page": null, "heading": "Leave", "text": "…the passage…", "score": 0.0328, "similarity": 0.71,
           "by": "both"}]}
```
`by`: found by meaning (`vector`), by exact words (`words`), or `both`.
### `POST /api/kb/{id}/reindex` → `{"ok": true, …}` — reads every document again (after changing the embedder).

---

## 16. The semantic layer

Definitions of the business's numbers, in two spaces: `user` and `model` (what the analyst proposed). The user's
wins where the names are the same.

### `GET /api/semantic`
```json
{"definitions": [{"space": "user", "name": "fee_income", "kind": "metric", "domain": "finance", "version": 3,
                  "status": "active", "label": "Fee income", "description": "Fees earned",
                  "body": {"dataset": "txns", "expr": "SUM(amount)", "filter": "txn_type = 'fee'", "format": "currency"},
                  "updated_at": …, "updated_by": "user", "shadowed": false}],
 "domains": [{"domain": "finance", "user": 5, "model": 2}], "kinds": ["metric", "dimension", "dataset", "calc", "rule"],
 "spaces": ["user", "model"], "fields": {"metric": ["dataset", "expr", "filter", "formula", "format", …], …},
 "formats": ["number", "currency", "percent", "ratio", "count"]}
```
`shadowed`: a model's definition that a user's definition of the same name overrides.

A definition's `body` by kind: **metric** `{"dataset", "expr", "filter"?}` (an aggregate) or `{"formula":
"{a} / {b}"}` (over other metrics), plus `format`, `unit`, `decimals`; **dimension** `{"dataset", "expr"}`;
**dataset** `{"source": "conn.schema.table"}` or `{"sql": "SELECT …"}`, plus `time`, `key`, `filter`, `joins:
[{"to": "<dataset>", "on": "{this}.k = {to}.k"}]`; **calc** `{"params": [..], "expr"}`; **rule** `{"text",
"applies_to"?, "sql"?}`. All take `label`, `description`, `synonyms`.

### `GET /api/semantic/{space}/{name}` → `{"definition", "history": [{"version", "body", "at", "by", "note", "changes": ["filter: … → …"]}], "sql": "…" | null, "problems": […]}`
### `PUT /api/semantic/{space}/{name}` — body `{"kind", "body", "domain"?, "note"?, "status"?}` → `{"ok", "definition", "created", "changed", "problems"}`. Every change is a new version. `400` says what to fix.
### `DELETE /api/semantic/{space}/{name}` → `{"ok": true}` (the history is kept)
### `POST /api/semantic/{space}/{name}/revert` — body `{"version": 2}` → the definition, as a new version equal to that one.
### `POST /api/semantic/model/{name}/promote` → the definition, now in the user's space.
### `POST /api/semantic/query` — body `{"metrics": ["fee_income"], "by"?: ["region"], "where"?, "grain"?, "from"?, "to"?, "order"?, "limit"?, "spaces"?, "domains"?}`
→ `{"columns", "rows", "total_rows", "sql", "dax", "notes", "by": "sql" | "dax"}`: the rows and the query that produced them.
### `POST /api/semantic/import-pbi` — body `{"path"?: "pbi/Report.pbix", "space"?, "domain"?}` → `{"ok", "domain", "dataset", "dimension", "metric", "untranslated": […]}`. Without `path`: the report open in Power BI Desktop.
### `GET /api/semantic/export[?space=user]` → every definition, as one JSON document · `POST /api/semantic/import` — body `{"data": <that document>, "space"?}`

---

## 17. Extensions (plugins)

### `GET /api/plugins` → `{"folder": "…/plugins", "plugins": [{"id", "name", "version", "description", "author", "source": "folder" | "package", "path", "enabled", "changed", "loaded", "error", "provides": {"connectors": […], "commands": […], "skills": […], "guides": […], "themes": […], "hooks": […]}}]}`
`changed`: the code is not what was enabled, so it is held back until enabled again.
### `POST /api/plugins/{id}/enable` · `POST /api/plugins/{id}/disable` → `{"ok", "plugin"?}` — enabling runs the plugin's code in the gateway: the user's decision.
### `POST /api/plugins/reload` → `{"ok", "plugins"}` — looks for plugins again.

---

## 18. Models

Models are profiles kept by LLMDyno: a model file on this computer with its launch settings (`local`), or a
model at a provider (`cloud`). **A provider's API key is accepted by these routes and never returned by any.**

### `GET /api/models[?fresh=true]`
```json
{"ok": true, "llmdyno": "0.7.0", "active": "Qwen3.8-27B · 64k", "in_use": "prof_38ed5ac4e8", "harness": "pi",
 "profiles": [{"id", "name", "kind": "local" | "cloud", "params": {…}, "ctx", "max_output_tokens", "pricing": {"input", "output", "cached"},
               "active", "on_this_computer", "model",
               "provider", "provider_name", "vendor",                                    // cloud
               "quant", "size_bytes", "model_id", "model_status", "repo", "smoke"}],     // local
 "providers": [{"id", "name", "vendor", "base_url", "api_style", "budget_usd", "spent_usd", "has_key", "models": […], "last_test", "on_this_computer", "preset"}],
 "vendors": [{"id": "anthropic", "name", "base_url", "api_style", "keys_url", "notes", "key_optional"}],
 "presets": [{"id": "azure" | "bedrock" | "vertex" | "ollama" | "lmstudio", "name", "base_url", "fields": [{"key", "label", "help"}], "notes", "key_optional"?, "local"?}],
 "models": [{"id", "name", "repo", "quant", "status", "size_bytes", "progress", "error"}],
 "downloads": [{"key", "repo", "quant", "started", "state": "running" | "done" | "failed"}],
 "limits": {"turn_max_cost_usd": 2.0, "daily_max_cost_usd": 20.0, "turn_max_tokens": 0},
 "spend": {"today_usd": 1.27, "daily_limit_usd": 20.0, "providers": [{"id", "name", "spent_usd", "budget_usd"}]}}
```
`{"ok": false, "error": …}` when LLMDyno is not installed. The three limits are settings (`PUT /api/settings`).

### `GET /api/models/choices` → `[{"id", "name", "kind", "local", "ctx", "model", "provider", "default", "price"}]` — for a model drop-down.
### `GET /api/harnesses/choices` → `[{"id", "name", "version", "default", "hint"}]` — the agent harnesses a chat can run on, the default first (since 0.6). A harness's sandbox image is built the first time a chat uses it (a few minutes, once; a `notice` says so).
### `GET /api/models/machine` → `{"cpu", "threads", "ram_gb", "gpus": [{"name", "vram_gb"}]}`

**Providers**
### `POST /api/models/providers` — body `{"vendor": "anthropic", "api_key", "name"?, "budget_usd"?, "headers"?}`, or `{"preset": "azure", "values": {"resource": "contoso"}, "api_key", …}`, or `{"vendor": "custom", "base_url", "api_style", "api_key"?, …}` → the provider.
### `PUT /api/models/providers/{id}` — any of `name`, `budget_usd`, `base_url`, `api_style`; `api_key` replaces the key (`""` removes it); `headers` replaces the extra headers (`{}` removes them) → the provider.

`headers` are sent with every request to the provider besides its key, for what is **not a secret**: Anthropic's
`anthropic-workspace-id` for a key that works across an organisation's workspaces, an API version, an organisation
id. They are kept in the clear and shown in the Studio, so a key is refused here (400): `authorization`, `x-api-key`,
`api-key`, `cookie`, any name ending in `-key` / `-token` / `-secret`, and any value shaped like a key. At most eight.
A provider in `GET /api/models` carries them as `"headers": {…}`.
### `DELETE /api/models/providers/{id}` → `{"ok", "models_removed": 2}`: the provider, its key and its models go; chats that ran on one of them return to the default model. Refused (400) while one of its models is the default.
### `POST /api/models/providers/{id}/test` → `{"ok", "error", "latency_ms", "models": […]}` · `POST /api/models/providers/{id}/reset-spend`
### `GET /api/models/price?vendor=openai&model=gpt-4o` → `{"match": {"input", "output", "cached", "context", "name"} | null}` (per million tokens, from a public catalogue)
### `GET /api/models/local-servers` → model servers already answering on this computer (Ollama, LM Studio, …).

**Models**
### `POST /api/models/profiles` — body `{"kind": "cloud", "provider", "model", "name"?, "pricing"?: {"input", "output", "cached"} | null, "params"?: {"ctx", "max_output_tokens", "reasoning_effort", "temperature", "top_p"}}`
or `{"kind": "local", "model_id" | ("repo", "quant") | "path", "name"?, "params"?: {"ctx", "gpu_layers", "cache_k", "cache_v", "thinking", "reasoning_budget", "max_output_tokens", "temperature", "top_p", "top_k", "n_cpu_moe", …}}` → the profile. `"pricing": null` looks the price up.
### `PUT /api/models/profiles/{id}` — `name`, `model`, `pricing`, `params`, `notes` → the profile · `DELETE /api/models/profiles/{id}` (chats that ran on it go back to the default model; `400` for the default itself)
### `POST /api/models/profiles/{id}/use` → `{"ok", "profile"}` — new chats run on it; an idle runtime switches now.
### `POST /api/models/profiles/check` — body `{"model_id", "params"}` → `{"verdict": "fits" | "tight" | "spill" | …, "memory": {"gpu_total", "cpu_total", "gpu_layers", "n_layer"}, "gpu": {"name", "total_mib", "free_mib"}, "headroom_mib", "decode_tps_estimate", "warnings": [{"level", "code", "text", "fix"?: {"label", "params"}}], "contexts": [{"ctx", "gpu_total"}]}` — will a local model fit with these settings (megabytes).
### `GET /api/models/defaults?kind=local|cloud[&model_id=…]` → the default parameters.

**Models for this computer**
### `GET /api/models/hub/search?q=qwen` → `[{"repo", "downloads", "likes", "updated", "gated"}]` · `GET /api/models/hub/recommended` → `[{"repo", "family", "kind", "why", "downloaded"}]`
### `GET /api/models/hub/repo?repo=unsloth/Qwen3.8-27B-GGUF` → `{"repo", "variants": [{"id", "quant", "size_bytes", "mmproj", "fits_hint"}]}`
### `POST /api/models/hub/estimate` — body `{"repo", "quant", "params"?}` → as `check`, before anything is downloaded.

The answer has the shape of `profiles/check` (`verdict`, `memory`, `gpu`, `headroom_mib`, `warnings`), with `contexts` (the need at several context sizes), `meta` (the file's own facts: `arch`, `size_label`, `n_layer`, `ctx_train`, `total_bytes`) and `params` (the settings assumed) beside it.
### `POST /api/models/hub/download` — body `{"repo", "quant"}` → `{"ok", "key"}` — in the background; resumes when interrupted.
### `GET /api/models/files` → `{"models": […], "downloads": […]}` (poll it for progress) · `DELETE /api/models/files/{id}[?files=true]`


## 19. Since 0.7 (R-023)

**Workspaces are folders.** GET /api/workspaces items carry layout (`"standard"`: made by Tharavu; `"folder"`:
a folder of the user's), pinned, ead_only, default. POST /api/workspaces with {"path"} opens a folder of the
user's as a workspace (400 for a drive root, the home folder itself, a system folder or Tharavu's own state); with
{"name", "parent"?} makes a new one. PUT /api/workspaces/{id} also takes pinned, ead_only (a folder of the
user's: the analyst may only add files, in outputs/ and .tharavu/) and default: true (new chats start there).
DELETE answers iles_deleted: a folder of the user's is only forgotten. GET /api/fs/dirs?path= lists the
folders in a folder (names only; with no path: the usual places and the drives), with efused and workspace.

**Ollama.** GET /api/ollama → {running, version, models: [{name, size, params, quant, profiles}], loaded, pulls};
GET /api/ollama/search?q=, GET /api/ollama/tags?model= (Ollama's library), GET /api/ollama/fit?name=&ctx=,
POST /api/ollama/pull {name} and DELETE /api/ollama/pull?name= (progress in pulls), POST /api/ollama/add
{name, ctx} (a copy with that context is made in Ollama, and the profile; 400 for a model that cannot call tools),
DELETE /api/ollama/models?name= (409 while a profile runs on it).

**Models in and out.** DELETE /api/models/profiles/{id}?files=true also deletes what it runs on (a local model's
file, unless another model uses it; the model in Ollama); 409 while a turn runs on it.

**Benchmarks.** GET /api/bench → {job: {state, plan_id, request, plan: {status, counts, runs, leaderboard}}};
POST /api/bench/quick-fit {ctx?, limit?} (model headers only); POST /api/bench {profiles, harnesses, benchmarks?,
iterations?} (the runtime is stopped while it runs and started again after); POST /api/bench/cancel.

**The knowledge base.** Collections carry settings: {chunking: {strategy, size, overlap}, retrieval: {mode, k,
neighbors, min_similarity}}, set with PUT /api/kb/{id} {settings}; GET /api/kb-options lists the strategies and
modes; POST /api/kb/{id}/documents takes a chunking form field (JSON) for the documents added;
POST /api/kb/{id}/preview (a ile, or document = an id, and chunking) shows the parts without keeping them.
Search hits carry span when the collection returns the parts around a hit.

**The first run.** GET /api/onboarding → {done, existing, user_name, onboarding}; PUT /api/onboarding {user_name?,
done?, skipped?, choice?}; GET /api/onboarding/checks → {machine, items: [{id, label, ok, detail, fix, optional?}],
ready}; POST /api/onboarding/recommend → {fit, model, harness, reasons}.
