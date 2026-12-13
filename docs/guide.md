# User guide

How to run Tharavu Labs and use each part of it. Back to the [README](../README.md).

- [Install](#install) · [Start and stop](#start-and-stop) · [Using it](#using-it) · [Starting a conversation: workspaces and what it carries over](#starting-a-conversation-workspaces-and-what-it-carries-over) · [Adding a data source](#adding-a-data-source) · [Definitions: the semantic layer](#definitions-the-semantic-layer) · [What it knows about your data](#what-it-knows-about-your-data) · [Knowledge base and attached files](#knowledge-base-and-attached-files) · [Documents and workbooks](#documents-and-workbooks) · [Your own Power BI reports](#your-own-power-bi-reports) · [Memory](#memory) · [Schedules and e-mail](#schedules-and-e-mail) · [Web lookups](#web-lookups) · [Limits](#limits) · [From your phone or another computer](#from-your-phone-or-another-computer) · [Extensions](#extensions) · [From Python](#from-python) · [Where things are](#where-things-are)

## Install

It needs Python 3.12 or newer, [Docker](https://www.docker.com/) (Docker Desktop, or Docker Engine on Linux) and
[LLMDyno](https://github.com/speak2jerome/llmdyno) 0.7 or later, which runs the models and provides the sandbox images.
0.9 or later runs local models about twice as fast ([Models](models.md#a-local-model-that-fits)). `uv tool upgrade
llmdyno` updates an older one; `tharavu doctor` says when it is too old, or too old to be fast.

```sh
uv tool install llmdyno && llmdyno setup      # llama.cpp for this machine, the sandbox and harness images
uv tool install tharavu-labs                  # or: pip install tharavu-labs
tharavu doctor                                # what this computer still needs, and how to get it
tharavu start                                 # starts the Studio and opens it
```

Database drivers that do not install on every system are extras: `pip install "tharavu-labs[mssql]"`,
`"tharavu-labs[cassandra]"`, or `"tharavu-labs[all]"`.

Installed this way, everything you own lives in `~/TharavuLabs` (or the folder `THARAVU_HOME` names): workspaces,
the vault, chat history, plugins. `tharavu where` prints the folders. Run from a checkout of this repository
instead, everything stays in the checkout ([development.md](development.md#a-checkout-of-this-repository)).

Then, in the Studio: **Models** to choose a model that fits this computer ([models.md](models.md)), **Sources** to
add a database (or drop files into the workspace), and ask.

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
to a crawl, see [Troubleshooting](troubleshooting.md).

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
[ledger/DECISIONS.md](../ledger/DECISIONS.md) D-035). A message you send while another chat, or the same one, is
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

## Adding a data source

**Sources → Add**. Pick the type, fill in the form, **Test**, **Save**. Supported: PostgreSQL, MySQL,
SQL Server, Oracle, Cassandra, MongoDB, REST APIs (PostgREST and similar), SQLite files, and folders of files;
plugins add more ([Extensions](#extensions)).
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

## What it knows about your data

The first time it meets a source it reads the tables and columns and keeps them; later chats start from that
instead of looking everything up again. **Data → Known tables** shows what is known, how old it is, and for each
table its columns with value ranges, common values and quality flags. Refresh a source there after it changes.
Notes you add to a table ("status R means reversed") are read by the analyst whenever it uses that table.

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

## Limits

A turn cannot run away. The analyst is reminded of the goal when it runs long or repeats itself, told to wrap up
at the hard limits (30 minutes or 150 steps by default), and stopped if it does not. One command is ended after
10 minutes. A quick question gets tighter limits than an analysis or a build. All of it is under **Settings →
Keeping a turn on track**.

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

### On your home Wi-Fi, without Tailscale

On a network you trust (your home Wi-Fi, not an office or a café), the Studio can also answer every device on it:

```sh
tharavu lan on        # off | status; then restart the Studio: tharavu stop, tharavu start
```

or **Settings → From your phone or another computer → On this computer's network**. `tharavu lan` lists the addresses
to open, such as `http://192.168.1.20:8790`. There is **no login**: anyone on the network can use the Studio, your data
sources and files included, so leave it off anywhere else. Windows also needs the network marked *Private* and port
8790 allowed for private networks:

```powershell
New-NetFirewallRule -DisplayName "Tharavu Labs Studio (home network)" -Direction Inbound -Protocol TCP -LocalPort 8790 -Profile Private -RemoteAddress LocalSubnet -Action Allow
```

(in a PowerShell run as administrator). A web page on another site still cannot reach the Studio through your
browser, and the agent's own API stays on this computer.

It works while the PC is on and awake, you are signed in to Windows, and Tharavu Labs is running (install the
background task so that it always is: [Keeping it running](#keeping-it-running)). On a phone the Studio is one column: the button at the top left lists your conversations, the
grid button at the top right opens Files, Data, Sources, Memory, Schedules, Settings and System, and the
phone's Back button closes them. The browser marks the address "not secure" because it is plain `http`; the
traffic is encrypted by Tailscale between your devices.

## Extensions

A plugin adds source types, commands, analysis recipes, guides and deck themes. Put its folder in the plugins
folder (`tharavu where`) or install its package, then switch it on under **Settings → Extensions**. Nothing runs
until you do, and a plugin whose code changed is held back until you switch it on again. To write one:
[docs/plugins.md](plugins.md); `tharavu plugins new <name>` starts one.

## From Python

```python
from tharavu_labs.client import Studio

studio = Studio()
chat = studio.new_chat("Fee income", new_workspace="Q2 review")
answer = studio.ask(chat["id"], "What was fee income by region in June? Chart it.")
print(answer.text, answer.files, answer.stats.get("cost_usd"))
```

It talks to the Studio's own API ([api.md](api.md)), which answers on this computer only. A TypeScript client with
the same calls is in [`js/`](../js/) of the repository; it is not on npm yet.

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
