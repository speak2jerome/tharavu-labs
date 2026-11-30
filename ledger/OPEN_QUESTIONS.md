# Open questions and assumptions

## Questions for the user

None open.

### Q-1 · Power BI Modeling MCP EULA — answered 2026-11-29: **yes, accept it**
Microsoft's Power BI Modeling MCP server only works once its End User License Agreement is accepted
(<https://go.microsoft.com/fwlink/?LinkId=2381247>). Started without `--accept-eula` it reports
`EulaAccepted=False`. The user approved starting it with `--accept-eula` for this project.

### Q-2 · Test databases and their licence terms — answered 2026-11-29: **all six**
Asked which throwaway Docker test databases to run, noting that SQL Server (Developer edition, `ACCEPT_EULA=Y`)
and Oracle Database Free require accepting licence terms to start. The user chose all six: MySQL, PostgreSQL,
SQL Server, Oracle Free, Cassandra, MongoDB.

### Q-3 · Download of the model's vision projector — answered 2026-11-30: **yes, download it**
`mmproj-F16.gguf` (0.86 GB) from `huggingface.co/unsloth/Qwen3.8-27B-GGUF` into `C:\LocalDA`. Needed for image
reading (D-029). Fetched with `scripts/get_vision_projector.py`.

### Q-4 · Pecca: depend on it, or build its flow in — answered 2026-11-30: **build the flow in, Pecca optional**
Pecca on PyPI is version 0.1.1, alpha. The Record → Shadow → Live flow is implemented in `da_server/decisions.py`
with scikit-learn (D-030).

## Known gaps (not done, or not tested)

| # | Gap | Effect |
|---|---|---|
| G-1 | No per-statement approval for connections switched to `write` (D-019). The approval mechanism now exists (D-025) but is not wired to write statements. | Read-only is the default and is enforced; a connection you set to `write` lets the analyst's statements through without asking. |
| G-2 | The Cassandra password path is untested: the test container runs without authentication. | Connecting to a secured Cassandra uses the standard driver login; expected to work, not proven here. |
| G-3 | The gateway's commands are not also exposed as an MCP server. | Only the built-in Studio and the `da` command use them; another MCP client cannot. |
| G-4 | Oracle, SQL Server and MySQL are tested on one version each (Free 23, 2022, 8.4). | Older servers may need driver options. |
| G-5 | Schedules run only while Tharavu Labs is running (D-031). | Since D-042 it is kept running while you are signed in to Windows, so this now means: not while the PC is off, restarted and not yet signed in, or after `stop.cmd`. A run more than six hours late is recorded as missed, not made up. |
| G-6 | E-mail delivery is tested against a local SMTP sink, not a real mail provider. | Providers differ (app passwords, OAuth-only accounts). A provider that only allows OAuth sign-in will not work with a password. |
| G-7 | Pecca itself is not used and there is no export to it; Jev-style local decision models were not run. | The built-in flow covers the same stages. The `decision_endpoint` setting speaks the `/v1/systemone` format and is tested against a stand-in, not against a real Ollaya or Ollama ≥ 0.40 server (this PC has Ollama 0.20.5). |
| G-8 | Web pages are untrusted text (D-028). | A page can try to instruct the model. It has no credentials and no network of its own, results are marked as reference material, and outgoing queries are checked, but a persuaded model could still write a misleading answer. Web access can be switched off or limited to listed sites. |
| G-9 | "Bing" search is served through Yahoo (which carries Bing's index); there is no direct Bing API client. | A Bing API key could not be used without adding one. |
| G-10 | Image reading has no OCR step: text inside a picture is read by the model's vision only. | Small print in a low-resolution scan may be misread; `--detail high` and `--region` help. |
| G-11 | Memory search is full-text, not semantic. | A fact phrased very differently from the question may not be recalled. |
| G-12 | The phone layout (D-041) was checked at 375×812 in the browser's device emulation, light and dark, not on a phone: touch, the on-screen keyboard and the phone browser's own bars were not tried; iOS not at all. The desktop layout was checked at 1440×900. No formal accessibility audit. | On a phone the Studio is one column and usable; each panel is the desktop panel at full width, so dense ones (Sources, Schedules) are tight. Windows between 760 and 1000 px get the desktop layout with the conversations list closed. |
| G-13 | The queue of waiting messages lives in memory (D-035). | Stopping the runtime or closing Tharavu Labs drops messages that were waiting; they have to be sent again. |
| G-14 | Two chats cannot run at the same time. | By design on this GPU (D-035). A "two small chats" mode (2 × 32k context) fits in memory and was measured, but is not built. |
| G-15 | Measuring tables in the background reads a sample of every table of every source once a week (D-039). | On a slow or metered source this is unwanted load: switch off `profile_on_start`; tables are then measured when first used. |
| G-17 | An underspecified question can get a well-formed answer with a wrong number. Seen twice on "How are we doing?" (T-034): first an estimate instead of the recorded figure, then a target over-counted by a join. With the definitions given (UC-2, UC-13) the same figures came out right to the cent. | The data map now shows what columns hold and which keys are untidy (D-039), which removes the two causes seen; it cannot remove the class. For measures that matter, write the definition down once (a note on the table in **Data**, or "remember that …"): the analyst then uses it in every chat. Read the "Read as" line and the note under an answer before relying on it. |
| G-18 | A tool call that hangs inside the harness itself (its built-in file reader on a pipe or a device, UC-16) cannot be ended on its own. | The turn is stopped after 90 s with a reason that names the call; the chat stays usable, but that turn gives no answer. A shell command that hangs is ended alone and the turn carries on. |
| G-16 | ~~No licence file.~~ **Closed in 0.4:** MIT, `LICENSE` (D-052). | The repository on GitHub is private and carries no licence; choose one before making it public. |
| G-19 | With remote access on, the Studio trusts Tailscale to say who is asking (D-040); it has no login of its own. | A device signed in to your Tailscale account is treated as you: it can read every chat, ask questions of every connected source and approve what the analyst asks permission for. Credentials stay unreadable as before (the vault is never sent to any browser). The address is plain `http` inside the tailnet, which Tailscale encrypts between devices; `tailscale serve --https` would add a certificate and was not set up. |
| G-20 | Tharavu Labs and Tailscale both run only while you are signed in to Windows (D-042). | After a restart of the PC, for example by Windows Update, the Studio is unreachable (also from the phone) until someone signs in at the PC. Not changed: automatic sign-in to Windows is a security decision of yours, and Tailscale's "run unattended" would keep the network up but not the Studio. The PC is set never to sleep. |
| G-21 | **Nothing has been run on a Mac, and the sandbox has not been run on Docker Engine for Linux** (D-049). The suite passes from the installed package in a Linux container (T-046), which has no Docker inside it. The launchd agent and the systemd unit are generated and parsed, never installed. | The first person to start it on macOS or on a Linux machine is testing it. `tharavu doctor` is the place to start; `THARAVU_SANDBOX_HOST` overrides where the sandbox reaches the host (Colima, Podman, rootless Docker). |
| G-22 | **One cloud provider was called with a real account: OpenAI, GPT-6 Luna (T-051, UC-26 and UC-27).** The others (Anthropic, Gemini, Bedrock, Foundry, Vertex, DeepSeek, Kimi …) were not: the key's path, pricing, the ledgers and the limits are the same code and are proven against a stand-in provider (T-044), but whether each provider accepts exactly what the harness sends (reasoning settings, tool formats) is LLMDyno's and the harness's side and was exercised for OpenAI's Responses API only. | Give a new provider a small budget and run one chat before relying on it. A Vertex AI token is renewed only when Google's application-default credentials are set up on this computer (and `pip install "tharavu-labs[vertex]"`). |
| G-30 | **What a cloud chat cost is worked out here**, from the tokens each response reports and the prices entered with the model (D-050, D-054). It is not reconciled with the provider's invoice. Known difference: OpenAI lists a surcharge for writing to its prompt cache; if it applies to these requests it is not counted (at most a quarter more on the input side). Prices change; nothing here follows them. | The provider's usage page is the authority. Keep the budget a little under what you mean. |
| G-31 | **A table that lists the same thing twice** (D-055): the data map now says so and both models tested then kept the latest row. Which row is right is a judgement the analyst makes and states; it is not checked. The warning looks at the cleaned value of text columns and at a keyless table's first key-like column; a repeat it does not recognise (a composite key, a numeric code stored with and without leading zeros) is not flagged. | Write the rule down once as a dataset under **Metrics** (UC-18 does). `da keys` shows duplicates on either side of any join. |
| G-23 | Downloading a model from the Studio was not run (it is gigabytes): the search, the will-it-fit check and setting up a file that is on disk were (T-043, T-047). | The download itself is LLMDyno's, which is how the models here were fetched. |
| G-24 | The Studio's new screens were looked at against scripted data (T-047) and then used against the real backend through the API in the end-to-end cases, not clicked through by hand against the real backend on every path. | A form may send something the backend refuses with a message; the message is shown. |
| G-25 | A plugin runs inside the gateway with its rights (D-048). Switching one on is a matter of trust; there is no sandbox for plugins. | Read a plugin before enabling it. Changed code is held back until enabled again. |
| G-26 | A DAX measure that could not be turned into SQL is only computed while its report is open in Power BI Desktop (D-045). Without Desktop it is kept as text and refused when queried. | Rewrite it as a metric in SQL under **Metrics**; the DAX is shown beside it. |
| G-27 | On Linux without a keyring the vault's key is a file next to the vault (D-049). | It protects a copied database or backup, not against someone who can read your files. `tharavu doctor` says which protection applies. |
| G-28 | The knowledge base and attachments have no OCR: a scanned PDF yields no text and is reported as such. | Same limit as G-10. |
| G-29 | With Power BI Desktop absent, nothing is *built* for Power BI (no project is written for opening later). | By decision (D-049): it could not be tested where it would be written. |

## Left for you to decide

| # | What | Detail |
|---|---|---|
| L-1 | Two downloaded models are not in use. | `C:\LocalDA\llmdyno\models\unsloth__Qwen3.8-27B-GGUF\Qwen3.8-27B-UD-Q2_K_XL.gguf` (9.3 GB: benchmarked, not chosen, safe to delete) and `…\unsloth__Qwen3.6-35B-A3B-GGUF\Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf` (12.3 GB: the fast alternative of D-020, about 2.6× the speed, 33 of 37 hidden tests; keep it if you want that option). C: has 547 GB free, so nothing forces the choice. I did not delete either. |
| L-2 | The GitHub repository is private. | "Publish" could also mean public. Before that: pick a licence (G-16); note that `testdata/sources.json` and `docker/testdbs/docker-compose.yml` contain the throwaway passwords of the local test databases (not secrets, but they look like them to scanners); and that the ledger holds your requests word for word, a description of this PC (`ledger/SYSTEM.md`) and, since R-008, this PC's Tailscale name and address and your phone's device name (`ledger/REQUESTS.md`; reachable only from inside your tailnet, but they identify it). Nothing from `state\` or `workspace\` is in the repository (no vault, no chats, none of your reports or data). |
| L-3 | Remote access over Tailscale is switched **on** (R-008, D-040). | You asked for it, so it is on: `http://jerrys-pc.tail4e5f8c.ts.net:8790` answers for devices signed in to your own Tailscale account, and for nobody else. It works while the PC is on and you are signed in to Windows (G-20); Tharavu Labs is kept running by its task (D-042) and Tailscale starts at sign-in. To switch remote access off: **Settings → From your phone or another computer → Off**, and `tailscale serve --http=8790 off` to remove the forwarder. Anyone who can unlock your phone can then use the Studio (it has no login of its own): see G-19. |
| L-4 | **Publishing 0.4.0 is not done.** Everything for it is in the repository (MIT licence, the wheel builds, the npm package builds, CI and a release workflow). Not done: making the GitHub repository public, `uv publish` / PyPI, `npm publish`. | Decide how to publish the history: it contains this machine's name and tailnet address (this ledger, `docs/evidence`), so either publish a fresh export, scrub those first, or accept them. Check that the name `tharavu-labs` is free on PyPI and npm. `pyproject.toml` names you as author with the address from LLMDyno's package: change it if you want another. For the release workflow: a PyPI trusted publisher and an `NPM_TOKEN` secret. |
| L-5 | Spending limits for cloud models default to $2 for one request and $20 a day (D-050). | Change them under **Models → Spend on cloud models**; 0 means no limit. |
| L-6 | The end-to-end chats UC-18 … UC-27 are in your conversations list, like the earlier ones, and the circular that UC-19 attached is still among the default workspace's attached files (searchable from its chats). | Delete them from the list (and the file under **Files → uploads**) when you no longer want them. |
| L-7 | **The OpenAI provider is left set up** (R-013): its key in the encrypted store, a budget of $3.00 of which $0.0116 was spent in testing, GPT-6 Luna in the model list. The default model is still the local one; a chat uses GPT-6 Luna only when you choose it. `Keys\openai key.ini` is no longer read by anything. | Delete the key file if you do not want the key lying in the project folder (it is git-ignored, never committed). Change the budget under **Models → Providers** or with `tharavu provider budget OpenAI --budget N`; remove the provider there if it was only for the test. |

## Findings in pbidriver 0.3.1 worth fixing upstream (worked around here)

1. `refresh --sync` straight after a write through the Modeling MCP can save before Power BI Desktop has
   registered the change; the new table is then lost while the command reports success. Here: wait for the
   window's unsaved flag, verify with `COUNTROWS`, retry once, otherwise fail.
2. `close --save` loops on Power BI's "Auto recovery" prompt (it cancels the prompt and Power BI asks again). The
   prompt's default option is "No, remove the files", so pressing OK blind would delete recovered work. Here:
   D-018.
3. The CLI's JSON can be preceded by pywin32 cache messages that contain braces. Here: the JSON object is located
   by its first line.

## Assumptions made without asking (say if any is wrong)

| # | Assumption | Why | Cost of being wrong |
|---|---|---|---|
| A-1 | "postgrest" means PostgreSQL. A generic REST connector is included too, which covers PostgREST. | Listed among databases | none — both supported |
| A-2 | Source testing uses local Docker databases with synthetic data; real sources are added by you in the Studio's Connections page. | No real endpoints or credentials were given, and the agent must not see them | none — real sources plug into the same connectors |
| A-3 | Connections are read-only by default (D-011). | Safety | flip `mode` to `write` per connection |
| A-4 | The UI is a local web app in the browser at `http://127.0.0.1:8790` (R-004 stack), not a terminal UI. | "exactly like Claude Code" + inline charts and tables need a real UI | the harness's own terminal UI can also be attached |
| A-5 | Models and LLMDyno data live in `C:\LocalDA`; ~33 GB downloaded for the benchmark shortlist. | H: is small | delete unused models after selection |
| A-6 | ~~The agent has no internet access.~~ **Changed by R-006 (D-028):** the sandbox still has none; the analyst can search and read public pages through the gateway, guarded and logged. | Data stays local; lookups of documentation were asked for | set `web_access` to `off` or to listed sites |
| A-7 | ~~Text-only model.~~ **Changed by R-006 (D-029):** the model's projector is loaded on the CPU and `da look` reads images. Power BI visuals are still verified through the numbers read back; looking at a capture is an extra check. | No VRAM cost on the CPU | set `vision` to `off` |
| A-8 | A request is sized (quick / analysis / build) before work starts and the soft limits follow (D-033). | Simple questions were costing minutes | switch off `size_requests` |
| A-9 | Thinking is capped at 2,048 tokens per response (D-024). | Thinking was 43–71% of output | raise `thinking_budget_tokens`, or −1 for no cap |
| A-10 | New chats start with saved facts, not with earlier chats (D-027). | A wrong remembered chat should not bias a new one unasked | change the default in the Memory panel |
| A-11 | "Two separate spaces" for the semantic layer: yours, and the model's. Yours wins where names are the same; the model writes freely to its own and to yours only through a request you approve (D-045). | The request names both | adopt or delete the model's definitions under **Metrics** |
| A-12 | A workspace separates files and the cache. Sources, memory, the knowledge base, definitions and models are shared and chosen per chat (D-043). | The request lists them as things a chat carries over | – |
| A-13 | Bedrock, Azure Foundry and Vertex AI are reached through their OpenAI-compatible endpoints, not their own SDKs (D-050). | One small key path to keep safe | a LiteLLM proxy as the provider, for IAM signing and anything else |
| A-14 | "Like LLMDyno" was read as: MIT licence, a Python package with a console command, an npm package with a typed client and an `npx` launcher (D-052). | LLMDyno's own packaging | – |
| A-15 | Documents are embedded on this computer by a small model, not by the chat's model or a provider (D-044). | Nothing should leave the machine for a search | **Settings → Attached files and the knowledge base** names another embedder |
| A-16 | Installed as a package, everything lives in `~/TharavuLabs`; from a checkout, in the checkout (D-043). | Nothing moves for the installation that exists | `THARAVU_HOME` |
| A-17 | "Budget = 3$ max" was read as the provider's budget: requests are refused once $3.00 has been spent, for the tests and afterwards (D-054). The tests were kept far below it. | The only reading that holds without anyone watching | `tharavu provider budget OpenAI --budget N` |
| A-18 | "GPT 6 Luna" is the model OpenAI serves as `gpt-6-luna` (its list also has `gpt-5.6-luna`). Prices as on OpenAI's pricing page on 2026-11-30; reasoning effort left at LLMDyno's default (medium); context set to 200,000 of its million, below the dearer long-context rate. | The name, and the provider's own list | edit the model under **Models** |
