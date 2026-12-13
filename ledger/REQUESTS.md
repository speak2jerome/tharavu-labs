# Requests

Every request from the user, verbatim. Status: `open` · `in progress` · `done` · `superseded`.

---

## R-001 · 2026-11-29 · Build a local AI data-analytics agent — done (tested end to end on 2026-11-30: TESTS T-034, T-035)

> I want to setup a local ai agent to do data analytics for me through powerbi vscode MCP, pip install pbidriver and sandboxed python and SQLite. The agent should be able to choose the right tools for the right job. Use LLMdyno for choosing the right agent and harness for my system specs
>
> Here is what I want it to:
>
> 1. Create powerbi dashboards in powerbi desktop using powerbi vscode mcp and pbidriver
> 2. Connect to multiple data sources - mysql, postgrest, sqlserver, oracledb, casandra, mongodb, excel, csv, json and all the different structured and unstructured one and test them, agents should not able to see the creds and their store encrypted keys
> 3. For the analytics engine the agents can either use powerbi desktop or duckdb to interconnect between multiple dbs, for example joining a powerbi table with a csv branch master and a transaction table in sql server
> 4. For visualization it can use seaborn, matplotlib, or even powerbi desktop's visuals and capture it using pbidriver
> 5. The ultimate idea is to have a proper workflow of a data analyst using powerbi, sql, sqlite (local caching), duckdb for analytics engine, python for complex data analysis and data science work and mish and mash of all these tools locally
> 6. Last but not the least it should be able to make good ppt presentations and output as pptx or pdf.
> 7. Most importantly, a good UI and UX just like claude code where I should be able to see exactly what the agent is going, its thinking, its code output - exactly like claude code
>
> Plan and build thoroughly  and test it for complex DA use cases before flagging completed
>
> Let me know in case of any clarification

Requirements derived from R-001 (tracked in [PLAN.md](PLAN.md)):

| # | Requirement | Where it is met |
|---|---|---|
| R-001.0 | Model and harness chosen with LLMDyno for this machine | [MODEL_SELECTION.md](MODEL_SELECTION.md) |
| R-001.1 | Build Power BI dashboards in Power BI Desktop via the Power BI Modeling MCP + pbidriver | `da pbi …`, `da model …` |
| R-001.2 | Connect to and test MySQL, PostgreSQL / PostgREST, SQL Server, Oracle, Cassandra, MongoDB, Excel, CSV, JSON, other structured and unstructured sources; credentials encrypted and never visible to the agent | vault + connectors |
| R-001.3 | Cross-source analytics in DuckDB or Power BI (e.g. Power BI table ⋈ CSV branch master ⋈ SQL Server transactions) | engine |
| R-001.4 | Visualisation with seaborn / matplotlib, or Power BI visuals captured by pbidriver | sandbox + `da pbi shot` |
| R-001.5 | A real analyst workflow mixing Power BI, SQL, SQLite (local cache), DuckDB, Python | agent guide + tools |
| R-001.6 | Good presentations as `.pptx` and `.pdf` | deck builder |
| R-001.7 | Claude Code-like UI: see what the agent does, its thinking, its code and output | Studio UI |
| R-001.8 | Tested on complex DA use cases before being called complete | [TESTS.md](TESTS.md) |

## R-002 · 2026-11-29 · Disk space freed; keep ledgers — done (standing)

> Made some space for you in disk - also have a proper ledgers and plans (.mds) for all the requests, plans, changes, decisions and everything

Action: this `ledger/` folder. H: went from 6.6 GB to 19.0 GB free. Standing instruction — the ledgers are kept current for the life of the project.

## R-003 · 2026-11-29 · Docker Desktop failed to start (screenshot) — done

The user sent a screenshot of Docker Desktop's "An unexpected error occurred" dialog:

> starting services: initializing Inference manager: listening on unix://C:/Users/ADMIN/AppData/Local/Docker/run/dockerInference: remove C:/Users/ADMIN/AppData/Local/Docker/run/dockerInference: The file cannot be accessed by the system.

Action: `llmdyno repair-docker` (moves stale sockets aside, restarts Docker). Docker 29.6.1 came up. Nothing was deleted and "Reset to factory defaults" was not used. See [CHANGELOG.md](CHANGELOG.md) and D-003.

## R-004 · 2026-11-29 · Tech stack for the app — done

> Also use fastapi serving the backend and typesript, react, tailwing css for frontend (ui/ux).  Continue

Action: backend is FastAPI; the Studio UI is TypeScript + React + Tailwind CSS (Vite). See D-010.

## R-005 · 2026-11-29 · No delegated agents — done (standing)

> Erm, no agents please

Context: I had just launched three background helper agents (frontend, test databases, deck builder) to build in
parallel with the backend core. Action: all three stopped within seconds; a check found no files, containers or
processes left by them. Everything is built in the main session from here on. See D-013.

## R-006 · 2026-11-29 · Second round: thirteen additions after the first real use — done

> Continue from where you left off since the usage limit has been reset and do the following as well:
>
> 1. Image reading strategy - create a flow to help the qwen model describe an image without much impact on GPU. For example to visually inspect a pdf or an image or a powerbi snapshot from pbidriver. Qwen model currently being used does not support that on its own.
> 2. Decision models - Check how decision models can be implemented into our workflow. Lookup Pecca and Jev local alternatives
> 3. Schema and table profile caching - Most DA work are repetative, so comeup with a strategy for schema and table profile caching and their refresh on demand.
> 4. Memory and persistence - Create a way for the model to remember chats and weather a new session should remember it
> 5. Task scheduling - For example a report to be sent at 9 am
> 6. Use internet for searching and reference - create bing/ddgs search for the llm to lookup for docs and references - and a strategy to read them properly without blowing up the context window
> 7. Collapse by default - thinking, code sandbox and everything should be collapsed by default
> 8. Add running tasks like in claude code.
> 9. Supports only .pbip - check the recent chat, a runaway chat and looping happened for ~21 partly because of this
> 10. Process timeout and status watchers - you dont want a stuck process and the agent waiting on it forever
> 12. Proper plan and execution - loosing its mind for simple task. A vague prompt should not give a vague output but at the same time overstretch its scope.
> 13. UI/UX could use a lot of improvement.
> 14. Analyse the LLM's performance and add more skills and tools that would make it work better as a DE/DA/DS
>
> Be thorough

(The list has no item 11.) Tracked as R-006.1 … R-006.14 in [PLAN.md](PLAN.md), Phase 10 onwards. What the "recent
chat" of item 9 showed is written up in [TESTS.md](TESTS.md) (T-020) and drives several of the items.

| # | Asked for | Where it is met | Decision | Tested |
|---|---|---|---|---|
| R-006.1 | Image reading without much impact on the GPU | `da look`: facts → the file's own text → the model's own vision, with its projector on the CPU | D-029 | T-024, UC-14 |
| R-006.2 | Decision models; Pecca and local alternatives to Jev | typed one-token decisions from the loaded model; record → shadow → live with a small CPU model; a Jev-compatible endpoint optional | D-030 | T-025, UC-15 |
| R-006.3 | Schema and table-profile caching, refreshed on demand | the knowledge store, `da know`, `da find`, the data map; background measuring | D-026, D-039 | T-022, UC-13 |
| R-006.4 | Memory across chats, and whether a new chat remembers | facts and chat summaries; per-chat choice of what it starts with and whether it is kept | D-027 | T-022, UC-13 |
| R-006.5 | Task scheduling, e.g. a report at 9 am | schedules run as chats; e-mail through a channel with an allow-list | D-031 | T-026, UC-15 |
| R-006.6 | Internet search and reading without blowing up the context | `da web search`, `da web read` through the gateway, ranked passages under a token budget | D-028 | T-023, UC-14 |
| R-006.7 | Everything collapsed by default | work groups and one-line steps; `ui_expand_details` | D-034 | T-032 |
| R-006.8 | Running tasks, as in Claude Code | the task dock: task list, clock, running commands with End | D-034 | T-032 |
| R-006.9 | "Supports only .pbip"; the runaway chat | attach, `.pbix` read-only, approvals for the user's project | D-025 | T-021, UC-12 |
| R-006.10 | Process timeouts and status watchers | the watchdog and the process watcher | D-024 | T-021, UC-16 |
| R-006.12 | Proper plan and execution; a vague prompt gets neither a vague answer nor an overstretched one | request sizing, scope rules, `da plan` | D-033 | UC-11 (and its limits: G-17) |
| R-006.13 | UI/UX improvement | the Studio overhaul | D-034, D-036, D-038 | T-032 |
| R-006.14 | Analyse the model's performance; more skills and tools | [PERFORMANCE.md](PERFORMANCE.md); seven recipes, `da keys`, `da compare`, SQL helpers | D-032 | T-027, UC-17 |


## R-007 · 2026-11-30 · Third round: queue, earlier open items, richer answers, the name, resizable panels, GitHub — done

Sent while R-006 was being finished, with a screenshot of the status report from the end of the first round
(its "Not done" list):

> Great! Once done, Now do the following
>
> 1. Check how Multiple chats sessions. If the memory would spill to system RAM, or the tokens/second would reduce a lot, just add a queue system.
> 2. Previous work status (in the image which you claimed as not done)
> 3. Give a nicer output. Most of the time it just gives the files as output and a few bullet points. A proper output with the output images embedded with explanation, copyable tables etc, would add a lot of value. The output should be  visually pleasing with proper insights. Also when the output is done give files under something collapsible since lot of files make the chat cluttered
> 4. Name this platform "Tharavu" with suffix "Labs"
> 5. Need resizable and collapsible side panels on both sides
>
> Once done, Publish to GitHub with the name mentioned above

The "Not done" list in the screenshot (item 2): UC-3 to UC-10 not run; the whole suite not re-run since the last
changes; `start.cmd` never run and the job-object behaviour not proven by killing the Studio; VRAM headroom with
Power BI Desktop open next to the model unmeasured; cleanup of `C:\LocalDA\pbi_probe` and the two unused models;
known gaps (no approval prompt for write mode). Tracked in [PLAN.md](PLAN.md), Phase 11.

A follow-up on 2026-11-30, after a usage limit had interrupted the work:

> The usage limit has been reset, please continue from where you left off. Also ensure everything in the ledger is completed

| # | Asked for | Where it is met | Decision | Tested |
|---|---|---|---|---|
| R-007.1 | Check multiple chat sessions; queue if memory would spill or speed would drop a lot | measured (two full-size chats spill); messages queue | D-035 | T-029, T-030, T-032 |
| R-007.2 | The "not done" list of round one | UC-3 … UC-10 run (T-035); whole suite re-run (T-028, T-036); `start.cmd` and the job object proven (T-031); video memory with Power BI open measured (T-033); `pbi_probe` removed; the two unused models listed for the user to decide (L-1); write-mode approvals still open (G-1) | — | as listed |
| R-007.3 | A nicer output: charts embedded with explanation, copyable tables, insights; files collapsed | the answer as a short report; **Copy table**; files folded under the answer | D-036 | T-032, UC-17 |
| R-007.4 | The name: "Tharavu" with the suffix "Labs" | Tharavu Labs in everything a user reads | D-037 | T-032 |
| R-007.5 | Resizable and collapsible side panels on both sides | drag handles, fold buttons, keyboard | D-038 | T-032 |
| R-007.6 | Publish to GitHub under that name | <https://github.com/speak2jerome/tharavu-labs>, private (whether to make it public is left to the user: OPEN_QUESTIONS L-2) | — | — |

## R-008 · 2026-11-30 · The Studio from the phone, over Tailscale — done

Sent while the third round was being finished:

> While you are at it, open tailscale, if it is not logged in, login using my gmail using claude in chrome if needed, so that I can access from my phone.. tell me the ip and port since I am away from my PC

and, after my first attempt had gone to the wrong computer:

> I mean in my PC, not the current PC I am at

**What happened, in order.**

1. Tailscale 1.102.2 was installed on JERRYS-PC with the user's profile, but not connected: its sign-in had
   expired (`tailscale up` answered "To authenticate, visit: https://login.tailscale.com/a/…").
2. **My mistake.** I opened that sign-in page in the only Chrome that was connected to Claude at that moment.
   That was the browser of the computer the user was sitting at (a work PC), not JERRYS-PC. Its web filter showed
   a block page (Zscaler, category "Anonymizer"). I did not work around the block, which was right, but I
   concluded that Tailscale was blocked *on this PC* and wrote that into this ledger, which was wrong: the block
   belongs to the other computer's network and says nothing about JERRYS-PC. The user corrected me.
3. Chrome was started on JERRYS-PC and chosen as the browser to drive. `tailscale up` was run again and its
   sign-in page opened there. Sign-in was with Google through the account chooser (the user's Google account was
   already signed in in that Chrome): **no password was typed by me anywhere.** Tailscale answered "Login
   successful".
4. When the command-line client exited, Tailscale's service dropped back to "no state" (on Windows the connection
   belongs to the signed-in user's tray app). The tray app (`tailscale-ipn.exe`) was started; state: Running.
5. The Studio had no way to be reached from another device, on purpose: it has no login of its own and refuses
   every host name but localhost. A narrow, opt-in way was built (D-040) and switched on, because that is what
   the request asks for: setting `remote_access = tailscale`, and
   `tailscale serve --bg --http=8790 http://127.0.0.1:8790`.

**Result.**

| | |
|---|---|
| Address to open on the phone | **http://jerrys-pc.tail4e5f8c.ts.net:8790** (short form inside the tailnet: `http://jerrys-pc:8790`) |
| Tailscale IP and port of the PC | `100.105.30.31`, port `8790`. The bare IP answers 404: Tailscale's forwarder routes by name, so use the name |
| Who can open it | devices signed in to the user's own Tailscale account; a device of another account in the tailnet is refused (one such device exists in this tailnet) |
| The phone | `audioconfig-14` (100.110.229.35), online in the tailnet and answering pings from the PC |

**What must be true for it to work** (also in OPEN_QUESTIONS L-3): the PC is on (it is set never to sleep), the
user is signed in to Windows (Tailscale is not in unattended mode), Tharavu Labs is running, and the phone has
Tailscale connected with the same account.

| # | Asked for | Where it is met | Decision | Tested |
|---|---|---|---|---|
| R-008.1 | Tailscale open and logged in on the user's PC | signed in with Google on JERRYS-PC; tray app running | — | T-037 |
| R-008.2 | The Studio usable from the phone | `da_server/remote.py`, setting `remote_access`, `tailscale serve` | D-040 | T-037 |
| R-008.3 | The IP and port | above; given to the user in the chat | — | T-037 |

Confirmed by the user: at 11:39 they sent a screenshot of the Studio open in the phone's browser at
`…4e5f8c.ts.net:8790` (the welcome page, runtime Ready). That screenshot is also the start of R-009.

## R-009 · 2026-11-30 · The Studio on a phone — done (checked in emulation; the user's own look is pending)

Sent with a screenshot from the phone (the welcome page; the icon rail on the right takes a fifth of the width,
the heading wraps, the message box shows a scrollbar and its placeholder and footer wrap onto two lines):

> The right side nav makes it too crammed.. make it properly collapsible or come up with a better ui/ux for mobile

| # | Asked for | Where it is met | Decision | Tested |
|---|---|---|---|---|
| R-009.1 | The right-hand navigation out of the way on a phone | below 760 px there is no icon rail; one button in the header opens the panels full-screen, with the seven panels as a strip of tabs and "← Chat" to go back | D-041 | T-038 |
| R-009.2 | A better layout for a phone in general | one column; the conversations list lies over the chat; the phone's Back button closes what is open; smaller welcome, a one-line message box and footer; what a mouse reveals by hovering is shown; tables scroll sideways instead of breaking words | D-041 | T-038 |

Desktop layout (760 px and wider): unchanged.

## R-010 · 2026-11-30 · The Studio must not stop — done

Sent from the phone, after the Studio had stopped answering there:

> Why does the background worker stop? Please ensure it doesnt

**Why it stopped.** Since the morning the Studio had been running as a *preview server* of the Claude desktop
session that built it: a child process of that app, started for looking at the UI during development. At 12:20
the app ended it (its own record says "was stopped by the app"), about half an hour after this session's last
turn. Nothing was wrong with Tharavu Labs itself; it was running in a place that is not meant to keep things
running. **This was my omission:** I had named the risk at the end of the previous turn and asked a question
about it instead of fixing it, while the user was already relying on the Studio from the phone.

| # | Asked for | Where it is met | Decision | Tested |
|---|---|---|---|---|
| R-010.1 | Why it stops | above | — | — |
| R-010.2 | Ensure it does not | a keeper process of its own, started at sign-in by a scheduled task and again every five minutes; it restarts the server whenever it ends; `stop.cmd` to stop on purpose | D-042 | T-039 |

What still stops it, and is not changed (OPEN_QUESTIONS G-20): the PC switched off or restarted until someone
signs in to Windows; signing out; `stop.cmd`.

## R-011 · 2026-11-30 · "A new level": eleven additions — done, except publication, which waits for you (see the table)

> We are going to take this to a new level:
>
> 1. Metric/semantic layer - Need an place where data analyst can add business logics, calculations and everything
>    the llm can call and use rather than assuming with versioning. The llm itself should also be able to add and
>    maintain them - two seperate spaces - one for model and another for the user. Powerbi and its calculation can
>    also be used as semantic layer.
> 2. Knowledge base - A knowledge case the user can, add pick and choose to use. Use a vector db like chroma for this.
> 3. Cross platform support - For now this is limited to windows. Add support for mac and linux. But powerbi would
>    not work, but add proper fallback for those too
> 4. Connector SDK - Let developers add their own integrations
> 5. Plugin architecture - Support custom analytical capabilities
> 6. Packaging and distribution - We need to make this a python and node library itself and opensource it, just
>    like llm dyno
> 7. Add workspace management. For now a new chat starts with existing workspace. A new chat should have the option
>    to start with new workspace. When starting a chat give options to the users for weather they should carry over
>    memory, knowledge base, semantic layer, workspace and if yes which of those as checkboxes.
> 8. Option to attach files and add it to workspace called "uploads". When the file is large, instead of context
>    dumping, first chunk it down and create a vector database, so the model can retrieve accordingly
> 9. Create support for create long work documents
> 10. Create support for creating excel workbooks with calculations and everything
> 11. For now all ppts look more or less the same. Give the model the liberty to choose themes, layouts, contents
>     and everything.
>
> Plan thoroughly and execute.

How each item is read, and where it is met (filled in as the work lands; plan in [PLAN.md](PLAN.md), Phase 15):

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-011.1 | Metric / semantic layer, versioned, two spaces, Power BI as one | definitions (metrics, dimensions, datasets, calculations, rules) the analyst *calls* (`da sem query`) instead of inventing a formula; every change is a version; a space the user owns and one the model owns; Power BI measures imported and usable | `semantic.py` (`da sem list / find / show / query / define / suggest / history / revert / retire / check / import-pbi`), `pbi_files.py`; Studio: **Metrics** (list, editor, *Try it*, versions, adopt, import from Power BI, export); a chat's `semantic` scope | D-045 | T-040 (30), UC-18 14/14 |
| R-011.2 | Knowledge base on a vector database, pick and choose | collections of documents, chunked and embedded (Chroma); chosen per chat | `ingest.py`, `vectors.py` (Chroma + MiniLM on ONNX; fallbacks), `library.py` (`da kb list / search / read`); Studio: **Knowledge** (collections, documents, notes, a search to try); a chat's `kb` | D-044 | T-040 (14), UC-19 14/14 |
| R-011.3 | macOS and Linux; fallbacks where Power BI cannot run | every Windows-only piece gets an equivalent or a stated fallback | `hostos.py`, the vault's key per system, `keeper.py` + `autostart.py` (task / launchd / systemd), `pbi_offline.py` (Power BI from files, and what to build instead), `reports/pdf.py` + `convert.py` (LibreOffice), the guides rewritten per machine; `tharavu doctor` | D-049 | T-045, T-046 (511 on Linux from the wheel); **macOS not run, the sandbox not run on Docker Engine** (G-21) |
| R-011.4 | Connector SDK | a public, documented API and a way to install a connector without touching this repository | `tharavu_labs.sdk` (`Connector`, `Field`, `Result`, …), `tharavu_labs.testing.check_connector`, `examples/plugins/duckdb_file`, [docs/plugins.md](../docs/plugins.md) | D-048 | T-042 |
| R-011.5 | Plugin architecture for analytical capabilities | plugins add commands, sandbox skills, guides, themes | `plugins.py`: commands, sandbox recipes, guides with routing lines, deck themes, a turn-end hook; nothing runs until enabled; Studio: **Settings → Extensions**; `tharavu plugins`; `examples/plugins/tharavu-experiments` | D-048 | T-042 |
| R-011.6 | A Python and a Node library, open source, like LLMDyno | `pip install tharavu-labs` (CLI `tharavu`), `npm i tharavu-labs` (typed client, `npx tharavu-labs`), MIT like LLMDyno; publication itself is the user's go-ahead | `pyproject.toml` (one wheel: `da_server`, `da_client`, `tharavu_labs`, the Studio and the Dockerfile inside; console script `tharavu`), `tharavu_labs.client`, `js/` (npm `tharavu-labs`: typed client + `npx` launcher), LICENSE (MIT), NOTICE, SECURITY, CONTRIBUTING, CI and release workflows. **Not published: that step is yours** (L-4) | D-052 | T-046 |
| R-011.7 | Workspaces; a new chat chooses what it carries over | several workspaces; the new-chat dialog has checkboxes for memory, knowledge base, semantic layer and workspace, each with "which" | `workspaces.py`, `config.WORKSPACE` per chat, the sandbox re-mounted per workspace; Studio: the **New conversation** dialog (a tick each for workspace, memory, knowledge base, semantic layer, and which; the model), the workspace chip and manager | D-043 | T-040 (10), T-047, UC-23 11/11 |
| R-011.8 | Attach files into `uploads`; large ones indexed, not dumped | a paper-clip in the message box; small text goes in with the message, anything large is chunked into the vector store and retrieved | `uploads.py`: the paper-clip, drop and paste in the message box; `uploads/` of the workspace; a table / read in full / made searchable / a picture | D-046, D-044 | T-040, UC-19 14/14, UC-23 11/11 |
| R-011.9 | Long work documents | an outline and one file per section, assembled into Word / PDF / HTML with contents, numbering, figures, tables, cross-references | `reports/document.py`, `da document guide / new / status / add / remove / check / build` → Word, PDF, HTML | D-051 | T-041 (10), UC-20 13/13 (second run) |
| R-011.10 | Excel workbooks with calculations | a workbook builder with live formulas, tables, named cells, charts, formats; recalculated and checked for errors | `reports/workbook.py`, `da workbook guide / build / check / read`: formulas, tables, names, charts; calculated and checked | D-051 | T-041 (39), UC-21 13/13 (second run) |
| R-011.11 | Decks that do not all look the same | many themes, custom themes, layout variants and free-form slides; the model chooses | `reports/deck_themes.py` (13 themes, custom palettes), layouts per slide type, 8 more slide types, free-form slides; `da deck themes / guide / check` | D-047 | T-040 (39), UC-22 15/15 |

## R-012 · 2026-11-30 · Cloud models and local model management — done (see the gaps named in the table)

Sent while R-011 was being built:

> 1. Option for invoking cloud models through APIs. Support for anthropic, openAI, Gemini, bedrock, azure foundry,
>    google vertex and chinese models like kimi, deepseek etc. It should also be configurable like context window,
>    token limit, cost limit, drop down model choosing, and all other configurations in Frontend
> 2. Option for picking and choose locally runnable models, setting paramters and everything instead of doing
>    everything manually.
>
> Add these as well and proceed

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-012.1 | Cloud models through provider APIs, configured in the Studio | provider accounts (Anthropic, OpenAI, Gemini, DeepSeek, Kimi, GLM, Qwen, MiniMax, OpenRouter …; Bedrock, Azure Foundry and Vertex through their OpenAI-compatible endpoints or a LiteLLM proxy), keys that never reach the sandbox, a model drop-down per chat, context window, output-token limit, reasoning effort, prices, cost limits per turn / day / provider | `models.py` over LLMDyno, `llmdyno_helper.py`, the runtime's `ensure_model`, the proxy with the key, prices and ledgers, `llm.py` / `llm_anthropic.py`; Studio: **Models** (providers and keys, cloud models with context window, longest answer, reasoning effort, prices; spend and the three limits), the model chip of a chat | D-050 | T-043, T-044 (9, a stand-in provider), UC-24 13/13 (second run); **with a real account: OpenAI GPT-6 Luna, T-051** (UC-26 21/21, UC-27 13/13); the other providers were not called (G-22) |
| R-012.2 | Choose and tune local models in the Studio | search Hugging Face for GGUF models, see whether one fits this machine before downloading, download it, set its parameters (context, GPU layers, KV cache, thinking, sampling), pick it; also servers already running here (Ollama, LM Studio) | **Models → Find or download** (Hugging Face search, will-it-fit per file, download with progress), the settings form of a local model with a fit check for the settings in it, servers already running here; `tharavu use` | D-050 | T-043 (a model file set up, checked and tuned), T-047, UC-25 10/10; a download was not run in a test (G-23) |

## R-013 · 2026-11-30 · Test cloud models with a real account: OpenAI GPT 6 Luna, $3 at most — done

Sent while the end-to-end runs of R-011 and R-012 were in progress:

> I have added openai key at "H:\Python\Local DA\Keys\openai key.ini" in OPEN_AI_KEY =
> Use GPT 6 Luna for testing cloud models. Budget = 3$ max

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-013.1 | The key in that file is the one to use | It must get from the file into the encrypted store without passing through a conversation, a log, a command line or the repository | `tharavu provider add openai --key-file … --key-name OPEN_AI_KEY` (new, with `provider test / models / key / budget` and `model add / list`); `Keys/` git-ignored | D-054 | T-051: the provider answers and lists 105 models; the key was searched for and found nowhere it must not be |
| R-013.2 | GPT 6 Luna for testing cloud models | Real end-to-end chats on `gpt-6-luna`: an analysis with a chart judged against the truth, a picture, both limits, and the switch back to the local model | UC-26, UC-27 (`tests/usecases/cases3.py`); **Models** in the Studio | D-054 | T-051: UC-26 21/21, UC-27 13/13 |
| R-013.3 | Budget = 3$ max | The provider's budget is $3.00 (requests are refused beyond it), and the testing stays far below | the provider's budget, enforced by the proxy's ledger | D-054, A-17 | T-051: $0.0116 spent in all; a turn was refused when the budget was set below the spend |

## R-014 · 2026-12-01 · Test what was not tested, a second provider, packages, versioning, CI/CD, a logo — done, except the publishing itself, which is yours to start (OPEN_QUESTIONS L-4)

Sent after the report on R-013:

> Do these:
>
> 1. macOS, and the sandbox on Docker Engine for Linux. - Test it
> 2. Downloading a model from the Studio. - test it
> 3. The older cases UC‑1 to UC‑17 were not re-run after tonight's fixes. - test it
> 4. Any cloud provider other than OpenAI with a real account. - Added anthropic api key "H:\Python\Local DA\Keys\anthropic key.ini" ANTHROPIC_AI_KEY= - test it using the latest haiku, sonnect and opus models.
> 5. Once done Create a pypi package and a node package.. we are going to publish them in pypi.org and npm library for anyone to pull and use
> 6. Create a versioning system and a CICD pipeline in github

Sent while it was being worked on, in this order:

> I have promotional 100$ credits for anthropic, so its all yours

> Create a logo using chatgpt using claude in chrome for branding since we are opensouring this. Chatgpt is logged in - add this request to the list and continue

> Replaced the key with non organizational one

> The logo looks too simple, with not so good color combination. Come up something modern and better

> Lot of your tests are running into costs limits. Please verify and then test

(with two pictures of chats: "The budget of Anthropic (Claude) ($0.0788) is used up …" and "The cost limit of $0.08 for one request was reached …")

> Also for the logo, use something relevant to our color theme. We are using orange-yellow-brown, but the logo you generated is blue-violet-purple

> We will go with A for logo

> The usage limit has been reset, please continue from where you left off

(The work had stopped at a usage limit of the assistant doing it, and was taken up again from the ledger drafts
and the repository.)

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-014.1 | macOS, and the sandbox on Docker Engine for Linux: test it | There is one computer here and it runs Windows. Test on machines that are those systems, on every push, and fix what they find; say plainly what such machines cannot show | `.github/workflows/ci.yml` (jobs *Tests*, *Whole suite with Docker Engine and LLMDyno*, *Installs and runs*), `scripts/smoke.py`; the fixes in `sandbox.py`, `hostos.py`, `models.py`, `vault.py`, `runtime.py`, `library.py`, `js/src/cli.ts` | D-061, D-063, D-058, D-059 | T-056: green on Ubuntu 26.04, Windows Server 2025 and macOS 26 (arm64) on the fifth push, after seven defects of the product were found and fixed; on Docker Engine 29.4 the suite with a real harness in the real sandbox, 582 passed. **Not shown by them:** a turn with a real model on either system, the sandbox on a Mac (G-32) |
| R-014.2 | Downloading a model from the Studio: test it | A real download through the Studio's own pages, then set up, used once, removed | **Models → Local models** | – | T-054: pass; three defects found on the way and fixed |
| R-014.3 | UC-1 … UC-17 were not re-run after the fixes: test it | All seventeen again with the real local model, on the code as it is now | `scripts/run_usecases.py UC-1 … UC-17` | – | T-055: 14 of 17 cases clean and 176 of 180 checks at the first run. Of the four failed checks two were the judge's (UC-7, judged again: 12/12), one could not be shown either way (UC-6) and one was one command over a limit (UC-17); UC-6 and UC-17 run again on the final code: 10/10 and 11/11 |
| R-014.4 | A cloud provider other than OpenAI with a real account: Anthropic, key in `Keys\anthropic key.ini` (`ANTHROPIC_AI_KEY`), the latest Haiku, Sonnet and Opus | The key from the file into the encrypted store, never read by me or shown; the two cloud cases on each of Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5, and four of the heavy cases on each | `tharavu provider add anthropic --key-file …`; `da_server/thinking.py`; `llmdyno_helper.py` (adaptive thinking, extra headers) | D-056, D-057 | T-053: Sonnet 89/89, Opus 89/89 (after a fix: first 87/89), Haiku 88/89; $4.94 spent |
| R-014.5 | A PyPI package and a node package, to be published for anyone to pull and use | Both built, checked for what must and must not be in them, installed by themselves on three systems and run; the names are free. **Publishing itself is not done:** it needs the owner's PyPI and npm accounts and a decision that cannot be taken back | `pyproject.toml`, `js/`, `scripts/check_packages.py`, `.github/workflows/release.yml`, `docs/releasing.md` | D-061 | T-057: wheel, source archive and npm tarball pass their checks and `twine check --strict`; installed and started on three systems; the release workflow rehearsed |
| R-014.6 | A versioning system and a CI/CD pipeline on GitHub | One version in five places moved by one script; CI on every push; a release by pushing a tag | `scripts/release.py`, `.github/workflows/ci.yml`, `release.yml`, `.github/dependabot.yml`, `docs/releasing.md` | D-060, D-061 | T-056, T-057; `tests/test_release.py` |
| R-014.7 | A logo made with ChatGPT through Claude in Chrome, for branding ("add this request to the list") | Proposals made in the user's ChatGPT through the browser; the user chooses | `docs/brand/`, the Studio's header and tab, both READMEs, a social card; `scripts/brand_assets.py` | D-062 | Two sets rejected by the user (too simple; wrong colours), option A of the third chosen. Looked at in the Studio, light and dark |
| R-014.8 | "I have promotional 100$ credits for anthropic, so its all yours" | The provider's budget is $100.00: requests are refused beyond it. Spend what the testing needs, not more | the provider's budget | A-19 | T-053: $4.94 of $100.00 |
| R-014.9 | "Replaced the key with non organizational one" | The first key needed a workspace named in a header and was refused; the new one is taken from the same file the same way | `tharavu provider key Anthropic --key-file …` | D-057 | T-053: the provider's test passed and listed the models |
| R-014.10 | "Lot of your tests are running into costs limits. Please verify and then test" | Find out whether any test met a limit it was not meant to meet, before spending more | UC-27 (its chats are now titled "LIMITS TEST, set very low on purpose …"); `run_usecases.py --room` | – | T-053 row 4: the two messages in the pictures were UC-27's own, which sets those limits low on purpose and puts them back; no other chat met a limit; limits and budget verified afterwards |

## R-015 · 2026-12-01 · Publish 0.4.0 to PyPI and npm, through Claude in Chrome — PyPI done; npm after 2026-12-02 14:21 UTC, a day lost to my mistake (OPEN_QUESTIONS L-11)

Sent after the report on R-014 (two messages in between were meant for another chat; the user withdrew them, and
they are not recorded here):

> Ignore the last 2 messages that was a mistake and in wrong chat window.
> Publish to pypi.org and npmjs. Use claude in chrome

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-015.1 | Publish to pypi.org | With no token stored: a pending trusted publisher in the user's PyPI account, then the release tag, which builds, verifies on three systems and only then publishes | pypi.org → *Publishing* (project `tharavu-labs`, `speak2jerome/tharavu-labs`, `release.yml`, environment `pypi`); tag `v0.4.0` on `26a078e` | D-064 | T-059: **0.4.0 is on PyPI** (wheel and source archive); installed from PyPI into an empty environment on this PC: 0.4.0, from site-packages, with the Studio's pages |
| R-015.2 | Publish to npmjs | The same with npm's trusted publisher. npm links a workflow only to a package that exists, so the package was first made by staging a copy | npmjs.com → the package → *Settings → Trusted Publisher* | D-064 | **Not done yet.** Rejecting the staged copy deleted the package with its trusted publisher, and npm refuses the name for 24 hours; the release's npm job then failed with E404, as it had to. To finish after 2026-12-02 14:21 UTC (L-11) |
| R-015.3 | Use Claude in Chrome | The user's Chrome on this PC ("Browser 1"), where npm was signed in already and the user signed in to PyPI. I filled in the forms and clicked; I typed no password, and the security key was always the user's | – | – | Six steps were the user's: the PyPI sign-in and five security-key prompts on npm (two for the command line's sign-in, the first wasted because the command was not running in a real terminal; the package's settings; saving the publisher; the rejection) |
| R-015.4 | "Yes, tomorrow" (to: finish npm tomorrow after 19:51, when the user is at the PC for the security key) | npm is finished on 2026-12-02 after the name's block ends, with the user there for two security-key prompts | OPEN_QUESTIONS L-11 | – | – |

## R-016 · 2026-12-01 · "Effectively Windows-only for now": the working name, Windows commands, no real model off Windows — done (the release of 0.5.0 is yours to start)

Sent after R-015:

> Effectively Windows-only for now. No real model has run on macOS or Linux, and the sandbox has never run on a Mac at all. The README's commands use Windows paths (.venv\Scripts\python.exe, C:\LocalDA), and the project's old name, Local DA, survives in container prefixes, environment variables and the model folder.
>
> This shouldn't happen, no?

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-016.1 | "No real model has run on macOS or Linux" | Run one, on the machines there are: a small model on the CPU of a Linux runner, through the whole chain, and check what it answers | `.github/workflows/real.yml` (job *linux*), `scripts/real_model_check.py` | D-065 | T-061: **PASS** in the sixth run: Qwen3-4B on four CPU cores ran the command in the sandbox and answered all four totals right (346 s), after three defects of the product were found by the earlier runs and fixed |
| R-016.2 | "the sandbox has never run on a Mac at all" | Docker on a Mac runner: an Intel one, whose VM can hold another, with Colima; the whole sandbox suite there | `real.yml` (job *mac-sandbox*) | D-065 | T-061: 585 passed, 37 skipped on macOS (Intel, Colima, virtiofs), third run; again in the fourth and fifth runs (585, 586 passed) |
| R-016.3 | "The README's commands use Windows paths" | Every command and path in the README, the docs and the scripts' own help reads the same on the three systems; what only a checkout had (the vision projector) gets a command | `README.md`, `docs/`, `scripts/*` usage lines, `tharavu vision` (`da_server/vision.py`) | – | T-060; the README checked for `\Scripts\`, `C:\LocalDA` and PowerShell-only blocks: none left outside the two places that name Windows on purpose |
| R-016.4 | "the old name, Local DA, survives in container prefixes, environment variables and the model folder" | Out of the code, without breaking this PC or an installation of 0.4.0 | `config.env()`, `sandbox.remove_legacy()`, the image re-tag, `ui/src/storage.ts`, the connectors' names, the test databases | D-066 (supersedes D-037's half about internal names) | T-060: 565 + 37 + 658 passed here; this PC moved over (containers, network, image, test databases, the Studio's storage) |
| R-016.5 | "This shouldn't happen, no?" | No, it should not: a package published for anyone was shaped by the one computer it was built on. Fix what can be fixed, and say plainly what still cannot be shown | this request | – | the gaps left: OPEN_QUESTIONS G-32, G-38 |

## R-017 · 2026-12-02 · Forget npm; the docs on GitHub and PyPI; a short README that positions the product — done (0.5.0 on PyPI, T-062)

Sent after the report that CI on `main` was green again:

> Forget npm for now
> Update the docs in GitHub and pypi. It still shows as ci failed.
> Besides, the read me is way too long. Keep it sharp, precise, proper positioning and use case. The objective is for a local data analytics assistant for sensitive data work,  analytics work, with security and semantic layers. The installation and model selection is also made easy by LLMdyno to check system fit. Cloud models are still available if the need calls for it, but primarily focus on local analytics.. something on those lines along with how the product is positioned among similar products and alternatives. Rework it.

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-017.1 | "Forget npm for now" | No npm work today (L-11 set aside), and a release must no longer wait for npm or fail on it | `.github/workflows/release.yml` (npm only with the repository variable `NPM_PUBLISH=true`; the GitHub release follows PyPI when npm is skipped), `docs/releasing.md`, OPEN_QUESTIONS L-11 | D-067 | T-062: the release ran without npm (skipped) and made the GitHub release |
| R-017.2 | "Update the docs in GitHub and pypi. It still shows as ci failed." | On GitHub both badge addresses already read "CI - passing" when this was asked (checked). PyPI showed the README of 0.4.0: a badge address from then and an npm badge for a package that does not exist. A PyPI page changes only with a new version, so: release 0.5.0, which was ready (CI and `real.yml` green on `main`) and carries the new README | `README.md`; the tag `v0.5.0` | D-067 | T-062: 0.5.0 on PyPI with the new README; its CI badge reads "passing" there |
| R-017.3 | "the read me is way too long. Keep it sharp, precise, proper positioning and use case … how the product is positioned among similar products and alternatives" | A README of about 130 lines that says who it is for (sensitive data, analysed locally), the three ideas it is built on (local first, secure by design, your own definitions), what it is for, how LLMDyno sizes a local model, that cloud models are there when needed, how to install, how it compares and when something else is the better choice. Everything else moved, unchanged, into `docs/` | `README.md`; `docs/guide.md`, `models.md`, `platforms.md`, `troubleshooting.md`, `development.md`, `limitations.md`; the package's description and keywords; the repository's description on GitHub | D-067 | T-062: 619 → 128 lines; links and anchors checked; rendered on GitHub and PyPI |

## R-018 · 2026-12-02 · "Broken icon, wrong version" on the README's top — done (the version; the icon is the user's network)

A screenshot of the README's top on GitHub: the logo as a broken image, and the PyPI badge saying v0.4.0. Then,
when I began to look into the logo:

> Broken icon, wrong version

> Ignore the logo issue, thats just my office network, look the rest

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-018.1 | "wrong version" | The PyPI badge showed v0.4.0 an hour after 0.5.0 was out. shields.io already answered v0.5.0, but GitHub's copy (camo, `max-age=21600`) still held v0.4.0, and purging it fetched v0.4.0 again from a shields.io cache. Make the badge right now and after every release | `README.md` (a badge per version), `scripts/release.py` (`tag` writes it, `check --tag` insists), `tests/test_release.py`, `docs/releasing.md` | D-068 | T-063 |
| R-018.2 | "Broken icon … Ignore the logo issue, thats just my office network" | Left as it is: `raw.githubusercontent.com` answers (200, the PNG) and PyPI showed the logo | – | – | – |

## R-019 · 2026-12-03 · Stop the auto starter: it holds the GPU — done

> Please stop the auto starter please, I am not able to do anything else on my GPU and it wont close without restarting either

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-019.1 | "stop the auto starter" | Remove the start-at-sign-in task, and stop what it started, so that nothing of Tharavu Labs holds the GPU until the user starts it | this PC: the scheduled task "Tharavu Labs" deleted (`tharavu autostart remove`), the Studio stopped and kept stopped (`tharavu stop`, `state/keeper.off`), the runtime's containers stopped | – | the model server (`llama-server`, 11 GB of the RTX 5080's 16 GB) ended with the Studio; GPU memory in use 14,069 MiB before, 1,429 MiB after; no Tharavu process left; `tharavu-agent`, `-edge`, `-llm` stopped |
| R-019.2 | "it wont close without restarting" | The keeper brings the Studio back when it ends, by design (D-042); the only ways to stop it were `stop.cmd` / `tharavu stop` and *Stop runtime* in the Studio, and none of them was where the user looked | – | – | OPEN_QUESTIONS U-6 |

## R-020 · 2026-12-06 · LLMDyno and the Studio on the home Wi-Fi — done

> Ensure I am able to view both llmdyno and tharavu labs are viewable in devices connected to my wifi network

Asked how the Studio should be reached (it has no login) and how the firewall should let devices in, the user
answered: "Changed my wifi to private - as it is supposed to be. Enable it" and "read my previous message". While I
was building it with an access key:

> No need of any key or login. This is just my home wifi lol

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-020.1 | the Studio "viewable in devices connected to my wifi network", "No need of any key or login" | A LAN mode in the product, off by default, with no login; on this PC switched on | `da_server/lan.py`, `lan_access` setting, `tharavu lan`, Settings, `main.py` (listens on 0.0.0.0 only when on) | D-069 | T-064 |
| R-020.2 | LLMDyno "viewable" on the Wi-Fi | `llmdyno serve --host 0.0.0.0`. LLMDyno has no mode without its token (it also guards the cloud keys and their spend), so the token rides in the link (`#token=`, which its dashboard stores) behind a QR code: opened once per device, never typed | this PC (terminal tab running the dashboard) | D-069 | T-064 |
| R-020.3 | "Changed my wifi to private" | The network "Loading" (192.168.88.0/24) is Private; two inbound rules for TCP 8777 and 8790, Private profile, local subnet only (approved by the user at the administrator prompt) | this PC | – | T-064 |

## R-021 · 2026-12-06 · Qwen 4: fit, benchmark, and which is better — done; not switched (D-070)

> qwen 4 has been released. Run fit test, run benchmarks and see which performs better

Then, while it ran:

> Also you evaluate the comparison based on the quality of the final output of all of them. A simple pivot table analysis vs an analyst that used logistic regression but both passing 100% cannot be quantified the same, so this is where you come in, so once done evaluate the quality of the output as well.

> Check why this frequent compaction happens and ensure chats from one test does not bleed into the other

Asked whether to run the Studio's own end-to-end cases on Qwen 4 IQ4_XS and switch if they held up:

> yes, run the use cases and switch if they pass

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-021.1 | "Run fit test" | `llmdyno estimate` for six quantisations at 64k with experts on the CPU | MODEL_SELECTION §6 | – | T-065 |
| R-021.2 | "run benchmarks and see which performs better" | The selection's grid again (3 harnesses × 2 data benchmarks) for two Qwen 4 quantisations and the chosen model, on one llama.cpp build | plan_d63bc0fc39 (llama.cpp b13019 installed) | – | T-065 |
| R-021.3 | "evaluate the quality of the output" | Every run's deliverables read and graded against the raw data on a written rubric | `docs/evidence/model_selection/2026-12-06_qwen4_output_quality.md` | – | T-065 |
| R-021.5 | "yes, run the use cases and switch if they pass" | UC-1 … UC-23 on Qwen 4 IQ4_XS + Pi in the Studio, every failure and every analytical answer read; switch only if it holds up | MODEL_SELECTION §6.1; not switched | D-070 | T-066 |
| R-021.4 | "why this frequent compaction happens … chats from one test does not bleed into the other" | Qwen Code moves its memory-catalog reminder to the end of every request; LLMDyno's view reads that as a rewrite. Each run has its own container, home and workspace | – | – | T-065 |

## R-022 · 2026-12-06 · A harness per chat — done

> Which harness is it using btw?

> Give open to in tharavu labs to choose the harness per chat as well

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-022.1 | "choose the harness per chat as well" | Like a chat's model: Pi, OpenCode or Qwen Code, in New conversation and in the chat's menu, changeable mid-chat | `sessions.harness`, `runtime.ensure_model(harness=)`, `/api/harnesses/choices`, Composer and NewChat | D-071, D-072 | T-067 |

## R-023 · 2026-12-06 · Onboarding, a new look, Ollama, folders as workspaces, chat-managed knowledge, the knowledge base, models in and out — done

Sent while R-022 was being tested, to be done after it:

> Once that is finished do the following:
>
> 1. Onboarding - When someone first opens, a proper easy, simple and straight forward onboarding should be done. Get their name, get their PC specs, run quick checks and benchmarks, determine what models, how and which harness might best fit (do not run the full tests yet), allow users to choose their models and harness apart from your selection, ask them if they would like to add knowledge through files, ask in the user wants to run a full benchmark for proper fit test then off to chat.
> 2. UI/UX Rework - The current UI looks kind of dated and intimidating. Use the modern glass UI principles, rounded edges, sleek but not interruptive animations, improve accessibility. Anyone should be able to open and just use it but advance users should not miss out any knobs for tweaking.
> 3. Ollama support. Add support for pulling models and using them from ollama as well. Add proper UI for search and lookup from both hugging face and ollama and benchmarking them.
> 4. Move away from the current workspace system and use folders as workspace instead - just like claude code. Have a default workspace as well - which should be asked when the user first installs on onboarding.
> 4. Instructions to update semantic layer, knowledge base and memory through chat.
> 5. Drag and drop files into KB - With optimal and manual chunking and retrieval strategy
> 6. Option to add/remove models
>
> Plan and execute each of these proper. First a proper detailed plan .md then working through it.

The plan: [PLAN_R023.md](PLAN_R023.md).

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-023.1 | "Onboarding … get their name, get their PC specs, run quick checks and benchmarks, determine what models … and which harness … allow users to choose … add knowledge through files … full benchmark … then off to chat" | Eight skippable steps; the quick fit reads model headers, the full benchmark is offered, not run unasked | `onboarding.py`, `Onboarding.tsx` | D-078 | T-068 |
| R-023.2 | "UI/UX Rework … modern glass UI … rounded edges, sleek but not interruptive animations, improve accessibility … advance users should not miss out any knobs" | Glass design system with AA contrast checked by a test; simple mode and a command palette; every setting kept (Advanced, search) | `index.css`, `prefs.ts`, `CommandPalette.tsx`, App, Settings | D-077 | T-068 |
| R-023.3 | "Ollama support … pulling models and using them … search and lookup from both hugging face and ollama and benchmarking them" | Library search, pull, a context copy to use, fit, the card shared; Models › Benchmark for any model | `ollama.py`, `bench.py`, `ModelsExtra.tsx` | D-074 | T-068 |
| R-023.4 | "use folders as workspace instead - just like claude code … a default workspace … asked … on onboarding" | Any folder; .tharavu/ for Tharavu's files; instructions in the harness's home; default, pins, read-only | `workspaces.py` v2, the folder picker | D-073 | T-068 |
| R-023.5 | "Instructions to update semantic layer, knowledge base and memory through chat" | `da forget`, `da kb add/note/remove`, `da sem suggest-retire`, `da guide keeping`; the user's things through approval | `keeping.py` | D-076 | T-068 |
| R-023.6 | "Drag and drop files into KB - With optimal and manual chunking and retrieval strategy" | Drop zones; six ways of cutting, retrieval modes, a preview | `ingest.cut_with`, `library.py`, `LibraryPanel.tsx` | D-075 | T-068 |
| R-023.7 | "Option to add/remove models" | Add from Hugging Face, Ollama or a provider; remove with or without the files | `/api/models/profiles/{id}?files=`, Models | D-074 | T-068 |

## R-024 · 2026-12-06 · Screenshots of the onboarding, then release to PyPI and npm — done (0.6.1 on PyPI, GitHub and, on 2026-12-07, npm)

> Can you show me screenshots of the full onboarding journey before we push to pypi and npm?

> Yes. Proceed now

(The yes answered "Shall I commit this, bump to 0.7.0 and publish to PyPI (and npm too)?")

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-024.1 | "screenshots of the full onboarding journey" | Every step, from the mock backend with this PC's real specs and quick fit, sent to the user | `docs/screenshots/onboarding/` | — | T-069 |
| R-024.2 | "push to pypi and npm" … "Proceed now" | Release what is on `main`: 0.6.1 (0.6.0 was tagged and stopped at the macOS check; nothing went out); npm from this PC once the user is signed in | PyPI, GitHub release v0.6.1, npm (2026-12-07, R-025) | D-079 | T-069, T-070 |

## R-025 · 2026-12-07 · npm through Claude in Chrome; a website on GitHub Pages with search and AI-assistant files — done

> Use claude in chrome for npm.. also create github pages and all the SEO and AIO stuff

> Done continue

> Done

(The two "Done" messages: the user approved with the security key, first the npm sign-in and publish, then the
npm package settings page.)

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-025.1 | "Use claude in chrome for npm" | `npm login` and `npm publish` with web sign-in; their pages opened in the user's Chrome; the user approves with the security key | npm `tharavu-labs` 0.6.1 | D-079, D-080 | T-070 |
| R-025.2 | "create github pages" | A website from the repository's own documentation, published by a workflow on every change | `site/`, `scripts/build_site.py`, `.github/workflows/pages.yml`; https://speak2jerome.github.io/tharavu-labs/ | D-080 | T-070 |
| R-025.3 | "all the SEO and AIO stuff" | Search engines: titles, descriptions, canonical addresses, social cards, schema.org data, sitemap, robots. AI assistants (AIO): llms.txt, llms-full.txt, every page as Markdown, questions answered in plain facts. GitHub: homepage and topics | the same; the repository's settings | D-080 | T-070 |

## R-026 · 2026-12-07 · The website in Google Search Console and Bing Webmaster Tools — done

> Yes, open them

(The yes answered "Shall I open Google Search Console and Bing Webmaster Tools in Chrome so you can sign in and I
can submit the sitemap?" The user was already signed in to both in Chrome.)

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-026.1 | "open them" | Open both in the user's Chrome; add the site, prove ownership, submit the sitemap | Search Console (URL-prefix property), Bing Webmaster Tools; `site/google45c223acb433ee4b.html`, the `msvalidate.01` tag | D-080 | T-071 |

## R-027 · 2026-12-07 · The README on GitHub, PyPI and npm; the CI badge — done (0.6.3)

> Bruh.. please be thorough with readme everywhere - github, pypi, npm..

(With a picture of the README's badges: CI "failing".)

> What are these?

(A picture of the open pull request's checks: six failing.)

Answer to "How should GitHub publish future npm versions of tharavu-labs?": "Direct from GitHub (Recommended)".

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-027.1 | the red CI badge | No test had failed: runs on `main` were cancelled by the next push, and the badge shows a cancelled run as failing | `ci.yml`: no cancelling on `main`; `ledger/**` starts no run (`ci.yml`, `real.yml`) | D-081 | T-072 |
| R-027.2 | "be thorough with readme everywhere - github, pypi, npm" | Each page checked as it is shown there; the npm page written for npm; on PyPI the documents link to the website; PyPI and npm take a new README only with a new version | `README.md`, `js/README.md`, `js/package.json`, `pyproject.toml`; released as 0.6.3 (0.6.2 tagged, not published) | D-081 | T-072 |
| R-027.3 | "What are these?" | Dependabot's pull request #1 (`@types/node` 22 → 26 in `js/`), opened on 2026-12-01: every job failed in seconds on `astral-sh/setup-uv@v10`, a version that does not exist, in the workflow as it was then; not the update itself | answered; left open | – | – |

## R-028 · 2026-12-07 · The gaps found in LLMDyno — answered

> Tell me all the gaps we found with llmdyno we found so far so that I can work on that

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-028.1 | "all the gaps we found with llmdyno" | Every finding in the ledgers and the code, checked, with where each is worked around; two that looked like LLMDyno's named as Tharavu's own | the answer in the conversation: U-1 … U-5, the dashboard's token, `llmdyno token` without `LLMDYNO_DATA`, impossible speed projections, no architecture check before a download, `benchmark validate` not running the reference, no stable API (internals reached by `llmdyno_helper.py`), the `0.0.0-stage` placeholder on npm | – | – |

## R-029 · 2026-12-07 · The npm placeholder deprecated; Dependabot's pull request rebased — done

> Yes, do both

> Done

(The yes answered "Shall I deprecate the npm placeholder and ask Dependabot to rebase its pull request?"; "Done":
the user approved the deprecation with the security key.)

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-029.1 | deprecate the npm placeholder | `npm deprecate tharavu-labs@0.0.0-stage` with a note pointing at `latest`; never unpublish or reject it (L-11's lesson) | npm | – | T-073 |
| R-029.2 | rebase Dependabot's pull request | A comment `@dependabot rebase` on #1; its checks run again against today's workflows; merging stays the user's | pull request #1 | – | T-073 |

## R-030 · 2026-12-07 · Badges like LLMDyno's; the documents before every push — done

> Why dont we have tags like these in this project?

(With a picture of LLMDyno's badges: CI, release, pypi, npm, docs, license, python, platform, arch.)

> Always update docs before pushing. Please note it in memory.

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-030.1 | "tags like these" | The same set in both READMEs: CI, release, PyPI, npm, docs, licence, Python, platform, arch; the version badges written by `release.py` (no cache can hold an old one); arch only what CI runs on: x86-64 and Apple Silicon, not LLMDyno's "ARM64" | `README.md`, `js/README.md`, `scripts/release.py`, `tests/test_release.py` | D-082 | T-074 |
| R-030.2 | "Always update docs before pushing" | Every push carries the documents its change touches; noted in memory | `docs/releasing.md` brought up to date (badges, the rehearsal, npm from GitHub, CI's runs); memory `update-docs-before-pushing` | D-082 | T-074 |

## R-031 · 2026-12-07 · Built on the new LLMDyno — done (released as 0.7.0, R-032)

> BTW, new LLMdyno dropped with most, if not all the changes you mentioned. Update this application based on that. Be thorough and test it properly, update all docs before pushing

> Also a new llmdyno 0.7.1 will drop in like 10 mins - but its purely just a docs update. Just giving you a heads up

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-031.1 | "Update this application based on that" | LLMDyno 0.7's public API in place of every internal call; the workarounds for what 0.7 fixed removed; 0.7 required, with a clear message for an older one | `llmdyno_helper.py` (rewritten), `models.py`, `runtime.py`, `sandbox.py`, `onboarding.py`, `tharavu_labs/cli.py`, the Studio's onboarding | D-083 | T-075 |
| R-031.2 | "Be thorough and test it properly" | The bridge against a stand-in on every system and against the real LLMDyno; the whole suite with the sandbox; a live quick fit; real turns on the local model and on Claude | `tests/test_llmdyno_helper.py` (new), `tests/test_models.py`, `tests/test_models_runtime.py`, `tests/test_onboarding.py` | – | T-075 |
| R-031.3 | "update all docs before pushing" | Every document that names what changed, in the same push | README, guide, models, platforms, troubleshooting, limitations, api, SECURITY, js/README, the website, CHANGELOG 0.7.0, ledgers | – | – |
| R-031.4 | "0.7.1 … purely just a docs update" | Taken as it is: the same API 1.0; installed and checked | this PC | – | T-075 |

## R-032 · 2026-12-07 · Publish 0.7.0 — done

> Yes, publish 0.7.0

(The yes answered "Shall I tag 0.7.0 and publish it to PyPI, npm and GitHub?")

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-032.1 | "publish 0.7.0" | Tag `v0.7.0` on the commit after the one CI, the rehearsal and `real.yml` passed on (ledgers only in between) | PyPI, npm (from the workflow, with provenance), GitHub release *Tharavu Labs 0.7.0* | D-081, D-083 | T-076 |

## R-033 · 2026-12-13 · Why the local model is slow — answered; the fixes go to LLMDyno

> Why is the local model so slow? I am seeing people with much lower spec hardware cross 100+ t/s easily on qwen 4. Research thoroughly and check where we are going wrong

> What is the ETA for completion

> Dont do the fixes here that can be done in LLMdyno upstream. Give exact prompt to fix it, so that I can give it to that agent

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-033.1 | "Why is the local model so slow? … check where we are going wrong" | Our launch arguments against what is published, then 18 configurations measured on this card | `docs/evidence/model_selection/2026-12-13_local_speed.md` | – | T-077 |
| R-033.2 | "Dont do the fixes here that can be done in LLMdyno upstream. Give exact prompt" | Every cause is in the llama-server arguments LLMDyno chooses (the Studio passes them on): nothing changed here; a prompt for LLMDyno's agent | OPEN_QUESTIONS U-14 … U-18; the prompt in the conversation | – | – |

## R-034 · 2026-12-13 · LLMDyno 0.8.0 checked — done

> Check the llmdyno 0.8.0 version

> Status please

> ETA please

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-034.1 | "Check the llmdyno 0.8.0 version" | Install it, check the Studio works on it (API 1.1, the test suite), that the profiles now get the speed arguments, and measure them as R-033 did | `docs/evidence/model_selection/2026-12-13_local_speed.md` (the new section); `docs/models.md`, `docs/troubleshooting.md` | No code change: launch_spec carries the arguments | T-078 |

## R-035 · 2026-12-13 · llama.cpp updated to b13171 — done

> Yes, update it

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-035.1 | "Yes, update it" (the closing question of R-034: update llama.cpp to b13171 and measure again) | `llmdyno update-llama-cpp`, check the profiles' arguments, measure the three profiles again | `docs/evidence/model_selection/2026-12-13_local_speed.md` (b13171 section); `docs/models.md` | – | T-079 |

## R-036 · 2026-12-13 · Qwen4 IQ4_XS as the default; a slow chat found to run its experts on the CPU

> Switch the default model to Qwen4 IQ4_XS and start the server so that I can test

> Check my current chat.. I feel like it is slower and running on my CPU instead

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-036.1 | "Switch the default model to Qwen4 IQ4_XS and start the server" | `tharavu use` the IQ4_XS profile (Pi harness), `tharavu start` | the user's settings | – | started 17:12:37 with the expert cache (9,216 MiB), MTP 2, `--load-mode none` |
| R-036.2 | "Check my current chat … running on my CPU" | Right: the chat (Qwen Code harness) made the Studio ask LLMDyno again; LLMDyno sized its automatic settings against the memory its loaded model held, answered with no expert cache, no MTP and mmap, and the Studio reloaded the model with that: 47–52 tok/s | OPEN_QUESTIONS U-19; a prompt for LLMDyno's agent | Fixed in LLMDyno (the user's rule) | `state/logs/llama-server.log` 17:14:06; `launch_spec` asked again with the model loaded gave a third answer (5,888 MiB cache, mmap) |

> Stop the services please

The Studio stopped (`tharavu stop`); the GPU back to 1.2 GB. The test databases (`tharavu-testdbs-*`) and
`stirling-pdf` were left running: not the Studio's, and not started here.

## R-037 · 2026-12-13 · LLMDyno 0.9.0 checked; the Studio runs the fast layout — done

> Done. Check llmdyno 0.9.0 and ensure my UI runs the faster one

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-037.1 | "Check llmdyno 0.9.0" | Install it (API 1.2), the test suite, and U-19: the same arguments with the profile's own model loaded | OPEN_QUESTIONS U-19 closed | No code change | T-080 |
| R-037.2 | "ensure my UI runs the faster one" | Start the Studio on Qwen4 IQ4_XS and run a chat with the Qwen Code harness (the case that went slow): no reload, the expert cache and MTP in use | `docs/models.md`, `docs/troubleshooting.md` (LLMDyno 0.9) | The Studio left running for the user | T-080 |

## R-038 · 2026-12-13 · Release 0.7.1: docs, README and version badges everywhere

> Now push the updated tharavu labs with proper docs, readme and tags update everywhere - github, npm and pypi

> Pause your work after the run, I need to restart my PC. Once restarted you can continue

> eta please

> Done. Continue.

| # | Asked for | Read as | Where it is met | Decision | Tested |
|---|---|---|---|---|---|
| R-038.1 | "push the updated tharavu labs" | Release 0.7.1: since 0.7.0 only documents had changed, so the release also carries what users need for the speed: `tharavu doctor` and the first-run checks name an LLMDyno before 0.9 as the slow one (advice, never a requirement) | `da_server/llmdyno_bridge.py` (`slow_reason`), `tharavu_labs/cli.py`, `da_server/onboarding.py` | – | `tests/test_platform.py::test_an_llmdyno_before_0_9_is_named_as_the_slow_one`; T-081 |
| R-038.2 | "proper docs, readme … everywhere" | README (speeds, LLMDyno 0.9), CHANGELOG 0.7.1, the user guide, troubleshooting, the npm README, the website (the version line, a new question "How fast is a local model?") | those files | – | the site build's own checks; T-081 |
| R-038.3 | "tags update everywhere - github, npm and pypi" | `release.py tag --push` (the release, PyPI and npm badges), after CI on `main` and a release rehearsal | GitHub release, PyPI, npm | – | T-081 |
| R-038.4 | "Pause … restart my PC" | Stopped after the full test run, nothing committed; continued after the restart | – | – | – |
