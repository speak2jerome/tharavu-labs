# Plan

Status: ☐ not started · ◐ in progress · ☑ done · ✗ dropped. Updated as work moves.
Last update: 2026-12-07 (Phase 23: R-024 to R-027, 0.6.3 on PyPI, npm (from CI) and GitHub; the website, in Google and Bing).

## Phase 0 — Survey and research ☑
- ☑ Hardware, disks, installed software ([SYSTEM.md](SYSTEM.md))
- ☑ Read LLMDyno 0.6.3 and pbidriver 0.3.1 documentation and the relevant LLMDyno source
- ☑ Measure the tool-schema cost of the Power BI Modeling MCP and pbidriver MCP
- ☑ Repair Docker Desktop (R-003)

## Phase 1 — Model and harness selection with LLMDyno ☑
- ☑ Install LLMDyno (isolated), llama.cpp CUDA 13 build
- ☑ Fit projections for nine configurations → shortlist of three (D-004)
- ☑ Download the three shortlisted models (~33 GB)
- ☑ Write a data-analyst benchmark for LLMDyno (`da_branch_analytics`: multi-source SQL + Python + chart +
  findings, hidden tests; validated, T-004)
- ☑ Run 3 models × 4 harnesses × {`t4_data_ml`, `da_branch_analytics`} = 24 runs on this machine
  (plan `plan_10d9761e45`)
- ☑ Pick the profile and harness; record evidence in [MODEL_SELECTION.md](MODEL_SELECTION.md) (D-020)

## Phase 2 — Backend core (FastAPI) ☑
- ☑ Project scaffolding, config, logging
- ☑ Vault: AES-256-GCM, key wrapped with DPAPI; write-only secrets; redaction of secrets in errors
- ☑ Connectors: MySQL, PostgreSQL, SQL Server, Oracle, Cassandra, MongoDB, REST/PostgREST, Excel, CSV, JSON,
  Parquet, SQLite, documents — each with `test`, `schema`, `sample`, `query`
- ☑ Read-only enforcement (D-011)
- ☑ Engine: SQLite cache + catalog, DuckDB locked to the workspace, auto-pull of `conn.schema.table`
- ☑ Agent API (:8791) and UI API (:8790)
- ✗ Approval prompts for connections in write mode (D-019): not built. Every connection is read-only; the
  setting exists in the vault but nothing can switch a source to write through the agent.

## Phase 3 — Test data sources ☑
- ☑ Docker Compose: MySQL, PostgreSQL, SQL Server, Oracle Free, Cassandra, MongoDB
- ☑ One coherent synthetic business (Meridian Bank, a branch network) spread across all sources, with a known
  ground truth so cross-source answers can be checked
- ☑ Connection tests for every source type (Cassandra without a password: its test image has no authentication)

## Phase 4 — Sandbox and agent client ☑
- ☑ `da` CLI + Python module
- ☑ Agent image: harness + data-science stack + `da` (`localda-agent:pi-1.4.0` built; rebuilt for another
  harness if the benchmark picks one)
- ☑ Internal network, LLM proxy, edge proxy; verified from inside the sandbox that it cannot reach the internet,
  the databases or the vault
- ☑ Agent guide (`da guide`) and system instructions: the tool-routing table

## Phase 5 — Power BI ☑
- ☑ Modeling MCP client in the gateway (EULA accepted by the user, Q-1)
- ☑ pbidriver integration: new project, tables from prepared data, measures, relationships, visuals, capture, read
- ☑ Power BI tables as an engine source (`pbi.<Table>` via DAX)
- ☑ Power Query guard: the agent never writes M; projects are scanned before open and refresh

## Phase 6 — Reports ☑
- ☑ Deck spec + generator (python-pptx): two themes, 11 slide types, native charts, images
- ☑ PDF and per-slide image export through PowerPoint

## Phase 7 — Runtime and Studio UI ☑
- ☑ Runtime manager: llama-server, containers, harness turns, stop
- ☑ Transcript stream (LLMDyno proxy format → WebSocket)
- ☑ UI (React + TypeScript + Tailwind): chat with thinking / tool calls / code / output, inline tables and
  images, sessions, files and outputs, connections manager, data catalog, system status — verified against
  recorded events (mock mode) in dark and light
- ☑ UI verified against the live runtime with the real model (T-019, T-032)
- ☑ One-command start (`start.cmd`; run and proven in T-031)

## Phase 8 — Testing ☑
- ☑ Unit and integration tests (vault, read-only guard, connectors, engine, agent API, UI API, sandbox, runtime
  with a scripted model, Power BI live, decks)
- ☑ Security tests: attempts to extract credentials through SQL, errors, files and the network
- ☑ End-to-end agent use cases with the real model: UC-1 … UC-17 (T-019, T-034, T-035)
- ☑ Fix what the tests find; re-run (seven of the seventeen cases led to a change; all re-run)

## Phase 10 — Second round (R-006) ☑

Order follows dependencies and what the first real use showed ([PERFORMANCE.md](PERFORMANCE.md)).

| Step | R-006 item | What | Status |
|---|---|---|---|
| 10.1 | 9, 14 | Read the runaway chat and the logs; write up findings | ☑ |
| 10.2 | 1, 2, 6 | Research: vision for this model, decision models (Pecca; local alternatives to Jev), web search | ☑ |
| 10.3 | 10, 8, 12 | Brakes: turn and tool time limits, stall and loop detection, process watcher; the `da plan` task list; request triage and scope rules in the standing instructions; thinking budget | ☑ |
| 10.4 | 9 | Power BI: attach to a report the user has open, open `.pbix`, approvals for reports that carry the user's own queries or scripts; fix the frictions found | ☑ |
| 10.5 | 3 | Knowledge cache: schemas, row counts, profiles and column values kept per source table, refreshed on demand or when stale; a compact data map in the standing instructions | ☑ |
| 10.6 | 4 | Memory: chat summaries and durable facts; per-chat choice of what a new chat remembers; recall on demand | ☑ |
| 10.7 | 6 | Web: search and budgeted reading through the gateway; the sandbox stays offline | ☑ |
| 10.8 | 1 | Image reading: `da look` in tiers (facts → the file's own text → the model's own vision on the CPU projector), cached | ☑ |
| 10.9 | 2 | Decisions: typed decisions from the loaded model in one token; record → shadow → live with a small CPU model; Jev-compatible endpoint optional | ☑ |
| 10.10 | 5 | Schedules: run a prompt at a time, deliver by email or to a folder; approvals when the analyst proposes one | ☑ |
| 10.11 | 14 | Skills and tools for DE / DA / DS work, chosen from the findings | ☑ |
| 10.12 | 7, 8, 13 | Studio: everything collapsed by default, task list and running processes, approvals, memory, schedules, settings; a design pass over the whole UI | ☑ |
| 10.13 | — | Tests for all of the above; the whole suite; UC-3 … UC-10 and new end-to-end cases; ledgers and README | ☑ |

## Phase 11 — Third round (R-007) ☑

| Step | R-007 item | What | Status |
|---|---|---|---|
| 11.1 | 1 | Measure what a second simultaneous chat would cost (memory, speed); queue messages instead of refusing them | ☑ |
| 11.2 | 3 | Answers as a short report: finding first, charts embedded where they are discussed, copyable tables, insights; files folded away under the answer | ☑ |
| 11.3 | 4 | The platform is called Tharavu Labs (what the user sees; internal identifiers stay) | ☑ |
| 11.4 | 5 | Both side panels resizable by dragging and collapsible | ☑ |
| 11.5 | 2 | The open items of round one: UC-3 … UC-10, the whole suite, `start.cmd` and the job object, VRAM with Power BI open, cleanup | ☑ |
| 11.6 | — | Publish to GitHub as `tharavu-labs` | ☑ |

## Phase 12 — The Studio from the phone (R-008) ☑

| Step | What | Status |
|---|---|---|
| 12.1 | Tailscale signed in and running on the user's PC (Google sign-in in Chrome on that PC; no password typed) | ☑ |
| 12.2 | An opt-in, owner-only way for the Studio to answer through Tailscale (D-040): `remote.py`, the request check, the setting, the address in Settings | ☑ |
| 12.3 | Forwarder set up, setting switched on, the address checked through the tailnet and given to the user | ☑ |
| 12.4 | The Studio at a phone's width: side panels lie over the chat instead of squeezing it | ☑ |
| 12.5 | Tests (T-037), ledger corrected (the first entry wrongly said "blocked"), README and API contract | ☑ |

## Phase 13 — The Studio on a phone (R-009) ☑

| Step | What | Status |
|---|---|---|
| 13.1 | No icon rail below 760 px; one header button; panels full-screen with a tab strip and "← Chat" | ☑ |
| 13.2 | Back button closes layers; welcome, message box and footer sized for a phone; hover-only controls shown on touch; tables scroll instead of breaking words | ☑ |
| 13.3 | Checked at 375×812 (light, dark) and 1440×900; ledger | ☑ |

## Phase 14 — The Studio keeps running (R-010) ☑

| Step | What | Status |
|---|---|---|
| 14.1 | Why it stopped: it ran as a preview server of the Claude app, which ended it | ☑ |
| 14.2 | `scripts/keeper.py`, `scripts/autostart.py`, the task "Tharavu Labs"; `stop.cmd`, `start.cmd` | ☑ |
| 14.3 | Proven by ending the server, ending the keeper, and stopping and starting on purpose (T-039) | ☑ |

## Phase 15 — A new level (R-011, R-012) ☑

Order follows dependencies: where things live (15.1) before what lives there; the stores (15.3) before what
searches them; the backend before the Studio; everything before the end-to-end runs.

| Step | R-011 item | What | Status |
|---|---|---|---|
| 15.0 | all | Read the code as built; write this plan; install Chroma, pbixray, formulas, keyring, platformdirs | ☑ |
| 15.1 | 7, 6, 3 | **Where things live.** A home folder (the repository when run from source, `~/TharavuLabs` or `THARAVU_HOME` when installed); `workspaces.py`: a registry, the workspace of a chat, `config.WORKSPACE` resolved per request and per turn; one engine per workspace; the sandbox re-mounted when the chat's workspace differs | ☑ |
| 15.2 | 7 | **What a chat carries over**: session fields `workspace`, `memory`, `kb`, `semantic`; API; standing instructions follow them | ☑ |
| 15.3 | 2, 8 | **Text into vectors**: `ingest.py` (PDF, Word, slides, Markdown, HTML, text → parts with page and heading), `vectors.py` (embedders: MiniLM on ONNX, hashing fallback, an OpenAI-compatible endpoint; stores: Chroma, a built-in fallback), hybrid search (vectors + full-text, fused) | ☑ |
| 15.4 | 2 | **Knowledge base**: `library.py`: collections, documents, per-chat choice; `da kb list / search / read`; API | ☑ |
| 15.5 | 8 | **Attachments**: `uploads/` in the workspace; small text inline, large indexed; tables as `files.*`; the message tells the analyst what was attached and how to read it | ☑ |
| 15.6 | 1 | **Semantic layer**: `semantic.py`: metrics, dimensions, datasets, calculations, rules; two spaces; versions, history, revert; compile to SQL across datasets and joins; `da sem …`; Power BI import (open model; `.pbip` / `.pbix` read as files) and DAX metrics | ☑ |
| 15.7 | 9 | **Long documents**: `reports/document.py`: outline + section files → `.docx`, `.pdf`, `.html`; `da document …` | ☑ |
| 15.8 | 10 | **Excel workbooks**: `reports/workbook.py`: spec → workbook with formulas, tables, names, charts; recalculation and error check; `da workbook …` | ☑ |
| 15.9 | 11 | **Decks**: themes, custom themes, layout variants, free-form slides, checks; `da deck themes`; the guide rewritten around choosing a design | ☑ |
| 15.10 | 4, 5 | **SDK and plugins**: `tharavu_labs.sdk`; plugin discovery (entry points, a plugins folder), explicit enabling; connectors, commands, sandbox skills, guides, deck themes; contract tests; scaffolds; two example plugins | ☑ |
| 15.11 | 3 | **Other systems**: vault key (DPAPI / Keychain / Secret Service / key file), process lifetimes, autostart (Task Scheduler / launchd / systemd), Office conversions (COM / LibreOffice), Docker host gateway on Linux, paths; Power BI fallbacks | ☑ |
| 15.12 | 6 | **Packaging**: `pyproject` (hatchling, console script `tharavu`), the built UI and Docker context inside the wheel; `js/` npm package (typed client + launcher); LICENSE, NOTICE, CONTRIBUTING, SECURITY, CI | ☑ |
| 15.13 | 1, 2, 7, 8, 4, 5 | **Studio**: new-chat dialog, workspace switcher and manager, Semantic layer panel, Knowledge base panel, attachments in the message box, Extensions in Settings; phone layout kept | ☑ |
| 15.14 | all | **Tests**: unit and integration per module; Linux in a container; the built wheel and npm package installed clean; end-to-end with the real model on new complex cases (UC-18 …); fix; re-run | ☑ |
| 15.16 | R-012 | **Models**: `models.py` over LLMDyno's providers, profiles and model hub (run under its own interpreter); the runtime describes and starts any profile, local or cloud; the model of a chat; cost per turn in the events; limits per turn and per day through the proxy's ledgers and the watchdog; side calls (sizing, summaries, image reading) go to the chat's model | ☑ |
| 15.17 | R-012 | **Studio**: Models panel (providers and keys, cloud models with context window, token limit, reasoning, prices, budgets; local models with search, fit estimate, download, parameters), a model drop-down in the message box, spend shown per chat and per provider | ☑ |
| 15.15 | all | Ledger, README, API contract, SDK guide; commit; push | ☑ |
| 15.18 | R-013 | **A real cloud model**: the key from the user's file into the store without passing through a conversation (`tharavu provider add --key-file`, D-054); OpenAI GPT-6 Luna with a $3 budget; UC-26 (analysis, chart, picture, back to local) and UC-27 (both limits) | ☑ |
| 15.19 | all | **What the end-to-end runs found**: a key must be unique once cleaned and the map warns of repeated keys (D-055); a failed check shows its details; one lock for the PDF renderer; a provider's models go with it; small amounts shown in full | ☑ |

## Phase 16 — Tested where it had not been; packages, versions, CI/CD, a logo (R-014) ☑ (publishing itself: yours)

Order: what costs money or needs the user's browser first, while the long runs go in the background; CI as early
as possible, because each round on GitHub's machines takes ten minutes and finds one layer of problems at a time.

| Step | R-014 item | What | Status |
|---|---|---|---|
| 16.1 | 4, 8, 9, 10 | **Anthropic with a real account**: the key from the user's file; Claude Haiku 5.5, Sonnet 5.5, Opus 5.5; UC-26 and UC-27 on each, then UC-18, 20, 21, 22 on each; adaptive thinking, signed reasoning, extra headers (D-056, D-057) | ☑ T-053 |
| 16.2 | 7 | **A logo** through ChatGPT in the user's browser; three rounds; the user's choice cut into every size (D-062) | ☑ |
| 16.3 | 2 | **A model downloaded through the Studio**, set up, used, removed | ☑ T-054 |
| 16.4 | 6 | **One version, one script**: `scripts/release.py`, the changelog's sections, `docs/releasing.md` (D-060) | ☑ |
| 16.5 | 1, 6 | **CI on Linux, Windows and macOS**, the whole suite on Docker Engine, the package installed and started on each; everything it found fixed in the product (D-058, D-059, D-061, D-063) | ☑ T-056 |
| 16.6 | 5, 6 | **The packages**: contents checked, `twine check`, names free; the release workflow, rehearsed twice | ☑ T-057 |
| 16.7 | 3 | **UC-1 … UC-17 again** with the local model on the code of this round | ☑ T-055 |
| 16.8 | all | The whole suite on the final code; the Studio switched to it; ledger; commit; push | ☑ T-058 |
| 16.9 | 5 | **Publish 0.4.0** to PyPI and npm | → Phase 17 (R-015) |

## Phase 17 — Publishing 0.4.0 (R-015) ◐ (npm: after 2026-12-02 14:21 UTC)

| Step | What | Status |
|---|---|---|
| 17.1 | PyPI: a pending trusted publisher in the user's account, through Claude in Chrome | ☑ |
| 17.2 | npm: the package made by staging a copy; its trusted publisher | ☒ undone by my rejection of the staged copy (D-064); the name is blocked for 24 hours |
| 17.3 | The tag `v0.4.0`, pushed; the release workflow (the macOS job re-run after GitHub found no machine for it) | ☑ T-059: PyPI published |
| 17.4 | Installed from PyPI into an empty environment | ☑ T-059 |
| 17.5 | npm again: a bootstrap copy, the trusted publisher, the failed jobs re-run (npm, then the GitHub release), the copy rejected | ✗ set aside (R-017.1: "Forget npm for now"); the steps stay in OPEN_QUESTIONS L-11 |

## Phase 18 — The same on every system (R-016) ☑ (released as 0.5.0 in R-017)

| Step | What | Status |
|---|---|---|
| 18.1 | The working name out of the code; what an older installation has honoured or cleaned up (D-066) | ☑ T-060 |
| 18.2 | The test databases renamed and reloaded on this PC | ☑ T-060 |
| 18.3 | README, docs and the scripts' help: commands and paths for every system; `tharavu vision` | ☑ |
| 18.4 | A real model on the CPU on Linux, end to end, checked (D-065) | ☑ T-061 (one defect found and fixed) |
| 18.5 | The sandbox on a Mac (Intel, Colima) | ☑ T-061 |
| 18.6 | This PC on the final code; the whole suite; version 0.5.0; ledger; to `main` | ☑ |
| 18.7 | Release 0.5.0 | ☑ R-017, T-062 (PyPI and GitHub; npm set aside) |

## Phase 19 — A README that positions the product; 0.5.0 on PyPI (R-017) ☑

| Step | What | Status |
|---|---|---|
| 19.1 | Where "CI failed" still shows: GitHub's badges (green), PyPI's page (0.4.0's README) | ☑ |
| 19.2 | The README rewritten around who it is for, the three ideas, LLMDyno, the comparison (D-067) | ☑ |
| 19.3 | The rest moved into `docs/`; links and anchors checked; the PyPI description built and checked | ☑ T-062 |
| 19.4 | A release that skips npm unless it is switched on | ☑ |
| 19.5 | To `main`, CI green; 0.5.0 tagged and published to PyPI; both pages checked | ☑ T-062 |

## Phase 20 — A version badge that is right after a release (R-018) ☑

| Step | What | Status |
|---|---|---|
| 20.1 | Why the badge said v0.4.0: GitHub's and shields.io's caches; a purge does not help | ☑ T-063 |
| 20.2 | A badge per version, written by `release.py tag`, insisted on by `check --tag` (D-068) | ☑ T-063 |
| 20.3 | To `main`; the README on GitHub checked | ☑ |

## Phase 21 — A harness per chat (R-022) ☑

| Step | What | Status |
|---|---|---|
| 21.1 | Per-chat harness: API, runtime (image per harness, hand-over), Studio | ☑ D-071 |
| 21.2 | Unit and sandbox tests; Qwen Code's differences fixed | ☑ D-072, T-067 |
| 21.3 | UC-28 and six cases each on OpenCode and Qwen Code on the real model | ☑ T-067 |

## Phase 22 — Onboarding, a new look, Ollama, folders, the knowledge base (R-023) ☑

The plan, phase by phase: [PLAN_R023.md](PLAN_R023.md).

## Phase 23 — Releases 0.6.1 and 0.6.3; npm; the website (R-024 … R-027)

| # | Step | Status |
|---|---|---|
| 23.1 | Screenshots of the whole onboarding, sent to the user | ☑ T-069 |
| 23.2 | 0.6.0 tagged; its release run stopped at macOS (nothing published) | ☒ T-069 |
| 23.3 | CI on `main` green on every system (three fixes) | ☑ T-069 |
| 23.4 | 0.6.1 on PyPI and GitHub; installed from PyPI into an empty environment | ☑ T-069 |
| 23.5 | npm: the user signs in; the verified tarball published from this PC (through Claude in Chrome, R-025) | ☑ T-070 |
| 23.6 | npm's trusted publisher and `NPM_PUBLISH=true`, so later versions come from CI | ☑ T-072 (0.6.3 from CI, with provenance) |
| 23.7 | The website on GitHub Pages: home, documents, search data, llms.txt (R-025) | ☑ T-070 |
| 23.8 | The website in Google Search Console and Bing Webmaster Tools: verified, sitemaps submitted (R-026) | ☑ T-071 |
| 23.9 | The README checked on GitHub, PyPI and npm, and rewritten for npm; the CI badge (R-027) | ☑ T-072 |
| 23.10 | 0.6.2 tagged, stopped at "Verify the wheel" (nothing published) | ☒ T-072 |
| 23.11 | 0.6.3 on PyPI, npm and GitHub, after CI and a rehearsal | ☑ T-072 |

## Phase 24 — Built on LLMDyno 0.7 (R-031)

| # | Step | Status |
|---|---|---|
| 24.1 | LLMDyno 0.7.0 read against the findings; upgraded on this PC (backup first) | ☑ |
| 24.2 | The bridge on the public API; workarounds removed; API 1.x required | ☑ T-075 |
| 24.3 | Tests: a stand-in bridge test for every system; the real-LLMDyno tests; the whole suite; a live quick fit; real turns | ☑ T-075 |
| 24.4 | Documents and ledgers; CI on `llmdyno>=0.7` | ☑ |
| 24.5 | Release 0.7.0 after CI and a rehearsal | ☑ T-076 |

## Phase 9 — Handover ☑
- ☑ README: start, stop, add a connection, typical prompts, troubleshooting
- ☑ Ledgers complete; open questions listed (OPEN_QUESTIONS: G-1 … G-20, L-1 … L-3)
