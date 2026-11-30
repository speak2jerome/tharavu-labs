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
| G-16 | No licence file. | The repository on GitHub is private and carries no licence; choose one before making it public. |
| G-19 | With remote access on, the Studio trusts Tailscale to say who is asking (D-040); it has no login of its own. | A device signed in to your Tailscale account is treated as you: it can read every chat, ask questions of every connected source and approve what the analyst asks permission for. Credentials stay unreadable as before (the vault is never sent to any browser). The address is plain `http` inside the tailnet, which Tailscale encrypts between devices; `tailscale serve --https` would add a certificate and was not set up. |
| G-20 | Tharavu Labs and Tailscale both run only while you are signed in to Windows (D-042). | After a restart of the PC, for example by Windows Update, the Studio is unreachable (also from the phone) until someone signs in at the PC. Not changed: automatic sign-in to Windows is a security decision of yours, and Tailscale's "run unattended" would keep the network up but not the Studio. The PC is set never to sleep. |

## Left for you to decide

| # | What | Detail |
|---|---|---|
| L-1 | Two downloaded models are not in use. | `C:\LocalDA\llmdyno\models\unsloth__Qwen3.8-27B-GGUF\Qwen3.8-27B-UD-Q2_K_XL.gguf` (9.3 GB: benchmarked, not chosen, safe to delete) and `…\unsloth__Qwen3.6-35B-A3B-GGUF\Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf` (12.3 GB: the fast alternative of D-020, about 2.6× the speed, 33 of 37 hidden tests; keep it if you want that option). C: has 547 GB free, so nothing forces the choice. I did not delete either. |
| L-2 | The GitHub repository is private. | "Publish" could also mean public. Before that: pick a licence (G-16); note that `testdata/sources.json` and `docker/testdbs/docker-compose.yml` contain the throwaway passwords of the local test databases (not secrets, but they look like them to scanners); and that the ledger holds your requests word for word, a description of this PC (`ledger/SYSTEM.md`) and, since R-008, this PC's Tailscale name and address and your phone's device name (`ledger/REQUESTS.md`; reachable only from inside your tailnet, but they identify it). Nothing from `state\` or `workspace\` is in the repository (no vault, no chats, none of your reports or data). |
| L-3 | Remote access over Tailscale is switched **on** (R-008, D-040). | You asked for it, so it is on: `http://jerrys-pc.tail4e5f8c.ts.net:8790` answers for devices signed in to your own Tailscale account, and for nobody else. It works while the PC is on and you are signed in to Windows (G-20); Tharavu Labs is kept running by its task (D-042) and Tailscale starts at sign-in. To switch remote access off: **Settings → From your phone or another computer → Off**, and `tailscale serve --http=8790 off` to remove the forwarder. Anyone who can unlock your phone can then use the Studio (it has no login of its own): see G-19. |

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
