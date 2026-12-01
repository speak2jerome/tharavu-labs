# Changelog

What changed for someone who uses Tharavu Labs, newest first. The project's full record (every change, including
those made to the machine it was built on, with the reasons and the tests) is in [ledger/](ledger/).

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
