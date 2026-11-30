# Changelog

What changed for someone who uses Tharavu Labs, newest first. The project's full record (every change, including
those made to the machine it was built on, with the reasons and the tests) is in [ledger/](ledger/).

## 0.4.0 — unreleased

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
- **The `tharavu` command**: `start`, `serve`, `stop`, `status`, `doctor`, `use`, `autostart`, `plugins`, `where`.
- **Clients**: `tharavu_labs.client.Studio` (Python) and the npm package `tharavu-labs` (a typed client, and
  `npx tharavu-labs` to start it).

### Changed
- The Studio's pages are built into the Python package (`da_server/_assets/studio`).
- The sandbox image is built from a context that holds only the `da` client; its clock follows your time zone.
- SQL Server and Cassandra drivers are optional extras (`[mssql]`, `[cassandra]`).
- Settings: `turn_max_cost_usd`, `daily_max_cost_usd`, `turn_max_tokens`, `embedding`, `vector_store`,
  `kb_results`, `attach_inline_chars`, `attach_max_mb`, `office`, `powerbi`.
- A path with a drive letter is refused as a workspace path on every system.

### Not yet
- Nothing has been run on a Mac, and the sandbox has not been run on Docker Engine for Linux.
- Cloud providers were tested against a stand-in, not with real accounts.

## 0.3.0 and earlier

Built and used on one Windows machine: the sandboxed agent, the encrypted vault, the engine across SQL and NoSQL
sources, Power BI, decks, memory, schedules, web lookups, image reading, decision models, remote use over
Tailscale, and the keeper. See [ledger/CHANGELOG.md](ledger/CHANGELOG.md).
