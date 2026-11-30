# Architecture

Version 4.1 · 2026-11-30 (as built, after R-007 and R-008) · reasons are in [DECISIONS.md](DECISIONS.md).
The platform is called **Tharavu Labs**; internal identifiers (`localda-…`, `LOCALDA_*`, `C:\LocalDA`) keep the
working name it was built under (D-037).

```
 Browser ── Studio UI (React + TypeScript + Tailwind)        the user's phone, if switched on (D-040):
    │  REST + WebSocket                                     127.0.0.1:8790 ◄── `tailscale serve` (tailnet only,
    ▼                                                                          the owner's devices only)
┌──────────────────────── HOST (trusted) ────────────────────────────────────────────┐
│  da-server (FastAPI, project venv)                                                 │
│   ├─ UI API  :8790   sessions, live transcript, files, connections admin, status   │
│   ├─ Agent API :8791 the only host endpoint the sandbox can reach; returns no      │
│   │                  secrets                                                       │
│   ├─ Vault           AES-256-GCM, key wrapped with Windows DPAPI                   │
│   ├─ Connectors      MySQL · PostgreSQL · SQL Server · Oracle · Cassandra ·        │
│   │                  MongoDB · REST/PostgREST · Excel · CSV · JSON · Parquet ·     │
│   │                  SQLite · documents (PDF, Word, text)                          │
│   ├─ Engine          DuckDB (locked to the workspace) over the SQLite cache        │
│   ├─ Power BI        pbidriver  +  Power BI Modeling MCP (MCP client over stdio)   │
│   ├─ Reports         deck builder (python-pptx) + PowerPoint COM → PDF             │
│   ├─ Knowledge       tables, columns, profiles, notes per source; the data map     │
│   ├─ Memory          saved facts and chat summaries (SQLite + full-text search)    │
│   ├─ Web             search and budgeted page reading, guarded, logged             │
│   ├─ Look            image / PDF / slide reading: facts → text → the model's eyes  │
│   ├─ Decisions       typed one-token decisions; record → shadow → live small model │
│   ├─ Schedules       clock thread; each run is a chat; e-mail through a channel    │
│   ├─ Approvals       requests to the user, remembered grants                       │
│   └─ Runtime         llama-server, containers, harness turns, transcript stream,   │
│                      a watchdog per turn (limits, loops, stuck commands)           │
│                                                                                    │
│  llama-server :18180 (LLMDyno's llama.cpp build and profile; + thinking budget,    │
│                       + the model's vision projector on the CPU)                   │
│  Power BI Desktop (driven over DevTools :9333 and the Desktop Bridge)              │
└───────────▲──────────────────────────────▲──────────────────────────────────────────┘
            │ host.docker.internal          │
┌───────────┴──────── DOCKER ───────────────┴─────────────────────────────────────────┐
│  localda-llm   LLMDyno's logging proxy  → llama-server; writes transcript.jsonl    │
│  localda-edge  the same proxy script, pass-through → Agent API                     │
│        ▲ internal network `localda-internal` (no internet, no route to databases)  │
│  localda-agent the harness LLMDyno selected + Python data stack + `da`             │
│        /workspace  ← bind mount of the project workspace (the only shared state)   │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

## What the agent can and cannot do

| The agent can | The agent cannot |
|---|---|
| run shell and Python in its container (pandas, numpy, scipy, scikit-learn, statsmodels, seaborn, matplotlib, duckdb, openpyxl, python-pptx …) | reach the internet, the databases or the host filesystem from its container |
| search the web and read public pages **through the gateway** (`da web`), within a budget, with every request logged | send anything that names a connection, a host or a login to the web; reach a private address |
| ask for the user's permission (open their Power BI report, switch on a schedule, let a small model decide) | grant itself anything: only the user answers, in the Studio |
| read and write `/workspace` | read the vault, the DPAPI key, or any connection string |
| call `da …` / `import da` → gateway | call the UI API (connection admin lives there) |
| query sources by connection **name** | learn a host, user or password — names and types only |

## The `da` command (agent side)

One command, the same verbs from the shell and from Python (`import da`). The command list is not baked into the
client: it is fetched from the gateway, so a new gateway command is available in the sandbox without rebuilding
the image. Output is written for a model to read, not JSON: a first line `ok: …` or `error: …`, then a
pipe-separated table preview with `(showing n of N rows)`, then `note:`, `table:`, `saved:` and `hint:` lines.
From Python, `da.sql(...)` returns a DataFrame.

| Area | Commands |
|---|---|
| Orient | `da guide [topic]` · `da status` · `da plan set|next|add|drop|show` (the task list the Studio pins) |
| Sources | `da conn list` · `da conn test` · `da schema` · `da sample` · `da files` · `da know [table] [--refresh] [--note …]` · `da find <word>` |
| Get data | `da pull <conn> "<query in the source's language>" --as <name>` · `da refresh` · `da drop` |
| Analyse | `da sql "<DuckDB SQL>"` · `da tables` · `da describe` · `da profile` · `da export` · `da keys` (check a join) · `da compare` (two tables by key) · `da skill run trend|anomaly|drivers|groups|forecast|pareto|segment` · `da decide` (typed decisions over a text or a column) |
| Look things up | `da web search` · `da web read <# or url> [--ask …] [--section …]` · `da look <image, PDF or slide> [question]` |
| Remember | `da remember "<fact>"` · `da recall [words]` · `da memory` |
| Power BI | `da pbi status|new|open|attach|detach|convert|inspect|table|measure|relationship|model|dax|page|visual|layout|shot|read|refresh|save|close|guide` · `da model help|call` (Modeling MCP) · `da pbi run` (other pbidriver commands) |
| Deliver | `da deck guide|check|build [--pdf]` · `da schedule propose|list` |

`da guide` is the routing table: which tool for which job (source SQL for filtering at source, DuckDB for
cross-source joins, Python for statistics and modelling, Power BI for dashboards, the deck builder for slides).
The standing instructions a chat starts with (`AGENTS.md` in the workspace, which the harness loads) are that
guide plus three sections that depend on the moment: the notes on the sources, the **data map** (a few lines
per source: tables, size class, columns) and what this chat **remembers**. The map and the memory are frozen
for the life of a chat, so the model server's prompt cache stays valid.

A command's answer can end with `attention:` lines. That is how the gateway talks to the model mid-turn (it is
running long, it is repeating itself, a refusal is final): in the output of the next command, where it reads.

## Names in SQL

| Name | What it is |
|---|---|
| `cache.<name>` | a table pulled with `--as <name>` or saved from a query; a typed view over the SQLite cache that casts dates, timestamps and decimals back to their recorded types |
| `files.<name>` | a file in `workspace/data`, read live (Excel sheets as `<workbook>__<sheet>`) |
| `<conn>.<schema>.<table>` | a source table; a small one is copied into the cache on first use as `src_<conn>__<schema>__<table>`, a big one is refused with a hint to `da pull` a filtered part |
| `pbi.<Table>` | a table of the open Power BI model, read with DAX |

`src_` is reserved for the automatic copies, so a name the analyst chooses can never collide with one.

## Power BI: what is guarded

A Power BI model can run Power Query (M), and M can reach files, databases and the web with the user's own
rights. So the analyst never writes M (D-014):

- `da pbi table` takes SQL for the analytics engine; the gateway writes the result as Parquet inside the project
  and generates the one M expression that reads it.
- Before a project is opened or refreshed, its model and report files are scanned; any M the gateway did not
  generate, or a path outside the project, stops the command.
- `da model call` and `da pbi run` pass through only allow-listed operations; requests that carry M are refused.
- Closing answers Power BI's "Auto recovery" prompt only with "keep the files" (D-018).

That guard is about what the *analyst* brings in. A report the *user* already has is a different case (D-025),
with three ways in:

| The user has | Command | What the analyst may do | Needs |
|---|---|---|---|
| a report open in Power BI Desktop | `da pbi attach` | read pages, visuals, the model and data; capture pages | approval, once per report title |
| a `.pbix` file | `da pbi open x.pbix` | the same, read-only; `da pbi convert` saves a copy as a project in the workspace for changes | approval, per file content |
| a `.pbip` project with their own queries or scripts | `da pbi open x.pbip` | read and edit | approval, per content of those queries and scripts |

A blocking dialog of Power BI is read and reported in the command's answer instead of being waited on.

## Data flow for a cross-source question

1. `da conn list` → names and types. `da schema mssql_erp` → tables and columns.
2. `da pull mssql_erp "SELECT … WHERE txn_date >= '2026-01-01'" --as txns` → gateway runs it with the stored
   credentials, writes `cache.txns` into `workspace/cache/cache.sqlite`, records lineage and TTL.
3. `da sql "SELECT … FROM cache.txns t JOIN files.branch_master b … JOIN pbi.Sales s …"` → DuckDB joins the cache,
   a CSV and a Power BI table (pulled with DAX on first use).
4. Python in the sandbox reads results for statistics and charts (`da.sql(...)` returns a DataFrame).
5. `da pbi table` publishes prepared data into a Power BI model; `da pbi visual` builds the page, `da pbi read`
   checks its numbers, `da pbi shot` captures it.
6. `da deck build` assembles charts, captures and findings into `.pptx` / `.pdf`.

## Runtime

- **Keeper** (D-042): the scheduled task "Tharavu Labs" starts `scripts/keeper.py` at sign-in and every five
  minutes; the keeper starts da-server and starts it again whenever it ends. Task → keeper → da-server →
  llama-server, each in a Windows job that closes with its parent, so nothing is orphaned. `stop.cmd` leaves
  `state/keeper.off`, which keeps it stopped until `start.cmd`.
- **Model**: llama-server started with the arguments LLMDyno generates for the selected profile. If a server is
  already running with the same model it is used and left running; a different model on the port is an error.
- **Harness**: the id LLMDyno selected; config files, environment and the per-turn command come from LLMDyno's
  catalog. A user turn is `docker exec` of that command in `localda-agent`, continuing the session.
- **Sandbox**: `localda-agent` runs with all capabilities dropped, no new privileges, a memory, CPU and process
  limit, on the internal network only. Mounts: the workspace at `/workspace`, the sessions' harness homes at
  `/sessions` (each chat keeps its own harness history there), the `da` client read-only at `/opt/da`.
- **Transcript**: LLMDyno's proxy writes `transcript.jsonl` (requests with new messages and tool results, block
  starts, deltas, responses with token counts and speed). da-server tails it, normalises it into the event model
  in `docs/api.md` (thinking, text, tool call, tool result, artifact, usage) and pushes it over WebSocket; events
  are also stored per session so a chat can be reopened.
- **Stop**: ends every process in the sandbox except its PID 1 (D-017); the session stays usable.
- **Output scrubbing**: everything the gateway returns to the sandbox passes through a scrubber that removes any
  stored secret value (plain, URL-encoded, JSON-escaped), whatever produced it.
- **A turn, start to end** (D-024, D-033): size the request (one-token decision) → write the standing
  instructions for this chat → run the harness → every second the watchdog looks at the turn: commands run,
  repeats, failures, the time, and the processes in the sandbox (`docker exec ps`). It reminds (an `attention:`
  line), winds down (told to report, 150 s of grace) or stops; a command older than its limit is killed alone.
  After the turn: remember the chat (a summary, off the turn's thread).
- **One turn at a time, the rest queue** (D-035): a message sent while a turn runs, in any chat, waits in a
  first-come queue held by the runtime (up to 20) and starts when the turn before it ends; the Studio shows it as
  waiting, with a way to cancel. Two full-size chats at once do not fit in 16 GB of video memory (measured).
- **After start**: the source listings are brought up to date and every table without a profile is measured in
  the background (D-039), so the data map can say what category columns hold.
- **A turn cut off by a crash or a restart** is closed in its log when the server starts again (stopped, with
  the reason), so its chat does not look busy.
- **Side calls to the model**: sizing, typed decisions, summaries and image descriptions go straight to
  llama-server from the gateway with thinking off. The server runs one slot; its prompt cache in host RAM lets
  a side call and the main conversation alternate without re-reading the whole context.
- **Images** (D-029): the projector is loaded with `--no-mmproj-offload` (CPU). An image is seen in a side call
  and only its description goes back to the analyst.

## Who the UI API answers (`ui_api._request_allowed`, `remote.py`)

The UI API has no login. Every HTTP request and every WebSocket goes through one check:

| Request | Answered? |
|---|---|
| host `localhost` / `127.0.0.1` on the Studio's port, no foreign `Origin` | yes |
| any other host name (a LAN address, a public name, a name pointed at 127.0.0.1) | no, `403` |
| a foreign `Origin` | no, `403` |
| this machine's own Tailscale name or address, **and** `remote_access = tailscale`, **and** Tailscale connected, **and** `Tailscale-User-Login` = the account this machine is signed in with | yes |
| the same without the header, or with another account's login | no, `403` with the reason |

The server itself stays bound to 127.0.0.1. `tailscale serve` (set up once by the user) forwards from the tailnet
to it and adds the header. The agent API (8791) is not forwarded. Reasons and limits: D-040, G-19.

## The Studio (`ui/`)

One page, three columns: conversations (resizable, foldable) · the chat · a side panel chosen from an icon rail
(Files, Data, Sources, Memory, Schedules, Settings, System; resizable, foldable). Below 760 px it is one column
(D-041).

| Part | File | What it does |
|---|---|---|
| Event model | `events.ts` | folds the event stream into turns, messages and blocks; the task list; what is being done now |
| Layout of a turn | `segments.ts` | question → *work group* (every thought, command and short remark between two pieces of prose) → answer |
| Transcript | `components/Transcript.tsx`, `ToolCall.tsx` | a work group is one line when the turn is over and its latest steps while it runs; each step is one line that opens; permission cards; files folded under the answer |
| Answer | `components/Markdown.tsx` | Markdown as a report: lead paragraph, tables with **Copy table**, workspace pictures as figures, callouts; pictures from anywhere else are not loaded (D-036) |
| Task dock | `components/TaskDock.tsx` | what it is doing, the task list, clock, step count, running commands with **End** |
| Message box | `components/Composer.tsx` | send or queue; the memory of this chat; whether web lookups are on |
| Panels | `components/Panels.tsx`, `Knowledge.tsx`, `MemoryPanel.tsx`, `SchedulesPanel.tsx`, `SettingsPanel.tsx` | each reads and writes through `docs/api.md` |
| Panel widths | `components/Resizer.tsx` | drag, arrow keys, double-click to reset, remembered in the browser |
| On a phone | `narrow.ts` (`NARROW` = 760 px), `App.tsx` | one column: no icon rail, a header button opens the panels full-screen with a tab strip; the conversations list lies over the chat; the Back button closes what is open (D-041) |

`?mock=1` runs the same UI on an in-memory backend with a scripted turn (`mock.ts`), for looking at it without
the model, Docker or a database.

## State kept on this computer (`state/`, outside the workspace, never mounted into the sandbox)

| File | Holds |
|---|---|
| `vault/` | connections with encrypted secrets; the key wrapped with DPAPI |
| `settings.json` | every setting that differs from its default (defaults in `da_server/config.py`), `remote_access` among them |
| `sessions/<id>/` | a chat's events, its plan (`plan.json`), its memory snapshot, the harness's own history |
| `knowledge.sqlite` | tables, columns, row counts, profiles, notes |
| `memory.sqlite` | saved facts, chat summaries, their full-text index |
| `approvals.json` | requests and grants |
| `schedules.json` | schedules and their last 30 runs |
| `decisions/<name>/` | a named decision: its definition, every recorded answer, the trained model, the audit report |
| `web_cache/`, `look_cache/` | fetched pages (24 h) and image descriptions (by file hash and question) |
| `logs/web.jsonl`, `logs/agent_calls.jsonl` | every web request and every `da` command the analyst ran |
| `logs/keeper.log`, `logs/server.log` | when the keeper started and restarted the server; the server's own output |
| `keeper.off`, `keeper.lock` | stopped on purpose (`stop.cmd`); one keeper at a time |

## Workspace layout (`H:\Python\Local DA\workspace`, mounted at `/workspace`)

```
workspace/
  data/        files the user drops in (csv, xlsx, json, parquet, pdf …) → schema `files`
  cache/       cache.sqlite (pulled data + catalog)
  outputs/     charts, exports, decks, Power BI captures
    scheduled/<name>/<date_time>/   what a scheduled run produced, with a summary.md
  pbi/         Power BI projects (PBIP)
  notes/       the agent's working notes and scripts
```

## Repository layout

```
da_server/     FastAPI backend (vault, connectors, engine, powerbi, reports, runtime, api; and from R-006:
               watchdog, plans, approvals, knowledge, memory, web, look, decisions, schedules, skills, llm, context)
da_client/     the `da` CLI + Python module, mounted read-only in the sandbox; `skills/` holds the analysis recipes
ui/            React + TypeScript + Tailwind (Vite)
docker/        agent image, test databases (compose + seed)
scripts/       setup, selection, diagnostics
tests/         unit, integration, security, end-to-end
ledger/        this folder
workspace/     the agent's working folder (see above)
```
