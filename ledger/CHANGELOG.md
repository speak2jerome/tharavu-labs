# Changelog

Newest first. Covers files in the project and changes made to the machine.

## 2026-11-30 — third round (R-007)

### Machine
- The model server was stopped and started several times: for the two-chats measurement
  (`scripts/measure_parallel.py` starts llama-server by hand on port 18755 in three configurations), and to prove
  `start.cmd` and the crash protection (the Studio's process was killed on purpose once).
- Docker Desktop was found stopped on the morning of 2026-11-30 and started again with `llmdyno start-docker`;
  the six test databases were started with `docker compose … up -d`.
- `start.cmd` was run once; it opened the Studio in the default browser.
- A git repository was created in the project folder and published to GitHub as `tharavu-labs` (private).
  Commits are authored with the account's GitHub no-reply address, set for this repository only.
- Tailscale (R-008), on JERRYS-PC: Chrome was started and left open; `tailscale up` was run and the sign-in done
  with Google in that Chrome (account chooser, no password typed); the Tailscale tray app (`tailscale-ipn.exe`)
  was started, since the connection dropped when the command-line client exited; a forwarder was added with
  `tailscale serve --bg --http=8790 http://127.0.0.1:8790` (kept by Tailscale across restarts; remove with
  `tailscale serve --http=8790 off`). No firewall rule, no open port on the LAN, no change to Windows settings.
  An earlier attempt had opened the sign-in page in the browser of another computer (the one the user was
  sitting at), where a web filter blocked it; nothing was changed there and the tab was closed.
- The setting `remote_access` of Tharavu Labs was changed from `off` to `tailscale` (in `state\settings.json`).
- A scheduled task **"Tharavu Labs"** was created for the user ADMIN (R-010, D-042; no administrator rights):
  at sign-in and every five minutes it starts `scripts\keeper.py` without a window, which keeps the Studio
  running. Remove it with `.venv\Scripts\python.exe scripts\autostart.py --remove`. The Studio now runs under
  it; before, it ran as a preview server of the Claude app, which ended it at 12:20 while it was in use from
  the phone. For the tests of T-039 the server and the keeper were killed on purpose, once each.
- Removed `C:\LocalDA\pbi_probe` (throwaway Power BI projects from the first round's probes).
- The end-to-end cases wrote test files into `workspace\outputs`, `workspace\pbi` and `workspace\notes` (names
  starting with `uc`), created and removed a schedule, facts, notes and permissions of their own, and changed
  the setting `tool_max_seconds` for one case and put it back.

### Project
- **Name:** the platform is Tharavu Labs in everything a user reads (D-037): Studio, README, titles, generated
  files, e-mails, package names; version 0.3.0. Internal identifiers keep `localda`.
- **Queue** (D-035): `runtime.py` (`submit`, `cancel_queued`, the queue in the status), `ui_api.py`
  (`POST …/messages` queues, `DELETE /api/queue/{id}`), `schedules.py` (a scheduled run waits behind the queue).
- **Answers as reports** (D-036): `guides.py` ("How to answer"), `ui/src/components/Markdown.tsx` (figures from
  workspace paths only, **Copy table**, numeric alignment, callouts), `Transcript.tsx` (files folded under the
  answer, charts not embedded shown as a fallback), `schedules.py` (a picture in an answer becomes "see
  attachment" in the e-mail).
- **Panels** (D-038): `ui/src/components/Resizer.tsx`; fold buttons and Ctrl+B / Ctrl+Alt+B in `App.tsx`.
- **What the first end-to-end runs showed** (D-039, T-034): `knowledge.py` (`profile_missing`,
  `category_values`, values in the data map), `main.py` (background measuring), setting `profile_on_start`;
  `guides.py` (never estimate what the data records; `Read as:`; the recipes named in the routing table).
- **Also from the end-to-end runs:** untidy key columns named in the data map (`knowledge.quirks`); starting a
  chat clean no longer blocks "remember that …" (`memory.py`); a tool call stuck inside the harness stops the turn
  after 90 s with its name (`watchdog.py`); `save_settings` writes only what differs from the defaults.
- **From the user's own chat of the night before** (PERFORMANCE §4.2, item 6): `da pbi --help` and friends list
  the group's commands (`da_client/da.py`); `pbi read`, `pbi shot` and `pbi layout` take a page name without
  `--page`; `pbi dax` runs a bare expression as a one-row query and explains a DAX error; a dialog whose text
  cannot be read says so (`powerbi.py`).
- **Defects fixed:** a turn cut off by a restart looked busy for ever (`sessions.py`, `tests/test_sessions.py`);
  the Power BI line of the System panel claimed a report was open after its window had been closed
  (`powerbi.py`); sending to a chat that no longer exists (`App.tsx`); a remembered panel width overwritten by a
  narrow window (`Resizer.tsx`).
- **Tests:** `tests/usecases/cases2.py` (UC-11 … UC-17), `scripts/run_usecases.py` (host-side hooks, standing in
  for the user on permission prompts, video-memory sampling), `tests/test_runtime.py` (queue),
  `tests/test_knowledge.py` (category values), `ui/src/__tests__/markdown.test.ts`; 38 UI unit tests.
- **Remote access** (D-040, R-008): `da_server/remote.py` (new), `ui_api.py` (`_request_allowed` for HTTP and
  the WebSocket, `GET /api/remote`), setting `remote_access` (`off` by default), the Settings group "From your
  phone or another computer" with the address to open, `tests/test_remote.py`.
- **The Studio on a phone** (R-008, R-009, D-041): below 760 px one column. No icon rail: a header button opens
  the panels full-screen with a tab strip and "← Chat"; the conversations list lies over the chat; the phone's
  Back button closes them (`ui/src/narrow.ts`, `App.tsx`). Welcome, message box and footer sized for a phone
  (`Composer.tsx`); a chat with nothing in it opens at the top (`Transcript.tsx`); hover-only controls shown on
  touch, thin scrollbars for a mouse only, tables scroll sideways instead of breaking words (`index.css`);
  the layout shrinks for the on-screen keyboard (`index.html`).
- **Keeping it running** (R-010, D-042): `scripts/keeper.py`, `scripts/autostart.py`, `stop.cmd`; `start.cmd`
  starts the task when it is installed and only opens the browser when the Studio already runs;
  `.gitattributes` (batch files keep Windows line endings); `.claude/launch.json` attaches to the running
  Studio instead of starting one.
- The file name of the user's own report no longer appears in examples and tests.
- `.gitignore`: `state/`, `sandbox_home/`, `workspace/*`, environments, build output, logs.
- Ledgers: REQUESTS R-007, PLAN phase 11, DECISIONS D-035…D-042, ARCHITECTURE v4, TESTS T-020 onward,
  PERFORMANCE §3–4, OPEN_QUESTIONS, `docs/api.md` (queue, pictures).

## 2026-11-30 — second round (R-006)

### Machine
- Downloaded `mmproj-F16.gguf` (0.86 GB, the model's vision projector) to
  `C:\LocalDA\llmdyno\models\unsloth__Qwen3.8-27B-GGUF\` with the user's consent (Q-3).
- Installed into the project venv: `ddgs` 9.16.1, `trafilatura` 2.4.0 (with `lxml` 6.2.0), `pypdfium2` 5.15.2;
  `scikit-learn` 1.9.1, `joblib` 1.6.0 and `scipy` 1.18.1 are now runtime dependencies (were test-only).
- llama-server is now started with a thinking budget (`--reasoning-budget 2048`) and the projector on the CPU
  (`--mmproj … --no-mmproj-offload`). Video memory in use by the model is unchanged (14.4 GB).
- New state files under `state\`: `knowledge.sqlite`, `memory.sqlite`, `approvals.json`, `schedules.json`,
  `decisions\`, `web_cache\`, `look_cache\`, `logs\web.jsonl`.
- The gateway now makes outbound web requests when the analyst searches or reads a page (D-028). Before this
  round nothing in the application reached the internet. Every request is in `state\logs\web.jsonl`.
- Power BI Desktop was opened and closed by tests and probes on throwaway reports under the test folder; the
  attach test attaches to a window the test itself opened. The tests do not touch reports in `workspace\pbi`.

### Project: new modules (`da_server/`)
- `watchdog.py` (turn limits, loop and failure detection, process watcher), `context.py` (the turn a command
  belongs to), `plans.py` (`da plan`), `approvals.py` (requests and grants).
- `knowledge.py` (`da know`, `da find`, the data map), `memory.py` (`da remember`, `da recall`, `da memory`),
  `web.py` (`da web search|read`), `look.py` (`da look`), `llm.py` (side calls to the model),
  `decisions.py` (`da decide`, record → shadow → live), `schedules.py` (`da schedule propose|list`, the clock),
  `skills.py` (`da keys`, `da compare`, the skill catalogue), `connectors/delivery.py` (SMTP channel).
- `da_client/skills/`: `trend`, `anomaly`, `drivers`, `groups`, `forecast`, `pareto`, `segment` and their
  shared helpers.

### Project: changed
- `config.py`: 23 new settings with typed validation. `commands.py`: `attention:` lines for agent calls,
  result filters, hints from errors, `da schema` served from the knowledge store.
- `runtime.py`: sizing, standing instructions per chat, the watchdog loop, killing one command, hooks after a
  turn, projector and thinking budget, `turn` and `vision` in the status.
- `guides.py`: the start guide rewritten (size the request, concrete answers to vague requests, scope, refusals,
  plans); sections for notes, the data map and memory.
- `powerbi.py`: `attach`, `detach`, `convert`, `inspect`; `.pbix` read-only; approval instead of refusal for the
  user's own projects; dialogs reported; instance cache; apostrophes in paths.
- `engine.py`: SQL helpers (`initcap`, `title`, `proper`, `clean_key`, `pct`, `safe_div`).
- `ui_api.py`: endpoints for approvals and grants, plans, processes, knowledge, memory, schedules, decisions;
  settings validation (see `docs/api.md` §7–12).
- `ui/`: transcript rewritten around folded work groups; task dock; approvals in the chat and in the header;
  memory control under the message box; side panels moved to an icon rail with new Memory, Schedules and
  Settings panels and a "Known tables" view; new files `segments.ts`, `components/{TaskDock,Knowledge,
  MemoryPanel,SchedulesPanel,SettingsPanel,panel}.tsx`; 35 unit tests.
- `pyproject.toml`: new dependencies; pytest marker `web`.
- `scripts/`: `session_report.py`, `calls_report.py` (performance evidence), `get_vision_projector.py`,
  `da_host.py` (run `da` from the host against the running Studio), `try_skills.sh`.
- Tests: `test_brakes.py`, `test_knowledge.py`, `test_memory.py`, `test_web.py`, `test_look.py`,
  `test_decisions.py`, `test_schedules.py`, `test_tools.py`, `smtp_sink.py`; additions to `test_runtime.py`,
  `test_powerbi.py`, `test_sandbox.py`, `mock_llm.py`.
- Ledgers: REQUESTS R-006, PLAN phase 10, PERFORMANCE (new), DECISIONS D-024…D-034, ARCHITECTURE v3,
  OPEN_QUESTIONS (Q-3, Q-4, G-5…G-12, A-6…A-10), TESTS T-019 onward, `docs/api.md`.

## 2026-11-29 (night)

### Machine
- LLMDyno plan `plan_10d9761e45` finished (24 runs). `llmdyno serve` is still running on port 8777.
- `state\settings.json` created: model profile `prof_38ed5ac4e8` (Qwen3.8-27B UD-IQ3_XXS, 64k), harness `pi`,
  Power BI Modeling MCP EULA accepted (Q-1).
- The six test databases registered in the real vault as `erp`, `crm`, `lending`, `fin`, `telemetry`, `digital`
  (read-only `da_reader` accounts), all tested OK.
- The Studio was started with the real model for the end-to-end runs; containers `localda-agent`, `localda-llm`,
  `localda-edge` and network `localda-internal` exist while it runs.

### Project
- `README.md`, `start.cmd` (one-command start), `scripts/select_runtime.py`, `scripts/add_test_connections.py`,
  `scripts/run_usecase.py` (one turn through the Studio API, live), `scripts/run_usecases.py` and
  `tests/usecases/` (the ten end-to-end cases with checks against the ground truth).
- `da_server/main.py`: a second start reports that the Studio is already running instead of failing on the port.
- `da_server/runtime.py`: the user's standing notes (`notes/README.md`) are picked up on every turn, not only at
  start; llama-server is tied to the Studio process (D-023).
- `da_server/sqlguard.py`, `connectors/`, `redact.py`, `commands.py`: identity guard and identity scrubbing of
  messages (D-021); exact row counts in `da schema` (D-022); `da pull` prints small results in full.
- `da_server/reports/pdf.py`: export no longer leaves a PowerPoint process behind (T-017).
- `ui/`: events are flushed on a timer as well as on animation frames, so a hidden tab keeps up; several `da`
  calls in one shell command render as separate calls with their own results (31 unit tests).
- Ledgers: PLAN, ARCHITECTURE (as built), DECISIONS D-020…D-023, MODEL_SELECTION sections 4 and 5, TESTS
  T-010…T-018, OPEN_QUESTIONS (known gaps, pbidriver findings).

## 2026-11-29 (evening)

### Machine
- Built Docker image `localda-agent:pi-1.4.0` (LLMDyno's Pi harness image + duckdb, seaborn, statsmodels,
  openpyxl, python-pptx, pypdf, python-docx and the `da` client).
- Tests create and remove their own containers and networks, all prefixed `localda-test`; nothing of theirs is
  left running after a run.
- Power BI Desktop was started and closed many times by the Power BI tests and probes, each time on throwaway
  projects under the test folder or `C:\LocalDA\pbi_probe`. Power BI's "Auto recovery" prompt (recovered files
  from earlier sessions of yours) came up on close; it was only ever answered "Yes, I want to view the files
  later" (D-018). Your recovered files were not removed.
- PowerPoint is started windowless by the deck export and its tests, and quit again; a PowerPoint that was
  already open is left alone.
- `ui/node_modules` installed with npm (Vite 8, React 19, Tailwind 4, TypeScript 7, vitest 5); `ui/dist` built.
- In the venv, used from here on: `mcp` 2.3 (client for the Modeling MCP), `psutil`, `pywin32`, `websockets`,
  `httpx`, `pillow`.
- Saved two notes in Claude's project memory: keep the ledgers; no delegated agents.

### Project
- `da_client/da.py` — the analyst's `da` command and Python module (standard library only).
- `da_server/`: `agent_api.py`, `ui_api.py`, `main.py`, `sessions.py`, `sandbox.py`, `llmdyno_bridge.py`,
  `runtime.py`, `powerbi.py`, `reports/` (`deck.py`, `pdf.py`, `commands.py`); `guides.py` extended.
- `docker/agent/Dockerfile`; `scripts/llmdyno_helper.py`, `scripts/probe_powerbi.py`, `scripts/contact_sheet.py`.
- `ui/` — the Studio (React + TypeScript + Tailwind): transcript with thinking, tool calls, code and output;
  tables and images inline; sessions; files; connections; data catalog; status. `?mock=1` replays recorded events.
- `examples/deck/build_example.py` and its rendered decks; `docs/evidence/powerbi_live_test_page.png`.
- `tests/`: `mock_llm.py`, `test_agent_api.py`, `test_security.py`, `test_sandbox.py`, `test_runtime.py`,
  `test_ui_api.py`, `test_powerbi.py`, `test_deck.py`.
- `run.py`, `.claude/launch.json`.
- Fix (found by test): the PDF / image export left a PowerPoint process behind when two exports ran back to
  back, and held COM objects past the point PowerPoint had gone. The export now tracks the process it started
  by id, keeps no outside reference to PowerPoint objects, and waits for its process to exit.
- Fix (found by test): the open Power BI model showed up as a connection type in the Connections form; it is an
  internal source now and cannot be added or edited as a connection.

## 2026-11-29 (later)

### Machine
- Started `llmdyno serve` (dashboard on http://127.0.0.1:8777, logs in `C:\LocalDA\logs`) and launched plan
  `plan_10d9761e45` "Local DA selection 2026-11-29": 3 profiles × 4 harnesses × 2 benchmarks = 24 runs.
- Created three LLMDyno profiles (`DA Qwen3.8-27B IQ3_XXS 64k`, `DA Qwen3.8-27B Q2_K_XL 64k`,
  `DA Qwen3.6-35B-A3B IQ3_XXS 48k (3 expert layers on CPU)`) and benchmark `da_branch_analytics` in
  `C:\LocalDA\llmdyno\benchmarks`.
- Pulled and started six test databases (compose project `localda-testdbs`, all on 127.0.0.1): MySQL 8.4,
  PostgreSQL 16, SQL Server 2022 Developer, Oracle Free 23, Cassandra 5, MongoDB 7. The user approved accepting
  the SQL Server and Oracle licence terms for these containers (Q-2).
- Installed into the venv: FastAPI, uvicorn, duckdb 2.0.1, pandas 3.1, pyarrow, sqlglot, the six database
  drivers, `pyasyncore` (needed by the Cassandra driver on Python 3.12), cryptography, python-pptx, matplotlib,
  seaborn, pypdf, python-docx, pytest, scikit-learn.
- DuckDB extensions `sqlite` and `excel` installed under `%USERPROFILE%\.duckdb\extensions`.
- Three helper agents were launched and stopped within seconds at the user's request (R-005); they left nothing.

### Project
- `testdata/meridian.py` (synthetic bank generator + ground truth), `testdata/sources_truth.py` (cross-source
  truth), `testdata/load_sources.py` (loads the six databases and `workspace/data`), `testdata/sources.json`,
  `testdata/truth.json`.
- `bench/`: the LLMDyno data-analyst benchmark (prompt, hidden grader, reference) and its builder.
- `docker/testdbs/docker-compose.yml`.
- `da_server/`: `config.py`, `vault.py`, `redact.py`, `sqlguard.py`, `connectors/` (PostgreSQL, MySQL,
  SQL Server, Oracle, SQLite, Cassandra, MongoDB, REST, files), `engine.py`, `commands.py`, `guides.py`.
- `tests/`: `conftest.py`, `test_vault.py`, `test_sqlguard.py`, `test_sources.py`.
- `scripts/probe_duckdb_lockdown.py`, `scripts/probe_sqlite_types.py`.
- `docs/api.md` (backend ↔ UI contract), `pyproject.toml`.

## 2026-11-29

### Machine
- Started Docker Desktop; it failed on a stale socket (`%LOCALAPPDATA%\Docker\run\dockerInference`). Ran
  `llmdyno repair-docker`: moved `Docker\run` → `Docker\run.stale-20261129-184102` and
  `docker-secrets-engine` → `docker-secrets-engine.stale-20261129-184102`, restarted Docker. Nothing deleted.
- Installed LLMDyno 0.6.3 as a uv tool (`llmdyno` on PATH via `%USERPROFILE%\.local\bin`).
- Created `C:\LocalDA\llmdyno` (LLMDyno data folder); loaded LLMDyno's bundled sample results into it.
- Installed llama.cpp b12844 (CUDA 13) into `C:\LocalDA\llmdyno\bin\llama.cpp\b12844-cuda-13`.
- Installed uv-managed Python 3.12.12.
- Downloading GGUF models into `C:\LocalDA\llmdyno\models`: Qwen3.8-27B UD-IQ3_XXS (done, 10.2 GB),
  Qwen3.8-27B UD-Q2_K_XL, Qwen3.6-35B-A3B UD-IQ3_XXS.
- A first `llmdyno` call before `LLMDYNO_DATA` was set created an empty database under the Store Python's
  private folder (`…\Packages\PythonSoftwareFoundation.Python.3.12…\LocalCache\Local\LLMDyno\llmdyno.db`,
  573 KB). Unused; left in place.

### Project
- Created `.venv` (Python 3.12.12); installed `pbidriver` 0.3.1 and the `mcp` SDK.
- Added `scripts/inspect_mcp.py` (lists an MCP server's tools and their schema size).
- Added `ledger/` (this folder): README, REQUESTS, PLAN, ARCHITECTURE, DECISIONS, SYSTEM, MODEL_SELECTION,
  CHANGELOG, TESTS, OPEN_QUESTIONS.
