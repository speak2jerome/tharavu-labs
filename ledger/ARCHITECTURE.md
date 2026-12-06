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

## Since 0.4 (R-011, R-012): what was added, and where it sits

Nothing above changed its shape: there is still one trusted gateway on the host and one offline sandbox. What was
added sits on one side of that line or the other.

```
                         the user's browser (the Studio)          tharavu_labs.client · npm tharavu-labs
                                        │  /api  (this computer only)        │
┌───────────────────────────────────────▼───────────────────────────────────▼──────────────────────────────┐
│ GATEWAY (host, trusted)                                                                                  │
│  vault ── connectors (+ plugin connectors) ── engine: one DuckDB per workspace                           │
│  semantic.py   definitions → one SQL statement         library.py   documents → parts → vectors + words  │
│  uploads.py    what was attached, and in which form     reports/     decks · documents · workbooks        │
│  models.py ──► llmdyno_helper.py (LLMDyno's own interpreter): providers, keys, profiles, the model hub   │
│  plugins.py    code the user switched on                pbi_offline.py   Power BI from files             │
│  hostos.py     what differs between Windows, macOS and Linux                                             │
└──────┬───────────────────────────────────────────┬───────────────────────────────────────────────────────┘
       │ agent API (never returns a secret)        │ starts
┌──────▼─────────┐   internal Docker network   ┌───▼──────────────┐        ┌─────────────────────────────┐
│ edge proxy     │◄────────────────────────────│ SANDBOX (agent)  │───────►│ LLM proxy                   │
└────────────────┘        no internet          │ one workspace    │        │ holds the provider's key    │
                                               │ /opt/da (ro)     │        │ prices each response        │
                                               │ /opt/da_ext (ro) │        │ enforces the ledgers        │
                                               └──────────────────┘        └──────┬──────────────────────┘
                                                                                  │
                                                     llama-server on this computer, or a provider's API
```

### Home and workspaces (`config.py`, `workspaces.py`; D-043)
`config.HOME` is the checkout when run from source and `~/TharavuLabs` (or `THARAVU_HOME`) when installed. A
workspace is a folder; the registry is `state/workspaces.json`. `config.WORKSPACE` is not a constant: it is
resolved on every access to the workspace of whoever is asking (the chat whose turn runs, or the workspace the
Studio named with `X-Workspace`). There is one DuckDB engine and one cache per workspace. Before a turn the
runtime starts the agent container on the chat's workspace when it is not the one mounted (`Runtime._mount`).

### What a chat carries (`sessions.py`)
`workspace`, `memory`, `kb` (collections), `semantic` (spaces and subject areas), `model`. The standing
instructions written before each turn follow them: the semantic layer and the knowledge base appear as sections
only in chats that carry them.

### Text into vectors (`ingest.py`, `vectors.py`, `library.py`, `uploads.py`; D-044, D-046)
A document is read into blocks with page and heading, cut into parts of about 900 characters that never separate
a heading from its text, embedded (MiniLM as ONNX on the CPU; a hashing embedder or an embeddings server as
alternatives) and stored (Chroma, or SQLite and numpy). Search runs the vector query and a full-text query and
fuses the ranks. Knowledge-base collections are global; an attachment's index belongs to its workspace.

### The semantic layer (`semantic.py`; D-045)
`state/semantic.sqlite`: `definitions` (the head of each) and `versions` (every change). `compile_query` builds
one CTE per dataset and one per (dataset, filter) group of metrics, joins datasets along their declared joins,
and returns the SQL with the result. Calculations are DuckDB macros. Power BI models come in through
`pbi_files.py` (TMDL, TMSL, `.pbix`) or the open report.

### Models (`models.py`, `llmdyno_helper.py`, `llm.py`, `llm_anthropic.py`; D-050)
A model is an LLMDyno profile. `describe` returns how to run it: for a local model the llama-server command line;
for a cloud model the upstream, the API style, the prices, the budgets and the key. The key goes into the LLM
proxy container's environment through a file that is deleted at once. The proxy prices each response into the
transcript (`cost_usd`), writes the ledgers, and refuses a request when a ledger is used up. `Runtime.ensure_model`
runs before every turn; `Watch.spend` winds a turn down at its cost or token limit. The gateway's own side calls
go straight to llama-server for a local model, and through the proxy's published loopback port for a cloud one.

### Plugins (`plugins.py`, `tharavu_labs/sdk.py`; D-048)
Discovery reads folders and entry points and imports nothing. Enabling records a fingerprint of the code in
`state/plugins.json`. A plugin's recipes are copied to `sandbox_share/skills`, mounted read-only at `/opt/da_ext`.

### Other systems (`hostos.py`, `keeper.py`, `autostart.py`, `pbi_offline.py`, `reports/convert.py`; D-049)
See the table at the top of `hostos.py`. The commands of the group "Power BI" pass through a guard
(`commands.GUARDS`): where there is no Power BI Desktop, the guard answers from the report's file or says what to
build instead, and `guides.get` rewrites the pages the analyst reads to match.

### State added (`state/`, never mounted into the sandbox)
`workspaces.json`, `semantic.sqlite`, `library.sqlite`, `vectors/`, `uploads/<workspace>.json`, `plugins.json`,
`model_providers.json` (which preset a provider was made from, and its extra headers; no secrets),
`runtime/powerbi_file.json`.
A provider's key: on Windows it is not in `state/` at all, it is in LLMDyno's own store (DPAPI). On macOS and Linux
it is in the vault (`state/vault/kept.json`, D-058).

## Since R-014: what changed in how it is put together

### Where a provider's key is kept, by system (`models.py`, `vault.py`, `llmdyno_helper.py`; D-058)
| | Windows | macOS, Linux |
|---|---|---|
| At rest | LLMDyno's `secrets.json`, each value encrypted with DPAPI | the vault: `state/vault/kept.json`, AES-256-GCM, the vault's key in the Keychain or the keyring |
| How LLMDyno gets it | reads its own store | `models._ask` and `Runtime._describe` put `_keys` ({provider id: key}) into the request to the helper process (standard input); the helper gives them to LLMDyno with `llmdyno.session_keys()` for that one process (LLMDyno 0.7; before, it patched `llmdyno.secrets.get/has`) |
| While a chat runs | the proxy container's environment, through a file deleted at once | the same |

The vault grew single named secrets for this (`keep`, `kept`, `kept_names`); they are scrubbed from output like
every other stored secret. Until LLMDyno 0.7, `models.overview` moved a key LLMDyno held in the clear into the vault;
since 0.7 LLMDyno keeps such a key in the Keychain or the Secret Service, and it is used from there (R-031).

### Who the containers run as (`sandbox.run_as`, `sandbox.limits`; D-059)
Docker Desktop: as the image says (root, every capability dropped for the agent); its file sharing gives what is
written to the folder's owner. Docker Engine on Linux: `--user <uid>:<gid>` of the Studio's own user for the agent
and both proxies, with `HOME`, `USER` and `LOGNAME` set for the agent. Rootless Docker: nothing added. The agent's
memory and CPUs are the settings, capped at what `docker info` reports.

### Reasoning that is signed (`thinking.py`, `Runtime.write_agent_files`; D-056)
`Runtime.signs_its_reasoning()` is true for a model whose profile says it thinks adaptively. For such a model the
chat's standing instructions are written once (`sandbox_home/<chat>/.turn/standing_first.md`) and what changed
since goes to the end of the user's message; `thinking.forget` strips signed blocks from the harness's stored
history when the provider refuses it, and the turn's loop sends the message once more. Other models: instructions
written afresh each turn.

### What is told to the user at the end of a turn (`Runtime._turn`, `watchdog.py`)
The watchdog queues notices for the user; the runtime reads them once a second while the harness runs and once
more when it has ended, before the turn's end is recorded.

### Versions, CI, releases (`scripts/release.py`, `.github/workflows/`; D-060, D-061)
One version in five places, written by `release.py`. `ci.yml`: version check → Studio and npm tests → Python
tests on three systems → the whole suite on Docker Engine → packages built and checked → the wheel installed and
smoke-tested on three systems. `release.yml` (a tag `v*`): check → build → verify on three systems → PyPI and npm
→ GitHub release; by hand it stops before publishing. `scripts/smoke.py` is what both run against an installed
package; `scripts/check_packages.py` is what looks inside the files.

### The npm package (`js/`; D-063)
A typed client (`Studio`) and a launcher with one command, `tharavu-labs`, which runs the Python program: an
installed `tharavu` found on the PATH by its own search (never itself), else `uvx`, else `pipx`.

## Since R-031: LLMDyno's public API (LLMDyno 0.7, API 1.x; D-083)

`llmdyno_helper.py` still runs under LLMDyno's own interpreter and answers in JSON, but every call goes through
`llmdyno.__all__`, and it refuses an LLMDyno whose `API_VERSION` is not 1.x with what to install (`tharavu doctor`
and onboarding say the same).

| The bridge's action | LLMDyno 0.7 |
|---|---|
| `describe` | `Profile.launch_spec(harness, proxy=, session_id=, include_key=True)`: the llama-server command line, the harness's files, environment and commands, and the proxy's environment, which the gateway starts its proxy with (its own values over LLMDyno's: `sandbox.start_proxy(settings=)`) |
| keys from the vault | `llmdyno.session_keys({provider id: key})` for the one process |
| a cloud model on an existing provider | `Provider.cloud_model(model, …)` |
| extra headers | `Provider.update(headers=)`, sent by LLMDyno's proxy and its connection test |
| `paths`, `specs` | `llmdyno.paths()` (with `llama_cpp_status()`), `llmdyno.machine()` |
| lists | `list_profiles`, `list_providers`, `list_models`, `vendors`, `list_harnesses` (`.to_dict()`) |
| `profile_check` of settings not yet saved | not public (U-7): LLMDyno's own check, else `Model.contexts()` |

Claude: LLMDyno's proxy turns a thinking budget into adaptive thinking and adds the effort (`ANTHROPIC_THINKING`,
`EFFORT`); `launch_spec()["thinking"]` is `adaptive` or `budget`. `thinking.py` still keeps a chat's instructions fixed
for an adaptive model and recovers a refused history once; LLMDyno's proxy strips refused thinking blocks first.

## Repository layout

```
da_server/     the gateway (FastAPI): vault, connectors, engine, runtime, the two APIs, and everything listed above;
               _assets/studio is the built Studio, llmdyno_helper.py is run by LLMDyno's interpreter
da_client/     the `da` CLI + Python module, mounted read-only in the sandbox; `skills/` holds the analysis recipes
tharavu_labs/  the public Python surface: sdk, testing, client, and the `tharavu` command (cli)
ui/            the Studio: React + TypeScript + Tailwind (Vite); `npm run build` writes into da_server/_assets/studio
js/            the npm package: a typed client and the `npx tharavu-labs` launcher
docker/        the agent image's Dockerfile, test databases (compose + seed)
examples/      two plugins (a connector in one file; a package), a deck showcase
docs/          api.md (the Studio's API), plugins.md (the SDK), evidence, screenshots
scripts/       selection, diagnostics, end-to-end runs; keeper.py and autostart.py hand over to da_server
tests/         unit, integration, security, the sandbox with a scripted model, end-to-end cases
ledger/        this folder
workspace/     the first workspace (see above); workspaces/ holds the others
```
