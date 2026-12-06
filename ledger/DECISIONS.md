# Decisions

Each record: the context, the options considered, the choice, and why. Status: `accepted` · `provisional`
(may change after measurement) · `superseded by D-nnn`.

---

## D-001 · LLMDyno is installed as an isolated tool, not into the project venv — accepted
2026-11-29

LLMDyno pins exact versions (fastapi 0.115.6, pydantic 2.10.4, uvicorn 0.34.0, httpx 0.28.1, sqlalchemy 2.0.36).
The app needs the MCP SDK and newer FastAPI. **Choice:** `uv tool install llmdyno`, driven through its CLI
(`llmdyno … --json`) and, where its Python internals are needed (llama-server arguments for a profile, harness
config files), through a helper run with LLMDyno's own interpreter. One source of truth, no dependency conflict.

## D-002 · The project runs on a uv-managed Python 3.12, not the Microsoft Store Python — accepted
2026-11-29

The Store Python redirects writes under `AppData\Local` into a package-private folder (LLMDyno's default data
folder landed in `…\Packages\PythonSoftwareFoundation…\LocalCache\Local\LLMDyno`). That is confusing for a vault,
caches and Docker bind mounts. **Choice:** `uv python install 3.12` + `uv venv --managed-python`.

## D-003 · Heavy data lives in `C:\LocalDA`; the project stays on H: — accepted
2026-11-29

H: had 6.6 GB free (19 GB after the user cleared space); one model is 10–13 GB. **Choice:** models, LLMDyno data
and llama.cpp go to `C:\LocalDA\llmdyno` via `LLMDYNO_DATA` set per command. No machine-wide environment variable
is changed. Docker Desktop's failure to start was fixed with `llmdyno repair-docker` (stale sockets moved to
`%LOCALAPPDATA%\Docker\run.stale-20261129-184102`), not a factory reset, so existing images were kept.

## D-004 · Shortlist of model configurations, from LLMDyno's fit projection — accepted
2026-11-29

LLMDyno's RTX 5080 sample ranks Qwen3.8-27B UD-Q3_K_XL @64k first among local models (90.9; 100% correct overall
and on the data task). On this desktop it projects to 14.8 GB against 13.3 GB free: **spill**. Projections
(`llmdyno estimate`, free VRAM 13.3 GB):

| Configuration | GPU need | Verdict | Est. tok/s | Sample score (all / data task) |
|---|---|---|---|---|
| Qwen3.8-27B UD-Q3_K_XL, 64k | 14.8 GB | spill | 47 | 90.9 / 88.5 |
| Qwen3.8-27B UD-Q3_K_XL, 32k | 13.7 GB | spill (by 76 MiB) | 47 | — |
| Qwen3.8-27B UD-IQ3_S, 48k | 13.2 GB | tight | 52 | — |
| **Qwen3.8-27B UD-IQ3_XXS, 64k** | 12.8 GB | fits (+0.8 GB) | 57 | 90.7 / 83.4 |
| **Qwen3.8-27B UD-Q2_K_XL, 64k** | 11.9 GB | fits (+1.7 GB) | 62 | 90.1 / 85.0 |
| Qwen3.6-35B-A3B MXFP4, experts of 22 layers on CPU | 11.8 GB | fits | 26 | 89.0 / 86.2 (measured at 75 tok/s with a free GPU) |
| **Qwen3.6-35B-A3B UD-IQ3_XXS, 48k** | ~13.2 GB | fits at 48k | ~290 est. / 163 measured | 86.6 / 84.9 |
| Gemma 4 26B-A4B UD-Q3_K_XL, 64k | 14.0 GB | spill | 244 | 87.2 / 80.8 |

**Choice:** benchmark the three in bold. The MoE with enough experts on the CPU to fit drops to ~26 tok/s, slower
than the dense 27B and no more accurate, so it is out. Power BI Desktop also takes VRAM while the agent works, so
headroom counts: the Q2_K_XL profile has the most.

## D-005 · Nothing from the existing Ollama library is used — accepted
2026-11-29

The 11 Ollama models are small or older general models (gemma3:12b, gpt-oss, uncensored fine-tunes). In LLMDyno's
data gpt-oss-20b scored 48.5 overall and **0% correct on the data task**; 12B-and-under models fail most agentic
work. llama.cpp through LLMDyno's profile gives exact control of context, KV cache and offload, which Ollama hides.

## D-006 · The agent runs inside an offline Docker sandbox; a host gateway does everything privileged — accepted
2026-11-29

"Agents should not be able to see the creds." Encrypting the vault is not enough on its own: on Windows anything
running as the user can decrypt DPAPI data, so an agent with a host shell could read the vault. **Choice:** the
harness, its shell and its Python run in a Linux container on an internal Docker network (no internet, no route
to the databases), with only the workspace folder mounted. A FastAPI gateway on the host holds the vault, the
database drivers, the DuckDB engine, Power BI and PowerPoint. The sandbox can reach exactly two things: the model,
and the gateway's agent API — which has no endpoint that returns a secret. This is LLMDyno's own run architecture
(internal network + proxy), so the model × harness scores LLMDyno measures are for the same setup.

Rejected: harness on the host with its shell disabled (safety depends on one config file; models work best with a
real shell and files); encrypt-only (does not stop an agent with a shell).

## D-007 · One analytics model: pull → SQLite cache → DuckDB — accepted
2026-11-29

DuckDB has live scanners for only some sources (Postgres, MySQL, SQLite, files), and attaching credentialed
databases inside the engine the agent sends SQL to would put secrets one query away. **Choice:** every source is
read by its native driver in the gateway (`da pull` — the agent's source-native SQL pushes filters down), the
result lands in the local cache, a SQLite database, with lineage and TTL in a catalog table. DuckDB attaches that
cache plus workspace files and does all cross-source work; it is locked to the workspace and holds no secrets.
Referencing a small remote table directly in `da sql` (`conn.schema.table`) auto-pulls it. Power BI tables join
the same way (pulled with DAX). Uniform across MySQL, PostgreSQL, SQL Server, Oracle, Cassandra, MongoDB, REST,
Excel, CSV, JSON and Power BI.

## D-008 · Tools are a CLI and Python module inside the sandbox, not 57 raw MCP tools — accepted
2026-11-29 · confirmed 2026-11-30

*Confirmed by use:* the end-to-end cases run entirely through `da` (T-019, T-034, T-035); the standing
instructions that describe it are about 1,850 tokens against roughly 36,000 for the raw tool schemas. The
"provisional" reservation below (native MCP tool calls) was not pursued; the gap is listed as G-3.

The two Power BI servers expose 57 tools ≈ 36k tokens of schema (SYSTEM.md). A 27B model at 3-bit quantisation
with a 64k window cannot carry that and still reason. **Choice:** the agent gets one command, `da` (and
`import da` in Python), with progressive help (`da --help`, `da guide <topic>`); the gateway talks MCP to the
Power BI Modeling MCP and drives pbidriver. Curated commands cover the common path (`da pbi new`, `da pbi table`,
`da pbi measure`, `da pbi visual`, `da pbi shot`, `da pbi read`); the long tail is reachable as
`da model call <tool> <json>` with `da model help <tool>`. Works with every harness (all have a shell), costs
almost no context, and mirrors pbidriver's own CLI-first design. Provisional: revisit if the chosen model handles
native MCP tool calls better; the gateway can expose the same registry over MCP.

## D-009 · Harness adapters, the LLM proxy and llama-server arguments come from LLMDyno — accepted
2026-11-29

LLMDyno already knows how to configure each harness for a llama.cpp endpoint, start llama-server for a profile,
and record a harness-neutral transcript (thinking, text, tool calls, tool results, tokens, speed) through its
proxy. **Choice:** the runtime reuses those: the chosen harness id and profile are config values, so the harness
can be swapped without code changes, and the Studio UI renders LLMDyno's transcript format — the same view for any
harness.

## D-010 · App stack: FastAPI backend; TypeScript + React + Tailwind CSS frontend — accepted
2026-11-29 · from R-004

Backend: FastAPI (two apps: UI API on 8790, agent API on 8791). Frontend: Vite + React + TypeScript + Tailwind,
built to static files served by the backend. Live updates over WebSocket.

## D-011 · Source connections are read-only unless the user says otherwise — accepted
2026-11-29

An analytics agent should not be able to change production data by accident. **Choice:** each connection has a
`mode` (`read` default, `write` opt-in). In `read` mode the gateway rejects anything that is not a single
read-only statement and opens read-only sessions where the database supports them. Error messages are scrubbed of
secret values before they reach the agent.

## D-083 · Built on LLMDyno 0.7's public API; 0.7 is required — accepted
2026-12-07 · R-031

LLMDyno 0.7 (2026-12-07) answered the findings U-1 … U-5 and U-8 … U-13 (OPEN_QUESTIONS): a public Python API with
its own version (`API_VERSION` 1.0), `Profile.launch_spec`, `session_keys`, `Provider.cloud_model`, `paths`,
`machine`, keys in the system's key store, adaptive thinking and effort in its proxy, history repair, trusted
networks, realistic speed projections, a llama.cpp architecture check.

**Choice:** the bridge (`llmdyno_helper.py`) keeps its actions and the answers the gateway reads, and goes through
`llmdyno.__all__` only; it refuses an LLMDyno whose API is not 1.x with "uv tool upgrade llmdyno". Removed: the
thinking detection of D-056 (name rules, a Models API call, a week's cache) and the dropping of the effort; the
patching of `llmdyno.secrets` with handed-over keys (now `session_keys`, keyed by provider id); the moving of a key
LLMDyno held in the clear into the vault (`provider_secret_take`: LLMDyno 0.7 keeps it in the Keychain or the
Secret Service, so it stays there and is used from there); the patching of `registry.auth_headers` (headers go to
LLMDyno with `Provider.update(headers=)`); the speed cap of R-023. The proxy is started with LLMDyno's environment
from the launch spec under the gateway's own values, so `ANTHROPIC_THINKING`, `EFFORT` and whatever a later LLMDyno
adds reach it. Kept: the vault for keys added in the Studio on macOS and Linux (D-058; the agent never sees a key
either way); `thinking.py`'s fixed instructions for an adaptive model (fewer refusals and retries) and its one
recovery (now behind LLMDyno's own). One internal call is left, isolated with a fallback: checking settings for a
model on disk before they are a profile (U-7, not in the public API).

Rejected: importing LLMDyno into the application's environment (0.7's dependency ranges allow it, but the separate
interpreter costs nothing and keeps either side's upgrades apart); keeping 0.6 working beside 0.7 (two code paths for
one user base on one PC and CI; an upgrade is one command and LLMDyno migrates its data folder).

Tharavu Labs 0.7.0 (minor: a set-up with LLMDyno 0.6 stops working until it is upgraded).

## D-082 · The README's badges; the version ones written at each release — accepted
2026-12-07 · R-030

**Choice:** both READMEs carry CI, release, PyPI, npm, docs, licence, Python, then platform and arch on a second
line, in the project's colours. The three version badges (release, PyPI, npm) are static addresses that name the
version; `scripts/release.py tag` writes them in `README.md` and `js/README.md` and `check --tag` refuses a mismatch.
Rejected: LLMDyno's dynamic ones (GitHub's release, PyPI's JSON, npm's): caches showed the previous version for
hours (0.5.0) and minutes (npm after 0.6.3). **arch** says x86-64 | Apple Silicon: CI runs the tests on x86-64
Linux and Windows and on Apple-Silicon macOS (macos-26-arm64), the real sandbox on an Intel Mac; ARM64 Linux and
Windows on ARM have never run, so they are not claimed. Python stays 3.12 | 3.13 (`requires-python >= 3.12`, the two
CI runs), not "3.11+".

**Documents before pushing** (the user's rule, R-030.2): a push carries the documents its change touches, checked by
searching them for the names of what changed.

## D-081 · The README per site; npm straight from GitHub; a rehearsal before every tag — accepted
2026-12-07 · R-027

**The CI badge.** It read "failing" though no test had failed: `cancel-in-progress` cancelled a run on `main` when
the next push came, and GitHub's badge shows the last run, cancelled, as failing. **Choice:** on `main` every run
goes to the end (`cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}`); pull requests still replace their
runs; a push that touches only `ledger/**` starts no CI and no real-model run.

**The README per site.** GitHub shows `README.md` with its relative links. PyPI shows the same text, rewritten
when the wheel is built (`hatch-fancy-pypi-readme`): pictures from raw.githubusercontent, the documents linked to
their pages on the website (new), folders as GitHub folders (new), other files on GitHub. npm shows `js/README.md`,
which is now a page of its own for someone who finds the package on npm: what Tharavu Labs is, what it needs
(Python through uv or pipx, Docker, LLMDyno, Node 20), `npx`, the client, badges and a picture, absolute links only.
Links named in words, not file names. PyPI and npm take a new README only with a new version.

**npm from GitHub.** The user chose direct publishing (asked; npm marks it "not recommended" against staged
publishing, where each version waits for approval with the security key). Trusted publisher on npmjs.com:
`speak2jerome/tharavu-labs`, `release.yml`, environment `npm`, *Allow npm publish* only (not dist-tag);
`NPM_PUBLISH=true`. 0.6.3 is the first version from CI, with provenance; the connection was validated by it.

**0.6.2 was burned.** Its release stopped at "Verify the wheel" on Linux: `tests/test_site.py` looked for
`scripts/build_site.py`, which is not beside an installed package (CI on `main` runs from a checkout and passed).
Nothing was published; a tag is never reused, so 0.6.3 carries 0.6.2. **From now on a tag is pushed only after CI
on `main` is green and a release rehearsal (`release.yml` by hand on `main`) has passed for that commit.**

## D-080 · The website: a static build of the repository's own documents, on GitHub Pages — accepted
2026-12-07 · R-025

**Choice:** `scripts/build_site.py` (about 550 lines, one dependency: `markdown`) turns `site/home.html` and the
documents (`docs/*.md`, `SECURITY.md`, `CHANGELOG.md`) into static pages; `.github/workflows/pages.yml` builds and
publishes it on every change to them. The documents stay the single source: the README and GitHub keep working, and
links written for GitHub are turned into site links (headings keep GitHub's ids). Rejected: a site generator (MkDocs,
Docusaurus, Astro): another toolchain and a second copy of the navigation for ten pages; the Studio's React app: it
needs JavaScript to show text, which search engines and AI crawlers read worst.

**Search (SEO):** a title, description, canonical address, Open Graph and Twitter card on every page; schema.org
JSON-LD (SoftwareApplication with version, price 0, licence and features; WebSite; Organization; FAQPage; TechArticle
and BreadcrumbList on documents); sitemap with each page's git date; 404 with `noindex`; pages readable without
JavaScript, one `<h1>` each, alt text on every picture. **AI assistants (AIO):** `llms.txt` (llmstxt.org form),
`llms-full.txt`, each document as Markdown with absolute links (`<link rel="alternate" type="text/markdown">`), and
eleven questions answered with the README's own facts, on the page and as FAQPage data (they must match). The build
checks every page and link and fails the workflow on a problem; `tests/test_site.py` runs it in CI.

**Limits, said plainly:** a project site lives at `speak2jerome.github.io/tharavu-labs/`; crawlers read `robots.txt`
only at the host's root, which belongs to a `speak2jerome.github.io` repository, so ours is informative and the
sitemap is found through the pages' links or by submitting it in Google Search Console / Bing Webmaster Tools (the
user's accounts; done on 2026-12-07, R-026: verified by a file for Google and a meta tag for Bing, both kept in the
repository, since removing either ends the verification). Nothing tracks visitors.

**npm (R-025.1):** published through Claude in Chrome: `npm login --auth-type=web` and `npm publish --auth-type=web`
in the Terminal panel, their pages opened in the user's Chrome, the user approving each with the security key. The
first publish got `409 Conflict`, the second went through; npm then showed a placeholder `0.0.0-stage` ("submitted
for review") for about three minutes before 0.6.1 appeared. The trusted publisher (23.6) waits for the next release:
an unused connection expires after two days (`docs/releasing.md`).

## D-079 · R-023 is released as 0.6.1; npm's first version is published from this PC — accepted
2026-12-06 · R-024

The user said yes to "bump to 0.7.0 and publish". 0.7.0 was my mistake: `main` was at 0.6.0, unreleased, so the
release was 0.6.0. Its run (tag `v0.6.0`, commit `f65c8fd`) stopped at the macOS check, before anything was
published: CI on `main` had been failing since R-023 (a macOS temporary folder refused as a system folder, a Windows
8.3 path in a test, the benchmark marking itself done before restarting the runtime), and I had tagged without
looking. **Choice:** fix the three, wait for CI green on every system, release **0.6.1** (a tag is never reused,
`docs/releasing.md`); the changelog marks 0.6.0 "tagged, not published". Rejected: deleting and re-pushing
`v0.6.0` (it changes a published tag). **From now on a tag is pushed only after CI on `main` is green for that
commit.**

npm: the package does not exist (removed 2026-12-01, L-11), and a trusted publisher can be added only to a package
that exists. **Choice:** publish the tarball the release workflow built and verified (`tharavu-labs-0.6.1.tgz`, from
the GitHub release) from this PC with `npm publish --access public`, after the user signs in to npm. That needs no
staged bootstrap copy (the cause of the lost day in R-015). The trusted publisher and `NPM_PUBLISH=true` can then be
set up for the next release, so later versions come from CI with provenance.

## D-078 · The first run: a few skippable steps; an installation from before counts as done — accepted
2026-12-06 · R-023 (Phase G)

Onboarding asks for the user's name, checks the computer, runs the quick fit, recommends a model and harness with the
reasons, lets any other be chosen, makes or picks the default folder, takes documents for the knowledge base, and
offers the full benchmark; every step can be skipped, and setup as a whole too. An installation that already has a
model and chats (this PC) is not sent through it; Settings › Interface › "Run setup again" brings it back. The
recommendation prefers a model already on the computer that fits, then the largest quantisation of LLMDyno's
recommended models that fits the card wholly at 64k; the harness is Pi (fastest in the benchmarks, the one the
Studio is tuned on).

## D-077 · Simple by default for a new user, everything for an existing one; Ctrl+K reaches anything — accepted
2026-12-06 · R-023 (Phase F)

The new look is glass over a soft backdrop, with WCAG AA contrast checked by a test over every text colour and
surface, short motion that reduced-motion switches off, and a choice of solid panels. "Anyone should be able to just
use it, advanced users should not miss any knob": simple mode shows Files, Knowledge, Models and Settings with the
rest one click away (More), Settings folds the specialist groups under Advanced with a search over all, and a command
palette reaches every panel, action and conversation. A first visit starts simple; a browser that has used the
Studio before keeps every panel.

## D-076 · The analyst changes what the user owns only with their approval — accepted
2026-12-06 · R-023 (Phase E)

From the chat the analyst can remember (as before), forget, propose definitions for the user's semantic layer and
their retirement, and add to or take out of the user's knowledge base. Forgetting a fact saved in another chat, adding
to or removing from the knowledge base, and changing the user's definitions each wait for the approval card; what the
analyst saved in the same chat it may take back. A guide (`da guide keeping`) says which goes where, and never to say
something is saved when no command saved it.

## D-075 · The knowledge base cuts by structure by default; other ways per collection and per document — accepted
2026-12-06 · R-023 (Phase D)

"Optimal" is the existing structure-aware cut sized for the embedder (about 900 characters for MiniLM, 1,800 for an
embedding endpoint); fixed windows, paragraphs, sections, pages and sentences are there for documents it does not
suit, with a preview before anything is kept and "cut again" for the documents already there. Search per collection:
meaning and words (as before), either alone, the number of results, the parts around a hit, a least similarity.

## D-074 · Ollama's models through a context copy; one model on the card — accepted
2026-12-06 · R-023 (Phase B)

Ollama serves 4,096 tokens unless told, and its OpenAI endpoint cannot be told per request, so a model is used through
a copy made with `/api/create` (`tharavu/<model>-<n>k`, `num_ctx` set, sharing the original's files); a model that
cannot call tools is refused. llama-server and Ollama do not share the 16 GB card: an Ollama chat puts llama-server's
model away first, and llama-server loading unloads the Studio's Ollama copies, never models the user loaded in Ollama
themselves. The library search reads ollama.com's pages from what is stable on them and says so when it cannot.

## D-073 · Folders as workspaces: the user's files stay the user's — accepted
2026-12-06 · R-023 (Phase A)

A workspace can be any folder; its files are the data wherever they are in it. In such a folder Tharavu writes only
`.tharavu/` (cache, uploads, notes) and `outputs/` (documents/ and pbi/ when used); forgetting it never deletes a file;
it can be opened read-only (only outputs/ and .tharavu/ writable). The analyst's instructions no longer go into the
workspace as AGENTS.md: they are written into the chat's home where each harness reads instructions for every folder
(Pi `~/.pi/agent/AGENTS.md`, OpenCode `~/.config/opencode/AGENTS.md`, Qwen Code `~/.qwen/QWEN.md`), so a user's own
AGENTS.md is left alone. Drive roots, the home folder itself, system folders and Tharavu's state are refused; a large
folder is read with limits and the usual ignores.

## D-072 · Qwen Code's own memory is off in the sandbox; the brakes read its result lines — accepted
2026-12-06 · R-022, T-067

Running the Studio's turns on Qwen Code showed three things the other harnesses do not do. After every turn it ran
a helper conversation that wrote notes of its own into the chat's home, and it put a reminder of them after every
tool result; the Studio has its memory (memory.py), so `memory.enableManagedAutoMemory` and `enableManagedAutoDream`
are set to false in the settings file LLMDyno writes for it (runtime.HARNESS_SETTINGS). Its results end with
"Error: (none)" and "Exit Code: 0", which the brakes counted as failures and stopped a turn after nine successful
commands of one kind: the failure pattern now leaves "(none)" alone and reads "Exit Code: [1-9]". The moving
reminder made the proxy flag every request as a rewritten history: the notice "Earlier messages were condensed" is
said only when more than two messages were replaced.

## D-071 · A harness per chat; one that joins part-way is handed the conversation as text — accepted
2026-12-06 · R-022, T-067

A chat has a harness as it has a model (None: the default). Only Pi, OpenCode and Qwen Code are offered
(config.CHAT_HARNESSES): the three the selection benchmarked and the Studio's own turns have now run on; LLMDyno's
others (Codex, Crush, Aider, mini-SWE-agent) are not offered until they have. A turn puts the sandbox on that
harness's image (built from LLMDyno's the first time, a few minutes, said in the chat); the model is not reloaded.
Each harness keeps its own history in the chat's home, so the Studio records which harness ran each turn
(`.turn/harnesses.json`), and a harness that has not seen some turns is given their questions and final answers with
the next message (not the commands and their output, which a harness cannot replay; the files are in the
workspace), and the chat says so. Coming back to a harness continues its own history plus what it missed. Chats
from before ran every turn on the default harness.

## D-070 · Qwen3.8-27B stays the Studio's model; Qwen 4 IQ4_XS did not pass the use cases — accepted
2026-12-06 · R-021.5, T-066

The user asked to switch to Qwen 4 IQ4_XS "if they pass". They did not: UC-21 gave a wrong fee income twice (no
`posted` filter), and the answers of UC-6 and UC-8 stated targets and monthly results that the data contradicts,
which no check caught. Qwen 4 was three times as fast (43 against 129 minutes for 23 cases) and passed everything
else when run again; speed does not make up for figures a reader would act on. The default model is the 27B again
(`tharavu use "DA Qwen3.8-27B IQ3_XXS 64k" --harness pi`). Qwen 4's profiles, its vision projector and llama.cpp
b13019 stay installed: it can be chosen for a chat, and looked at again when a later release or quantisation
comes out. The UC-6 check now counts `da pbi visual` calls, not the shell commands that hold them.

## D-069 · The Studio can answer the home network with no login, off by default; LLMDyno keeps its token — accepted
2026-12-06 · R-020, T-064

The Studio has no login, which is safe only because it answers 127.0.0.1 (and, opted in, the owner's Tailscale
devices). The user asked for every device on their home Wi-Fi, and then for no key or login.

**Choice.** A second opt-in, `lan_access` ("off" | "on"): when on, the server listens on 0.0.0.0 and answers a
request that names this machine by one of its own network addresses or names, with no login. Kept: a request
naming any other host is refused (DNS rebinding), and so is one whose Origin is another site, so a web page
elsewhere still cannot drive the Studio through a browser on the network; the agent API stays on the loopback.
Off by default, said in the setting, the command, the changelog and SECURITY.md: anyone on the network can use the
analyst and its data sources. A first version with an access key in a cookie was replaced before it shipped, at
the user's word.

**LLMDyno** has no mode without its token for other machines, and its token also stands between the network and
the cloud providers' keys and spend. Changing that is LLMDyno's own decision, not this project's; here it runs with
`--host 0.0.0.0` and the token travels inside the link (`/#token=…`, kept by the dashboard in the browser), given
as a QR code, so a device opens it once and is never asked.

**Firewall.** Two inbound rules, Private profile, local subnet, ports 8777 and 8790, rather than a rule for every
profile: on a public network nothing is let in.

## D-068 · The README's PyPI badge names the released version in its address — accepted
2026-12-02 · R-018, T-063

After 0.5.0 was published the README's badge (`img.shields.io/pypi/v/tharavu-labs`) still said v0.4.0 on GitHub
and on PyPI. shields.io answers with `max-age=21600`; GitHub's image proxy kept its copy for that long, and a purge
of that copy (`curl -X PURGE`, which GitHub documents) fetched v0.4.0 again from a shields.io edge that had not
expired either. Every release would show the previous version for up to six hours.

**Choice:** a static badge whose address names the version (`img.shields.io/badge/PyPI-v0.5.0-e8a15c`; a release
candidate is written `v0.6.0--rc.1`). A new version is a new address, so no cache has an old copy of it.
`release.py tag` writes it into the release commit next to the dated changelog, and `release.py check --tag` (the
release workflow's first job) refuses a README that names another version, so the README inside the published
package always names its own version.

**Rejected:** purging GitHub's proxy after each release (shown not to work while shields.io's edge is stale); a
query parameter per release on the dynamic badge (if anything asks for it before PyPI has the version, it caches the
old one for six hours under the new address); a badge from another service (the same caching). **Cost:** between
pushing the tag and PyPI publishing it (about fifteen minutes) GitHub's README names a version PyPI does not have
yet, and names it for good if the release fails; the next release corrects it.

## D-067 · The README positions the product and the manual lives in `docs/`; npm is opt-in for a release — accepted
2026-12-02 · R-017, T-062

The README had grown into the manual: 619 lines of panels, commands, settings, troubleshooting and test
instructions. On PyPI it is the project's page. Someone deciding whether Tharavu Labs is for them found no
sentence saying who it is for, and nothing on how it differs from the many other ways of putting AI on data.

**Choice.** The README answers four questions and stops: what it is and for whom (an analyst for sensitive data,
on your own computer); why it can be trusted with that (local first, secure by design, your own definitions);
how to start (LLMDyno sizing a model to the machine, four commands); and how it compares. Its status takes one
paragraph that names the main gap and points at the full list. Everything else moved unchanged into pages under
`docs/` (guide, models, platforms, troubleshooting, development, limitations), links rewritten for their new
place; `docs/models.md` gained a section on how LLMDyno decides whether a model fits.

**The comparison** is by kind of product, each named by examples, dated (December 2026), and says what each kind
does well and when it is the better choice. Products in this field change monthly, and a comparison that only
flatters is not believed.

**npm.** "Forget npm for now": the release workflow's npm job runs only when the repository variable
`NPM_PUBLISH` is `true`, and the GitHub release follows PyPI when npm is skipped. Rejected: deleting the npm job
(its set-up is written down and will be wanted), and letting it fail without stopping the release (every release
would carry a red job).

**PyPI** shows the README of a version and cannot be edited, so its page changes by releasing: 0.5.0, which was
ready and green on `main`.

## D-066 · The working name leaves the code; what an older installation has is still honoured or cleaned up — accepted
2026-12-01 · R-016, T-060

Until 0.5 the platform's working name, *Local DA*, was in 13 environment variables (`LOCALDA_*`), the names of its
containers, network, labels and sandbox image (`localda-…`), the name databases saw a connection by (`LocalDA`),
the Studio's browser storage (`localda.*`), the test databases and two scripts' default folder (`C:\LocalDA`).
README said so and called it invisible; it is not invisible to a DBA's session list, `docker ps`, or anyone
setting up a second installation, and it reads as a project nobody finished naming. Renaming outright would have
broken this PC (its scheduled task, its running containers holding the model port, its 30 GB model folder) and
any installation of 0.4.0.

| Where | Now | What an older installation keeps |
|---|---|---|
| Environment | `THARAVU_<NAME>`, read by `config.env()` | `LOCALDA_<NAME>` is read when the new one is not set; the scheduled task passes both on |
| Containers, network | `tharavu-agent`, `-llm`, `-edge`, `tharavu-internal`; label `org.tharavu.role` | `sandbox.remove_legacy()` removes `localda-agent`, `-llm`, `-edge` before the runtime starts, each only if it carries the old label of this platform, and the old network |
| Sandbox image | `tharavu-agent:<harness>-<version>` | the old image is re-tagged (seconds) instead of rebuilt (minutes), and its old name dropped |
| Databases | `application_name` / `appname` "Tharavu Labs" | – |
| The Studio's browser storage | `tharavu.*` | moved over once, before anything reads it (`ui/src/storage.ts`) |
| The vault | – | **unchanged:** the DPAPI entropy `localda-vault-v1` is part of every existing vault key; only its description changed |
| LLMDyno's folder | LLMDyno's own default for the system | `C:\LocalDA\llmdyno` is used where it exists (this PC) |
| Test databases | compose project `tharavu-testdbs`, admin passwords `Tharavu-…` | recreated on this PC and reloaded; the old ones removed after the new ones passed |

**Not changed:** the checkout's folder on this PC (`H:\Python\Local DA`, not in the repository) and the ledger,
which records history under the names it had.

## D-065 · A real model and the sandbox on a Mac in CI, in a workflow of their own — accepted
2026-12-01 · R-016, T-061

GitHub's machines have no GPU and its Macs no Docker, so until now no real model had answered on Linux or macOS
and the sandbox had never run on a Mac (G-32). Both can be had without a GPU and without Docker Desktop:

* **Linux:** a small model on the CPU. Qwen3-4B-Instruct-2507, Q4_K_M, 2.5 GB, Apache-2.0, not gated; LLMDyno's
  CPU build of llama.cpp. `scripts/real_model_check.py` writes a table of 48 orders into the workspace, asks for
  the number of orders and the total per region, and checks the answer against the table: the model must start,
  the harness must run in the sandbox on Docker Engine, a command must run there, and the figures must be right.
  The model files are cached between runs.
* **macOS:** an Intel runner (`macos-15-intel`), whose virtual machine can run another: Colima (a Linux VM, the
  way Docker Desktop has one) with Homebrew's docker and buildx, the home folder shared writable. The whole suite
  with a real harness in the real sandbox, as on Linux. Apple-silicon runners cannot run a VM inside theirs.

Kept in `.github/workflows/real.yml`, apart from `ci.yml`: a CPU model is slow (4 tokens a second) and a small
one can be wrong, and neither should turn the CI badge red. It runs on every push to `main`, on `try/…` branches,
by hand and weekly.

**What a small model is asked:** the question names the command to run (a pandas one-liner) and the model samples at
temperature 0. Left to itself the 4B model read the file and added 48 amounts in its head (all four totals wrong,
run 1); told to "use Python", it did so in one run of two (right in run 3, invented totals in run 5). A check that
passes or fails by the model's mood would be ignored. This one is about the chain: the model answers, the harness
runs a command in the sandbox, the result reaches the model and comes back right. The analyst's judgement is
what UC-1 … UC-27 test, with the large model.

**What the first runs found in the product (all fixed, each with a test):** on Linux the local model server was
ended seconds after loading (its tie to the Studio followed the thread that started it), so each turn loaded the
model again and a turn could get no answer; a turn whose requests all went unanswered showed as done with an
empty answer; and on a computer without a GPU the stall rule stopped a turn while the model was still reading.
None of the three can happen with the scripted stand-in model that `ci.yml` uses, and none on this PC's GPU.

**Still not shown:** a GPU model on Linux or macOS; Metal; Docker Desktop on a Mac (Colima is not it, though its
file sharing works the same way for the sandbox); a person.

## D-064 · Both indexes publish from the release workflow through trusted publishers; npm's package is made by staging a copy that is never released — accepted
2026-12-01 · R-015, T-059

PyPI registers a publisher for a project that does not exist yet (a "pending" publisher). npm does not: its trusted
publisher is set in a package's settings, so the package has to exist first. The ways to get there:

| Option | Against it |
|---|---|
| A granular token in the repository secret `NPM_TOKEN` | I may not handle a token or enter one anywhere; npm is withdrawing tokens that bypass 2FA from direct publishing (announced for January 2027) |
| The first version published by hand from this PC | it goes out before the verify jobs and without provenance; npm's command-line sign-in may not publish directly without the security key anyway |
| **`npm stage publish`** (npm 11.15 or later) | none found: it needs only a signed-in command line, makes the package with a public placeholder `0.0.0-stage`, and keeps the staged copy private until someone approves it |

**Choice:** the third, then the trusted publisher (GitHub Actions, `speak2jerome/tharavu-labs`, `release.yml`,
environment `npm`, *Allow npm publish* ticked: a configuration made after 2026-09-03 otherwise allows only staged
publishes), so that 0.4.0 is published by the workflow after the three verify jobs, with provenance. The user's
`llmdyno` and `pbidriver` came to npm the same way (both carry the `0.0.0-stage` placeholder). The workflow is
unchanged.

**What went wrong:** I staged 0.4.0 itself and then rejected the staged copy, so that the workflow could publish
that version. It was the package's only version: npm removed the package, its trusted publisher with it, and
refuses the name to everyone for 24 hours. The way that works is to stage a version no release uses
(`0.4.0-bootstrap.0`, under the tag `bootstrap`) and to reject it only after a real version is out.
`docs/releasing.md` now says so, with a warning.

## D-063 · What the CI runs on three systems found is fixed in the product, not in the workflow — accepted
2026-12-01 · R-014.1, T-056

The first runs on hosted Linux, Windows and macOS failed for reasons that were all real defects somebody installing
the package would have met. Each got a change in the product and a test that fails without it; none was made to
pass by changing what the workflow asks.

| Found on | What happened | Changed |
|---|---|---|
| every fresh installation (found by `scripts/smoke.py` on this PC against an empty home, while the install job was being written) | the server crashed three seconds after starting when no model was chosen yet (a quote in the wrong place in a line it prints; introduced the evening before) | the line; `tests/test_fresh_start.py` starts a new installation and waits for the Studio |
| Linux, Docker Engine | `docker run --cpus 12` is refused on a four-core machine | D-059 |
| Linux, Docker Engine | the agent could not write to its workspace or its home | D-059 |
| Linux | a provider's key was readable in LLMDyno's `secrets.json` | D-058 |
| Linux, npm installed globally | the launcher found its own `tharavu` command, ran it as "the installed tharavu", which found it again: a storm of processes until the runner was shut down | the npm package's only command is `tharavu-labs`; the launcher looks through the PATH itself, leaves out anything that is itself (a link to its file, or npm's few lines that start it), and whatever it starts carries a mark that stops a second launcher from looking again |
| macOS without Docker | the keeper waited two and a half minutes for Docker before starting the Studio (`open -ga Docker` found no such application; the wait came anyway), so the Studio started at sign-in was late by that much and the test gave up | no `docker` command: nothing is tried; a start command that fails (`open`, `colima`, `systemctl`) is not waited for |
| Linux, a fast machine | a limit was reached, the analyst wrapped up at once, and the turn ended before the once-a-second look at what the watchdog had to tell the user: the turn stopped and nothing said why | the watchdog's notices are read once more when the harness has ended |
| Linux, by chance (one run in sixteen) | `da kb read b.md` returned `a.md`: the name asked for was compared with the end of the file name the library stores a document under, which is its id, and that id ended in "b" | a path is matched by whole names |
| all | the suite needed demo data that only existed on the machine it was written on | the test session generates it when it is absent |

Two changes were made on a wrong guess and kept because they are right anyway: `autostart.install()` clears an
earlier "stay stopped" before installing (suspected as the cause of the Mac's late start; the cause was the wait
for Docker), and `tharavu start` starts this installation's keeper directly when the system's start-at-sign-in
entry belongs to another installation and brings nothing up in 20 s (met on this PC while testing beside the
user's own installation, not in CI).

In the workflows themselves, four mistakes of mine: `uv pip install --system` on a Python the system manages; an
action version that has no moving tag; a test that needed a git identity; and `npm install js/x.tgz`, which npm
reads as the GitHub repository `js/x.tgz` (the same mistake sat in the release workflow's publish step, found by
reading it and proven with `npm publish --dry-run`; a rehearsal now runs that dry run).

* **Rejected:** marking the failing steps as allowed to fail, or skipping them on the system that failed. A step
  that cannot run on a hosted machine (a GPU model, Power BI Desktop, Microsoft Office, the six demo databases)
  is left out by a marker and named in the workflow's header, so what is not tested is written down.
* **What a hosted machine cannot show:** a turn with a real model on a Mac or on Linux, and the sandbox on a Mac
  (the hosted Macs have no Docker). Those stay open (G-32).

## D-062 · The logo is the user's choice, and everything else is cut from that one picture — accepted
2026-12-01 · R-014.7

Asked for: a logo made with ChatGPT through the browser, for an open-source project. The first proposal (a flask,
indigo and amber) was "too simple, with not so good color combination"; the second set was modern but blue-violet,
and the Studio is orange, yellow and brown. The third set was made in the Studio's own palette and the user chose
option A.

* **Choice:** `docs/brand/logo-source.png` is the picture as chosen. `scripts/brand_assets.py` cuts everything else
  from it: the mark at 512 … 32 px, `favicon.ico`, the Studio's `favicon.png` and header logo, and a 1280×640 social
  card. Nothing is redrawn by hand, so a new source picture replaces all of them in one run.
* It is in the Studio's header and browser tab, at the top of both READMEs (with absolute links for the package
  pages, which do not resolve relative ones) and in `docs/brand/README.md`, which says what may be done with it.
* **Not done:** a vector version. The source is a raster picture from an image model; tracing it would be a redraw.

## D-061 · macOS and Docker Engine are tested by GitHub's machines on every push; a release publishes only what was installed and run on all three systems — accepted
2026-12-01 · R-014.1, R-014.5, R-014.6

There is one computer here and it runs Windows. "Test it on macOS and on Docker Engine for Linux" can only be met
by machines that are those systems.

* **CI (`.github/workflows/ci.yml`), on every push and pull request:** one version everywhere (D-060); the Studio's
  tests and build and the npm package's tests; the Python tests on Ubuntu (3.12 and 3.13), Windows and macOS; the
  whole suite on Ubuntu with Docker Engine and LLMDyno, a real harness in the real sandbox against a stand-in for
  the model; the wheel, source archive and npm tarball built and their contents checked; then, on each of the three
  systems, the wheel installed with nothing from the checkout and `scripts/smoke.py` run against it: start, the
  Studio served, a vault whose key is kept by that system (DPAPI, the Keychain, the keyring), stop, start at
  sign-in the way that system does it (a scheduled task, a launchd agent, a systemd user unit), and the npm
  package starting the same program.
* **Release (`.github/workflows/release.yml`), on a tag `v<version>`:** the tag must match the version in all five
  places and the changelog must have that section; the packages are built once; those exact files are installed
  and smoke-tested on the three systems; only then are they published to PyPI and npm, and a GitHub release is
  made with the changelog section as its text. A release candidate goes out as a pre-release (npm tag `next`).
  Run by hand (`workflow_dispatch`) it does everything except publish: a rehearsal.
* **No stored passwords.** PyPI by trusted publishing (the workflow's identity, environment `pypi`); npm by
  trusted publishing or, until that is set up, a token in the environment `npm`. Both environments can require a
  person's approval. Setting up the two publishers needs the owner's accounts: `docs/releasing.md` lists the steps.
* **Action versions are named exactly where a moving tag does not exist** (`astral-sh/setup-uv@v10.4.0`); Dependabot
  proposes updates weekly for actions, Python and npm.
* **Rejected:** a self-hosted runner on the user's PC for the GPU and Power BI cases (a public repository must not
  run pull requests' code on someone's own machine); publishing from a laptop (nothing proves what was uploaded
  is what was tested).

## D-060 · One version number, written in five places, moved by one script — accepted
2026-12-01 · R-014.6

The version was in `da_server/__init__.py`, two `package.json` files and their lock files, and in prose. They had
already drifted once.

* **Choice:** semantic versioning, `MAJOR.MINOR.PATCH`, release candidates `-rc.N` (written `rcN` for Python, as
  PEP 440 wants). While the major is 0 a minor may break things and says so. The Python package and the npm package
  always carry the same version and are released together.
* `scripts/release.py`: `show`, `check [--tag]`, `sync`, `bump patch|minor|major|rc|release|<version>`, `notes`
  (that version's changelog section), `tag [--push]` (dates the section, commits, tags). It reads and writes this
  repository and runs git; it talks to no package index.
* `CHANGELOG.md` has one section per version, `## x.y.z — unreleased` until the day it is tagged. `check` fails when
  the section is missing, so a version cannot be released without saying what changed.
* **A release is a tag on `main`; pushing the tag is what publishes** (D-061). Nothing else does.
* **Rejected:** deriving the version from git tags at build time (the Studio shows its version, and an installation
  from a source archive has no tags); a release bot that writes the changelog from commit messages (the changelog
  is written for the person who uses the program, the commits are not).

## D-059 · With Docker Engine on Linux the sandbox runs as the person who runs the Studio, and never asks for more than Docker has — accepted
2026-12-01 · R-014.1, found by CI (T-056)

Two things that Docker Desktop hides and Docker Engine does not.

* **Who writes.** Docker Desktop passes a mounted folder through a file-sharing layer: whatever the container's user
  is, it may write, and the files belong to the folder's owner. Docker Engine mounts the folder as it is. The
  sandbox runs with every capability dropped, and without them the container's root may not write into a folder
  that belongs to someone else: every turn ended with `EACCES: mkdir /sessions/<chat>/sessions`. **Choice:** with
  Docker Engine on Linux the agent's container and the two proxies run as the Studio's own user (`--user uid:gid`),
  with a name and a home given in the environment for programs that ask. What the analyst writes is then the
  user's to open, change and delete. Rootless Docker and Docker Desktop for Linux already behave that way and are
  left alone; `THARAVU_SANDBOX_USER` overrides (`uid:gid`, or `image`).
  **Rejected:** giving the container back the capability to override file permissions (it would write, as root,
  files the user cannot change, and it weakens the sandbox); making the workspace writable by everyone.
* **How much.** The settings ask for 16 GB and 12 CPUs. Docker Engine refuses a container that asks for more CPUs
  than the machine has. **Choice:** `sandbox.limits()` takes the settings and never more than `docker info` reports
  (CPUs as they are, memory at most nine tenths).

## D-058 · On macOS and Linux a model provider's key is kept in the vault, not by LLMDyno — accepted
2026-12-01 · the standing rule that keys are stored encrypted; found by CI (T-056)

A test that looks for a provider's key in every file LLMDyno writes passed on Windows and failed on Linux:
`secrets.json` held the key as it is. LLMDyno encrypts with Windows DPAPI and has nothing of the kind elsewhere
(the file is readable by its owner only, which is not encryption).

* **Choice:** where LLMDyno would write the key in the clear (every system but Windows), Tharavu Labs keeps it:
  `state/vault/kept.json`, AES-256-GCM like the connections' credentials, the vault's own key in the Keychain or
  the keyring. LLMDyno is told nothing. The one short-lived process that asks LLMDyno how to run a model is handed
  the keys on its standard input (`_keys`) and puts them where LLMDyno looks, in memory, for that one call: never
  on a command line, in the environment or on disk.
* A key LLMDyno already holds (added there directly, or before this rule) is moved into the vault the first time
  the Studio lists its providers, and removed from LLMDyno's file.
* Windows is unchanged: DPAPI, by LLMDyno.
* **What it costs:** on macOS and Linux, LLMDyno's own app and command line no longer see a key that was added
  through Tharavu Labs (G-33). Its budget ledgers are still shared.
* **Rejected:** teaching LLMDyno to use the Keychain and the keyring (the right place for it, and proposed upstream
  in OPEN_QUESTIONS; it would not protect anyone on the released LLMDyno); leaving it as it is and documenting it
  (the user's rule is that stored keys are encrypted).

## D-057 · A provider can be sent headers that are not keys — accepted
2026-12-01 · R-014.4

The first Anthropic key was one that works across an organisation's workspaces, and the API answered 400: such a
key must say which workspace it means, in a header (`anthropic-workspace-id`). There was nowhere to put one.

* **Choice:** a provider has optional extra headers, stored with the provider's other settings (not in the vault:
  they are not secrets) and sent by the proxy with every request beside the key. The provider's form in the Studio,
  `tharavu provider header <provider> k=v`, and `headers` in the API. A header named like a credential
  (`authorization`, `x-api-key`, anything ending in `-key`, `-token` or `-secret`), or whose value has the shape of
  a key, is refused: a key belongs in the key field, where it is encrypted and never shown again. At most eight.
* When a provider's test fails with that error, the hint says which header is missing and where to find its value.
* The user then replaced the key with one that belongs to a single workspace, so the tests ran without the header;
  the feature stays, tested against the stand-in.

## D-056 · Claude's current models think adaptively, and a chat on a model that signs its reasoning keeps the instructions it began with — accepted
2026-12-01 · R-014.4, from the first real runs (T-053)

Two refusals from the real API that no stand-in had produced.

* **`thinking.type.enabled` is not supported.** Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5 take no reasoning budget;
  they decide themselves how much to think. LLMDyno's profile for them asked for a budget. **Choice:** before a
  model is described to the harness, the provider's own list of models is asked whether it takes a budget (the
  answer is kept for a week); where that cannot be asked, the model's name decides. For such a model no reasoning
  setting is sent at all. **Not done:** passing the effort setting (low … max) to these models; the harness cannot
  write it yet (G-34).
* **`Invalid signature in thinking block … The system prompt differs`.** These models sign each piece of reasoning,
  and the signature covers the system prompt, the tools and every message before it. The standing instructions
  (AGENTS.md) are the system prompt and were written afresh before every turn: one definition saved mid-chat, and
  the next message was refused (UC-18 on Opus, 12 of 14). **Choice** (`da_server/thinking.py`): for a model that
  signs its reasoning, a chat's standing instructions stay as they were when the model first read them; what has
  changed since is added to the end of the user's next message as a note. If a history is refused all the same,
  the signed blocks are taken out of the harness's stored history and the message is sent once more: what was said
  and done stays, only the model's private notes go.
* **A turn whose every request the provider refused now ends as an error, in the provider's words.** It ended as
  "done" with an empty answer.
* Models that do not sign their reasoning (the local model, OpenAI's) are untouched: their instructions are written
  afresh each turn, as before.
* **Rejected:** never changing the instructions for any model (the local model is the default and benefits from
  fresh instructions every turn); dropping all reasoning from every history (it is what makes these models good
  at long tool-using work).

## D-055 · A column is a key only if it is still unique once cleaned; profiles carry a version — accepted
2026-11-30 · from the first run of UC-21 (T-050)

The branch master lists nine branches twice, an old row beside the new one, each time spelled differently
(`BR014`, ` br014 `). Measured as written, `branch_code` had 66 different values in 66 rows, so the profile called it
"unique, never null (a possible key)", and separately "untidy: stray spaces, case variants". The analyst did what the
page said: cleaned the key, joined, and counted those nine branches' fees twice. Every regional figure in the
workbook was wrong and nothing in the result said so.

* **Choice:** for a text column, "unique" is measured on the cleaned value (trimmed, case-folded). A column whose
  values are all different as written but not once cleaned is flagged "N row(s) repeat a key that another row has",
  and the data map says "the same key on more than one row … keep one row per key before anything joins to it (or
  the other table's rows are counted twice)". The same flag is raised for a table with no key at all whose first
  column named like one (`…_code`, `…_id`) is nearly unique.
* **Not flagged:** a foreign key in a table of facts (it repeats by nature; the table has its own key) and
  categories. A false warning there would have the analyst remove rows that belong.
* **Profiles carry a version** (`PROFILE_VERSION`, now 2). A stored profile from before is made again the next time
  it is needed or by the background pass after start, so an existing installation learns this without anyone
  refreshing anything. **Rejected:** deleting all profiles on upgrade (remote tables would all be read again at once).
* **What it does not solve:** which of the repeated rows is the right one. The map says there is a choice to make;
  the analyst makes it (both models that met it chose the latest `updated_on`) and says so in its answer. Writing the
  rule down once as a dataset in the semantic layer (as UC-18 does) is the lasting answer.

## D-054 · A provider's key comes from a file or the environment, never through a conversation — accepted
2026-11-30 · from R-013

The user put an OpenAI key in a file in the project folder and asked for cloud models to be tested with it. An
assistant that opens that file has the key in its conversation, its logs and whatever it writes next.

* **Choice:** `tharavu provider add <vendor> --key-file <file> [--key-name NAME]` (or `--key-env NAME`): the program
  reads the file (`NAME = value` lines, an `.env` or `.ini`, or a file holding only the key), hands the key to the
  running Studio over the loopback (or to LLMDyno's store when the Studio is not running) and prints the provider's
  name and budget. With it `provider test / models / key / budget` and `model add / list`, so the whole set-up can be
  done without the Studio's form. Nothing prints a key; `tharavu provider` shows "key stored".
* `Keys/`, `.env*` and `*.pem` are git-ignored. The file was never tracked.
* **The $3:** it is the provider's budget, enforced by the proxy that holds the ledger (requests are refused beyond
  it), not a promise to be careful. The tests themselves cost about a cent.
* **Prices** were taken from OpenAI's pricing page on the day and typed in with the model, because a model that has no
  price is not counted and no limit applies to it. The command says so loudly when a model is added without one.
* **Rejected:** reading the key in a script of mine and posting it (the key would have been in a command line or a
  scratch file); asking the user to paste it into the Studio (they had already said where it is).
* **Left as it is:** the provider stays configured with its $3 budget and GPT-6 Luna stays in the model list; the
  default model is still the local one. The key file is no longer needed by anything (L-7).

## D-053 · The standing instructions may be 7,800 characters, up from 7,400 — accepted
2026-11-30 · from R-011.9, R-011.10

The page the analyst reads on every turn had a budget of 7,400 characters (about 1,850 tokens), enforced by a
test. R-011 added four things it can do. **Choice:** two of them get a row in the routing table (a long document,
a workbook), because nothing else on the page would lead to them: +400 characters, about 100 tokens a turn. The
other two do not: the semantic layer and the knowledge base explain themselves in their own sections, which are
only present in chats that carry them (D-045, D-044). **Rejected:** a row for everything (8,300 characters, and
two rows that are noise in a chat with no definitions and no documents); no rows at all (the first real turn
would have written a "report" as one Markdown file).

## D-052 · One wheel, an npm client and launcher; publishing is the user's step — accepted
2026-11-30 · from R-011.6

Asked for: "a python and node library itself and opensource it, just like llm dyno".

* **Python:** one distribution, `tharavu-labs`, with three top-level packages as they are in the repository:
  `da_server` (the gateway), `da_client` (the sandbox's `da`, mounted into the container), `tharavu_labs` (the
  public surface: `sdk`, `testing`, `client`, and the `tharavu` command). The Studio's built pages and the
  sandbox's Dockerfile travel inside `da_server/_assets`. **Rejected:** renaming `da_server` to live under
  `tharavu_labs`: every import, entry point and the running installation would change for a name nobody types.
* **Drivers:** the ones with a ready-made build for every system are dependencies (PyMySQL, psycopg, oracledb,
  PyMongo); SQL Server and Cassandra are extras (`[mssql]`, `[cassandra]`, `[sources]`), and a connection that
  needs a missing one says which `pip install` gets it. **Why:** one driver without a wheel must not make
  `pip install tharavu-labs` fail on a Mac.
* **Node:** `tharavu-labs` on npm is a typed client for the Studio's API (no dependencies) and `npx tharavu-labs`,
  which runs the Python command with whatever is there (an installed `tharavu`, `uvx`, `pipx`) and installs nothing
  behind the user's back. **Rejected:** bundling a Python runtime in the npm package (hundreds of megabytes, and a
  second place to update); re-implementing the server in Node.
* **Open source:** MIT, like LLMDyno, with NOTICE, SECURITY, CONTRIBUTING, a code of conduct, CI on three systems
  and a release workflow for tagged versions. **Not done, on purpose:** making the repository public and publishing
  to PyPI and npm. Those cannot be taken back, and the repository's history holds this machine's name and tailnet
  address (OPEN_QUESTIONS L-2): the user decides how to publish (as is, scrubbed, or a fresh export).
* **Proof it is self-contained:** the wheel is installed into a clean Linux container and the test suite is run
  there against the installed package, with no checkout on the path (T-046).

## D-051 · Long documents and workbooks are built from what the analyst writes, by generators — accepted
2026-11-30 · from R-011.9, R-011.10

The same choice as for decks (D-012), for the same reason: a model writing python-docx or openpyxl by hand gets
the mechanics wrong in ways it cannot see.

* **A document** is a folder: an outline (`document.json`) and one Markdown file per section. The analyst writes
  and rewrites a section at a time, so a 40-page report never has to fit in one answer or one context. The
  generator numbers headings, figures and tables, resolves cross-references (`@fig:…`, `@tbl:…`, `@sec:…`),
  fills values (`{{var|fmt}}`), and produces Word, HTML and PDF. `da document check` says what is missing before
  anything is built. **Rejected:** one long Markdown file converted with pandoc (no way to work on a part, no
  checks, another program to install).
* **A workbook** is a JSON spec: sheets, tables loaded from SQL, formulas, named cells, charts, formats. Formulas
  stay formulas (the point of "with calculations"), written with table references that the builder turns into
  plain ranges every spreadsheet program reads the same way. After building, the formulas are calculated (Excel,
  else LibreOffice, else a Python evaluator) and every cell that came out as an error is reported.
  **Rejected:** writing values instead of formulas (not what was asked); trusting formulas unchecked (a `#REF!`
  the analyst never sees).

## D-050 · Models are LLMDyno profiles; a provider's key lives in the proxy and nowhere else — accepted
2026-11-30 · from R-012

Asked for: cloud models through provider APIs, configurable in the Studio, and local models chosen and tuned
there "instead of doing everything manually".

* **Where models live.** LLMDyno already has providers with encrypted keys, budgets and price look-up, model
  profiles with launch settings, a Hugging Face search with a will-it-fit estimate, and a proxy that puts the key
  on outgoing requests and enforces budgets. `models.py` is a front end to that, through a helper run under
  LLMDyno's interpreter. **Rejected:** LiteLLM inside the gateway (the key would then live in the process that
  also talks to the agent); a second store of our own (two places for one truth).
* **Where a key goes** (the standing requirement: agents must not be able to see credentials). Studio → gateway
  → LLMDyno's store, encrypted. For a turn on a cloud model: LLMDyno → gateway → the environment of the *proxy
  container*, through a file deleted at once, never a command line. The agent's sandbox keeps a placeholder. Every
  key that passes through the gateway is added to the scrubber. Proven by looking for the key everywhere it must
  not be (T-044).
* **A chat's model.** A chat runs on the default model or one of its own; before a turn the runtime loads a local
  model or points the proxy at a provider. A local model stays loaded while another chat uses a cloud one. A
  changed key, price or setting takes effect with the next message (a change counter), a Vertex AI token is
  renewed before it expires.
* **Limits on spend, in three places, because each catches what the others cannot.** Per provider and per day:
  ledgers the proxy enforces (it refuses the request; nothing is spent). Per request: the watchdog, which tells
  the analyst to wrap up and stops the turn at one and a half times the limit. A turn does not start when a
  limit is already reached. A model with no price is not counted and not limited, and the Studio says so.
* **Bedrock, Azure Foundry, Vertex AI** through their OpenAI-compatible endpoints, as presets that build the
  address from a resource, region or project. **Why not their native SDKs:** three more credential schemes in a
  place that must stay small; a LiteLLM proxy remains the route for IAM signing.
* **Side calls** (sizing a request, summaries, reading an image) go to whatever answers the chat: straight to
  the local model server, or through the proxy for a cloud model, and with Anthropic's own SDK when the model is
  a Claude model on Anthropic's API.
* **Said in the Studio:** with a cloud model the conversation and the data the analyst reads leave the computer.

## D-049 · Other systems: one module for what differs, and fallbacks that say what they are — accepted
2026-11-30 · from R-011.3

Asked for: macOS and Linux; "powerbi would not work, but add proper fallback for those too".

* **`hostos.py`** holds every difference: a child tied to its parent (job object / PR_SET_PDEATHSIG / a watcher
  process), the one-instance lock, the time zone given to the sandbox, where the sandbox reaches this computer
  (the loopback with Docker Desktop; the bridge's gateway with Docker Engine on Linux, never 0.0.0.0), starting
  Docker. Nothing imports a Windows-only module at import time.
* **The vault's key** is kept by the system for the user: DPAPI, the macOS Keychain, the Secret Service keyring.
  Where there is no keyring (a server, a container) it is a file only the user can read. That is weaker, and it
  is said wherever the vault describes itself. **Rejected:** asking for a passphrase at every start (the Studio
  starts unattended); refusing to run without a keyring.
* **Power BI.** Building, refreshing and drawing a report need Power BI Desktop, which is a Windows program.
  Reading does not: `pbi_offline.py` answers the same `da pbi` commands from the report's file (pages, visuals,
  model, stored rows as `pbi.<Table>`), measures come in through the semantic layer, and what cannot be done says
  so with what to build instead (a workbook, a document, a deck). The guides the analyst reads are rewritten so
  that it is never sent to a command that cannot work. **Rejected:** writing a `.pbip` project by hand for
  opening on Windows later: it could not be tested where it is written, so it would be a guess presented as a
  deliverable.
* **Office.** Word, Excel and PowerPoint through COM where they are; LibreOffice otherwise; without either the
  files are still written and the answer says what was not made.
* **Keeping it running:** the keeper is the same program everywhere; what starts it is the system's own
  scheduler (a scheduled task, a launchd agent, a systemd user unit).
* **What was run where:** everything on Windows; the test suite from the installed wheel in a Linux container;
  nothing on macOS, and not the sandbox itself on Docker Engine (OPEN_QUESTIONS G-21).

## D-048 · Plugins: code the user chose, and nothing runs until it is switched on — accepted
2026-11-30 · from R-011.4, R-011.5

A plugin adds source types (the connector SDK), `da` commands, analysis recipes for the sandbox, guides and
routing rows, deck themes, and a hook when a turn ends. It is a folder (`plugins/<id>/plugin.py`) or an installed
package (entry-point group `tharavu_labs.plugins`), written against `tharavu_labs.sdk`.

* **A plugin runs inside the gateway**, with its rights: it could read the vault. So discovery never imports
  anything. The user switches a plugin on, in the Studio or with `tharavu plugins enable`; the code's fingerprint
  is recorded; a plugin whose code changed is held back until it is switched on again. Nothing is ever loaded
  from a workspace, so the agent cannot install or change one.
* **Recipes for the sandbox** are copied by the gateway into a folder mounted read-only: the agent can run them,
  not edit them.
* `tharavu_labs.testing.check_connector` runs a connector against the contract (read-only, typed errors, no
  secret in any output) before the analyst ever uses it.
* **Rejected:** running plugins in a sandbox of their own (a connector needs the network and the credentials: a
  sandbox that grants both protects nothing); loading every installed plugin automatically.

## D-047 · Decks: the model chooses the design, the generator keeps it legible — accepted
2026-11-30 · from R-011.11

"All ppts look more or less the same": there was one look. **Choice:** give the model real choices and make the
bad ones impossible rather than forbidden. Thirteen themes and custom ones (any palette, checked for contrast and
corrected where a pairing would be unreadable); style knobs (header, cover, section, cards, alignment, corner
radius); several layouts per slide type; eight more slide types; and free-form slides on a 12 × 8 grid for
anything else. Text is fitted to its box with per-typeface widths; `da deck check` reports what would overflow.
The guide leads with choosing a design for the audience. **Rejected:** letting it write python-pptx (D-012);
templates only (still the same deck, in more colours). Verified by rendering through PowerPoint and looking.

## D-046 · An attached file is given in the form that suits it — accepted
2026-11-30 · from R-011.8

A file attached to a message lands in `uploads/` of the chat's workspace, and the message tells the analyst
what it is and how to read it: a table becomes a table (`files.<name>`); a short text is given in full; a long
document is cut into parts and indexed, and the analyst searches it (`da kb search`) instead of having it
poured into its context; a picture is looked at. The threshold (6,000 characters) is a setting.
**Rejected:** always indexing (a two-line note should not need a search); always inlining (the request said why).

## D-045 · The semantic layer: definitions the analyst calls, in two spaces, every change a version — accepted
2026-11-30 · from R-011.1

Asked for: "an place where data analyst can add business logics, calculations and everything the llm can call
and use rather than assuming with versioning", maintainable by the model too, in "two seperate spaces".

* **Five kinds:** metric (an aggregate over a dataset, or a formula over metrics), dimension, dataset (a table,
  how it joins), calculation (a per-row formula, callable in SQL), rule (in words).
* **The analyst calls it:** `da sem query <metrics> --by <dimensions>` compiles to one SQL statement across
  datasets and joins. It never has to re-derive a formula, and the SQL is shown.
* **Two spaces:** the user's and the model's. The user's wins where names are the same; a model's definition can
  be adopted. In a chat the model writes to its own space, or proposes a change to the user's through an approval.
* **Versions:** every change is kept with who, when, why and what changed; any version can be restored.
* **Power BI as a semantic layer:** a model's tables, columns, relationships and measures are imported; simple
  DAX is turned into SQL (and marked as translated), the rest is kept as DAX and computed through Power BI when
  the report is open. A measure that could not be translated is never guessed at.
* **Per chat:** which spaces and subject areas a chat sees is chosen when it starts.
* **Rejected:** adopting dbt's or Cube's format (a second toolchain and a server for what is a table of
  definitions); free-text "business rules" in memory only (nothing to call, nothing to version).

## D-044 · Documents as vectors: Chroma with a small local model, and exact words as well — accepted
2026-11-30 · from R-011.2, R-011.8

* **Store:** Chroma, as asked, embedded and on disk, telemetry off; a built-in store (SQLite and numpy) where
  Chroma is not installed. A collection records which store and which embedder made it.
* **Embedder:** all-MiniLM-L6-v2 as ONNX on the CPU (79 MB, fetched once), so nothing leaves the computer and the
  GPU stays with the analyst's model. Fallbacks: a hashing embedder that needs no model at all, or an
  OpenAI-compatible embeddings server the user names.
* **Search is hybrid:** vectors for meaning and full-text for exact words (a product code, a clause number),
  fused by rank. **Why:** small embedding models miss exactly the tokens analysts search for.
* **Parts keep their place:** page and heading travel with each part; a heading is never separated from the text
  under it; an answer can say which document and page it came from.
* **Per chat:** the collections a chat may search are chosen when it starts.

## D-043 · A home folder, several workspaces, and a chat belongs to one — accepted
2026-11-30 · from R-011.7

Until now there was one workspace and every chat saw it. Asked for: a new chat can start with a new workspace,
and chooses what it carries over.

* **A workspace is a folder** (data, uploads, cache, outputs, documents, notes). The registry is a file; the
  first workspace is "main" and stays where it was.
* **What is per workspace:** the files, the cache database, attachments. **What is shared and chosen per chat:**
  sources, memory, the knowledge base, the semantic layer, the model.
* **Isolation is physical:** the sandbox mounts one workspace, and is started again on the chat's workspace when
  it differs (a second or two). The analyst cannot see another workspace's files, because they are not there.
  **Rejected:** mounting all workspaces and telling the analyst which folder is its own (a rule, not a wall).
* **`config.WORKSPACE` is resolved on every access:** the chat whose turn is running, or the workspace the Studio
  named in its request. Nothing caches it.
* **Home:** run from a checkout, everything stays in the checkout (nothing moves for the existing installation);
  installed as a package it is `~/TharavuLabs`, or `THARAVU_HOME`.
* **Starting a chat:** a dialog with a tick for each of workspace, memory, knowledge base and semantic layer,
  and under each one which; and the model.

## D-042 · The Studio runs under a keeper of its own, started by a scheduled task of the user — accepted
2026-11-30 · from R-010

The Studio had only ever been started from something that could take it down with it: a terminal window
(`start.cmd`: closing the window ends it) or the Claude app's preview (which ended it when the session went
quiet). For a tool that is used from a phone and runs schedules, it has to stand by itself. **Choice:**

1. **A keeper** (`scripts/keeper.py`, run with `pythonw.exe`: no window). It starts the server and starts it
   again whenever it ends, after 3 s, or with a growing pause (up to two minutes) when the server keeps ending
   within a minute. It starts Docker Desktop first when Docker is not running, as `start.cmd` did. One keeper
   at a time (a lock file). When something else already serves the port, it waits instead of fighting.
2. **A scheduled task of the signed-in user** (`Tharavu Labs`, installed by `scripts/autostart.py`, no
   administrator rights): at sign-in, and again every five minutes. A keeper that is running makes a second
   one leave at once, so the repeat only matters when the keeper itself has been ended. No time limit, normal
   priority (a task's default is below normal, which would slow the model), runs on battery.
3. **Nothing is left behind.** The server is in a Windows job that closes with the keeper, as the model
   server is in one that closes with the server (D-023): ending the keeper ends everything under it, and the
   task then starts a fresh one.
4. **Stopping on purpose.** `stop.cmd` leaves `state\keeper.off`; the keeper ends the server and exits, and
   every later start of the task exits at once while the file is there, also after signing in again.
   `start.cmd` removes the file and starts the task (and without the task installed runs the server in its
   window, as before). **Stop runtime** in the Studio still frees the GPU without stopping the Studio.
5. The development preview of the Claude app now attaches to the running Studio instead of starting one.

**Why not a Windows service:** it needs administrator rights and runs outside the user's session, where there
is no desktop for Power BI Desktop and no access to the vault key, which Windows ties to the user (D-006).
**Why not a shortcut in the Startup folder:** a window somebody closes, and nothing that starts it again.

**Limits.** It runs while the user is signed in to Windows: after a restart of the PC (Windows Update does
that) nothing runs until someone signs in (G-20). A chat that is working when the server dies is cut off; it
is closed as stopped at the next start (T-031) and has to be asked again; waiting messages are lost (G-13).
Tested: T-039.

## D-041 · On a phone the Studio is one column: no icon rail, panels full-screen behind one button — accepted
2026-11-30 · from R-009

On the user's phone the chat shared 380 px with a 58 px icon rail, and an open panel shared it again. The
choices were to make the rail foldable (still a strip of chrome to manage, and a folded rail needs a handle that
costs width too) or to give the phone its own navigation. **Choice:** below 760 px the layout is one column.

1. **No rail.** The header gets one button (a grid icon, on the right). It opens the side panel over the whole
   screen. The seven panels are a strip of tabs along its top, scrolled sideways, the open one brought into
   view; "← Chat" on the left of the strip goes back. The chat therefore always has the full width.
2. **The conversations list** lies over the chat (D-038 keeps resizing for wider windows); choosing a chat or
   starting a new one closes it.
3. **The phone's Back button** closes whatever lies over the chat instead of leaving the page (one history
   entry while a layer is open; `ui/src/narrow.ts`).
4. **Words and sizes.** The welcome heading fits on one line; the message box is one line with a short
   placeholder and 16 px type; its footer is one line ("Memory: starts clean", "Web: on"); the permission button
   in the header is a count. A chat with nothing in it shows its welcome from the top.
5. **No hover on a touch screen.** What a mouse reveals by hovering (Copy table, copy code, copy the answer,
   delete a note or a fact, rename and delete on the chosen chat) is shown outright there. Thin always-visible
   scrollbars are for a mouse only; a touch screen keeps its own.
6. **Tables** never break inside a word and numbers never wrap; a table too wide for the screen scrolls sideways
   inside its frame (this applies at every width).
7. The page asks the browser to shrink the layout when the on-screen keyboard opens
   (`interactive-widget=resizes-content`), so the message box stays just above the keyboard.

**Why a full-screen sheet and not a bottom tab bar:** seven panels do not fit a bottom bar, and the bottom of
the screen already holds the message box, the task line and the status line. **Not done:** swipe gestures; a
separate phone layout for each panel (they are the desktop panels at full width); an installable app (PWA).
Tested in the browser's device emulation, not on the phone itself: T-038, G-12.

## D-040 · The Studio can be opened from the user's other devices, through Tailscale only, owner only, off by default — accepted
2026-11-30 · from R-008

The Studio has no login of its own. What protects it is that it listens on 127.0.0.1 and refuses any request
whose host name is not localhost (which also shuts out a web page elsewhere that points a name at 127.0.0.1).
The user asked to use it from their phone. **Choice:**

1. **Nothing new listens on the network.** The server stays on 127.0.0.1. Tailscale's own forwarder
   (`tailscale serve`, inside the user's private tailnet) passes requests to it. No port is opened on the LAN or
   to the internet, and there is no firewall rule to forget.
2. **Opt-in.** Setting `remote_access`: `off` (default) or `tailscale`. Off, the API behaves exactly as before.
3. **Only this machine's own tailnet names** are accepted as extra host names, read from `tailscale status`
   (never from the request), and only while Tailscale is connected.
4. **Only the owner.** The forwarder adds who is asking (`Tailscale-User-Login`). A request under a tailnet name
   is answered only if that header is present and equals the account this machine is signed in with. A device
   shared in from another account, a tagged device, or a request that reached the port some other way is
   refused with a reason. Requests from this computer itself need no header, as before.
5. The same check guards the WebSocket. Cross-origin requests stay refused.
6. The agent API (the sandbox's door, port 8791) is not forwarded and not touched.
7. The address shown to the user is the **name** (`http://<machine>.<tailnet>.ts.net:8790`), not the IP:
   `tailscale serve` routes HTTP by host name and answers 404 to the bare address.

**Why not listen on the tailnet address directly** (`--host 100.x.y.z`): every device of the tailnet could then
reach it, including devices of other accounts that were invited in, with nothing to tell them apart; and the
header could be forged by any of them. Behind the forwarder the header is set by Tailscale, and the server is
not reachable except through it or from this computer. **Why not a password of our own:** a login screen is a
second thing to get wrong and to remember; Tailscale already knows the device and the person.

**Limits.** The Studio trusts Tailscale's word for who is asking, so whoever holds an unlocked device signed in
to the user's account is the user (G-19). A process on this computer can still call the API and could forge the
header: that was already true (it can call 127.0.0.1 without any header), so nothing is lost; the vault is not
readable through the API either way. Plain `http` inside the tailnet (WireGuard-encrypted between devices);
`--https` not set up. Tested: T-037.

## D-039 · Tables are measured before anyone asks, and the map shows what category columns hold — accepted
2026-11-30 · from the first end-to-end run of UC-11 (T-034)

Asked "How are we doing?", the analyst produced a well-formed report with a wrong core: it *estimated* fee
income from the fee schedule (ATM fee × billable transactions: about 1,700 a month, "0.2% of target") while
the transactions table records fee income directly (`txn_type = 'fee'`; the true attainment for the half is
100.7%). The data map listed column names but not what the columns hold, and profiles (which do) were built
only for tables someone had already asked about. **Choice:** (1) after start, every known table without a
usable profile is measured in the background (a sample of up to 50,000 rows per table, within four minutes;
setting `profile_on_start`). (2) The data map adds one line per table with its category columns and their
values (`txn_type = deposit | fee | …; status = posted | …`), alphabetical so the text is stable.
(3) `da find <word>` therefore finds values from the first chat on, and the standing instructions say: never
estimate what the data records; look for the measure first. (4) A request that had to be interpreted says so
in a `Read as: …` line after the finding. (5) After the second run (right transactions, but a join on the raw
branch code lost 47% of the fees): the map also names untidy text columns (`untidy: branch_code (stray spaces,
case variants): compare with clean_key(col), and check a join with da keys`). (6) The recipes are named in
the routing table instead of sitting behind `da skill list`: in UC-17 the analyst had written its own
regression (25 commands, 4.7 min); with the names in front of it, it used them (14 commands, 2.3 min).
**Cost:** about 30–50 tokens per profiled table in the standing instructions, and a read of a sample of each
table once a week. **Limit:** this makes the right path cheap; it does not make a wrong derivation impossible
(see G-17). UC-11 now checks the figures against the truth.

## D-038 · Both side panels can be resized and folded — accepted
2026-11-30 · from R-007 item 5

**Choice:** a drag handle on the inner edge of each panel (conversations: 200–440 px; right panel: 320 px up to
60% of the window). Dragging past the smallest width folds the panel; double-click restores the default; the
handle takes the arrow keys. Ctrl+B folds the conversations, Ctrl+Alt+B the right panel, and the icon rail has
a fold button. Widths are remembered in the browser. No library was added for this.

## D-037 · The platform is called Tharavu Labs; internal identifiers keep the old name — accepted; its half about internal identifiers superseded by D-066 (2026-12-01)
2026-11-30 · from R-007 item 4

*Tharavu* is Tamil for *data*. **Choice:** everything a user reads says Tharavu Labs: the Studio, the README,
window titles, generated files, e-mails, deck metadata, the package names (`tharavu-labs`, version 0.3.0) and the
GitHub repository. What a running installation depends on keeps "localda": the Docker container and network
prefix, the image name, `LOCALDA_*` environment variables, `C:\LocalDA`, browser storage keys, the vault's
DPAPI label and the project folder. Renaming those would break an existing installation (the vault could no
longer be read, containers and images would be orphaned) for no visible gain. The ledgers keep the old name in
entries written before the change: they are a record.

## D-036 · An answer is a short report; pictures come only from the workspace — accepted
2026-11-30 · from R-007 item 3

Answers were a few bullets and a list of file names; the charts sat below as attachments. **Choice:** (1) the
standing instructions describe the form: the finding first, key figures as a table, each chart embedded where
it is discussed with a sentence on what to see, two to four insights, caveats as a note, no file list. A
quick fact stays one or two sentences. (2) The Studio renders that form: `![caption](outputs/x.png)` becomes a
figure with its caption that enlarges on click; tables get a **Copy table** button (tab-separated, so it pastes
into a spreadsheet as cells), right-aligned numeric columns and banding; `> **Note:**` becomes a callout; the
first paragraph is set larger. (3) Everything a turn wrote is one folded line under the answer ("5 files · 2
charts · 1 deck"). If an answer embeds no chart although the turn made some, the newest two are shown under it,
so a chart is never hidden behind a click. **Security:** a picture is loaded only when its path is inside the
workspace. An `http(s)`, `data:` or `file:` picture is never fetched: the address of an image is a way to send
data out, and text read from the web could ask the model to write one (D-028).

## D-035 · One chat at a time; messages queue — accepted
2026-11-30 · from R-007 item 1 · evidence: `docs/evidence/parallel.json`, `scripts/measure_parallel.py`

Asked: what happens with several chats at once; add a queue if memory would spill or speed would drop a lot.
Measured on this PC (RTX 5080, 16 GB; 300-token answers, thinking off; about 1.6 GB of video memory in use by
the desktop before loading):

| Model server | Video memory | One chat alone | Two at once, each | Both done after |
|---|---|---|---|---|
| 1 slot, 64k context (as run) | 14.5 GB, 0.18 GB shared | 64.5 tok/s | 64 tok/s, one after the other | 9.6 s |
| 2 slots, 32k each | 14.7 GB, 0.15 GB shared | 65.4 tok/s | 58 tok/s | 5.4 s |
| 2 slots, 64k each | 15.8 GB of 16.3, 0.63 GB shared | 58.5 tok/s | 52 tok/s | 13.1 s |

Two full-size chats do spill into system RAM, and that is with nothing else on the GPU: Power BI Desktop and a
browser take several hundred MB more. Two half-size chats fit and are efficient (batched decoding costs each
chat only 11%), but 32k is too small: the end-to-end analyses peaked at 30k–52k of context. And the model is
not the only single thing: there is one sandbox, one workspace and one Power BI Desktop, and Stop ends every
process in the sandbox. **Choice:** one turn at a time, and a message sent meanwhile is *queued* instead of
refused: first come, first served, up to 20 waiting; it shows in its chat as waiting, with its place in line
and a way to cancel; scheduled runs wait until the queue is empty. The queue lives in memory: stopping the
runtime or the Studio empties it. **Not chosen, but possible later:** a "two small chats" mode (2 × 32k) for
days of quick questions.

## D-034 · The Studio shows the answer; the work is one line until asked for — accepted
2026-11-30 · from R-006 items 7, 8, 13

The transcript showed every thought, command and output in full. A 76-call turn was pages of cards with the
answer somewhere inside. **Choice:** a turn reads as question → work → answer. All thinking, commands and short
remarks between two pieces of prose are one *work group*: a single line ("Worked for 2 min 50 s · 19 steps ·
5 failed") when the turn is over; while it runs, its latest four steps. Each step is one line (what ran and
what came back) and opens to the command, the code and the output. A header button expands or folds
everything; the setting `ui_expand_details` restores the old behaviour. Above the message box a *task dock*
shows what is being done now, the analyst's task list (`da plan`), the turn's clock and step count, and every
command running in the sandbox with its age, CPU and memory and a button to end it. Requests for permission
show in the chat and as a button at the top of the window from any chat. **Considered:** keeping tool cards
open while they run (rejected: "everything collapsed" was the request, and the one-line outcome plus the dock
already say what is happening); hiding thinking entirely (rejected: showing the work is the product).

## D-033 · A vague request gets a concrete, small answer — accepted
2026-11-30 · from R-006 item 12

Two failures with one cause, both seen in real chats: a simple question that set off twenty minutes of work,
and a vague one that could have earned a vague essay. **Choice:** (1) every request is *sized* first: quick /
analysis / build, by a one-token typed decision of the loaded model (0.2 s, thinking off); the size sets the
soft limits of the turn (a quick question is nudged after 12 commands and 3 minutes; a build gets twice the
analysis limits) and is shown in the Studio. (2) The standing instructions were rewritten around four rules:
size the request; a vague request gets the most useful concrete reading, stated in the first line, plus what
was left out and one question at the end (never a list of questions up front); stay inside the request (no
unrequested rewrites, files or models); a refusal from the gateway is a decision to report, not a puzzle to
work around. (3) For anything with more than three steps the analyst keeps a task list (`da plan set | next |
add | drop`), which the Studio pins. The list survives a turn if steps are left. **Limits:** sizing is a
guess; a mis-sized request costs a reminder, not a wrong answer, because the size only moves soft limits.

## D-032 · Analysis recipes run in the sandbox; join and reconciliation checks run in the gateway — accepted
2026-11-30 · from R-006 item 14

[PERFORMANCE.md](PERFORMANCE.md): generation dominates (263 s of model time against 8 s of tools in UC-2), and
most of it went on re-deriving standard analyses in Python, one error at a time. **Choice:** seven recipes the
analyst calls with one command, each printing a finding, the evidence, caveats and a chart: `trend`, `anomaly`,
`drivers`, `groups`, `forecast`, `pareto`, `segment` (`da skill run <name> …`; source in `da_client/skills/`,
read-only inside the sandbox). They run in the sandbox because they are ordinary Python on data the analyst
may already read; the data still comes through `da`. Two checks that need the engine run in the gateway:
`da keys` (a join before it is made: matches, duplicates, keys that differ only by case or spaces) and
`da compare` (two tables by key: what changed, with a tolerance). SQL helpers (`initcap`, `clean_key`, `pct`,
`safe_div`, …) are defined in the engine, because the model kept writing its own, wrong, versions.

## D-031 · Scheduled requests run as chats; delivery only through a channel the user set up — accepted
2026-11-30 · from R-006 item 5

**Choice:** a schedule is a request, a time and a set of days (`daily`, `weekdays`, chosen days, `monthly:N`,
one date). A clock thread in the Studio (20 s tick) starts each due run as a chat of its own, so every run can
be opened and read like any other; the files go to `outputs/scheduled/<name>/<date_time>/` with a
`summary.md`. A run up to six hours late is made up when the Studio starts; later than that it is recorded as
missed. E-mail goes through a connection of type `smtp` (category *Delivery*): its password is in the vault
like any other secret, and it sends only to the addresses listed on the connection, attachments limited to
20 MB and to known file types. The analyst can *propose* a schedule (`da schedule propose`); it does nothing
until the user allows it. **Why not Windows Task Scheduler:** the model and sandbox must be running anyway,
and one place to see and stop schedules beats two. **Limit:** nothing runs while the Studio is closed;
`start.cmd` can be put in the Startup folder (README).

## D-030 · Typed decisions from the loaded model, and a small model that earns its place — accepted
2026-11-30 · from R-006 item 2

Looked up: **Jev** (TypeSafe AI's hosted "System One": state plus typed questions in, probabilities out) and
**Pecca** (PyPI 0.1.1, alpha: replace repetitive LLM label calls with small CPU models through Record → Shadow
→ Live gates). Local routes to Jev-style decisions: Ollaya (localhost:11435) or Ollama ≥ 0.40; this PC has
Ollama 0.20.5, too old. **Choice:** (1) *typed decisions* (`choice`, `score`, yes/no) are answered by the
model that is already loaded, as one token with `logprobs`, thinking off: about 0.2 s each, a probability per
answer, no second model in VRAM. A Jev-compatible server can take over through `decision_endpoint`
(`POST /v1/systemone`). (2) `da decide` applies a decision to a text or to a column of a table. (3) A *named*
decision records every answer; `train` fits three TF-IDF + logistic-regression candidates on the CPU, picks
one by cross-validation, sets the confidence threshold for 95% precision and writes an audit report; the
small model then runs in *shadow* (answers compared, not used) and may go *live* only after 150 recorded
answers, 40 shadow decisions, 90% agreement and the user's approval. Live, it answers only above its
threshold, 6% of its answers are still audited by the large model, and it is demoted automatically if
agreement drops. **Used inside the workflow for:** sizing each request (D-033). **Not done:** Pecca itself is
not a dependency; its flow is implemented with scikit-learn so that nothing alpha sits in the path
(the user chose "build the flow in, Pecca optional"; no Pecca export exists yet, see OPEN_QUESTIONS).

## D-029 · Image reading: the model's own projector, on the CPU, behind a three-step ladder — accepted
2026-11-30 · from R-006 item 1

The statement "the Qwen model does not support images" was true of how it was launched (`--no-mmproj`), not
of the model: Qwen3.8-27B is multimodal and its projector (`mmproj-F16.gguf`, 0.86 GB, downloaded with the
user's consent) is a separate file. **Choice:** load the projector with `--no-mmproj-offload`, so it runs on
the CPU and takes no video memory from the model (measured: 14.41 GB before and after loading; about +0.28 GB
while an image is in context). `da look <file>` climbs a ladder and stops at the first step that answers:
*facts* (size, pages, format: free), *text* (the PDF's or slide's own text: free), *see* (render, downscale
to at most 1280 px, one side call with a 380-token answer, thinking off; cached by file hash and question).
A Power BI capture was described correctly in 11 s. The image never enters the main conversation: only the
description does, so the context does not grow by an image per look. **Considered:** a second small vision
model (rejected: more VRAM or much slower on CPU, and worse at charts); OCR only (rejected: reads text, not
charts). Setting `vision: off` removes the projector.

## D-028 · The web is reached through the gateway; the sandbox stays offline — accepted
2026-11-30 · from R-006 item 6 · supersedes assumption A-6 ("no internet")

**Choice:** `da web search` and `da web read` run in the gateway. The agent's container still has no route
out. Search uses `ddgs` (DuckDuckGo, then Yahoo, Brave, Mojeek; `ddgs` 9 has no direct Bing text backend, so
"bing" is served through Yahoo, which carries Bing's index). A page is fetched once (cached 24 h), reduced to
its text, split into passages, and the passages are ranked against the question with BM25; the analyst gets
the best ones up to a budget (1,200 tokens by default, 3,000 at most) with a list of the page's sections, and
can ask for one section. A page never enters the context whole. **Guards:** only public http(s) addresses
(no private ranges, no localhost, redirects re-checked); nothing that names a connection, a host or a login
may appear in a query or URL; 30 requests per turn; every request is logged (`state/logs/web.jsonl`);
`web_access` can be `off` or limited to listed domains. **Risk accepted:** text from the web can try to
instruct the model. It reaches a model that has no credentials and no network of its own, and every page
comes back with a note that it is reference material, not instructions. See OPEN_QUESTIONS.

## D-027 · Memory is explicit, visible and optional per chat — accepted
2026-11-30 · from R-006 item 4

**Choice:** two kinds of memory in one local SQLite file: *facts* (a sentence the user or the analyst saved:
definitions, preferences; can be pinned) and *chat summaries* (written after a turn that produced an answer).
Each chat has a mode: `none`, `facts` (default) or `recent` (facts plus summaries of the latest chats), can
continue from one earlier chat, and can be excluded from being remembered. What a chat starts with is frozen
when it begins, so the prompt cache stays valid; later facts are reached with `da recall`. Everything
remembered is listed in the Studio's Memory panel and can be edited or deleted; deleting a chat forgets it.
**Considered:** a vector store (rejected for now: full-text search over a few hundred short texts is enough,
and it adds no model); always-on memory (rejected: a wrong remembered "fact" would quietly bias every chat).

## D-026 · What is known about a source is read once, kept, and refreshed on evidence — accepted
2026-11-30 · from R-006 item 3

Most questions touch the same few tables, and every chat began by listing and describing them again.
**Choice:** a knowledge store (`state/knowledge.sqlite`): per connection the tables, their columns and row
counts (kept 24 h), per table a profile (nulls, distinct values, ranges, common values, keys, hygiene flags
such as stray spaces and case variants; kept 7 days) and notes written by the user or the analyst. A profile
is rebuilt when it is older than the limit, when the table's row count or columns changed (a fingerprint), or
on request (`da know <table> --refresh`, or the Studio's Data panel). The standing instructions carry a *data
map*: a few lines per source with table names, size class and columns. It contains no timestamps and no exact
counts, so it only changes when the sources do and the prompt cache survives. `da find <word>` searches table
and column names across all sources.

## D-025 · The user's own Power BI reports: attach, read-only, or with approval — accepted
2026-11-30 · from R-006 item 9

The runaway chat ([PERFORMANCE.md](PERFORMANCE.md)): the user's open report was invisible to the gateway, a
`.pbix` was refused outright, and their `.pbip` was refused because it contains M queries, with no way to say
"yes, it is mine". The model then rebuilt the user's project by hand for 22 minutes. **Choice:** three ways
in, each with the least power that does the job. (1) *Attach* to a report already open in Power BI Desktop
(`da pbi attach`): read pages, visuals, the model and data; nothing is saved. (2) Open a `.pbix` *read-only*;
`da pbi convert` saves a copy as a project in the workspace when changes are wanted, and the original is not
touched. (3) Open the user's `.pbip` for editing. Each needs the user's *approval*, asked in the chat and
remembered for that content: a grant is keyed by a hash of the report's queries and scripts, so a changed
file asks again. Approvals are a general mechanism (`approvals.py`): the command waits about 75 s, then tells
the model to say what it needs and end its turn; grants are listed and revocable in Settings. Blocking
dialogs of Power BI are read and reported instead of waited on.

## D-024 · Brakes: a turn cannot run away or wait forever — accepted
2026-11-30 · from R-006 items 9, 10

Nothing stopped a 26-minute turn of 76 commands, two context compactions and seven open/close cycles of the
same file. **Choice:** a watchdog per turn (`watchdog.py`), in three stages. *Remind:* delivered as an
`attention:` line in the next command's output, where the model actually reads it: after 45 commands or 8
minutes; when the same command gives the same result 4 times; after 3 failures in a row or 5 of one kind;
after 2 refusals ("a refusal is a decision"). *Wind down:* at twice the repeat limit, 9 failures of one kind,
150 commands or 30 minutes the analyst is told to stop and report, and gets 150 s to do so. *Stop:* after
that grace, or when nothing at all has happened for 5 minutes, the turn is ended. Separately, a process
watcher lists what is running in the sandbox every 4 s: a command older than 10 minutes is killed (the turn
goes on, the model is told), and any command can be ended from the Studio. The model's thinking is capped at
2,048 tokens per response (`--reasoning-budget`), because thinking was 43–71% of everything it wrote. All
limits are settings. **Considered:** hard-stopping at the first loop (rejected: polling a status is
legitimate repetition; a loop is the same command *and* the same result).

## D-023 · The model server dies with the Studio — accepted
2026-11-29

Stopping the Studio's process abruptly (found while restarting it) left the sandbox containers running and
could have left llama-server holding 13 GB of VRAM with nothing to stop it. **Choice:** llama-server is started
inside a Windows job object that is closed when the Studio process ends for any reason, so it cannot outlive
it. Leftover containers are harmless (offline, idle) and are replaced on the next start. A model server that is
already running with the right model when the Studio starts is still used and left alone (it belongs to
whoever started it, for example an LLMDyno benchmark).

## D-022 · `da schema` counts rows exactly where that is cheap — accepted
2026-11-29

In the first end-to-end run the analyst reported 4,978 loans; the table has 5,000. The figure was MySQL's own
estimate, shown under a heading that said "approx." and repeated as fact. **Choice:** for sources whose
catalogue only has estimates (MySQL, PostgreSQL, Oracle) the listing runs `COUNT(*)` on tables up to 2 million
rows (at most 60 tables and 8 seconds per listing); anything it does not count is shown as `~n`, with a note on
how to get the exact figure. A number an analyst will quote should not look more certain than it is.

## D-021 · The analyst cannot ask a source who or where the connection is — accepted
2026-11-29

R-001: "agents should not able to see the creds". Passwords and keys were already unreachable, but a read-only
query can ask the source itself: `SELECT CURRENT_USER`, `@@SERVERNAME`, `inet_server_addr()`,
`pg_stat_activity`, `mysql.user`, `V$SESSION`, Cassandra's `system.local`, MongoDB's `$currentOp`. A login name
and a server address are part of a credential. **Choice:** (1) every query sent to a source passes an identity
guard, per dialect, in read and write mode alike; such queries are refused with a message that says why;
(2) host and login names are removed from error messages before the analyst sees them (the user still sees the
driver's full message in the Studio); (3) the login name is deliberately *not* scrubbed from result data,
because a login called `sales` would blank the word in every table. **Limits:** a block list cannot be
complete, and a name that reaches a result through something not on the list would be visible. The password
and keys do not depend on this layer.

## D-020 · Model and harness: Qwen3.8-27B UD-IQ3_XXS (64k) with Pi — accepted
2026-11-29

From 24 benchmark runs on this PC ([MODEL_SELECTION.md](MODEL_SELECTION.md)). The 27B + Pi and the 35B-A3B + Pi
tie on LLMDyno's score (89.8 and 89.7); the 27B passed 37 of 37 hidden tests, the 35B-A3B 33 of 37 and it
collapsed with two other harnesses. **Choice:** the 27B, because correctness outranks speed for analysis; the
tie-break rule in `scripts/select_runtime.py` says so explicitly. The 35B-A3B + Pi stays available as the fast
option (about 2.6× the speed).

## D-019 · Write-mode connections execute without an approval prompt — accepted, with a known gap
2026-11-29

`docs/api.md` describes approval events and the UI renders them, but the backend does not raise any: a connection
the user switches to `write` lets the analyst's statements through. **Why accepted for now:** `read` is the default
and is enforced three ways (D-011); `write` is an explicit, per-connection choice by the user. **Gap:** a
per-statement "allow / deny" for write mode would be the right finish. Listed in OPEN_QUESTIONS as not done.

## D-018 · Power BI's "Auto recovery" prompt is answered only one way: keep the files — accepted
2026-11-29

This machine has recovered Power BI files from earlier sessions. Closing a Power BI window then asks whether to
keep or delete them, and the delete option was the one selected. pbidriver can press the prompt's buttons but
cannot choose between the options; its `close` kept cancelling the prompt and asking again (never finishing), and
pressing OK blind would have deleted the user's recovered work. **Choice:** `powerbi.keep_recovered_files()`
selects "Yes, I want to view the files later", re-reads the prompt to confirm that option is selected and the
delete option is not, and only then presses OK; in any doubt it leaves the prompt alone and tells the user. `da pbi
close` saves first and closes second, handling the prompt on the way. Verified live (T-016).

## D-017 · Stop means: end every process in the sandbox — accepted
2026-11-29

Harnesses start tools in process groups of their own, so signalling the harness's group left a running tool
behind (found by test). The sandbox runs one turn at a time. **Choice:** Stop sends `kill -- -1` inside the
container (everything except PID 1), and PID 1 is a tiny reaper that collects the orphans so they do not pile up as
zombies against the PID limit.

## D-016 · A scripted stand-in for the model, for tests — accepted
2026-11-29

The GPU was busy with the selection benchmark for hours, and model output is not deterministic. **Choice:**
`tests/mock_llm.py` speaks enough of the OpenAI chat API for a real harness to run a real turn against it: the
harness executes the scripted tool calls in the real sandbox. Runtime tests are therefore real in everything
except the model's choices; model quality is tested separately with the model itself (Phase 8).

## D-015 · The UI's event stream is LLMDyno's proxy transcript, normalised — accepted
2026-11-29

Each harness has its own event format. LLMDyno's proxy sees the same model traffic whichever harness runs and
writes one transcript format (requests with new messages and tool results, block starts, deltas, responses with
token counts and speed). **Choice:** `runtime.Turn.on_transcript` turns that into the events of `docs/api.md` §3.
One renderer for every harness; swapping the harness needs no UI change. Tool results therefore appear when the
harness sends them back to the model, i.e. when the tool has finished.

## D-014 · The analyst never writes Power Query; the gateway generates it — accepted
2026-11-29

Power BI Desktop runs on the host as the user. Power Query (M) can read any file (`File.Contents`), reach the
network (`Web.Contents`) and, through script visuals, run Python: an analyst able to put its own M into a model
would have a way around the sandbox (D-006). **Choice:**
- data enters a model only through `da pbi table --from <SQL>`: the engine runs the SQL, the gateway writes a
  Parquet file inside the project and generates the M that reads exactly that file;
- the Modeling MCP passthrough (`da model call`) refuses requests that carry M or touch data sources, and the
  partition / named-expression / connection / database tools are not exposed at all;
- before any command that could evaluate M or render visuals, the project files are scanned
  (`powerbi.guard_project`): foreign M, dynamic evaluation (`Expression.Evaluate`, `#shared`) and script visuals
  stop the command. This also covers the analyst editing TMDL or PBIR files in the workspace by hand;
- `da pbi run` (pbidriver passthrough) is an allow-list; clicks must target a visual on the canvas, typing and key
  presses are not offered, so the ribbon and the Power Query editor are out of reach.
DAX stays open: it cannot read files or the network. Consequence: a model cannot be connected live to a
database by the analyst; the user can still do that by hand in Power BI Desktop. Tested in T-016.

## D-013 · No delegated agents; the build is sequential in one session — accepted
2026-11-29 · from R-005

I launched three helper agents to parallelise independent pieces (UI, test databases, deck builder). The user
objected ("no agents please"). **Choice:** stop them, build everything in the main session, one piece at a time.
Long-running commands (the LLMDyno benchmark, Docker pulls) still run in the background. Order: backend core →
test databases → sandbox client → deck builder → runtime → UI → Power BI → tests.

## D-012 · Decks are built from a JSON spec by a designed generator — accepted
2026-11-29

Freehand python-pptx from a local model gives uneven slides. **Choice:** `da deck build deck.json` renders a spec
(title, section, KPI row, chart + takeaway, table, image, two-column, closing) with a consistent theme, native
editable charts where the data is given, and images for seaborn / Power BI captures. PDF comes from PowerPoint
itself (COM) so it matches the `.pptx` exactly. Freehand python-pptx stays available in the sandbox.
