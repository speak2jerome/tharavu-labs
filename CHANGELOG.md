# Changelog

What changed for someone who uses Tharavu Labs, newest first. The project's full record (every change, including
those made to the machine it was built on, with the reasons and the tests) is in [ledger/](ledger/).

## 0.7.1 — unreleased

Local models run about twice as fast with **LLMDyno 0.9 or later**, which this release recommends:
`uv tool upgrade llmdyno` (or `pipx upgrade llmdyno`). LLMDyno 0.7 and 0.8 still work.

### New
- **`tharavu doctor` and the first-run checks say when LLMDyno is too old to be fast.** LLMDyno 0.8 added MTP
  drafting (the model's built-in draft head writes ahead, and llama.cpp checks every token, so answers are
  unchanged) and the GPU expert cache. LLMDyno 0.9 keeps that layout while a model is loaded. On a 16 GB RTX 5080,
  Qwen3.8-27B went from about 60 to 135 tokens a second, and Qwen4-35B-A3B from about 85 to 150–160. The check is
  advice only: it never stops the Studio from starting.

### Changed
- **The documentation describes the faster local models and what they cost.** A mixture of experts reads long
  prompts at about 600 tokens a second, so a new chat's first turn takes about 25 seconds before the answer starts.
  The measurements are in [docs/evidence](docs/evidence/model_selection/2026-12-13_local_speed.md). The website
  answers "How fast is a local model?".

### Fixed
- **A chat no longer drops to about 50 tokens a second when its harness differs from the one the Studio started
  with** (with LLMDyno 0.9). LLMDyno 0.8 sized its answer against the memory the loaded model held. It answered
  with a slower layout, and the Studio reloaded the model that way.
- **Troubleshooting covers an LLMDyno installed at a pinned version**, which `uv tool upgrade` does not move:
  `uv tool install llmdyno@latest`.

## 0.7.0 — 2026-12-07

Built on LLMDyno 0.7 and its public API. **LLMDyno 0.7 or later is needed now:** `uv tool upgrade llmdyno` (or
`pipx upgrade llmdyno`); `tharavu doctor` and the first-run checks say when an older one is installed. LLMDyno upgrades
its own data folder; your models, providers and keys stay as they are.

### New
- **The effort setting reaches Claude's newest models.** Haiku 5.5, Sonnet 5.5 and Opus 5.5 think adaptively; until now
  the effort you set on such a model had no effect. LLMDyno's proxy now sends it with every request.
- **A model your llama.cpp cannot load yet is flagged before you download it**: "llama.cpp too old" in the first-run
  list of models that fit, and it is not recommended. `tharavu doctor` says when llama.cpp is far behind, and
  `llmdyno update-llama-cpp` updates it.
- **LLMDyno's dashboard on your home network without its token**: `llmdyno serve --host 0.0.0.0 --trust private`.

### Changed
- **Speeds in the list of models that fit are LLMDyno's own projections again**, now realistic (about 53 tokens a
  second for Qwen3.8-27B on an RTX 5080, against 57 measured), instead of being dropped when they looked impossible.
- **On macOS and Linux a key you add in LLMDyno's own dashboard stays with LLMDyno**, which keeps it in the Keychain or
  the Secret Service now, instead of being moved into the Studio's vault. Keys added in the Studio are kept in the
  vault as before and handed to LLMDyno in memory.

### Fixed
- **A refused conversation with Claude is repaired before it reaches you**: when a history with signed thinking is
  refused (after the instructions changed), LLMDyno's proxy removes those blocks and sends the request again.


## 0.6.3 — 2026-12-07

The first published release with everything in 0.6.2 below: the website, and the package pages on npm and PyPI.
0.6.2 was tagged but never published, because a check of the release failed. The program itself is the same as
0.6.1.

### Fixed
- **The website's tests skip themselves beside an installed package**, where the website's sources are not; they
  run in a checkout of the repository, as before.

## 0.6.2 — 2026-12-07 (tagged, not published)

Documentation and packaging; the program itself is the same as 0.6.1.

### New
- **A website: <https://speak2jerome.github.io/tharavu-labs/>.** What Tharavu Labs is, questions and answers, and
  every document (user guide, models, security, platforms, API, plugins, changelog) as a web page. For AI
  assistants there is `llms.txt`, `llms-full.txt` and each page as Markdown.

### Changed
- **The package pages on npm and PyPI.** The npm page now introduces Tharavu Labs (what it is, what it needs, how
  to start it, the client), with badges and a picture. On PyPI the documents link to their pages on the website.
  The README mentions `npx tharavu-labs` and the npm client again, and links to the website.

### Fixed
- **The CI badge no longer shows "failing" for a run that was only cancelled** by a newer push.

## 0.6.1 — 2026-12-06

The first published release with everything in 0.6.0 below: onboarding, a harness per chat, folders as workspaces,
Ollama, keeping things from the chat, the knowledge base's drop-in, and the new look. 0.6.0 was tagged but never
published, because its checks failed on macOS.

### Fixed
- **macOS: a folder in your temporary folder can be a workspace.** macOS keeps it under `/private/var/folders`,
  inside the system folder `/var`, and it was refused as a system folder. The rest of `/var` still is.
- **A benchmark restarts the model runtime before it reports that it is done**, so a "done" never comes before the
  runtime is coming back.

## 0.6.0 — 2026-12-06 (tagged, not published)

### New
- **The Studio on your home network.** `tharavu lan on` (or **Settings → From your phone or another computer → On
  this computer's network**) lets devices on the same Wi-Fi or LAN open the Studio at this computer's address,
  `http://<this PC>:8790`, with no login. It is off by default and meant for a network you trust: anyone on it can
  use the Studio, your data sources included. Requests that name another site are still refused, so a web page
  elsewhere cannot use your browser to reach it, and the agent's own API stays on this computer.
  `tharavu lan` lists the addresses; allow port 8790 for private networks in the firewall.
- **Onboarding.** The first time the Studio opens it asks your name, checks this computer (Docker, LLMDyno, the
  graphics card, disk space, the sandbox, Ollama), runs a quick fit from the model files' headers and recommends a
  model and a harness. You can pick another, choose a default folder, drop in documents for the knowledge base, and
  start a full benchmark now or later. Every step can be skipped and changed later.
- **A harness per chat.** Each conversation can run on Pi, OpenCode or Qwen Code, chosen when it starts; a chat that
  changes harness hands over what was done so far.
- **Folders as workspaces.** Any folder on the computer can be a workspace, as in a code editor: its files are the
  data, read-only if you like, and what the analyst makes goes into its own subfolder. A default folder is set in
  onboarding; the workspaces you had keep working as they were.
- **Ollama.** Search Ollama's library and Hugging Face from **Models**, pull a model with progress, see whether it
  fits this computer before downloading, and chat with it; the graphics card is handed between Ollama and the
  local runtime. Models can be benchmarked from the same place, and removed with their files.
- **Keep things from the chat.** Ask the analyst to remember or forget something, add a note or a document to the
  knowledge base, or retire a definition: each change is shown to you for approval first.
- **The knowledge base takes dropped files**, with a choice of how they are cut (automatic, fixed size, paragraphs,
  headings, pages, sentences) and searched (by meaning, by words, or both; how many passages, their neighbours, a
  minimum similarity), per collection or per document, with a preview.

### Changed
- **A new look.** Glass panels, rounder corners and quieter motion; contrast checked to WCAG AA; **Simple** and
  **Advanced** modes, so the everyday screens stay short and every setting is still there; text size, reduced motion
  and reduced transparency in **Settings → Interface**; Ctrl+K finds any screen, setting or action.
- **The quick fit drops speed projections a graphics card cannot reach** and says that the benchmark measures them.

## 0.5.0 — 2026-12-02

The same on every system: no internal name from before the platform had its own, commands that read the same on
Windows, macOS and Linux, and a real model and a Mac in the tests.

### New
- **`tharavu vision`** downloads the selected local model's vision part (and `--check` says whether it is there),
  so an installed copy can read images on any system. Before, only a checkout had a way to get it.
- **A real model in CI.** Every push to `main` runs a small model on the CPU of a Linux machine through the whole
  chain (LLMDyno, llama.cpp, the runtime, the harness in the sandbox on Docker Engine) and checks its answer to a
  question about a file against figures that are known. `python scripts/real_model_check.py` does the same on any
  computer.
- **The sandbox on a Mac in CI**: the whole suite, with a real harness in the real sandbox, on an Intel Mac with
  Colima as its Docker.

### Changed
- **A short README**: what Tharavu Labs is for (sensitive data, analysed locally), the three ideas it is built on
  (local first, secure by design, your own definitions), how LLMDyno sizes a local model to the computer, and how
  it compares with other ways of putting AI on data. The details moved to `docs/`: a user guide, models,
  platforms, troubleshooting, development and the known gaps.
- **npm is left out of this release.** The release workflow publishes to npm only once the package is set up there
  (the repository variable `NPM_PUBLISH`), so a release no longer waits for it; `pip` and `uv` are the way to
  install.
- **Internal names are Tharavu's.** Environment variables are `THARAVU_*` (`THARAVU_STATE`, `THARAVU_UI_PORT`, …),
  containers, network and image `tharavu-…`, and databases see the connection as "Tharavu Labs". An older
  installation keeps working: `LOCALDA_*` variables are still read when the new one is not set, the old
  `localda-…` containers and network are removed when the runtime starts, the old sandbox image is re-tagged
  instead of rebuilt, and the Studio moves what it remembered in the browser (theme, panel widths, the open chat).
- **The documented commands work on every system**: paths with `/`, `python scripts/…` in an activated
  environment, and one page on working from a checkout. `tharavu autostart status` and `tharavu status` replace the
  Windows-only advice in the troubleshooting table.
- Messages that pointed at scripts of a checkout name the `tharavu` command instead ("choose one under Models, or
  `tharavu use`"; "start Docker", not only "start Docker Desktop").

### Fixed
- **On Linux the local model server was ended seconds after it had loaded.** It was tied to the Studio in a way
  Linux attaches to the thread that started it, and that thread ends once the runtime is up. Each turn started it
  again (and loaded the model again), and a turn that began in the wrong second got no answer at all. It now lives
  as long as the Studio, and still ends with it.
- **A turn whose model never answered showed as done, with an empty answer.** It is now an error that says so,
  and says when the model server is not running.
- **On a computer without a GPU a turn could be stopped as "nothing happened for 300 seconds"** while the model
  was still reading the turn's first request (over five minutes on four CPU cores). The runtime now asks the local
  model server whether it is working, and a model that is working is not a stall.
- `da find` missed the files in `data/` when a database had been looked at first in the same workspace.
- `tharavu stop` could say "not running" about a Studio it had just stopped.

## 0.4.0 — 2026-12-01

The first version meant to be installed rather than checked out.

### New
- **Semantic layer.** Metrics, dimensions, datasets, calculations and rules that the analyst calls instead of
  working a number out again (`da sem query`). Two spaces, yours and the analyst's; every change a version with a
  way back; a metric can be tried in the Studio with the SQL it compiles to. Power BI models can be imported:
  simple DAX becomes SQL, the rest is kept as DAX and never guessed at.
- **Knowledge base.** Collections of documents, indexed on your computer (Chroma and a small local embedding
  model), searched by meaning and by exact words, chosen per conversation.
- **Attachments.** A paper-clip in the message box. A table becomes a table, a short text is read in full, a
  long document is made searchable instead of filling the model's context.
- **Workspaces.** Several folders to work in; a conversation belongs to one and sees only that one. Starting a
  conversation asks what it carries over: workspace, memory, knowledge base, semantic layer, model.
- **Cloud models.** Anthropic, OpenAI, Google Gemini, DeepSeek, Moonshot (Kimi), Z.ai, Qwen, MiniMax, xAI, Mistral,
  OpenRouter, Groq and others; Amazon Bedrock, Microsoft Foundry and Google Vertex AI through their
  OpenAI-compatible endpoints; any compatible endpoint. Context window, longest answer, reasoning effort and prices
  per model; limits on spend per provider, per day and per request. A provider's key never reaches the analyst.
- **Local models from the Studio.** Search Hugging Face, see whether a file fits before downloading, download,
  and set how it runs. A conversation can run on a model of its own.
- **Long documents.** Written a section at a time, assembled into Word, PDF and HTML with contents, numbering,
  figures, tables and cross-references.
- **Excel workbooks** with live formulas, tables, named cells and charts, calculated and checked for errors.
- **Decks that do not all look alike.** Thirteen themes and custom palettes, layouts per slide type, eight more
  slide types, free-form slides.
- **Plugins and a connector SDK** (`tharavu_labs.sdk`): source types, commands, sandbox recipes, guides, deck
  themes. Nothing runs until you switch it on. Guide: [docs/plugins.md](docs/plugins.md).
- **macOS and Linux.** The vault's key in the Keychain or the keyring; start at sign-in through launchd or
  systemd; Power BI reports read from their files where there is no Power BI Desktop; LibreOffice where there is
  no Microsoft Office.
- **The `tharavu` command**: `start`, `serve`, `stop`, `status`, `doctor`, `use`, `autostart`, `plugins`, `where`,
  and `provider` / `model` to set up cloud models from a terminal with the key taken from a file or an environment
  variable (never typed, never printed).
- **Clients**: `tharavu_labs.client.Studio` (Python) and the npm package `tharavu-labs` (a typed client, and
  `npx tharavu-labs` to start it).
- **A provider can be sent headers that are not keys** (Anthropic's workspace id for a key that works across
  workspaces, an API version): the provider's form, `tharavu provider header`.
- **A logo**, in the Studio's own colours, in the Studio, the package pages and a social card
  ([docs/brand](docs/brand/README.md)).
- **Versions and releases by one script** (`scripts/release.py`), a CI that tests on Linux, Windows and macOS and
  in the real sandbox on Docker Engine, and a release workflow that publishes only what was installed and tested
  on all three ([docs/releasing.md](docs/releasing.md)).

### Changed
- The Studio's pages are built into the Python package (`da_server/_assets/studio`).
- The sandbox image is built from a context that holds only the `da` client; its clock follows your time zone.
- SQL Server and Cassandra drivers are optional extras (`[mssql]`, `[cassandra]`).
- Settings: `turn_max_cost_usd`, `daily_max_cost_usd`, `turn_max_tokens`, `embedding`, `vector_store`,
  `kb_results`, `attach_inline_chars`, `attach_max_mb`, `office`, `powerbi`.
- A path with a drive letter is refused as a workspace path on every system.
- **A column is called a key only if it is still unique once cleaned**, and the data map warns when the same key
  is on more than one row ("keep one row per key before anything joins to it"). Before, a branch master that
  listed nine branches twice under different spellings was "unique", and a join to it doubled their figures.
  Stored profiles are made again by themselves.
- **A failed check now shows what is wrong.** `da document check` (and a deck's or workbook's problems) said
  "2 things to fix" and the sandbox printed only that line.
- Removing a provider removes its models with it, and their conversations return to the default model.
- **Claude's current models work.** They refuse the old way of asking for reasoning (a token budget): they are now
  left to think adaptively. They also refuse a conversation whose instructions changed after they reasoned about it:
  a conversation on such a model keeps the instructions it began with and is told what changed with the next
  message, and if a history is refused all the same the Studio recovers by itself.
- **A turn the provider refuses ends as an error in the provider's words**, not as an empty answer.
- **A new installation starts.** With no model chosen yet the server crashed three seconds after starting (a quote
  in the wrong place in the line it prints).
- **"Check" beside a model file on Hugging Face no longer blanks the Studio**, and a part of the page that fails
  to draw now says so and offers to try again, with everything else still there.
- Setting up a model file right after downloading it works (it said "which model?").
- `tharavu start` starts this installation directly when the system's start-at-sign-in entry belongs to another one.
- The demo databases (`docker/testdbs`) start again with Docker after the computer restarts.
- Amounts under ten cents are shown with the places they need ($0.002, not $0.00).
- **On macOS and Linux a model provider's key is kept in the vault.** LLMDyno, which keeps it on Windows (encrypted
  with DPAPI), writes it to a file as it is on the other systems. A key it already holds is moved over by itself.
- **The sandbox works with Docker Engine on Linux.** There the analyst's processes run as your own user: as the
  container's root with every capability dropped they could not write to the workspace at all, and with them they
  would have left files you could not change.
- **The Studio no longer waits for a Docker that is not installed** (two and a half minutes at every start on a
  computer without Docker).
- The npm package's only command is `tharavu-labs`. It also installed a `tharavu`, which is the Python program's
  name: installed globally, the launcher found itself under that name and started itself without end.
- **Why a turn was told to stop is always shown.** When a limit was reached and the analyst wrapped up within a
  second, the turn ended without the notice that says which limit.
- **Reading a document by name no longer returns another one.** About one time in sixteen, `da kb read b.md` gave
  a different document (the name was compared with the end of the file name the library stores it under).
- A Power BI capture says in its last line, too, whether the layout check was clean.

### Not yet
- No turn with a real model has run on a Mac or on Linux, and the sandbox has not run on a Mac: both systems are
  tested by GitHub's machines (the tests, the installed package, and on Linux the sandbox on Docker Engine with a
  stand-in model), which have no GPU and, on the Mac, no Docker.
- Two cloud providers were tested with real accounts (OpenAI: GPT-6 Luna; Anthropic: Claude Haiku 5.5, Sonnet 5.5
  and Opus 5.5); the others against a stand-in.
- The effort setting is not sent to Claude's adaptive-thinking models (the harness cannot write it yet).

## 0.3.0 and earlier

Built and used on one Windows machine: the sandboxed agent, the encrypted vault, the engine across SQL and NoSQL
sources, Power BI, decks, memory, schedules, web lookups, image reading, decision models, remote use over
Tailscale, and the keeper. See [ledger/CHANGELOG.md](ledger/CHANGELOG.md).
