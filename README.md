# Tharavu Labs — a local AI data analyst

Tharavu Labs is a data analyst that runs entirely on this PC (*tharavu* is Tamil for *data*). You chat with it in a
browser ("the Studio"); it works the way an
analyst does: looks at the sources, pulls what it needs, joins data across systems, analyses it in Python, builds
Power BI reports in Power BI Desktop, and writes decks as PowerPoint and PDF. You see everything it does as it
does it: its thinking, every command, the code, the output, the tables and the charts.

- The model is a local one served by llama.cpp; the model and the agent harness were chosen by benchmarking on
  this machine with LLMDyno (see [ledger/MODEL_SELECTION.md](ledger/MODEL_SELECTION.md)).
- The agent runs in an offline Docker sandbox. It never sees a host name, user or password: sources are referred
  to by name, and credentials stay encrypted on the host.
- Your data stays on the machine. The one thing that goes out is a web lookup, when the analyst searches for
  documentation or reads a public page: that runs through a guarded gateway, is logged, and can be switched off
  (see *Web lookups*).

| While it works | The answer |
|---|---|
| ![A turn in progress: the work folded into one line per step, a queued message, and the task list above the message box](docs/screenshots/working_dark.jpg) | ![A finished answer: the finding, a table, and the chart where it is discussed](docs/screenshots/answer_light.jpg) |

(Screenshots show the Studio's demo mode with scripted data.)

## Start and stop

Double-click **`start.cmd`** (or run it from a terminal). It starts Docker Desktop if needed, then the server, and
opens <http://127.0.0.1:8790>. Run that way, the Studio lives in that window: closing it stops the Studio.

### Keeping it running

To have it run by itself, without a window, from the moment you sign in to Windows, and come back if it ever
ends, install the background task once:

```powershell
.venv\Scripts\python.exe scripts\autostart.py
```

It adds a scheduled task called "Tharavu Labs" for your account (no administrator rights). From then on:

| | |
|---|---|
| `start.cmd` | starts it in the background if it is stopped, and opens the browser |
| `stop.cmd` | stops it and keeps it stopped, also after signing in again, until `start.cmd` |
| **Stop runtime** in the Studio | frees the GPU (for a game, say) without stopping the Studio; **Start** loads the model again |
| `.venv\Scripts\python.exe scripts\autostart.py --status` | what Windows knows about the task |
| `.venv\Scripts\python.exe scripts\autostart.py --remove` | stops it and takes the task out |

It runs while you are signed in to Windows. After a restart of the PC it starts when you sign in. What the
keeper did is in `state\logs\keeper.log`; the server's own output is in `state\logs\server.log`.

The server loads the model and starts the sandbox by itself (about a minute; the status bar at the bottom of the
Studio shows progress and then the model, speed and context in use). **Stop runtime** in that bar unloads the
model and frees the GPU; **Start** loads it again. Without the background task, press Ctrl+C in the terminal
window, or close it, to stop the server; that stops the runtime as well.

The model needs most of the GPU's memory. Close games and other GPU-heavy programs first; if a response slows to
a crawl, see *Troubleshooting*.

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
| A deck | "Turn the findings into a six-slide deck for the regional heads, as PowerPoint and PDF." |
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
**Memory**, **Schedules**, **Settings**, **System** (model, harness, GPU, services).

## Adding a data source

**Sources → Add**. Pick the type, fill in the form, **Test**, **Save**. Supported: PostgreSQL, MySQL,
SQL Server, Oracle, Cassandra, MongoDB, REST APIs (PostgREST and similar), SQLite files, and folders of files.
Files you drop into `workspace\data` (CSV, Excel, JSON, Parquet, PDF, Word, text) need no connection.

What happens to the credentials:

- Passwords, tokens and keys are encrypted (AES-256-GCM) with a key that Windows protects for your user account
  (DPAPI). They are written to `state\vault` and are never shown again, not even to you; to change one, type a
  new value.
- The agent only ever gets the connection's *name* and type. Queries run on the host; the sandbox has no route to
  your databases and no access to `state\`.
- Whatever comes back from a source (results, error messages) is scrubbed of stored secret values before the
  agent sees it.
- Connections are read-only: anything that is not a single read statement is refused before it reaches the
  source. Use a read-only database account as well; that is the stronger guarantee.

## Your own Power BI reports

The analyst can work with a report you already have, in three ways. Each asks your permission first.

- **A report open in Power BI Desktop.** Say so; it attaches to the window and reads pages, visuals, the model and
  the data. It cannot save or change that report.
- **A `.pbix` file** in `workspace\pbi`. It opens it to read. If you want changes, it saves a copy as a project in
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
in the list); its files go to `workspace\outputs\scheduled\<name>\<date_time>\`. You can also ask in a chat; the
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
to `state\logs\web.jsonl`. A page is never loaded whole: the analyst gets the passages that match its question.
**Settings → The web** switches lookups off or limits them to sites you list.

## From your phone or another computer

Tharavu Labs answers on this computer only and has no login of its own. If you use
[Tailscale](https://tailscale.com), it can also answer on your own devices, and only those:

1. Tailscale is installed and signed in on this PC and on the phone, with the same account.
2. **Settings → From your phone or another computer → Through Tailscale, for my account only.**
3. Once, on this PC:

```powershell
tailscale serve --bg --http=8790 http://127.0.0.1:8790
```

The address to open is shown under the setting: `http://<this-pc>.<your-tailnet>.ts.net:8790`. Use the name;
the Tailscale IP with the port answers "404", because Tailscale forwards by name.

Nothing is opened on your local network or to the internet: Tailscale forwards inside your private network to
127.0.0.1, and the Studio answers only when Tailscale says the request comes from the account this PC is signed
in with. Someone else's device in your tailnet is refused. A device signed in as you *is* you, so lock your
phone. To switch it off: set the setting to **Off**, and remove the forwarder:

```powershell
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
workspace\data      your files (also what the agent sees as files.<name>)
workspace\outputs   charts, exports, decks, Power BI captures; scheduled\ holds what scheduled runs produced
workspace\pbi       Power BI projects it created (open them yourself in Power BI Desktop any time); put a .pbix
                    or project of your own here for it to read
workspace\notes     the agent's scripts and notes; notes\README.md is read by the agent at the start of every turn,
                    so standing instructions go there ("our fiscal year starts in April", "always use INR lakhs")
workspace\cache     the local cache (SQLite) of pulled data
state\              vault, settings, chat history, memory, what is known about the sources, schedules,
                    permissions, logs   (never mounted into the sandbox)
ledger\             the project's records: requests, plan, decisions, changes, tests, open questions
```

The platform was called *Local DA* while it was built. That name survives in places you do not normally see: the
project folder, the `localda-` prefix of its Docker containers, `LOCALDA_*` environment variables and the
`C:\LocalDA` folder that holds the models.

## Model and harness

The current choice is shown in the Studio under **System** and stored in `state\settings.json`. It comes from an
LLMDyno benchmark plan run on this machine; to re-run the selection after benchmarking other models:

```powershell
.venv\Scripts\python.exe scripts\select_runtime.py --dry
```

Without `--dry` it saves the winner; `--profile <id> --harness <id>` sets one by hand. LLMDyno's own dashboard
(`llmdyno serve`, <http://127.0.0.1:8777>) has the detailed results. LLMDyno's data, the models and llama.cpp are
in `C:\LocalDA\llmdyno`.

## Demo data

Six throwaway databases in Docker hold a synthetic bank ("Meridian Bank") spread across systems, with a known
ground truth that the tests check against: `erp` (SQL Server), `crm` (PostgreSQL), `lending` (MySQL), `fin`
(Oracle), `telemetry` (Cassandra), `digital` (MongoDB), plus files in `workspace\data`.

```powershell
docker compose -f docker\testdbs\docker-compose.yml up -d
```

```powershell
.venv\Scripts\python.exe scripts\add_test_connections.py
```

`add_test_connections.py --remove` takes the six connections out again, and
`docker compose -f docker\testdbs\docker-compose.yml down -v` deletes the databases.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest tests -q
```

The suite uses its own state folder, workspace, ports and containers (prefix `localda-test`), so it can run while
the Studio is in use. Tests that need something that is not available (the test databases, Docker, Power BI
Desktop, PowerPoint) skip themselves. The Power BI tests open and close Power BI Desktop windows. Results of every
run are in [ledger/TESTS.md](ledger/TESTS.md).

That suite uses a scripted stand-in for the model. What the real model does is tested by seventeen end-to-end
cases (UC-1 … UC-17): chats written the way a person would ask, each judged against the known truth of the demo
data. They need the Studio running with the runtime started, and take from one to twenty-five minutes each:

```powershell
.venv\Scripts\python.exe scripts\run_usecases.py UC-11 UC-14
```

`run_usecases.py all` runs every case (several hours); `--rejudge UC-2` judges a saved run again without the model.
The judged records are in `docs\evidence\usecases\`. Some cases open Power BI Desktop, and the ones about
permissions answer the analyst's requests with Allow, standing in for you, for reports and schedules the case
itself created.

## Troubleshooting

| Symptom | What to do |
|---|---|
| Docker Desktop will not start ("…dockerInference… cannot be accessed") | `llmdyno repair-docker` (moves stale sockets aside, restarts Docker). |
| "another model server is already running on port …" | An LLMDyno benchmark or another llama-server holds the GPU. Wait for it or stop it (`llmdyno panic` stops everything of LLMDyno's). |
| Responses suddenly 5–20× slower | The GPU ran out of memory and Windows moved part of the model to shared memory. Close GPU-heavy programs (games, video editors, many browser tabs), then Stop runtime → Start. |
| The agent says a table is too large to copy | Working as intended: it should pull a filtered or aggregated part (`da pull`). Tell it the period or the columns you need. |
| Power BI asks about "Auto recovery" files when closing | The gateway answers "keep the files" itself. If you see the prompt, choose what you want; nothing is decided for you. |
| A deck is built but there is no PDF | PDF export uses PowerPoint; it needs Microsoft PowerPoint installed. |
| A source test fails | The message in **Sources** is the driver's own (with secrets removed). Check host, port and account from this PC. |
| The Studio shows "runtime error" | The message says which step failed. Logs: `state\logs`. |
| A turn ended with "The turn is being stopped" | It hit a limit (time, steps, a loop, or nothing happening). The notice says which. Ask again more narrowly, or raise the limit in **Settings**. |
| It says it needs your permission and stops | Allow it on the card in the chat or from **Permission needed** at the top, then tell it to go ahead. |
| It cannot look at images | **System** shows whether the model can see. The vision part is a separate file: `.venv\Scripts\python.exe scripts\get_vision_projector.py`, then Stop runtime → Start. |
| A scheduled run shows as missed | Tharavu Labs was not running, or the analyst was busy for the whole window. **Run it now** in **Schedules**. |
| The phone shows "404 page not found" | You opened the Tailscale IP. Open the name shown under **Settings → From your phone or another computer**. |
| The Studio stopped answering | Look at `state\logs\keeper.log`. If it was started from a window or from another program, it ended with it: install the background task (*Keeping it running*). `scripts\autostart.py --status` shows whether the task is there and whether `stop.cmd` is keeping it stopped. |
| The phone cannot reach the address at all | Tailscale is off on the phone or on the PC (its tray icon), the PC is asleep, or Tharavu Labs is not running. "This API only answers on localhost" means the setting is Off. |
| A scheduled e-mail was not sent | The run's line in **Schedules** shows the mail server's answer. Check the channel with **Test** under **Sources**. |

## Rebuilding the environment

```powershell
uv venv --python 3.12 .venv
```

```powershell
uv pip install --python .venv\Scripts\python.exe -e ".[test]"
```

```powershell
npm --prefix ui install
```

```powershell
npm --prefix ui run build
```

Also needed on the machine: Docker Desktop, LLMDyno (`uv tool install llmdyno`, then `llmdyno setup`), Power BI
Desktop with the Power BI Modeling MCP extension for VS Code, and Microsoft PowerPoint for PDF export.

## Known gaps

See [ledger/OPEN_QUESTIONS.md](ledger/OPEN_QUESTIONS.md). The ones worth knowing before relying on it:

- **A loosely worded question can get a confident wrong number.** In testing, "How are we doing?" took three
  attempts and two changes to the platform before its figures were right. When a measure matters, write its
  definition down once (a note on the table under **Data**, or "remember that …"); the analyst then uses it in
  every chat. Read the *Read as* line and the note under an answer.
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
