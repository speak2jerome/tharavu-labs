# Troubleshooting

Back to the [README](../README.md); `tharavu doctor` is the place to start.

| Symptom | What to do |
|---|---|
| Docker Desktop will not start ("…dockerInference… cannot be accessed") | `llmdyno repair-docker` (moves stale sockets aside, restarts Docker). |
| "another model server is already running on port …" | An LLMDyno benchmark or another llama-server holds the GPU. Wait for it or stop it (`llmdyno panic` stops everything of LLMDyno's). |
| Responses suddenly 5–20× slower | The GPU ran out of memory and the system moved part of the model to shared memory (Windows does this silently). Close GPU-heavy programs (games, video editors, many browser tabs), then Stop runtime → Start. |
| The agent says a table is too large to copy | Working as intended: it should pull a filtered or aggregated part (`da pull`). Tell it the period or the columns you need. |
| Power BI asks about "Auto recovery" files when closing | The gateway answers "keep the files" itself. If you see the prompt, choose what you want; nothing is decided for you. |
| A deck or document is built but there is no PDF | PDF export needs Microsoft Office or LibreOffice (`tharavu doctor` shows what was found). |
| "A spending limit for cloud models has been reached" | Raise the limit under **Models → Spend**, reset the provider's spend, or switch the chat to a local model. |
| "Tharavu Labs needs LLMDyno 0.7 or later" | `uv tool upgrade llmdyno` (or `pipx upgrade llmdyno`), then `tharavu doctor`. LLMDyno upgrades its data folder by itself. If uv says LLMDyno "is pinned", it was installed at an exact version: `uv tool install llmdyno@latest`. |
| `tharavu doctor`: "LLMDyno runs local models the fast way (0.9 or later)" | Not a fault: your LLMDyno works, but runs local models slower than it can. 0.7 has no draft head or expert cache; 0.8 can answer with a slower layout while a model is loaded, and the Studio then reloads the model that way. `uv tool upgrade llmdyno`. |
| A local model runs at about 60 tokens a second where others report 100+ | Update to LLMDyno 0.9 or later, which uses the model's draft head and the GPU expert cache (see [Models](models.md#a-local-model-that-fits)). Then run `llmdyno update-llama-cpp`: newer llama.cpp builds speed up the expert cache. |
| "the installed llama.cpp cannot load this model" | The model is newer than your llama.cpp build: `llmdyno update-llama-cpp` (it waits while a model is loaded). `tharavu doctor` says how far behind it is. |
| A cloud model answers "401" or "the provider rejected the API key" | Set the key again under **Models → Providers**, then **Test**. A Vertex AI token lasts an hour. |
| A local model is slow after changing its settings | **Models → the model → Will it fit**: if it spills into system memory, use fewer layers on the card or a smaller context. |
| "the driver for SQL Server is not installed" | `pip install "tharavu-labs[mssql]"` (or `[cassandra]`), then restart. |
| A source test fails | The message in **Sources** is the driver's own (with secrets removed). Check host, port and account from this PC. |
| The Studio shows "runtime error" | The message says which step failed. Logs: `state/logs` (`tharavu where` shows where `state` is). |
| A turn ended with "The turn is being stopped" | It hit a limit (time, steps, a loop, or nothing happening). The notice says which. Ask again more narrowly, or raise the limit in **Settings**. |
| It says it needs your permission and stops | Allow it on the card in the chat or from **Permission needed** at the top, then tell it to go ahead. |
| It cannot look at images | **System** shows whether the model can see. The vision part is a separate file: `tharavu vision` downloads it (`--check` says whether it is there), then Stop runtime → Start. |
| A scheduled run shows as missed | Tharavu Labs was not running, or the analyst was busy for the whole window. **Run it now** in **Schedules**. |
| The phone shows "404 page not found" | You opened the Tailscale IP. Open the name shown under **Settings → From your phone or another computer**. |
| The Studio stopped answering | Look at `state/logs/keeper.log`. If it was started from a window or from another program, it ended with it: install the background task ([Keeping it running](guide.md#keeping-it-running)). `tharavu autostart status` shows whether it is there, and `tharavu status` whether `tharavu stop` is keeping it stopped. |
| The phone cannot reach the address at all | Tailscale is off on the phone or on the PC (its tray icon), the PC is asleep, or Tharavu Labs is not running. "This API only answers on localhost" means the setting is Off. |
| A scheduled e-mail was not sent | The run's line in **Schedules** shows the mail server's answer. Check the channel with **Test** under **Sources**. |
