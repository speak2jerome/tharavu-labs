<p align="center">
  <img src="https://raw.githubusercontent.com/speak2jerome/tharavu-labs/main/docs/brand/logo-256.png" width="128" height="128" alt="Tharavu Labs">
</p>

<h1 align="center">Tharavu Labs</h1>

<p align="center"><b>A private AI data analyst that runs on your own computer.</b></p>

<p align="center">
  <a href="https://pypi.org/project/tharavu-labs/"><img src="https://img.shields.io/pypi/v/tharavu-labs?color=e8a15c&label=PyPI" alt="PyPI"></a>
  <!-- npm badge: back once 0.4.0 is on npm (OPEN_QUESTIONS L-11)
  <a href="https://www.npmjs.com/package/tharavu-labs"><img src="https://img.shields.io/npm/v/tharavu-labs?color=e8a15c&label=npm" alt="npm"></a>
  -->
  <a href="https://github.com/speak2jerome/tharavu-labs/actions/workflows/ci.yml?query=branch%3Amain"><img src="https://github.com/speak2jerome/tharavu-labs/actions/workflows/ci.yml/badge.svg?branch=main&event=push" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.12%20%7C%203.13-b9571f" alt="Python 3.12 and 3.13">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-b9571f" alt="MIT licence"></a>
</p>

Tharavu Labs is a data analyst that runs on your own computer (*tharavu* is Tamil for *data*). You chat with it in
a browser ("the Studio"); it works the way an analyst does: looks at the sources, pulls what it needs, joins data
across systems, analyses it in Python, uses your own definitions of the numbers, looks things up in your
documents, and delivers Power BI reports, slide decks, written reports and Excel workbooks. You see everything it
does as it does it: its thinking, every command, the code, the output, the tables and the charts.

- **The model is yours to choose.** A local model served by llama.cpp keeps everything on the machine. A cloud
  model (Anthropic, OpenAI, Gemini, Bedrock, Azure Foundry, Vertex AI, DeepSeek, Kimi and others) is faster and
  stronger and is sent the conversation and the data the analyst reads; the Studio says so where you choose it.
  Models are managed by [LLMDyno](https://github.com/speak2jerome/llmdyno) and set up in the Studio (see *Models*).
- **The agent runs in an offline Docker sandbox.** It never sees a host name, user, password or API key: sources
  are referred to by name, and credentials stay encrypted on the host ([SECURITY.md](SECURITY.md)).
- **With a local model your data stays on the machine.** The one thing that goes out is a web lookup, when the
  analyst searches for documentation or reads a public page: that runs through a guarded gateway, is logged, and
  can be switched off (see *Web lookups*).
- **Windows, macOS and Linux.** Power BI Desktop and Microsoft Office are used where they exist; elsewhere reports
  are read from their files and LibreOffice does the conversions (see *On macOS and Linux*).

| While it works | The answer |
|---|---|
| ![A turn in progress: the work folded into one line per step, a queued message, and the task list above the message box](docs/screenshots/working_dark.jpg) | ![A finished answer: the finding, a table, and the chart where it is discussed](docs/screenshots/answer_light.jpg) |

(Screenshots show the Studio's demo mode with scripted data.)

## Install

It needs Python 3.12 or newer, [Docker](https://www.docker.com/) (Docker Desktop, or Docker Engine on Linux) and
[LLMDyno](https://github.com/speak2jerome/llmdyno), which runs the models and provides the sandbox images.

```sh
uv tool install llmdyno && llmdyno setup      # models, llama.cpp, the sandbox and harness images
uv tool install tharavu-labs                  # or: pip install tharavu-labs
tharavu doctor                                # what this computer still needs, and how to get it
tharavu start                                 # starts the Studio and opens it
```

From Node, without installing anything for good: `npx tharavu-labs doctor`, `npx tharavu-labs start`.
Database drivers that do not install on every system are extras: `pip install "tharavu-labs[mssql]"`,
`"tharavu-labs[cassandra]"`, or `"tharavu-labs[all]"`.

Installed this way, everything you own lives in `~/TharavuLabs` (or the folder `THARAVU_HOME` names): workspaces,
the vault, chat history, plugins. `tharavu where` prints the folders. Run from a checkout of this repository
instead, everything stays in the checkout (see *A checkout of this repository*).

## Start and stop

| | |
|---|---|
| `tharavu start` | starts the Studio in the background and opens <http://127.0.0.1:8790>; it keeps running after the terminal is closed |
| `tharavu stop` | stops it and keeps it stopped, also after signing in again, until `tharavu start` |
| `tharavu serve` | runs it in this terminal instead (Ctrl+C stops it) |
| `tharavu status` | is it running, on which model, where its files are |
| `tharavu doctor` | checks Docker, LLMDyno, the images, the model, the vault, Office and Power BI, and says what to do about each |
| **Stop runtime** in the Studio | frees the GPU (for a game, say) without stopping the Studio; **Start** loads the model again |

In a checkout on Windows, `start.cmd` and `stop.cmd` do the same as `tharavu start` and `tharavu stop`.

### Keeping it running

To have it start by itself when you sign in, and come back if it ever ends:

```sh
tharavu autostart install      # remove | status
```

It adds an entry to the system's own scheduler, for your account, with no administrator rights: a scheduled task
on Windows, a launchd agent on macOS, a systemd user unit on Linux. It runs while you are signed in. What the
keeper did is in `state/logs/keeper.log`; the server's own output is in `state/logs/server.log`.

The server loads the model and starts the sandbox by itself (about a minute for a local model; the status bar at
the bottom of the Studio shows progress and then the model, speed and context in use). **Stop runtime** in that
bar unloads the model and frees the GPU; **Start** loads it again.

A local model needs most of the GPU's memory. Close games and other GPU-heavy programs first; if a response slows
to a crawl, see *Troubleshooting*.

## Using it

Type what you want in plain language. Some requests that exercise each part:

| What you want | Example |
|---|---|
| See what is there | "What data sources do I have? Test them and tell me what each one holds." |
| Check data before trusting it | "Profile the branch master file and tell me about any quality problems." |
| Combine systems | "Fee income by region for 2026: transactions are in `erp`, the branch master is the CSV in data. Check the total against the source." |
| Use Power BI data in a join | "Join the Plan table of the open Power BI report with the branch CSV and the ERP transactions and show attainment by region." |
| Analysis in Python | "Is there seasonality in monthly withdrawals? Find anomalous branch-days and chart them." |
| NoSQL and files | "From the app events in `digital`, compare UPI success rate by app version; anything unusual?" |
| A Power BI report | "Build a Power BI report on fee income: a card with the total, income by region, a monthly trend, and a region slicer. Verify the numbers against SQL and show me a capture." |
| A deck | "Turn the findings into a six-slide deck for the regional heads, as PowerPoint and PDF. Pick a design that suits a board meeting." |
| A written report | "Write a ten-page report on fee income in 2026 H1 as a Word document, with a contents page, the key tables and charts." |
| A workbook that calculates | "Build an Excel workbook of fee income by region and month, with totals that recalculate, a target column and a chart." |
| A number with a definition | "What was fee income per transaction by region?" (it uses your definitions under **Metrics** instead of working them out) |
| Your documents | "What does the fee policy say about waivers for basic savings accounts?" (it searches the **Knowledge** base and says where it read it) |
| A file you attach | Attach a PDF or a spreadsheet with the paper-clip: "Summarise the attached circular and list what changes for us." |
| A report you already have | "I have a report open in Power BI. What are its top-line findings?" (it asks your permission, then reads it) |
| A standard analysis in one step | "What drives loan defaults?" · "Is the difference between app versions real?" · "Forecast fee income for the next quarter." |
| Look something up | "How does DuckDB's ASOF join work? Check the docs." |
| Read a picture or a PDF | "Look at outputs/fee_by_region.png: does the chart say what the title claims?" |
| Remember something | "Remember that our financial year starts in April." |
| Run it on a schedule | "Send me this report every weekday at 9." (it proposes a schedule; you approve it) |
| Label many rows | "For each complaint in crm, decide whether it is about fees, service or fraud." |

A turn reads as question, work, answer. The work (thinking, commands, code, output) is folded into one line per
step, and into a single line once the turn is over ("Worked for 2 min · 14 steps"); click a line to open it, or
use the button at the top of the chat to expand everything. To have it always expanded, switch on *Show the work
expanded* in **Settings**.

The answer to an analysis is a short report: the finding first, the key figures in a table, each chart shown
where it is discussed, what it means, and notes on how to read it. Hover over a table for **Copy table** (it
pastes into a spreadsheet as cells); click a chart to enlarge it. The files a turn wrote are folded into one line
under the answer ("5 files · 2 charts · 1 deck …"); open it for the list, or use **Files**.

The model answers one chat at a time (two at once would not fit in video memory, see
[ledger/DECISIONS.md](ledger/DECISIONS.md) D-035). A message you send while another chat, or the same one, is
working is not refused: it waits, shown with "Waiting: next in line" and a **Cancel** link, and starts by itself.

Above the message box, while it works, a dock shows what it is doing now, its task list with the steps ticked off,
the clock, the number of steps, and every command running in the sandbox with its age and an **End** button for
that one command. **Stop** (the square next to the message box) ends the whole turn.

When the analyst needs your permission (to open one of your Power BI reports, to switch on a schedule) a card
appears in the chat and a **Permission needed** button at the top of the window. Nothing happens until you answer.

Both side panels can be resized by dragging their inner edge (double-click the edge to reset) and folded away:
the button at the top left folds the conversations (Ctrl+B), the button at the top of the icon rail folds the
right panel (Ctrl+Alt+B). Widths are remembered.

Side panels (the icons on the right edge): **Files** (the workspace: upload data, open outputs), **Data** (what
the analyst knows about your tables, and the local cache), **Sources** (add, edit and test connections),
**Metrics** (your definitions), **Knowledge** (your documents), **Memory**, **Schedules**, **Models**,
**Settings**, **System** (model, harness, GPU, services).

## Starting a conversation: workspaces and what it carries over

**New conversation** asks what the chat starts with. Each is a tick, with a choice under it:

| | |
|---|---|
| **Workspace** | continue in an existing workspace, or start with a new, empty one (optionally with a copy of another's data files) |
| **Memory** | saved facts, or facts and recent chats, or nothing; and whether this chat is itself remembered |
| **Knowledge base** | which collections of documents it may search |
| **Semantic layer** | your definitions, the analyst's, and which subject areas |
| **Model** | the default model, or another one for this chat |

A **workspace** is a folder the analyst works in: your data files, what you attached, and everything it makes. In a
conversation it sees that one folder and nothing of the others (the sandbox mounts only that folder). Sources,
memory, the knowledge base and definitions are shared, and chosen per conversation. The workspace of the open
conversation is shown at the top of the window; click it to create, rename, delete, or move a chat to another.
Everything but the workspace's files can be changed later, under the message box.

## Definitions: the semantic layer

**Metrics** is where your business's own meanings live, so the analyst computes a number the way you defined it
instead of assuming:

- a **dataset** (a table, and how it joins to others), a **dimension** (something to group or filter by), a
  **metric** (an aggregate over a dataset such as `SUM(amount)` where the type is a fee, or a formula over other
  metrics), a **calculation** (a per-row formula it can call in SQL), and a **rule** in words;
- **two spaces**: yours, and the ones the analyst proposed while working. Yours win where names clash; adopt one of
  its definitions with one click;
- **every change is a version**: who, when, why, what changed, and a way back to any earlier one;
- **try it** on the spot: a metric by a dimension, with the SQL it compiles to;
- **from Power BI**: import a report's tables, columns and measures. Simple DAX is turned into SQL; the rest is
  kept as DAX, marked, and never guessed at.

In a chat the analyst calls `da sem query fee_income --by region`; ask it to "save that as a metric" and it does,
in its own space, or proposes a change to yours for you to approve.

## Knowledge base and attached files

**Knowledge** holds collections of documents (PDF, Word, PowerPoint, Markdown, HTML, text, or a note you write).
Each document is cut into parts and indexed on your computer (Chroma, with a small local embedding model; nothing
is sent anywhere). The analyst searches by meaning and by exact words, reads around what it finds, and says which
document and page a fact came from. Try a search in the panel to see what it would get.

The **paper-clip** in the message box attaches files to a message; they are kept in `uploads/` of the workspace.
A table becomes a table it can query, a short text is read in full, a picture is looked at, and a long document
is made searchable instead of being poured into the model's context.

## Documents and workbooks

- **A long document** is written a section at a time from an outline, then assembled into Word, PDF and HTML with
  a contents page, numbered headings, figures and tables, cross-references and page numbers.
- **A workbook** is built with live formulas, tables, named cells, formats and charts; the formulas are calculated
  and checked, and any cell that comes out as an error is reported before you see the file.
- **Decks** come in many looks: thirteen themes or a palette of your own, several layouts per slide type, and
  free-form slides. Ask for a style, or let it choose one for the audience.

## Models

**Models** is where you choose what the analyst runs on.

- **On this computer:** search Hugging Face for a model, see whether a file fits your graphics card *before*
  downloading it, download it, and set how it runs (context size, layers on the card, memory precision, thinking,
  sampling). The panel checks the fit with the settings in the form.
- **Cloud models:** add a provider with your own API key, then the models of it you want, each with its context
  window, longest answer, reasoning effort and prices. Providers: Anthropic, OpenAI, Google Gemini, DeepSeek,
  Moonshot (Kimi), Z.ai (GLM), Qwen, MiniMax, xAI, Mistral, OpenRouter, Groq and others; Amazon Bedrock, Microsoft
  Foundry and Google Vertex AI through their OpenAI-compatible endpoints; a LiteLLM proxy or any compatible
  endpoint; Ollama and LM Studio when they are running here.
- **Keys** are stored encrypted and never shown again. The analyst never sees one: the key is added to requests
  by a proxy outside its sandbox.
- **Spend:** every answer from a priced model is counted. Limits per provider, per day and per request are
  enforced; at a limit the analyst is told to wrap up, and beyond it requests are refused.
- **Per conversation:** a chat runs on the default model or one of its own (the chip under the message box).

The same from a terminal, with the key taken from a file or an environment variable so that it is never typed,
pasted or left in the shell's history:

```
tharavu provider add openai --key-file keys.ini --key-name OPENAI_API_KEY --budget 5
tharavu provider test OpenAI                     # does it answer, and how many models does it list
tharavu provider models OpenAI --like luna       # the ids it serves
tharavu model add OpenAI gpt-6-luna --name "GPT-6 Luna" --ctx 200000 --max-output 16000 --price-in 0.10 --price-out 0.50 --price-cached 0.01
tharavu provider                                 # every provider: key stored or not, spent, budget
tharavu provider budget OpenAI --budget 10       # requests are refused once this much has been spent
tharavu provider key OpenAI --key-env OPENAI_API_KEY   # replace the key
tharavu provider header Anthropic --header anthropic-workspace-id=wrkspc_…   # a header that is not a secret (see below)
tharavu model                                    # every model, its provider and prices
```

The key file is read once and the key goes into the encrypted store (on macOS and Linux: the vault); the file is
yours to delete afterwards. A model
with no price is not counted and no limit applies to it, so give one (per million tokens) when you add a model the
catalogue does not know.

**Claude (Anthropic).** Tested with Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5. Three things to know:

- *A key that works across workspaces* is refused by Anthropic unless each request names the workspace. Use a key made
  inside a workspace, or give the provider the header `anthropic-workspace-id` (the provider's form in the Studio, or
  `tharavu provider header`). Extra headers are for what is not a secret; a key is refused there.
- *These models decide how much to think by themselves* (adaptive thinking). The effort setting of a model is not sent
  to them yet: the agent harness in use cannot write it. They run at their own default effort.
- *They sign their reasoning and want the conversation back unchanged.* The analyst's standing instructions therefore
  stay as they were when a conversation began, and what changes later (a definition you edit, something remembered, a
  new source) is passed on with your next message; the Studio says so when it happens. If Anthropic refuses a
  conversation's history all the same, the Studio sets the model's private notes aside and sends your message again.

## Extensions

A plugin adds source types, commands, analysis recipes, guides and deck themes. Put its folder in the plugins
folder (`tharavu where`) or install its package, then switch it on under **Settings → Extensions**. Nothing runs
until you do, and a plugin whose code changed is held back until you switch it on again. To write one:
[docs/plugins.md](docs/plugins.md); `tharavu plugins new <name>` starts one.

## From Python and Node

```python
from tharavu_labs.client import Studio

studio = Studio()
chat = studio.new_chat("Fee income", new_workspace="Q2 review")
answer = studio.ask(chat["id"], "What was fee income by region in June? Chart it.")
print(answer.text, answer.files, answer.stats.get("cost_usd"))
```

```ts
import { Studio } from "tharavu-labs";

const studio = new Studio();
const chat = await studio.newChat({ title: "Fee income" });
const answer = await studio.ask(chat.id, "What was fee income by region in June?");
```

Both talk to the Studio's own API ([docs/api.md](docs/api.md)), which answers on this computer only.

## On macOS and Linux

| | Windows | macOS | Linux |
|---|---|---|---|
| The vault's key | DPAPI | the login Keychain | the Secret Service keyring; without one, a file only you can read (weaker; `tharavu doctor` says which) |
| A model provider's API key | LLMDyno's store, encrypted with DPAPI | the vault | the vault (LLMDyno has no encryption of its own outside Windows) |
| Who the analyst's sandbox runs as | Docker Desktop writes files as you | the same | Docker Engine: your own user (`--user`), so what the analyst writes is yours; Docker Desktop and rootless Docker as on the others |
| Start at sign-in | a scheduled task | a launchd agent | a systemd user unit |
| Power BI | Power BI Desktop is driven | reports are **read** from `.pbix` / `.pbip` files; measures come in through **Metrics** | the same |
| PDF of a deck or document, recalculated workbooks | Microsoft Office, else LibreOffice | LibreOffice | LibreOffice |

Where Power BI Desktop is not available the analyst is told so, reads reports from their files, and delivers
dashboards as workbooks, documents or decks; nothing pretends to be a Power BI report. Without any office program
the `.docx`, `.pptx` and `.xlsx` files are still written, and the answer says what was not made.

What has been run where: everything on Windows, by hand and by the tests. On Linux and macOS, by GitHub's machines:
the tests on both; on each of the three systems the package installed by itself, started, its Studio fetched, a
vault kept with that system's own key store, stopped, and started at sign-in the way that system does it. On
Linux the whole suite with Docker Engine, a real harness in the real sandbox, and **a real model** (a small one,
Qwen3-4B, on the CPU) answering a question about a file through the whole chain, checked against the figures. On
**a Mac** (Intel, with Colima as its Docker) the whole suite in the real sandbox. Nobody has yet used it by hand
on a Mac or a Linux desktop, with a GPU model there, or with Docker Desktop on a Mac (see *Known gaps*).
`python scripts/real_model_check.py` runs the same check on any computer.

## Adding a data source

**Sources → Add**. Pick the type, fill in the form, **Test**, **Save**. Supported: PostgreSQL, MySQL,
SQL Server, Oracle, Cassandra, MongoDB, REST APIs (PostgREST and similar), SQLite files, and folders of files;
plugins add more (*Extensions*).
Files you drop into `workspace/data` (CSV, Excel, JSON, Parquet, PDF, Word, text) need no connection.

What happens to the credentials:

- Passwords, tokens and keys are encrypted (AES-256-GCM) with a key that the operating system keeps for your
  user account (DPAPI on Windows, the Keychain on macOS, the keyring on Linux). They are written to `state/vault`
  and are never shown again, not even to you; to change one, type a new value.
- The agent only ever gets the connection's *name* and type. Queries run on the host; the sandbox has no route to
  your databases and no access to `state/`.
- Whatever comes back from a source (results, error messages) is scrubbed of stored secret values before the
  agent sees it.
- Connections are read-only: anything that is not a single read statement is refused before it reaches the
  source. Use a read-only database account as well; that is the stronger guarantee.

## Your own Power BI reports

The analyst can work with a report you already have, in three ways. Each asks your permission first.

- **A report open in Power BI Desktop.** Say so; it attaches to the window and reads pages, visuals, the model and
  the data. It cannot save or change that report.
- **A `.pbix` file** in `workspace/pbi`. It opens it to read. If you want changes, it saves a copy as a project in
  the workspace and works on the copy; your file is not touched.
- **A `.pbip` project.** It can read and edit it. Because a project can carry queries and scripts that run with
  your rights, you are shown what it contains and asked; if those change, you are asked again.

Permissions you have given are listed under **Settings** and can be taken back there.

## Memory

The analyst can carry things from one chat to the next: *facts* ("our financial year starts in April", how you
like charts) and short *summaries* of earlier chats. It is all in the **Memory** panel, where you can add, edit,
pin and delete it. Under the message box, **Memory** sets what the current chat starts with (nothing, saved
facts, or facts and recent chats), whether this chat is itself remembered, and whether it continues an earlier
one. New chats start with saved facts unless you change the default.

## What it knows about your data

The first time it meets a source it reads the tables and columns and keeps them; later chats start from that
instead of looking everything up again. **Data → Known tables** shows what is known, how old it is, and for each
table its columns with value ranges, common values and quality flags. Refresh a source there after it changes.
Notes you add to a table ("status R means reversed") are read by the analyst whenever it uses that table.

## Schedules and e-mail

**Schedules → New**: a name, the request, a time and the days. Each run is a chat of its own (marked with a clock
in the list); its files go to `workspace/outputs/scheduled/<name>/<date_time>/`. You can also ask in a chat; the
analyst then proposes a schedule and you approve it.

To have results e-mailed, add a connection of type **E-mail (SMTP)** under **Sources**: the mail server, the
login, the sender address and the list of addresses it may send to. The password is stored like any other
credential, and a schedule can only send to addresses on that list.

Schedules run while Tharavu Labs is running. For unattended use install the background task (*Keeping it
running*, above). A run missed by less than six hours is made up at the next start.

## Web lookups

The analyst can search the web and read public pages, for documentation and reference. The sandbox itself still
has no internet access: the request is made by the gateway, which refuses private addresses, refuses anything
that names one of your connections, hosts or logins, limits the number of requests per turn, and logs each one
to `state/logs/web.jsonl`. A page is never loaded whole: the analyst gets the passages that match its question.
**Settings → The web** switches lookups off or limits them to sites you list.

## From your phone or another computer

Tharavu Labs answers on this computer only and has no login of its own. If you use
[Tailscale](https://tailscale.com), it can also answer on your own devices, and only those:

1. Tailscale is installed and signed in on this PC and on the phone, with the same account.
2. **Settings → From your phone or another computer → Through Tailscale, for my account only.**
3. Once, on this PC:

```sh
tailscale serve --bg --http=8790 http://127.0.0.1:8790
```

The address to open is shown under the setting: `http://<this-pc>.<your-tailnet>.ts.net:8790`. Use the name;
the Tailscale IP with the port answers "404", because Tailscale forwards by name.

Nothing is opened on your local network or to the internet: Tailscale forwards inside your private network to
127.0.0.1, and the Studio answers only when Tailscale says the request comes from the account this PC is signed
in with. Someone else's device in your tailnet is refused. A device signed in as you *is* you, so lock your
phone. To switch it off: set the setting to **Off**, and remove the forwarder:

```sh
tailscale serve --http=8790 off
```

It works while the PC is on and awake, you are signed in to Windows, and Tharavu Labs is running (install the
background task so that it always is: *Keeping it running*). On a phone the Studio is one column: the button at the top left lists your conversations, the
grid button at the top right opens Files, Data, Sources, Memory, Schedules, Settings and System, and the
phone's Back button closes them. The browser marks the address "not secure" because it is plain `http`; the
traffic is encrypted by Tailscale between your devices.

## Limits

A turn cannot run away. The analyst is reminded of the goal when it runs long or repeats itself, told to wrap up
at the hard limits (30 minutes or 150 steps by default), and stopped if it does not. One command is ended after
10 minutes. A quick question gets tighter limits than an analysis or a build. All of it is under **Settings →
Keeping a turn on track**.

## Where things are

```
workspace/data      your files (also what the agent sees as files.<name>)
workspace/uploads   what was attached to messages
workspace/outputs   charts, exports, decks, workbooks, Power BI captures; scheduled/ holds what scheduled runs produced
workspace/documents long documents in the making: an outline and a file per section
workspace/pbi       Power BI projects it created (open them yourself in Power BI Desktop any time); put a .pbix
                    or project of your own here for it to read
workspace/notes     the agent's scripts and notes; notes/README.md is read by the agent at the start of every turn,
                    so standing instructions go there ("our fiscal year starts in April", "always use INR lakhs")
workspace/cache     the local cache (SQLite) of pulled data
workspaces/<name>/  further workspaces, each with the same folders
plugins/            extensions you installed (never mounted into the sandbox)
state/              vault, settings, chat history, memory, definitions, the knowledge base, what is known about
                    the sources, schedules, permissions, logs   (never mounted into the sandbox)
ledger/             the project's records: requests, plan, decisions, changes, tests, open questions (in a checkout)
```

All of it is under the home folder: the checkout when run from source, `~/TharavuLabs` when installed
(`tharavu where`).

Until 0.5 a few internal names still used *Local DA*, the platform's working name. They are Tharavu's now
(`THARAVU_*` environment variables, `tharavu-` containers). An older installation keeps working: its `LOCALDA_*`
variables are still read when the new one is not set, and its `localda-` containers are removed when the runtime
starts.

## Model and harness

The model new chats run on is chosen under **Models** (or with `tharavu use "<model>"`); the agent harness is
stored in `state/settings.json`. On the machine this was built on, both came from an LLMDyno benchmark plan (see
[ledger/MODEL_SELECTION.md](ledger/MODEL_SELECTION.md)); to re-run that selection after benchmarking other models,
in a checkout (*A checkout of this repository*):

```sh
python scripts/select_runtime.py --dry
```

Without `--dry` it saves the winner; `--profile <id> --harness <id>` sets one by hand. LLMDyno's own dashboard
(`llmdyno serve`, <http://127.0.0.1:8777>) has the detailed results. LLMDyno's data, the models and llama.cpp are
in LLMDyno's folder, which `tharavu where` shows: `%LOCALAPPDATA%\LLMDyno` on Windows,
`~/Library/Application Support/LLMDyno` on macOS, `~/.local/share/llmdyno` on Linux, or the folder `LLMDYNO_DATA`
names. (On the PC it was built on that is `C:\LocalDA\llmdyno`, from before it was a package; a folder there is
used where it exists.)

## Demo data

Six throwaway databases in Docker hold a synthetic bank ("Meridian Bank") spread across systems, with a known
ground truth that the tests check against: `erp` (SQL Server), `crm` (PostgreSQL), `lending` (MySQL), `fin`
(Oracle), `telemetry` (Cassandra), `digital` (MongoDB), plus files in `workspace/data`. In a checkout:

```sh
docker compose -f docker/testdbs/docker-compose.yml up -d
python testdata/load_sources.py           # fills them (a few minutes, once)
python scripts/add_test_connections.py    # adds the six connections to the Studio
```

`add_test_connections.py --remove` takes the six connections out again, and
`docker compose -f docker/testdbs/docker-compose.yml down -v` deletes the databases.

## Tests

In a checkout:

```sh
python -m pytest tests -q
```

The suite uses its own state folder, workspace, ports and containers (prefix `tharavu-test`), so it can run while
the Studio is in use. Tests that need something that is not available (the test databases, Docker, Power BI
Desktop, PowerPoint) skip themselves. The Power BI tests open and close Power BI Desktop windows. Results of every
run are in [ledger/TESTS.md](ledger/TESTS.md).

`tests/test_models_runtime.py` runs a real harness in the real sandbox against a stand-in for a cloud provider,
and looks for the provider's key everywhere it must not be. `tests/test_fresh_start.py` starts a new installation
from nothing. `python scripts/smoke.py` does the same with the installed `tharavu` command on whatever computer
it is run on (version, doctor, start, the Studio's pages and API, stop; `--autostart` and `--keyring` for the
system's own start-at-sign-in and key store). The suite also runs from the installed wheel in a
Linux container (ledger T-046). The npm package has its own tests: `npm --prefix js test`.

That suite uses a scripted stand-in for the model. What the real model does is tested by end-to-end
cases (UC-1 … UC-17, and UC-18 onward for the newer parts): chats written the way a person would ask, each judged against the known truth of the demo
data. They need the Studio running with the runtime started, and take from one to twenty-five minutes each:

```sh
python scripts/run_usecases.py UC-11 UC-14
```

`run_usecases.py all` runs every case (several hours); `--rejudge UC-2` judges a saved run again without the model.
The judged records are in `docs/evidence/usecases/`. Some cases open Power BI Desktop, and the ones about
permissions answer the analyst's requests with Allow, standing in for you, for reports and schedules the case
itself created.

Two cases call a real cloud model and cost money (about a cent together on an inexpensive model): UC-26 (an
analysis, a chart, a picture, and back to the local model) and UC-27 (the limits). They use a model you have set
up yourself and never touch a key; name it with `THARAVU_CLOUD_MODEL` (default "GPT-6 Luna"):

```sh
THARAVU_CLOUD_MODEL="GPT-6 Luna" python scripts/run_usecases.py UC-26 UC-27
```

(In PowerShell, set it first: `$env:THARAVU_CLOUD_MODEL = "GPT-6 Luna"`.)

## Versions, releases and CI

One version number covers the Python package, the npm package and the Studio; `python scripts/release.py` keeps
it the same everywhere (`show`, `check`, `bump patch|minor|major|rc`, `tag --push`). A release is a tag
`v<version>` on `main`: pushing it builds everything, installs the wheel on Linux, Windows and macOS, runs the
tests from the installed package, and only then publishes to PyPI and npm and makes a GitHub release.
Every push runs the tests on the three systems and, on Linux, the whole suite with Docker Engine and LLMDyno
(`ci.yml`). Every push to `main` also runs a real model on the CPU through the whole chain on Linux, and the whole
suite in the real sandbox on a Mac (`real.yml`, kept apart so that a slow run there never colours the CI badge).
The rules and the one-time set-up: [docs/releasing.md](docs/releasing.md).

## Troubleshooting

| Symptom | What to do |
|---|---|
| Docker Desktop will not start ("…dockerInference… cannot be accessed") | `llmdyno repair-docker` (moves stale sockets aside, restarts Docker). |
| "another model server is already running on port …" | An LLMDyno benchmark or another llama-server holds the GPU. Wait for it or stop it (`llmdyno panic` stops everything of LLMDyno's). |
| Responses suddenly 5–20× slower | The GPU ran out of memory and the system moved part of the model to shared memory (Windows does this silently). Close GPU-heavy programs (games, video editors, many browser tabs), then Stop runtime → Start. |
| The agent says a table is too large to copy | Working as intended: it should pull a filtered or aggregated part (`da pull`). Tell it the period or the columns you need. |
| Power BI asks about "Auto recovery" files when closing | The gateway answers "keep the files" itself. If you see the prompt, choose what you want; nothing is decided for you. |
| A deck or document is built but there is no PDF | PDF export needs Microsoft Office or LibreOffice (`tharavu doctor` shows what was found). |
| "A spending limit for cloud models has been reached" | Raise the limit under **Models → Spend**, reset the provider's spend, or switch the chat to a local model. |
| A cloud model answers "401" or "the provider rejected the API key" | Set the key again under **Models → Providers**, then **Test**. A Vertex AI token lasts an hour. |
| A local model is slow after changing its settings | **Models → the model → Will it fit**: if it spills into system memory, use fewer layers on the card or a smaller context. |
| "the driver for SQL Server is not installed" | `pip install "tharavu-labs[mssql]"` (or `[cassandra]`), then restart. |
| A source test fails | The message in **Sources** is the driver's own (with secrets removed). Check host, port and account from this PC. |
| The Studio shows "runtime error" | The message says which step failed. Logs: `state/logs` (`tharavu where` shows where `state` is). |
| A turn ended with "The turn is being stopped" | It hit a limit (time, steps, a loop, or nothing happening). The notice says which. Ask again more narrowly, or raise the limit in **Settings**. |
| It says it needs your permission and stops | Allow it on the card in the chat or from **Permission needed** at the top, then tell it to go ahead. |
| It cannot look at images | **System** shows whether the model can see. The vision part is a separate file: `tharavu vision` downloads it (`--check` says whether it is there), then Stop runtime → Start. |
| A scheduled run shows as missed | Tharavu Labs was not running, or the analyst was busy for the whole window. **Run it now** in **Schedules**. |
| The phone shows "404 page not found" | You opened the Tailscale IP. Open the name shown under **Settings → From your phone or another computer**. |
| The Studio stopped answering | Look at `state/logs/keeper.log`. If it was started from a window or from another program, it ended with it: install the background task (*Keeping it running*). `tharavu autostart status` shows whether it is there, and `tharavu status` whether `tharavu stop` is keeping it stopped. |
| The phone cannot reach the address at all | Tailscale is off on the phone or on the PC (its tray icon), the PC is asleep, or Tharavu Labs is not running. "This API only answers on localhost" means the setting is Off. |
| A scheduled e-mail was not sent | The run's line in **Schedules** shows the mail server's answer. Check the channel with **Test** under **Sources**. |

## A checkout of this repository

To work on it rather than use it:

```sh
git clone https://github.com/speak2jerome/tharavu-labs
cd tharavu-labs
uv venv --python 3.12 .venv
uv pip install -e ".[all,test]"           # uv finds .venv in this folder
npm --prefix ui install
npm --prefix ui run build
```

Activate the environment in each new terminal and the `python …` commands in this README run in it:
`.venv\Scripts\activate` in PowerShell, `source .venv/bin/activate` on macOS and Linux. `tharavu serve` (or
`python run.py`) then runs the Studio from the checkout, and everything it owns stays in the checkout.

The Studio's pages are built into `da_server/_assets/studio`, inside the Python package. `uv build` then makes the
wheel and the source archive; `npm --prefix js run build` the npm package.

Also needed on the machine: Docker, and LLMDyno (`uv tool install llmdyno`, then `llmdyno setup`). Optional:
Power BI Desktop with the Power BI Modeling MCP extension for VS Code (Windows), and Microsoft Office or
LibreOffice for PDFs. `tharavu doctor` says what is there.

## Known gaps

See [ledger/OPEN_QUESTIONS.md](ledger/OPEN_QUESTIONS.md). The ones worth knowing before relying on it:

- **A loosely worded question can get a confident wrong number.** In testing, "How are we doing?" took three
  attempts and two changes to the platform before its figures were right. When a measure matters, write its
  definition down once (a note on the table under **Data**, or "remember that …"); the analyst then uses it in
  every chat. Read the *Read as* line and the note under an answer.
- **macOS and Linux are tested by machines, not yet by a person.** Every push runs the tests on both and the
  installed package's start, vault and start-at-sign-in on both; on Linux also the whole suite in the real sandbox
  on Docker Engine, and a real model on the CPU answering a checked question end to end; on an Intel Mac with
  Colima the whole suite in the real sandbox. The first runs found eight defects in the product, all fixed. What
  no hosted machine has: a GPU, so no large model has run on either and Metal is untried; a Mac with Apple
  silicon and Docker (those runners cannot run a virtual machine), Docker Desktop on a Mac, a desktop session,
  LibreOffice, or a keyring that asks for a password. Expect rough edges; `tharavu doctor` is the place to start.
- **Two cloud providers were tested with real accounts**, end to end (an analysis with a chart, a picture, a
  workbook, a long report, a deck, the limit of one request, the provider's budget, and back to the local model):
  **OpenAI** (GPT-6 Luna) and **Anthropic** (Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5). The others (Gemini,
  Bedrock, Foundry, Vertex, DeepSeek, Kimi …) were tested against a stand-in: the key handling, pricing and limits
  are the same code, but whether each provider's endpoint accepts exactly what is sent is not proven; the two real
  ones each refused something no stand-in had. Give a new provider a small budget and run one chat before relying
  on it. What a chat cost is worked out here from the tokens the provider reports and the prices you entered; the
  provider's own usage page is the authority. The effort setting is not passed to Claude's current models.
- **A table that lists the same thing twice can double a total.** The data map now warns when a key repeats ("keep
  one row per key before anything joins to it"), and both models tested then chose the latest row. Which row is
  the right one is still a judgement: write it down once as a dataset under **Metrics**.
- One chat works at a time; others wait. The waiting list is lost if the runtime is stopped.
- Connections are read-only; there is no approval flow for write access.
- Schedules run only while Tharavu Labs is running. E-mail delivery is tested against a local test server, not
  a real mail provider.
- Web pages are untrusted text. Lookups can be switched off or limited to sites you list.
- The Studio is designed for a desktop window. On a phone (through Tailscale) it becomes one column: the chat,
  with the conversations list and the panels opening over it. That layout was checked in a browser's phone
  emulation, not on many phones. With remote access on, any device signed in to your Tailscale account is
  treated as you.

## Evidence

Every decision, change and test run is in [ledger/](ledger/): what was asked ([REQUESTS](ledger/REQUESTS.md)),
why things are the way they are ([DECISIONS](ledger/DECISIONS.md)), every test with its real outcome including
the failures ([TESTS](ledger/TESTS.md)), and how the model performs here ([PERFORMANCE](ledger/PERFORMANCE.md)).
