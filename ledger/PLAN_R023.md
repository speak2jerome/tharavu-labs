# Plan R-023 — onboarding, a new look, Ollama, folders as workspaces, chat-managed knowledge, a better knowledge base, models in and out

Status: ☐ not started · ◐ in progress · ☑ done · ✗ dropped. Updated as work moves.
Asked 2026-12-06, verbatim in [REQUESTS.md](REQUESTS.md) R-023. Started after R-022 (a harness per chat).

The request has seven items (two are numbered 4). This plan takes them in the order that lets each build on the
last: the foundations first (folders, models, the knowledge base), then the new look, and the onboarding last,
because it uses all of them. Every phase ends with tests, and the whole ends with the use cases on the real model.

## What exists today (surveyed 2026-12-06)

| Area | Today | Where |
|---|---|---|
| First run | No onboarding. An empty chat shows a welcome with starter prompts; the model is chosen under Models or `tharavu use`. | `ui/src/App.tsx` `Welcome` |
| Workspaces | A registry of Tharavu-made folders: `main` (`<home>/workspace`) and others under `<home>/workspaces/<id>`, each with seven standard subfolders. A chat belongs to one. The sandbox mounts the chat's folder at `/workspace`. | `da_server/workspaces.py`, `config.py` |
| Models | LLMDyno profiles (local GGUF + llama.cpp, cloud providers, "a server already running here" incl. Ollama as an OpenAI-compatible endpoint). Hugging Face search, recommended list, fit check, download, delete file, remove profile. | `da_server/models.py`, `ui/src/components/ModelsPanel.tsx` |
| Ollama | Only as an endpoint someone else runs: no pulling, no search, no context-size handling, no GPU hand-over with llama-server. LLMDyno has `ollama-model` and `local-servers`. | `models.py` presets |
| Knowledge base | Collections of documents; read (`ingest.py`), cut into ~900-character parts with 140 overlap, embedded (MiniLM / hashing / endpoint, `vectors.py`), searched hybrid (FTS5 + vectors, RRF). Upload by picking files; no drag and drop into the panel; one fixed way of cutting. | `library.py`, `ingest.py`, `vectors.py`, `LibraryPanel.tsx` |
| Through chat | Memory: `da remember`, `da recall`. Definitions: `da sem define/suggest/revert` (the analyst's own space). Knowledge base: read-only (`da kb list/search/read`). Forgetting: not from chat. | `memory.py`, `semantic.py`, `library.py` |
| Look | Warm flat theme (cream / charcoal, orange accent), square-ish 6–8 px corners, dense 11–13 px text, a ten-icon rail on the right, panels that expose every setting at once. | `ui/src/index.css`, `ui.tsx` |

## Phase A — Folders as workspaces (item 4) ☑

Like Claude Code: a workspace is a folder on the computer, any folder, picked by the user. Tharavu remembers the
folders used (recent, pinned) and one default, asked for during onboarding.

**Design**
- A workspace is a path. Its id is a short stable hash of the resolved path (so chats keep pointing at it);
  its name is the folder's name, which the user may override. Registry `state/workspaces.json` v2:
  `{default, folders: [{id, path, name, pinned, last_used, created_by_tharavu}]}`.
- **Migration, nothing moves:** `main` becomes a folder entry for `<home>/workspace` (kept as id `main` so old
  chats and schedules resolve), each `workspaces/<id>` becomes a folder entry at its current path. A test proves
  every existing chat still opens its files.
- **The user's folder stays theirs.** Tharavu's own working files go in a hidden `.tharavu/` inside the folder
  (`cache/` pulled data and the DuckDB file, `uploads/`, `notes/`); deliverables go in `outputs/`, made when first
  needed. The user's files are the data: no `data/` folder is forced on them. A folder Tharavu creates for the user
  (the default) still gets the friendly layout (`data/`, `outputs/`, …).
- **The analyst's instructions leave the folder alone.** Today `AGENTS.md` is written into the workspace root;
  in a user's folder that would overwrite their own `AGENTS.md` (a code repository has one). It moves to the
  harness's home in the chat's `/sessions/<sid>` (Pi `~/.pi/agent/AGENTS.md`, OpenCode `~/.config/opencode/AGENTS.md`,
  Qwen Code `~/.qwen/QWEN.md`): verified per harness before the switch.
- **Choosing a folder** from a browser needs the server to list folders: `GET /api/fs/dirs?path=` lists
  directories only (names, no file contents), drives on Windows, with "recent" and "default" shortcuts; plus "type a
  path" for advanced users. A folder that is a drive root, the Windows or Program Files folder, or Tharavu's own
  state is refused.
- **Safety:** the analyst can write anywhere in the folder, as Claude Code can. A per-folder switch "the analyst
  may only add files (in outputs/)" mounts the folder read-only with `outputs/` and `.tharavu/` writable.
- Everything that asked `workspaces.path(id)` keeps working (engine, uploads, files panel, Power BI projects,
  schedules); `copy_data_from` becomes "copy files from another folder".

**Tests:** unit (registry, migration of a copy of the real `state/workspaces.json`, refusal list, path ids),
sandbox (a turn in a folder outside `<home>`, on another drive; AGENTS.md of the user untouched; read-only mode),
API, UI (folder picker in the browser pane).

## Phase B — Ollama: pull, search, use, benchmark (item 3) ☑

- **Detect** Ollama (`/api/version` on 11434); if missing, say how to install it (a link; nothing installed
  without the user's go-ahead).
- **Search** in one box across Hugging Face (LLMDyno `search-models`, GGUF repos) and the Ollama library
  (ollama.com search and a model's tags page, parsed, cached for a day; no API key). Each result shows size,
  quantisation, context, and the fit for this machine (LLMDyno `estimate` for GGUF; for Ollama, from the tag's size
  and the KV cache at the chosen context).
- **Pull** with progress (`POST /api/pull`, streamed; cancel; resume is Ollama's own).
- **Use:** a chat or the default can run on an Ollama model. Two things make that work for an agent:
  - Context: Ollama serves 4k by default, too small for an analyst. On adding, a variant with `num_ctx` set
    (64k by default, or what fits) is created through `/api/create`, and that is what the profile points at.
  - GPU: llama-server and Ollama must not both hold a model on a 16 GB card. Switching a chat to an Ollama model
    unloads llama-server first; switching back asks Ollama to unload (`keep_alive: 0`). The runtime treats Ollama
    as "local" for this, not as a cloud provider.
- **Benchmark:** the same quick check and full benchmark as GGUF models (LLMDyno `ollama-model` profile ×
  harness × `da_branch_analytics`, `t4_data_ml`), from the model's row.
- **Remove:** `ollama rm` through the API, with the size freed shown first.

**Tests:** unit (search parsing on saved pages, context variant, GPU hand-over logic with fakes), live with the
user's Ollama: **pulling needs a download; I will ask before pulling anything** (a small model, ~0.5–2 GB), then a
real turn on it and a quick benchmark.

## Phase C — Models in and out (item 6) ☑

One "Add a model" flow with three doors, and one "Remove" that says what it removes:
- **On this computer (Hugging Face GGUF)**: search, pick a quantisation with its fit, download, profile made with
  tuned settings.
- **Through Ollama**: Phase B.
- **A cloud provider**: as today (provider, key from a file or typed into the vault, model, prices, budget).
- **Remove**: the profile only, or the profile and its file / Ollama model (size shown); refused while a chat is
  running on it; chats on it go back to the default (as today).
- The model list shows per model: where it runs, size, context, measured speed and the last benchmark score.

**Tests:** API and UI for each door and for removal; the existing model tests stay green.

## Phase D — The knowledge base: drag and drop, chunking and retrieval you can choose (item 5) ☑

- **Drag and drop** files (and folders) onto the Knowledge panel or onto a collection; a drop anywhere on the
  window while Knowledge is open targets the open collection. Progress per file; failures say why.
- **Chunking**, per collection, overridable per document:
  - *Optimal (default):* chosen by the document's kind — headings and sections for Word, Markdown and HTML;
    pages, then paragraphs, for PDFs; slides for decks; rows grouped with their header for tables — with part sizes
    fitted to the embedder (MiniLM reads ~256 tokens; an endpoint model may take more).
  - *Manual:* strategy (fixed size, paragraphs, headings, pages, sentences), size, overlap.
  - **Preview** the parts of a document before keeping the setting; **re-cut** a collection after a change.
- **Retrieval**, per collection: hybrid (today's keyword + meaning, RRF), meaning only, keywords only; how many
  parts; neighbours (the parts around a hit, for context); a minimum score. A "try a question" box shows what
  would be found and why (scores).
- Stored with the collection; `da kb search` follows it.

**Tests:** unit for each strategy on the real test documents (`testdata`), a retrieval comparison on the UC-19
questions (hit rate per strategy, recorded), UI drag and drop in the browser pane.

## Phase E — Updating the semantic layer, knowledge base and memory through chat (item "4", second) ☑

What the user can say, and what the analyst then does:

| The user says | The analyst | Lands in |
|---|---|---|
| "Remember that fiscal years start in April" | `da remember` (exists) | memory |
| "Forget what you saved about X" | `da forget "<words>"` (new): finds, shows, removes | memory |
| "Fee income means posted fees only, from now on" | `da sem define … --for-user` (new flag): asks the user to approve, then it is *their* definition, not the analyst's proposal | semantic layer (user space) |
| "Change / drop that definition" | `da sem define` / `da sem retire` (new), with approval | semantic layer |
| "Add this file / these notes to the knowledge base" | `da kb add <path> [--collection]`, `da kb note "<title>" "<text>"` (new) | knowledge base |
| "Take X out of the knowledge base" | `da kb remove` (new), with approval | knowledge base |

- Changes the user owns (their definitions, the knowledge base, removals) go through the existing approval
  card, so nothing of theirs changes on the analyst's own initiative.
- The standing instructions (`guides.py`) gain a short section saying how to do each, and a reply that confirms
  what changed and where to see it (the panel name).

**Tests:** unit per command, sandbox turns with the scripted model, and a new use case (UC-29) on the real model
covering all six rows.

## Phase F — The new look (item 2) ☑

Principles: calm glass, not decoration. Readable first.

- **Design system** in `index.css` and `ui.tsx`, used by every component:
  - Glass surfaces: translucent panels (`backdrop-filter: blur`) over a soft, slow gradient backdrop; a solid
    fallback where blur is not supported or "reduce transparency" is on.
  - Rounded corners (12–20 px for panels and cards, full for chips and toggles), gentle shadows, more space.
  - Type: 14–15 px body, clear hierarchy; numbers tabular.
  - Motion: 120–240 ms fades and slides for panels, menus and dialogs, nothing that loops while idle;
    `prefers-reduced-motion` turns it all off.
  - Both themes reworked; contrast at least WCAG AA (4.5:1 for text), checked by a script over the tokens.
- **Simple by default, every knob for those who want it:**
  - The first screen is the chat, the folder, and the model. The ten-icon rail becomes a grouped sidebar:
    *Work* (Files, Knowledge), *Data* (Sources, Data, Metrics), *Assistant* (Memory, Schedules), *Setup* (Models,
    Settings, System).
  - Settings get "Basic" and "Advanced" sections; nothing is removed, the advanced ones are folded, and a
    search box finds any setting.
  - A command palette (Ctrl+K) to reach anything by typing.
- **Accessibility:** every control reachable by keyboard with a visible focus, ARIA names on icon buttons,
  dialogs that trap and return focus, live regions for streaming status, hit targets ≥ 32 px (44 on touch), a
  text-size setting, colour never the only signal.
- **Phones** keep the one-column layout, restyled.

**Tests:** the UI unit tests, a contrast check script, keyboard walk-throughs in the browser pane, screenshots of
every panel in light and dark and on a phone width, before and after.

## Phase G — Onboarding (item 1) ☑

Shown the first time the Studio opens (and from Settings, "Run setup again"). One step per screen, each
skippable, with Back; nothing irreversible without saying so. An installation that is already set up (this PC)
starts it with everything filled in.

1. **Welcome — your name.** Used to greet, and given to the analyst ("The user's name is …").
2. **This computer.** Detected: CPU, RAM, GPU and VRAM, free disk, Docker, LLMDyno, Ollama (LLMDyno `specs`,
   `doctor`). Quick checks run here: Docker answers, the sandbox image is there, the GPU is visible, disk space.
   Problems come with the one-click fix where there is one (start Docker, build the image).
3. **Quick fit (no full tests).** For a shortlist (LLMDyno `recommended-models` plus what is already on disk and
   in Ollama), the fit at 64k context and the projected speed (`estimate`), plus a 20-second speed probe of a
   model already on disk when there is one. A recommendation: model and quantisation, and harness (Pi by default;
   the reasons in a sentence), from the rules in MODEL_SELECTION and what fits.
4. **Choose.** The recommendation preselected; any other model (Hugging Face, Ollama, cloud) and harness can be
   picked instead. A download starts here and continues in the background.
5. **Your default folder.** Suggested `Documents\Tharavu`; any folder may be chosen (Phase A picker).
6. **Knowledge (optional).** Drop files to start a knowledge base (Phase D), or skip.
7. **Full benchmark (optional).** "Run a full fit test now?" — what it runs (models × harnesses × the two data
   benchmarks), how long (estimated from the quick fit), and that the GPU is busy meanwhile; runs in the
   background, results under Models.
8. **Off to chat.** A first chat in the default folder on the chosen model and harness, with starter prompts.

Stored in `settings.onboarding` (`done_at`, the steps' answers); `user_name` in settings.

**Tests:** API for each step; the whole flow in the browser pane on a fresh test home (`THARAVU_HOME` in a temp
folder) with screenshots; on this PC, prefilled; skipping every step leaves a working Studio.

## Phase H — Everything together ☑

- Full unit and UI suites, the sandbox suites, and the use cases on the real model: the earlier set on the
  27B + Pi (UC-1 … UC-23, no Power BI cases unless the user is away from the screen), UC-28, UC-29, and a run in
  a user-picked folder.
- Docs: README, `docs/api.md`, ARCHITECTURE; the ledgers (REQUESTS, DECISIONS, TESTS, CHANGELOG, this plan).
- Version 0.7.0 on `main`; released only on the user's go-ahead.

## Things that need the user

- Restarting the Studio between phases (it is in use): asked each time, or done when it is idle.
- Pulling an Ollama model and running the full benchmark: downloads and hours of GPU time, asked first.
- The look: screenshots of the new design after Phase F's design system, before every panel is converted.

## Risks

- Folder workspaces and the sandbox: paths with spaces, other drives, OneDrive folders, and very large folders
  (the files panel and "what changed" must not walk 100,000 files). Limits and ignores (`.git`, `node_modules`)
  are part of Phase A.
- Ollama's library has no public search API; the parser may break when the page changes. It is isolated, cached,
  and fails to "search Hugging Face only" with a message.
- Glass effects cost GPU in the browser; the blur is limited to a few large surfaces and off with reduced
  transparency.
