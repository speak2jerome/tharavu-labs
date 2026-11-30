# Plan

Status: ☐ not started · ◐ in progress · ☑ done · ✗ dropped. Updated as work moves.
Last update: 2026-11-30 (all phases done; what is left is in OPEN_QUESTIONS).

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

## Phase 9 — Handover ☑
- ☑ README: start, stop, add a connection, typical prompts, troubleshooting
- ☑ Ledgers complete; open questions listed (OPEN_QUESTIONS: G-1 … G-20, L-1 … L-3)
