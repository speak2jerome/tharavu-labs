# Changelog

Newest first. Covers files in the project and changes made to the machine.

## 2026-12-13 — R-038: release 0.7.1

### Project
- Version 0.7.1 (`release.py bump patch`). `llmdyno_bridge.slow_reason`: `tharavu doctor` and the first-run checks
  name an LLMDyno before 0.9 (API 1.2) as slower, with the update command; a test.
- README, CHANGELOG, `docs/guide.md`, `docs/troubleshooting.md`, `js/README.md`, `site/home.html`,
  `scripts/build_site.py` (a question on local speed): LLMDyno 0.9 and the speeds measured.
- Released: commit `0798435`, tag `v0.7.1`; PyPI, npm (provenance) and the GitHub release (T-081).

## 2026-12-13 — R-036, R-037: a slow chat traced to LLMDyno; LLMDyno 0.9.0

### Project
- `docs/models.md`, `docs/troubleshooting.md`: LLMDyno 0.9 or later for the fast layout (0.8 could reload a running
  model with a slow one, U-19), and the price of the expert cache: long prompts read at about 600 tokens a second.
- No code changed.

### Machine
- The selected model: Qwen4-35B-A3B IQ4_XS (Pi harness by default). LLMDyno 0.8.0 → 0.9.0.
- The Studio started, stopped (asked for), and started again; left running on the fast layout for the user.
- llama-server started and stopped once on 18180 by the U-19 check; a test chat run and deleted.

## 2026-12-13 — R-035: llama.cpp b13171

### Project
- `docs/evidence/model_selection/2026-12-13_local_speed.md`: the three profiles on b13171 (Qwen 4 IQ3 156 / 160,
  IQ4_XS 153 / 149, 27B unchanged at 136 / 116). `docs/models.md`: the figures.

### Machine
- llama.cpp b13019 → b13171 (`llmdyno update-llama-cpp`; b13019 kept by LLMDyno to go back to).
- llama-server started and stopped 3 times on port 18299; nothing left running.

## 2026-12-13 — R-034: LLMDyno 0.8.0 checked

### Project
- `docs/evidence/model_selection/2026-12-13_local_speed.md`: the speed under LLMDyno 0.8.0 with the Studio's own
  arguments (27B 136 / 117, Qwen 4 IQ3 141 / 133, IQ4_XS 125 / 124). `docs/models.md`: LLMDyno picks the fast way
  to run a model. `docs/troubleshooting.md`: a pinned LLMDyno install, and a slow local model. No code changed.

### Machine
- LLMDyno 0.7.1 → 0.8.0 (`uv tool install llmdyno@latest`; the old install was pinned). llama.cpp left at b13019.
- llama-server started and stopped 3 times on port 18299; nothing left running.

## 2026-12-13 — R-033: why the local model was slow

### Project
- `docs/evidence/model_selection/2026-12-13_local_speed.md`: 18 configurations measured; no code changed (the causes are
  in LLMDyno's launch arguments: OPEN_QUESTIONS U-14 … U-18).

### Machine
- llama-server started and stopped 18 times on port 18299 (scratchpad `speedbench.py`); nothing left running.

## 2026-12-07 — R-032: 0.7.0 published

### Published
- **PyPI** and **npm** (from the release workflow, with provenance): `tharavu-labs` 0.7.0. **GitHub:** the release
  *Tharavu Labs 0.7.0* with the wheel, the source archive and the npm tarball. Commit `4f44737`, tag `v0.7.0`.

## 2026-12-07 — R-031: built on LLMDyno 0.7's public API

### Project
- `da_server/llmdyno_helper.py` rewritten on LLMDyno's public API (API 1.x required); `models.py` (keys by provider
  id, no moving of LLMDyno's keys), `runtime.py` and `sandbox.py` (the proxy started with LLMDyno's settings),
  `onboarding.py` (a too-old LLMDyno; models llama.cpp cannot load are not recommended), `tharavu_labs/cli.py`
  (doctor: API version, llama.cpp behind). The Studio: "llama.cpp too old" in the list of models that fit; mock data
  from the live 0.7 quick fit.
- Tests: `tests/test_llmdyno_helper.py` (new, 16); `test_models.py`, `test_models_runtime.py`, `test_onboarding.py`
  brought to 0.7; the speed-cap test removed.
- CI and `real.yml`: `uv tool install "llmdyno>=0.7"`.
- Documents: README, docs/guide, models, platforms, troubleshooting, limitations, api, SECURITY, js/README, the
  website's FAQ and home page; CHANGELOG 0.7.0 (version bumped); ledgers.

### Machine
- LLMDyno 0.6.3 → 0.7.0 → 0.7.1 (`uv tool install`); its data folder `C:\LocalDA\llmdyno` migrated by LLMDyno
  (database schema 2). Backup of the 0.6.3 database and settings in the session's scratchpad
  (`llmdyno-backup-0.6.3`). The Studio and LLMDyno's dashboard were stopped for the upgrade and started again.

## 2026-12-07 — R-030: the badges; documents before every push

### Project
- `README.md`, `js/README.md`: CI, release, PyPI, npm, docs, licence, Python, platform, arch.
- `scripts/release.py`: the release, PyPI and npm badges in both READMEs are written at `tag` and checked at
  `check --tag`; `tests/test_release.py`.
- `docs/releasing.md`: the badges, CI and a rehearsal before every tag (0.6.0 and 0.6.2), npm from the workflow,
  how CI runs on `main`.

### Machine
- Claude's memory: `update-docs-before-pushing`.

## 2026-12-07 — R-029: the npm placeholder deprecated; Dependabot's pull request rebased

### Published
- npm: `tharavu-labs@0.0.0-stage` deprecated ("A placeholder npm made while the first version was reviewed; install
  tharavu-labs@latest.").
- GitHub: a comment on pull request #1 asking Dependabot to rebase; it did, and its checks pass.

## 2026-12-07 — R-027: the README on GitHub, PyPI and npm; 0.6.3; R-028

### Project
- `js/README.md` rewritten for npm; `js/package.json` keywords. `README.md`: `npx` and the client, the website,
  links named in words. `pyproject.toml`: PyPI links the documents to the website and folders as folders.
- `.github/workflows/ci.yml`: no cancelling on `main`; `ci.yml`, `real.yml`: no run for `ledger/**` alone.
- `tests/test_site.py` skips beside an installed package.
- Versions 0.6.2 (`ab3f662`, tag `v0.6.2`, not published) and 0.6.3 (`1e656a9`, `a3489cc`, tag `v0.6.3`).

### Published
- **PyPI** 0.6.3; **npm** 0.6.3 from the release workflow with provenance (the first from CI); **GitHub** release
  *Tharavu Labs 0.6.3*.
- npmjs.com: the trusted publisher for `release.yml` (environment `npm`, publish only). GitHub: the repository
  variable `NPM_PUBLISH` = `true`.

### Machine
- None beyond the scratchpad (a local wheel, rendered README pages).

## 2026-12-07 — R-026: the website in Google Search Console and Bing Webmaster Tools

### Project
- `site/google45c223acb433ee4b.html`: Search Console's ownership file. `scripts/build_site.py`: copies such files to
  the site's root and leaves them out of the page checks; Bing's `msvalidate.01` tag on the home page. Commits
  `d5e2223`, `047f192`.

### Published
- Google Search Console: the property `https://speak2jerome.github.io/tharavu-labs/`, verified; the sitemap
  submitted; indexing of the home page requested. Bing Webmaster Tools: the site added and verified; the sitemap
  submitted. Both in the user's accounts.

## 2026-12-07 — R-025: npm 0.6.1; the website

### Project
- `site/home.html`, `site/style.css`: the website's home page and style (the Studio's colours, light and dark).
- `scripts/build_site.py`: builds and checks the site; `tests/test_site.py`; `.github/workflows/pages.yml`.
- `README.md`: links to the website and an npm badge. `pyproject.toml`: Homepage and Documentation point at the
  website; `markdown` in the `test` extra. `js/package.json`: homepage. `.gitignore`: `_site/`. Commit `af6a8bd`.

### Published
- **npm:** `tharavu-labs` 0.6.1 (the release's tarball), 2026-12-07.
- **GitHub Pages:** https://speak2jerome.github.io/tharavu-labs/ (Pages enabled, built by the workflow).
- **GitHub repository:** homepage set to the website; topics added (ai-data-analyst, text-to-sql, llm, ollama,
  local-ai, data-analyst, offline-ai, gguf).

### Machine
- `markdown` installed into the user's Python 3.12 (a test dependency now). npm signed in on this PC.
- `.claude/launch.json`: `site-preview` (a static server for the built site in the scratchpad), not in the repository.

## 2026-12-06 — R-024: 0.6.1 on PyPI and GitHub

### Project
- `CHANGELOG.md`: the 0.6.0 section filled in (R-020 … R-023); 0.6.0 marked "tagged, not published"; 0.6.1.
- `da_server/workspaces.py`: a folder in the user's own temporary folder may be a workspace (macOS keeps it under
  `/private/var`); `da_server/bench.py`: the runtime is restarted before the job says it ended;
  `tests/test_workspace_folders.py`: a resolved temporary folder, and a test of the temporary-folder rule.
- Version 0.6.1 in the five places (`scripts/release.py bump patch`); commits `5b1b74b`, `f65c8fd` (Release 0.6.0,
  tag `v0.6.0`, not published), `cfc7715`, `fb47e7b`, `79fac71` (Release 0.6.1, tag `v0.6.1`).

### Published
- **PyPI:** `tharavu-labs` 0.6.1, by the release workflow. **GitHub:** the release *Tharavu Labs 0.6.1* with the
  wheel, the source archive and the npm tarball. **npm:** on 2026-12-07 (R-025).

### Machine
- `npm login --auth-type=web` started twice in the Terminal panel; both timed out and crashed. A scratch
  environment with 0.6.1 from PyPI in the session's scratchpad.

## 2026-12-06 — R-023: onboarding, a new look, Ollama, folders as workspaces, keeping things from the chat, the knowledge base

### Project
- Phase A: folders as workspaces (`workspaces.py` v2, `/api/fs/dirs`, the folder picker; the analyst's instructions in
  the chat's home). Phase B: Ollama (`ollama.py`) and benchmarks (`bench.py`). Phase C: removing a model with its
  files. Phase D: the knowledge base's ways of cutting and searching, drag and drop. Phase E: `keeping.py`
  (`da forget`, `da kb add/note/remove`, `da sem suggest-retire`, `da guide keeping`). Phase F: the new look
  (`index.css`, `prefs.ts`, `CommandPalette.tsx`). Phase G: onboarding (`onboarding.py`, `Onboarding.tsx`).
- Quick fit: impossible speed projections dropped. UC-29. `docs/api.md` §19, README. D-073 … D-078, T-068.
- Onboarding's "What fits" says "speed: the benchmark measures it" (with LLMDyno's projection on hover) where a
  projection was dropped. The mock's quick fit is now the six candidates the live quick fit found on the RTX 5080.
  Screenshots of the whole journey in `docs/screenshots/onboarding/` (from the mock, this PC's real specs and fit).

### Machine
- The Studio restarted on the new code while idle. A test folder `H:\Python\uc_folder_test` made and removed; a
  32k copy of the user's gpt-oss made in Ollama for the live check and removed.

## 2026-12-06 — R-022: a harness per chat

### Project
- A chat runs on Pi, OpenCode or Qwen Code (New conversation, the chat's menu); the harness that takes over is handed
  the conversation so far. `config.CHAT_HARNESSES`, `sessions.harness`, `runtime` (ensure_model with a harness, the
  image per harness, `harness_turns`, `handover_text`), `/api/harnesses/choices`, the `model` event names the harness.
- Qwen Code: its own memory off in the sandbox; the brakes read its result lines; "condensed" said only when it was.
- `scripts/run_usecases.py --harness`, the driver keeps the main conversation's answer; UC-28.
- `tests/test_harness_per_chat.py`; the harness switch in `tests/test_runtime.py`.
- `docs/api.md`, `docs/models.md`, README; D-071, D-072, T-067.

### Machine
- Sandbox images `tharavu-agent:opencode-1.19.4` and `tharavu-agent:qwen-code-0.26.1` built.
- The Studio was restarted twice, with the user's go-ahead, to run the use cases on the new code.

## 2026-12-06 — R-021.5: the use cases on Qwen 4; not switched

### Project
- `tests/usecases/cases.py`: UC-6 counts the `da pbi visual` calls, not the shell commands holding them.
- `docs/evidence/usecases/UC-n@qwen4-35b-a3b-ud-iq4-xs.json` (23, new) and `first-runs-2026-12-06-qwen4/` (6).
- `ledger/MODEL_SELECTION.md` §6.1, D-070, T-066.

### Machine
- Qwen 4's vision projector `mmproj-F16.gguf` (0.9 GB) downloaded next to the model.
- The Studio ran on Qwen 4 IQ4_XS for the cases, then was set back to Qwen3.8-27B (`tharavu use`) and its runtime
  stopped. A Power BI project left in the test workspace by an earlier run was moved to
  `workspace/_aside_2026-12-06/uc6_fee_income`.

## 2026-12-06 — R-021: Qwen 4 benchmarked against the chosen model

### Machine
- **llama.cpp b13019** installed through LLMDyno (`C:\LocalDA\llmdyno\bin\llama.cpp\b13019-cuda-13`), now
  LLMDyno's default; b12844 kept beside it. Qwen 4 needs it.
- **Qwen 4 downloaded**: `unsloth/Qwen4-35B-A3B-GGUF` UD-IQ3_XXS (28.7 GB) and UD-IQ4_XS (32.0 GB); profiles
  `prof_2f3480578e` and `prof_0cd58bbe2c`.
- LLMDyno plans plan_59cd7730d3 (cancelled) and plan_d63bc0fc39 (18 runs). The six test databases were stopped for
  the benchmark and started again after it.

### Project
- `ledger/MODEL_SELECTION.md` §6 and `docs/evidence/model_selection/2026-12-06_qwen4_output_quality.md` (new).

## 2026-12-06 — R-020: the Studio and LLMDyno on the home Wi-Fi; version 0.6.0 (not released)

### Project
- **`da_server/lan.py`** (new): LAN access with no login, off by default (D-069). `config.py`: setting `lan_access`
  ("off" | "on"). `main.py`: the Studio listens on 0.0.0.0 only when it is on, and prints the addresses.
  `ui_api.py`: `_request_allowed` answers this machine's own network names from their own origin; `/api/remote`
  carries the LAN status. `tharavu lan on | off | status`. Settings: a choice under *From your phone or another
  computer* and the addresses to open. `tests/test_lan.py` (new). `SECURITY.md`, `docs/guide.md`, `CHANGELOG.md`.
- Version 0.6.0 (`release.py bump minor`).

### Machine
- The Wi-Fi network "Loading" was set to Private by the user. Two inbound firewall rules, approved at the
  administrator prompt: "LLMDyno dashboard (home network)" TCP 8777 and "Tharavu Labs Studio (home network)" TCP 8790,
  Private profile, local subnet.
- LLMDyno's dashboard runs with `--host 0.0.0.0` in a terminal tab of the Claude app (plan_d63bc0fc39 was paused
  for the restart and resumed). Its token was made then; the links are given as QR codes.
- **The Studio is running again** (`tharavu start`, at the user's request to view it), with `lan_access` on. It was
  started with the runtime held back (`auto_start_runtime` off for that start, then back on) so that the model does
  not load next to the benchmark; the start-at-sign-in task stays removed (R-019).

## 2026-12-03 — R-019: the start-at-sign-in task removed from this PC

### Machine
- **The scheduled task "Tharavu Labs" is deleted** (`tharavu autostart remove`): the Studio no longer starts when the
  user signs in, and nothing restarts it. It was holding the GPU (the model, 11 GB) all the time.
- **The Studio is stopped and kept stopped** (`tharavu stop`, `state/keeper.off`); the runtime's containers
  `tharavu-agent`, `-edge`, `-llm` stopped. To use it again: `start.cmd` (or `tharavu start`); to have it start at
  sign-in again: `tharavu autostart install`.
- Left running: the six test databases `tharavu-testdbs-*` (restart policy `unless-stopped`, about 6 GB of memory,
  no GPU).

## 2026-12-02 — ninth round (R-018): a PyPI badge that names its version

### Project
- **`README.md`**: the PyPI badge is `img.shields.io/badge/PyPI-v0.5.0-e8a15c` instead of a lookup that caches kept
  at v0.4.0 (D-068).
- **`scripts/release.py`**: `badge()`, `badge_says()`, `write_badge()`; `tag` puts the badge into the release commit,
  `check --tag` refuses a README that names another version. `tests/test_release.py` covers both and the spelling
  of a release candidate. `docs/releasing.md` says so.

### Outside this computer
- GitHub's cached copy of the old badge was purged once (`curl -X PURGE` on its camo address); it fetched v0.4.0
  again, which is what led to D-068. The page of 0.5.0 on PyPI keeps the old badge address, frozen with that
  version; its caches expire within six hours.

## 2026-12-02 — eighth round (R-017): a short README, the manual in `docs/`, 0.5.0 on PyPI

### Project
- **`README.md`** (619 → 128 lines): who it is for, the three ideas it is built on, what it is for, models through
  LLMDyno, install, how it compares with other kinds of product and when they are the better choice, status, a
  table of the documentation. No npm badge or `npx` line (D-067).
- **`docs/guide.md`, `models.md`, `platforms.md`, `troubleshooting.md`, `development.md`, `limitations.md`** (new):
  the README's former sections, moved unchanged apart from links fitted to their new place; `models.md` begins with
  how LLMDyno sizes a model, `guide.md` with install and a contents line. The guide's client section names the
  Python client and says the TypeScript one is not on npm yet; `docs/api.md` likewise.
- **`.github/workflows/release.yml`**: the npm job runs only when the repository variable `NPM_PUBLISH` is `true`;
  the GitHub release follows PyPI when npm is skipped. `docs/releasing.md` and `docs/development.md` say so.
- **`pyproject.toml`**: the description says what the product is for; keywords `private-ai`, `data-privacy`,
  `offline`. `js/package.json`: the same description.
- **`CHANGELOG.md`** (the project's): 0.5.0 gains the README and npm lines, and is dated 2026-12-02 (commit
  "Release 0.5.0", `7cad00f`). `da_server/schedules.py`: a comment
  pointed at the README's old section.

### Outside this computer
- **PyPI:** `tharavu-labs` 0.5.0, published by the release workflow from the tag `v0.5.0` (`7cad00f`); its page
  shows the new README and description.
- **GitHub:** the release *Tharavu Labs 0.5.0* with the wheel, the source archive and the npm tarball (the first
  GitHub release: 0.4.0 has none). The repository's description now matches the README's position, its website
  is the PyPI page, and it has ten topics (`ai-agent`, `data-analysis`, `data-privacy`, `duckdb`, `fastapi`,
  `llama-cpp`, `local-llm`, `power-bi`, `private-ai`, `semantic-layer`).
- **npm:** nothing (set aside, R-017.1).

## 2026-12-01 — seventh round (R-016): the same on every system; version 0.5.0 (not released)

### Machine
- **The runtime's containers, network and image are `tharavu-…`** (D-066): the old `localda-agent`, `-llm`, `-edge`
  and `localda-internal` were removed by the runtime itself when the Studio restarted on the new code at 21:50;
  the sandbox image `localda-agent:pi-1.4.0` was re-tagged `tharavu-agent:pi-1.4.0` and its old tag dropped.
- **The six test databases are `tharavu-testdbs-*`**, with new throwaway admin passwords (`testdata/sources.json`),
  reloaded with the same data; the old `localda-testdbs` containers, volumes and network removed after the new ones
  passed. The Studio's six test connections use the reader accounts, unchanged.
- The built-in browser's storage for the Studio was used for the storage test and set back to the system theme.

### Outside this computer
- The branch `try/real-model` on GitHub (the work of this round before it went to `main`): merged into `main` when both jobs had passed, then deleted.

### Files
- The rename: `da_server/config.py` (`env()`), `sandbox.py`, `runtime.py`, `llm.py`, `llmdyno_helper.py`,
  `autostart.py`, `vault.py`, `web.py`, the connectors, `docker/agent/Dockerfile`, `ui/src/storage.ts` and the
  storage keys, `ui/index.html`, `docker/testdbs/docker-compose.yml`, `testdata/`, the tests, `start.cmd`.
- `da_server/vision.py` and `tharavu vision`; `scripts/get_vision_projector.py` uses it.
- `da_server/runtime.py`: a model that is working is not a stall (`_model_busy`).
- `da_server/knowledge.py`: `da find` looks at the files too.
- `tharavu_labs/cli.py`: `tharavu stop` asks before it writes the stop file.
- `scripts/release.py`: writes UTF-8 to a Windows console.
- `.github/workflows/real.yml`, `scripts/real_model_check.py`; `ci.yml` (container names).
- `README.md`, `docs/releasing.md`, `docs/api.md`, every script's usage lines.
- Version 0.5.0 in the five places; `CHANGELOG.md` section 0.5.0, unreleased.

## 2026-12-01 — sixth round (R-015): 0.4.0 on PyPI

### Outside this computer
- **PyPI:** the project `tharavu-labs` exists; 0.4.0 was published by the release workflow. Its trusted publisher is
  `speak2jerome/tharavu-labs`, `release.yml`, environment `pypi`, added as a pending publisher in the user's account
  through Claude in Chrome.
- **GitHub:** the tag `v0.4.0` on `26a078e` ("Release 0.4.0", which dates the changelog); the environments `pypi`
  and `npm`, created by the workflow's first run for a tag.
- **npm:** the package `tharavu-labs` was made (a staged copy, the placeholder `0.0.0-stage`, a trusted publisher)
  and removed again three minutes later by my rejection of the staged copy (D-064). The name is blocked until
  2026-12-02 14:21 UTC.

### Machine
- npm's command line on this PC is signed in as `speak2jerome` (`npm login`, npm's web sign-in, with the user's
  security key; the token is in the user's `.npmrc`, not read). `npm logout` signs it out.

### Files
- `CHANGELOG.md`: 0.4.0 dated 2026-12-01.
- `docs/releasing.md`: how to make an npm package ready for a trusted publisher without a token, and what not to do.
- `README.md`: the npm badge is commented out until 0.4.0 is on npm (it said "package not found"); the CI badge
  follows pushes to `main` only (`?branch=main&event=push`), so a pull request's run never colours it.
- `.github/workflows/ci.yml`: the Linux keyring step retries each download and installs gnome-keyring without what
  it merely recommends (172 packages instead of 227, counted in an Ubuntu 26.04 container). The run for the release
  commit failed there and nowhere else: Ubuntu's mirror dropped one file (`Failed to fetch … libgtk-4-bin`, exit
  100), which turned the README's CI badge red.

## 2026-12-01 — fifth round (R-014): tested where it had not been, a second provider, packages, versions, CI/CD, a logo

### Machine
- **LLMDyno's store now holds an Anthropic provider** ("Anthropic (Claude)", `prov_8b58faa60f`: the key from
  `Keys\anthropic key.ini`, encrypted with DPAPI; budget $100.00) and three model profiles: Claude Haiku 5.5, Claude
  Sonnet 5.5, Claude Opus 5.5. Added with `tharavu provider add` / `tharavu model add`, left in place
  (OPEN_QUESTIONS L-8). The key was replaced once, by the user's second key, the same way. The default model is
  unchanged (the local Qwen3.8-27B).
- **Money spent at Anthropic: $4.94** as counted here (T-053). OpenAI: nothing more ($0.0116 in all).
- UC-27 lowered the limit of one request and the provider's budget on purpose, three times (once per model), and
  put them back each time. Checked at the end: $2.00 for one request, $20.00 a day; budgets OpenAI $3.00, Anthropic $100.00.
- **A model was downloaded and deleted again** (T-054): `Qwen/Qwen2.5-1.5B-Instruct-GGUF`, the Q4_K_M file, 1.0 GB,
  into LLMDyno's model folder; its profile and the file were removed after one chat.
- **The PC was restarted at about 09:30** (not by me). The Studio came back by its scheduled task; the six demo
  databases did not, and were started by hand. `docker/testdbs/docker-compose.yml` now gives them
  `restart: unless-stopped`, so they come back with Docker.
- **The Studio was switched to new code several times** (`tharavu stop`, `tharavu start`), the last time at
  11:41 on the code of this round's last commit. The scheduled task is unchanged.
- **The user's Chrome was used for ChatGPT** (Claude in Chrome, on JERRYS-PC), in new conversations there,
  to make logo proposals. Four pictures were downloaded to `C:\Users\ADMIN\Downloads`; the chosen one was copied to
  `docs/brand/logo-source.png` (OPEN_QUESTIONS L-10).
- **GitHub:** eight commits pushed to `main` of `speak2jerome/tharavu-labs` (this one included), which is public. GitHub Actions ran on
  each push (T-056); the release workflow was run twice by hand as a rehearsal (T-057), which publishes nothing.
  Dependabot, switched on by `.github/dependabot.yml`, opened pull request 1 (L-9). **Not done:** no tag, no
  release, no environment, no secret, no setting of the repository was created or changed; nothing was published to
  PyPI or npm.
- A wheel, a source archive and an npm tarball were built locally several times (`dist/`, `js/*.tgz`; not
  committed). `npm publish … --dry-run` was run twice to prove a path (it uploads nothing).
- `scripts/smoke.py --autostart` was **not** run on this PC (it installs and removes the real start-at-sign-in
  entry); `scripts/smoke.py` without it was, against scratch home folders.
- Claude's own notes for this project (outside the repository) now say that the repository is public and that
  the autostart smoke test is for CI machines only.

### New files
- **Reasoning that is signed:** `da_server/thinking.py` (D-056).
- **Versions, packages, releases:** `scripts/release.py`, `scripts/check_packages.py`, `scripts/smoke.py`,
  `docs/releasing.md`, `.github/dependabot.yml`; `.github/workflows/ci.yml` and `release.yml` were written anew.
- **Brand:** `docs/brand/` (the source picture, the mark at six sizes, `favicon.ico`, a social card, a README),
  `ui/public/logo.png`, `ui/public/favicon.png`, `scripts/brand_assets.py`.
- **Studio:** `ui/src/components/ErrorBoundary.tsx`.
- **Tests:** `tests/test_thinking.py`, `tests/test_fresh_start.py`, `tests/test_release.py`.
- **Evidence:** `docs/evidence/usecases/UC-{18,20,21,22,26,27}@claude-{haiku,sonnet,opus}-5.5.json` (18 records);
  UC-1 … UC-17 written anew.

### Changed
- `da_server/llmdyno_helper.py`: which models take a reasoning budget (asked of the provider, kept a week);
  extra headers; keys handed over in memory (`_keys`) and `provider_secret_take`.
- `da_server/models.py`: extra headers (`clean_headers`, `set_headers`), the hint for a key that needs a workspace;
  one shape for a fit estimate (`fit_of`); removing a provider removes its models; any priced provider is booked;
  on macOS and Linux a provider's key goes to the vault (`keys_here`, `provider_keys`).
- `da_server/vault.py`: single named secrets (`keep`, `kept`, `kept_names`), scrubbed like the rest.
- `da_server/runtime.py`: instructions frozen per chat for models that sign their reasoning, the note of what
  changed, one recovery from a refused history; a refused turn ends as an error in the provider's words; the
  watchdog's notices are read once more when the harness has ended.
- `da_server/sandbox.py`: `run_as()` (the Studio's own user with Docker Engine on Linux), `limits()` (never more
  than Docker has). `da_server/hostos.py`: no wait for a Docker that is not installed; more places to find the
  `docker` command on a Mac. `da_server/autostart.py`: installing clears an earlier "stay stopped".
- `da_server/library.py`: a document's path is matched by whole names. `da_server/powerbi.py`: a capture says its
  layout verdict in its last line too. `da_server/main.py`: the line that crashed a new installation.
  `da_server/config.py`: `sandbox_memory_gb`, `sandbox_cpus`. `da_server/ui_api.py`: headers on a provider.
- `tharavu_labs/cli.py`: `provider header`; `start` falls back to starting this installation directly; `doctor`
  says where providers' keys are kept.
- `js/`: one command (`tharavu-labs`); the launcher searches the PATH itself and never runs itself.
- `ui/`: the logo in the header and the tab; the provider form's headers; "Check" and "Set up" in **Models**;
  an error boundary around the side panel and the transcript.
- `pyproject.toml`: the README for PyPI built with absolute links. `README.md`, `js/README.md`, `SECURITY.md`,
  `CHANGELOG.md`, `CONTRIBUTING.md`, `docs/api.md`.
- `scripts/run_usecases.py`: `--model`, `--room`, the cost in the summary. `tests/usecases/`: UC-26 and UC-27 run
  on a named model; UC-27's chats say that their limits are low on purpose; UC-7's judge (T-055).
- `tests/conftest.py`: the demo data is generated when it is absent. `tests/mock_llm.py`: the provider's list of
  models, signed reasoning and its refusal, which key a request carried.

### Removed
- The npm package's second command, `tharavu` (D-063).

## 2026-11-30 — fourth round (R-011, R-012): version 0.4.0

### Machine
- **Python packages added to `.venv`:** chromadb (with onnxruntime and tokenizers), pbixray, formulas, keyring,
  platformdirs, anthropic, tzlocal.
- **Downloaded once:** the knowledge base's embedding model (all-MiniLM-L6-v2 as ONNX, 79 MB) into
  `%USERPROFILE%\.cache\chroma`.
- **Docker:** `python:3.12-slim` was pulled and an image `tharavu-linux-test` built from it to run the test suite on
  Linux from the installed wheel; both were removed again afterwards (see the end of this entry).
- **LLMDyno's store was touched by the end-to-end case UC-24** (and later the same evening for the real cloud
  test: see the end of this entry). UC-24 added a provider entry ("UC-24 endpoint",
  pointing at the model server on this computer) and a model ("UC-24 priced"), and removed both afterwards together
  with the provider's ledger file. Today's spend ledger (`tharavu_day_2026-11-30__localda.json` in LLMDyno's
  `ledgers` folder) keeps the few cents the case booked at the made-up prices; it is not money. All other model
  tests ran LLMDyno on scratch data folders.
- **The Studio was switched to the new code** once: `stop.cmd`, `start.cmd` (T-049). The scheduled task is
  unchanged (it still starts `scripts\keeper.py`, which now hands over to `da_server/keeper.py`).
- `npm install` in `js/` (TypeScript and Node's types, for building the npm package). A wheel and a source archive
  were built into `dist/` (not committed, not published).
- Nothing was published: no push to PyPI or npm, the GitHub repository is still private.

### New files
- **Where things live:** `da_server/workspaces.py`.
- **Documents as vectors:** `da_server/ingest.py`, `vectors.py`, `library.py`, `uploads.py`.
- **Semantic layer:** `da_server/semantic.py`, `pbi_files.py`.
- **Deliverables:** `da_server/reports/deck_themes.py`, `document.py`, `document_commands.py`, `workbook.py`,
  `workbook_commands.py`, `convert.py`.
- **Plugins and the SDK:** `da_server/plugins.py`, `tharavu_labs/__init__.py`, `sdk.py`, `testing.py`,
  `examples/plugins/duckdb_file/`, `examples/plugins/tharavu-experiments/`.
- **Models:** `da_server/models.py`, `llmdyno_helper.py` (moved from `scripts/`), `llm_anthropic.py`.
- **Other systems:** `da_server/hostos.py`, `keeper.py`, `autostart.py`, `pbi_offline.py`.
- **The command and the clients:** `tharavu_labs/cli.py`, `tharavu_labs/client.py`, `js/` (`src/index.ts`,
  `src/cli.ts`, `test/client.test.mjs`, `package.json`, `tsconfig.json`, `README.md`).
- **The Studio:** `ui/src/components/NewChat.tsx`, `Workspaces.tsx`, `LibraryPanel.tsx`, `SemanticPanel.tsx`,
  `ModelsPanel.tsx`, `dialog.tsx`, `ui/src/mockMore.ts`.
- **Open source:** `LICENSE`, `NOTICE.md`, `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md`,
  `.github/workflows/ci.yml`, `release.yml`, `docs/plugins.md`.
- **Tests:** `tests/test_workspaces.py`, `test_library.py`, `test_semantic.py`, `test_deck_design.py`,
  `test_document.py`, `test_workbook.py`, `test_plugins.py`, `test_models.py`, `test_models_runtime.py`,
  `test_platform.py`, `test_powerbi_files.py`, `tests/usecases/cases3.py`.

### Changed
- `da_server/config.py`: a home folder; `WORKSPACE` resolved per request; where the bundled Studio, client and
  Dockerfile are; sixteen new settings; a drive letter refused in workspace paths on every system.
- `da_server/runtime.py`: the sandbox mounted on the chat's workspace; `ensure_model` before every turn; cost in
  the events and the chat; attachments with a message; the model server tied to the process through `hostos`.
- `da_server/sandbox.py`: the proxy takes a key (through an env file), prices, ledgers, an API style and a published
  port; the agent image is built from a context of two files; the sandbox's clock follows this computer's zone.
- `da_server/watchdog.py`: a cost limit and a token limit for one request.
- `da_server/vault.py`: the key kept by the system for the user on each of the three systems.
- `da_server/powerbi.py`, `guides.py`, `commands.py`: a group's stand-in (`GUARDS`), the guides as they apply on
  this computer, the start page with documents and workbooks.
- `da_server/reports/deck.py` rebuilt around themes, layouts and free-form slides; `reports/pdf.py`: LibreOffice
  where there is no PowerPoint.
- `da_server/llm.py`, `llmdyno_bridge.py`: side calls go to whatever answers the chat; LLMDyno's interpreter is
  found on any system.
- `da_server/ui_api.py`: the routes of sections 13 to 18 of `docs/api.md`; a workspace per request.
- `da_server/connectors/`: a missing driver says which extra installs it.
- `da_client/da.py`, `da_server/skills.py`: recipes from plugins.
- `ui/`: the app shell (ten panels, two dialogs, the workspace of the open chat), the message box (paper-clip, the
  chat's model and what it may use), the transcript (what went with a message, what answered, what it cost),
  Settings (attachments, programs, extensions); the build goes into `da_server/_assets/studio`.
- `scripts/keeper.py`, `scripts/autostart.py`, `run.py`: hand over to the package.
- `scripts/run_usecase.py`, `run_usecases.py`: a chat's starting choices, attachments, what answered, cost.
- `pyproject.toml`: hatchling, version from the package, extras, the `tharavu` script. Version 0.4.0.
- `tests/test_keeper.py` ported to the new keeper; `tests/conftest.py` (a home of its own, no model download, no
  office programs); `tests/mock_llm.py` also answers as a provider would (records keys, speaks Anthropic's API).
- `README.md`, `docs/api.md`, the ledger.

### Removed
- `scripts/llmdyno_helper.py` (now `da_server/llmdyno_helper.py`).

### The same evening, after the first end-to-end runs and R-013 (the real cloud test)

**Machine**
- **LLMDyno's store now holds an OpenAI provider** ("OpenAI", `prov_650291608d`: the key from
  `Keys\openai key.ini`, encrypted; budget $3.00) and a model profile "GPT-6 Luna" (`gpt-6-luna`, context 200,000,
  longest answer 16,000, $0.10 / $0.50 / $0.01 cached per million tokens). Both were added with the new
  `tharavu provider add` / `tharavu model add` and are left in place (OPEN_QUESTIONS L-7). The default model is
  unchanged.
- **Money spent at OpenAI: $0.0116** as counted here (UC-26 $0.0060, UC-27 $0.0056), plus one call to list the
  provider's models, which costs nothing. Ledger files `provider_prov_650291608d…` and today's
  `tharavu_day_2026-11-30…` in LLMDyno's `ledgers` folder hold it; today's also holds $0.0465 of UC-24's made-up
  prices, which is not money.
- The setting `turn_max_cost_usd` was 0.75 during the cloud cases and is back at 2.0. UC-27 lowered the provider's
  budget for one turn and put it back (checked: $3.00).
- **The Studio was restarted twice more** (`tharavu stop`, `tharavu start --no-open`, at about 23:12 and 23:57) to
  load the fixes below; the runtime came back by itself with the same model each time. Stored table profiles were made again by the background pass
  (profile version 2).
- `.gitignore`: `/Keys/`, `.env`, `.env.*`, `*.pem`. The key file was never tracked.
- A turn of the first UC-20 run was stopped by hand after 33 minutes (`POST /api/sessions/…/stop`).
- The Docker image `tharavu-linux-test` and `python:3.12-slim` were used again for the last Linux run and then
  removed.

**Changed**
- `da_server/knowledge.py`: unique means unique once cleaned; the repeated-key flag and its line in the data map;
  `PROFILE_VERSION` and stale profiles made again (D-055).
- `da_client/da.py`: a failure prints its details (`text`, notes) between the error line and the hint.
- `da_server/hostos.py`: `PDFIUM`, one lock for every use of the PDF renderer; `look.py` (a page drawn for
  `da look`), `ingest.py` (a PDF's text for the knowledge base), `reports/pdf.py` (slides drawn through LibreOffice)
  hold it from opening a document to closing it, and close pages and bitmaps themselves.
- `tharavu_labs/cli.py`: `tharavu provider` (list, add, test, models, key, budget) and `tharavu model` (list, add);
  `read_key`; `running()` looks at the port before asking for the status (D-054).
- `da_server/models.py`: a priced model books its provider's ledger wherever the provider is; `delete_provider`
  removes the provider's models first and returns them; amounts through `config.usd`.
- `da_server/ui_api.py`: deleting a provider resets the chats that ran on its models and reports
  `models_removed`.
- `da_server/config.py`: `usd()`. `da_server/watchdog.py`: the cost notices use it.
- `da_server/runtime.py`: a turn that may not start gives the reason without the name of a Python class.
- `da_server/library.py`: search results in a fixed order when scores tie; a hit is found by "meaning", "words"
  or "both" (`ui/src/api.ts`, `LibraryPanel.tsx`, `mockMore.ts` follow).
- `scripts/run_usecase.py`, `run_usecases.py`, `tests/usecases/cases.py`: side requests' cost counted; cost and "a
  hosted model" in a turn's summary; a case may carry on after a refused turn; all posted fees as a second rightful
  grand total.
- `tests/usecases/cases3.py`: UC-25 (another local model), UC-26 and UC-27 (a real cloud model and its limits).
- `tests/test_knowledge.py` (+2), `tests/test_document.py` (what the analyst is shown), `tests/test_models.py`
  (the key from a file, the commands, removing a provider), `tests/test_look.py` (+1: pages at the same moment),
  `tests/test_models_runtime.py` (the refusal's wording).
- `README.md`, `CHANGELOG.md`, `docs/api.md`.

## 2026-11-30 — third round (R-007)

### Machine
- The model server was stopped and started several times: for the two-chats measurement
  (`scripts/measure_parallel.py` starts llama-server by hand on port 18755 in three configurations), and to prove
  `start.cmd` and the crash protection (the Studio's process was killed on purpose once).
- Docker Desktop was found stopped on the morning of 2026-11-30 and started again with `llmdyno start-docker`;
  the six test databases were started with `docker compose … up -d`.
- `start.cmd` was run once; it opened the Studio in the default browser.
- A git repository was created in the project folder and published to GitHub as `tharavu-labs` (private).
  Commits are authored with the account's GitHub no-reply address, set for this repository only.
- Tailscale (R-008), on JERRYS-PC: Chrome was started and left open; `tailscale up` was run and the sign-in done
  with Google in that Chrome (account chooser, no password typed); the Tailscale tray app (`tailscale-ipn.exe`)
  was started, since the connection dropped when the command-line client exited; a forwarder was added with
  `tailscale serve --bg --http=8790 http://127.0.0.1:8790` (kept by Tailscale across restarts; remove with
  `tailscale serve --http=8790 off`). No firewall rule, no open port on the LAN, no change to Windows settings.
  An earlier attempt had opened the sign-in page in the browser of another computer (the one the user was
  sitting at), where a web filter blocked it; nothing was changed there and the tab was closed.
- The setting `remote_access` of Tharavu Labs was changed from `off` to `tailscale` (in `state\settings.json`).
- A scheduled task **"Tharavu Labs"** was created for the user ADMIN (R-010, D-042; no administrator rights):
  at sign-in and every five minutes it starts `scripts\keeper.py` without a window, which keeps the Studio
  running. Remove it with `.venv\Scripts\python.exe scripts\autostart.py --remove`. The Studio now runs under
  it; before, it ran as a preview server of the Claude app, which ended it at 12:20 while it was in use from
  the phone. For the tests of T-039 the server and the keeper were killed on purpose, once each.
- Removed `C:\LocalDA\pbi_probe` (throwaway Power BI projects from the first round's probes).
- The end-to-end cases wrote test files into `workspace\outputs`, `workspace\pbi` and `workspace\notes` (names
  starting with `uc`), created and removed a schedule, facts, notes and permissions of their own, and changed
  the setting `tool_max_seconds` for one case and put it back.

### Project
- **Name:** the platform is Tharavu Labs in everything a user reads (D-037): Studio, README, titles, generated
  files, e-mails, package names; version 0.3.0. Internal identifiers keep `localda`.
- **Queue** (D-035): `runtime.py` (`submit`, `cancel_queued`, the queue in the status), `ui_api.py`
  (`POST …/messages` queues, `DELETE /api/queue/{id}`), `schedules.py` (a scheduled run waits behind the queue).
- **Answers as reports** (D-036): `guides.py` ("How to answer"), `ui/src/components/Markdown.tsx` (figures from
  workspace paths only, **Copy table**, numeric alignment, callouts), `Transcript.tsx` (files folded under the
  answer, charts not embedded shown as a fallback), `schedules.py` (a picture in an answer becomes "see
  attachment" in the e-mail).
- **Panels** (D-038): `ui/src/components/Resizer.tsx`; fold buttons and Ctrl+B / Ctrl+Alt+B in `App.tsx`.
- **What the first end-to-end runs showed** (D-039, T-034): `knowledge.py` (`profile_missing`,
  `category_values`, values in the data map), `main.py` (background measuring), setting `profile_on_start`;
  `guides.py` (never estimate what the data records; `Read as:`; the recipes named in the routing table).
- **Also from the end-to-end runs:** untidy key columns named in the data map (`knowledge.quirks`); starting a
  chat clean no longer blocks "remember that …" (`memory.py`); a tool call stuck inside the harness stops the turn
  after 90 s with its name (`watchdog.py`); `save_settings` writes only what differs from the defaults.
- **From the user's own chat of the night before** (PERFORMANCE §4.2, item 6): `da pbi --help` and friends list
  the group's commands (`da_client/da.py`); `pbi read`, `pbi shot` and `pbi layout` take a page name without
  `--page`; `pbi dax` runs a bare expression as a one-row query and explains a DAX error; a dialog whose text
  cannot be read says so (`powerbi.py`).
- **Defects fixed:** a turn cut off by a restart looked busy for ever (`sessions.py`, `tests/test_sessions.py`);
  the Power BI line of the System panel claimed a report was open after its window had been closed
  (`powerbi.py`); sending to a chat that no longer exists (`App.tsx`); a remembered panel width overwritten by a
  narrow window (`Resizer.tsx`).
- **Tests:** `tests/usecases/cases2.py` (UC-11 … UC-17), `scripts/run_usecases.py` (host-side hooks, standing in
  for the user on permission prompts, video-memory sampling), `tests/test_runtime.py` (queue),
  `tests/test_knowledge.py` (category values), `ui/src/__tests__/markdown.test.ts`; 38 UI unit tests.
- **Remote access** (D-040, R-008): `da_server/remote.py` (new), `ui_api.py` (`_request_allowed` for HTTP and
  the WebSocket, `GET /api/remote`), setting `remote_access` (`off` by default), the Settings group "From your
  phone or another computer" with the address to open, `tests/test_remote.py`.
- **The Studio on a phone** (R-008, R-009, D-041): below 760 px one column. No icon rail: a header button opens
  the panels full-screen with a tab strip and "← Chat"; the conversations list lies over the chat; the phone's
  Back button closes them (`ui/src/narrow.ts`, `App.tsx`). Welcome, message box and footer sized for a phone
  (`Composer.tsx`); a chat with nothing in it opens at the top (`Transcript.tsx`); hover-only controls shown on
  touch, thin scrollbars for a mouse only, tables scroll sideways instead of breaking words (`index.css`);
  the layout shrinks for the on-screen keyboard (`index.html`).
- **Keeping it running** (R-010, D-042): `scripts/keeper.py`, `scripts/autostart.py`, `stop.cmd`; `start.cmd`
  starts the task when it is installed and only opens the browser when the Studio already runs;
  `.gitattributes` (batch files keep Windows line endings); `.claude/launch.json` attaches to the running
  Studio instead of starting one.
- The file name of the user's own report no longer appears in examples and tests.
- `.gitignore`: `state/`, `sandbox_home/`, `workspace/*`, environments, build output, logs.
- Ledgers: REQUESTS R-007, PLAN phase 11, DECISIONS D-035…D-042, ARCHITECTURE v4, TESTS T-020 onward,
  PERFORMANCE §3–4, OPEN_QUESTIONS, `docs/api.md` (queue, pictures).

## 2026-11-30 — second round (R-006)

### Machine
- Downloaded `mmproj-F16.gguf` (0.86 GB, the model's vision projector) to
  `C:\LocalDA\llmdyno\models\unsloth__Qwen3.8-27B-GGUF\` with the user's consent (Q-3).
- Installed into the project venv: `ddgs` 9.16.1, `trafilatura` 2.4.0 (with `lxml` 6.2.0), `pypdfium2` 5.15.2;
  `scikit-learn` 1.9.1, `joblib` 1.6.0 and `scipy` 1.18.1 are now runtime dependencies (were test-only).
- llama-server is now started with a thinking budget (`--reasoning-budget 2048`) and the projector on the CPU
  (`--mmproj … --no-mmproj-offload`). Video memory in use by the model is unchanged (14.4 GB).
- New state files under `state\`: `knowledge.sqlite`, `memory.sqlite`, `approvals.json`, `schedules.json`,
  `decisions\`, `web_cache\`, `look_cache\`, `logs\web.jsonl`.
- The gateway now makes outbound web requests when the analyst searches or reads a page (D-028). Before this
  round nothing in the application reached the internet. Every request is in `state\logs\web.jsonl`.
- Power BI Desktop was opened and closed by tests and probes on throwaway reports under the test folder; the
  attach test attaches to a window the test itself opened. The tests do not touch reports in `workspace\pbi`.

### Project: new modules (`da_server/`)
- `watchdog.py` (turn limits, loop and failure detection, process watcher), `context.py` (the turn a command
  belongs to), `plans.py` (`da plan`), `approvals.py` (requests and grants).
- `knowledge.py` (`da know`, `da find`, the data map), `memory.py` (`da remember`, `da recall`, `da memory`),
  `web.py` (`da web search|read`), `look.py` (`da look`), `llm.py` (side calls to the model),
  `decisions.py` (`da decide`, record → shadow → live), `schedules.py` (`da schedule propose|list`, the clock),
  `skills.py` (`da keys`, `da compare`, the skill catalogue), `connectors/delivery.py` (SMTP channel).
- `da_client/skills/`: `trend`, `anomaly`, `drivers`, `groups`, `forecast`, `pareto`, `segment` and their
  shared helpers.

### Project: changed
- `config.py`: 23 new settings with typed validation. `commands.py`: `attention:` lines for agent calls,
  result filters, hints from errors, `da schema` served from the knowledge store.
- `runtime.py`: sizing, standing instructions per chat, the watchdog loop, killing one command, hooks after a
  turn, projector and thinking budget, `turn` and `vision` in the status.
- `guides.py`: the start guide rewritten (size the request, concrete answers to vague requests, scope, refusals,
  plans); sections for notes, the data map and memory.
- `powerbi.py`: `attach`, `detach`, `convert`, `inspect`; `.pbix` read-only; approval instead of refusal for the
  user's own projects; dialogs reported; instance cache; apostrophes in paths.
- `engine.py`: SQL helpers (`initcap`, `title`, `proper`, `clean_key`, `pct`, `safe_div`).
- `ui_api.py`: endpoints for approvals and grants, plans, processes, knowledge, memory, schedules, decisions;
  settings validation (see `docs/api.md` §7–12).
- `ui/`: transcript rewritten around folded work groups; task dock; approvals in the chat and in the header;
  memory control under the message box; side panels moved to an icon rail with new Memory, Schedules and
  Settings panels and a "Known tables" view; new files `segments.ts`, `components/{TaskDock,Knowledge,
  MemoryPanel,SchedulesPanel,SettingsPanel,panel}.tsx`; 35 unit tests.
- `pyproject.toml`: new dependencies; pytest marker `web`.
- `scripts/`: `session_report.py`, `calls_report.py` (performance evidence), `get_vision_projector.py`,
  `da_host.py` (run `da` from the host against the running Studio), `try_skills.sh`.
- Tests: `test_brakes.py`, `test_knowledge.py`, `test_memory.py`, `test_web.py`, `test_look.py`,
  `test_decisions.py`, `test_schedules.py`, `test_tools.py`, `smtp_sink.py`; additions to `test_runtime.py`,
  `test_powerbi.py`, `test_sandbox.py`, `mock_llm.py`.
- Ledgers: REQUESTS R-006, PLAN phase 10, PERFORMANCE (new), DECISIONS D-024…D-034, ARCHITECTURE v3,
  OPEN_QUESTIONS (Q-3, Q-4, G-5…G-12, A-6…A-10), TESTS T-019 onward, `docs/api.md`.

## 2026-11-29 (night)

### Machine
- LLMDyno plan `plan_10d9761e45` finished (24 runs). `llmdyno serve` is still running on port 8777.
- `state\settings.json` created: model profile `prof_38ed5ac4e8` (Qwen3.8-27B UD-IQ3_XXS, 64k), harness `pi`,
  Power BI Modeling MCP EULA accepted (Q-1).
- The six test databases registered in the real vault as `erp`, `crm`, `lending`, `fin`, `telemetry`, `digital`
  (read-only `da_reader` accounts), all tested OK.
- The Studio was started with the real model for the end-to-end runs; containers `localda-agent`, `localda-llm`,
  `localda-edge` and network `localda-internal` exist while it runs.

### Project
- `README.md`, `start.cmd` (one-command start), `scripts/select_runtime.py`, `scripts/add_test_connections.py`,
  `scripts/run_usecase.py` (one turn through the Studio API, live), `scripts/run_usecases.py` and
  `tests/usecases/` (the ten end-to-end cases with checks against the ground truth).
- `da_server/main.py`: a second start reports that the Studio is already running instead of failing on the port.
- `da_server/runtime.py`: the user's standing notes (`notes/README.md`) are picked up on every turn, not only at
  start; llama-server is tied to the Studio process (D-023).
- `da_server/sqlguard.py`, `connectors/`, `redact.py`, `commands.py`: identity guard and identity scrubbing of
  messages (D-021); exact row counts in `da schema` (D-022); `da pull` prints small results in full.
- `da_server/reports/pdf.py`: export no longer leaves a PowerPoint process behind (T-017).
- `ui/`: events are flushed on a timer as well as on animation frames, so a hidden tab keeps up; several `da`
  calls in one shell command render as separate calls with their own results (31 unit tests).
- Ledgers: PLAN, ARCHITECTURE (as built), DECISIONS D-020…D-023, MODEL_SELECTION sections 4 and 5, TESTS
  T-010…T-018, OPEN_QUESTIONS (known gaps, pbidriver findings).

## 2026-11-29 (evening)

### Machine
- Built Docker image `localda-agent:pi-1.4.0` (LLMDyno's Pi harness image + duckdb, seaborn, statsmodels,
  openpyxl, python-pptx, pypdf, python-docx and the `da` client).
- Tests create and remove their own containers and networks, all prefixed `localda-test`; nothing of theirs is
  left running after a run.
- Power BI Desktop was started and closed many times by the Power BI tests and probes, each time on throwaway
  projects under the test folder or `C:\LocalDA\pbi_probe`. Power BI's "Auto recovery" prompt (recovered files
  from earlier sessions of yours) came up on close; it was only ever answered "Yes, I want to view the files
  later" (D-018). Your recovered files were not removed.
- PowerPoint is started windowless by the deck export and its tests, and quit again; a PowerPoint that was
  already open is left alone.
- `ui/node_modules` installed with npm (Vite 8, React 19, Tailwind 4, TypeScript 7, vitest 5); `ui/dist` built.
- In the venv, used from here on: `mcp` 2.3 (client for the Modeling MCP), `psutil`, `pywin32`, `websockets`,
  `httpx`, `pillow`.
- Saved two notes in Claude's project memory: keep the ledgers; no delegated agents.

### Project
- `da_client/da.py` — the analyst's `da` command and Python module (standard library only).
- `da_server/`: `agent_api.py`, `ui_api.py`, `main.py`, `sessions.py`, `sandbox.py`, `llmdyno_bridge.py`,
  `runtime.py`, `powerbi.py`, `reports/` (`deck.py`, `pdf.py`, `commands.py`); `guides.py` extended.
- `docker/agent/Dockerfile`; `scripts/llmdyno_helper.py`, `scripts/probe_powerbi.py`, `scripts/contact_sheet.py`.
- `ui/` — the Studio (React + TypeScript + Tailwind): transcript with thinking, tool calls, code and output;
  tables and images inline; sessions; files; connections; data catalog; status. `?mock=1` replays recorded events.
- `examples/deck/build_example.py` and its rendered decks; `docs/evidence/powerbi_live_test_page.png`.
- `tests/`: `mock_llm.py`, `test_agent_api.py`, `test_security.py`, `test_sandbox.py`, `test_runtime.py`,
  `test_ui_api.py`, `test_powerbi.py`, `test_deck.py`.
- `run.py`, `.claude/launch.json`.
- Fix (found by test): the PDF / image export left a PowerPoint process behind when two exports ran back to
  back, and held COM objects past the point PowerPoint had gone. The export now tracks the process it started
  by id, keeps no outside reference to PowerPoint objects, and waits for its process to exit.
- Fix (found by test): the open Power BI model showed up as a connection type in the Connections form; it is an
  internal source now and cannot be added or edited as a connection.

## 2026-11-29 (later)

### Machine
- Started `llmdyno serve` (dashboard on http://127.0.0.1:8777, logs in `C:\LocalDA\logs`) and launched plan
  `plan_10d9761e45` "Local DA selection 2026-11-29": 3 profiles × 4 harnesses × 2 benchmarks = 24 runs.
- Created three LLMDyno profiles (`DA Qwen3.8-27B IQ3_XXS 64k`, `DA Qwen3.8-27B Q2_K_XL 64k`,
  `DA Qwen3.6-35B-A3B IQ3_XXS 48k (3 expert layers on CPU)`) and benchmark `da_branch_analytics` in
  `C:\LocalDA\llmdyno\benchmarks`.
- Pulled and started six test databases (compose project `localda-testdbs`, all on 127.0.0.1): MySQL 8.4,
  PostgreSQL 16, SQL Server 2022 Developer, Oracle Free 23, Cassandra 5, MongoDB 7. The user approved accepting
  the SQL Server and Oracle licence terms for these containers (Q-2).
- Installed into the venv: FastAPI, uvicorn, duckdb 2.0.1, pandas 3.1, pyarrow, sqlglot, the six database
  drivers, `pyasyncore` (needed by the Cassandra driver on Python 3.12), cryptography, python-pptx, matplotlib,
  seaborn, pypdf, python-docx, pytest, scikit-learn.
- DuckDB extensions `sqlite` and `excel` installed under `%USERPROFILE%\.duckdb\extensions`.
- Three helper agents were launched and stopped within seconds at the user's request (R-005); they left nothing.

### Project
- `testdata/meridian.py` (synthetic bank generator + ground truth), `testdata/sources_truth.py` (cross-source
  truth), `testdata/load_sources.py` (loads the six databases and `workspace/data`), `testdata/sources.json`,
  `testdata/truth.json`.
- `bench/`: the LLMDyno data-analyst benchmark (prompt, hidden grader, reference) and its builder.
- `docker/testdbs/docker-compose.yml`.
- `da_server/`: `config.py`, `vault.py`, `redact.py`, `sqlguard.py`, `connectors/` (PostgreSQL, MySQL,
  SQL Server, Oracle, SQLite, Cassandra, MongoDB, REST, files), `engine.py`, `commands.py`, `guides.py`.
- `tests/`: `conftest.py`, `test_vault.py`, `test_sqlguard.py`, `test_sources.py`.
- `scripts/probe_duckdb_lockdown.py`, `scripts/probe_sqlite_types.py`.
- `docs/api.md` (backend ↔ UI contract), `pyproject.toml`.

## 2026-11-29

### Machine
- Started Docker Desktop; it failed on a stale socket (`%LOCALAPPDATA%\Docker\run\dockerInference`). Ran
  `llmdyno repair-docker`: moved `Docker\run` → `Docker\run.stale-20261129-184102` and
  `docker-secrets-engine` → `docker-secrets-engine.stale-20261129-184102`, restarted Docker. Nothing deleted.
- Installed LLMDyno 0.6.3 as a uv tool (`llmdyno` on PATH via `%USERPROFILE%\.local\bin`).
- Created `C:\LocalDA\llmdyno` (LLMDyno data folder); loaded LLMDyno's bundled sample results into it.
- Installed llama.cpp b12844 (CUDA 13) into `C:\LocalDA\llmdyno\bin\llama.cpp\b12844-cuda-13`.
- Installed uv-managed Python 3.12.12.
- Downloading GGUF models into `C:\LocalDA\llmdyno\models`: Qwen3.8-27B UD-IQ3_XXS (done, 10.2 GB),
  Qwen3.8-27B UD-Q2_K_XL, Qwen3.6-35B-A3B UD-IQ3_XXS.
- A first `llmdyno` call before `LLMDYNO_DATA` was set created an empty database under the Store Python's
  private folder (`…\Packages\PythonSoftwareFoundation.Python.3.12…\LocalCache\Local\LLMDyno\llmdyno.db`,
  573 KB). Unused; left in place.

### Project
- Created `.venv` (Python 3.12.12); installed `pbidriver` 0.3.1 and the `mcp` SDK.
- Added `scripts/inspect_mcp.py` (lists an MCP server's tools and their schema size).
- Added `ledger/` (this folder): README, REQUESTS, PLAN, ARCHITECTURE, DECISIONS, SYSTEM, MODEL_SELECTION,
  CHANGELOG, TESTS, OPEN_QUESTIONS.
