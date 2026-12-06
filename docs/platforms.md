# Windows, macOS and Linux

What differs between the three systems, and what has been run where. Back to the [README](../README.md).

| | Windows | macOS | Linux |
|---|---|---|---|
| The vault's key | DPAPI | the login Keychain | the Secret Service keyring; without one, a file only you can read (weaker; `tharavu doctor` says which) |
| A model provider's API key | LLMDyno's store, encrypted with DPAPI | the vault, handed to LLMDyno in memory (a key added in LLMDyno itself stays in the Keychain) | the vault, the same way (a key added in LLMDyno itself stays in the Secret Service, or a file only you can read where there is none) |
| Who the analyst's sandbox runs as | Docker Desktop writes files as you | the same | Docker Engine: your own user (`--user`), so what the analyst writes is yours; Docker Desktop and rootless Docker as on the others |
| Start at sign-in | a scheduled task | a launchd agent | a systemd user unit |
| Power BI | Power BI Desktop is driven | reports are **read** from `.pbix` / `.pbip` files; measures come in through **Metrics** | the same |
| PDF of a deck or document, recalculated workbooks | Microsoft Office, else LibreOffice | LibreOffice | LibreOffice |

Where Power BI Desktop is not available the analyst is told so, reads reports from their files, and delivers
dashboards as workbooks, documents or decks; nothing pretends to be a Power BI report. Without any office program
the `.docx`, `.pptx` and `.xlsx` files are still written, and the answer says what was not made.

What has been run where: everything on Windows, by hand and by the tests. On Linux and macOS, by GitHub's machines:
the tests on both; on each of the three systems the package installed by itself, started, its Studio fetched, a
vault kept with that system's own key store, stopped, and started at sign-in the way that system does it. On
Linux the whole suite with Docker Engine, a real harness in the real sandbox, and **a real model** (a small one,
Qwen3-4B, on the CPU) answering a question about a file through the whole chain, checked against the figures. On
**a Mac** (Intel, with Colima as its Docker) the whole suite in the real sandbox. Nobody has yet used it by hand
on a Mac or a Linux desktop, with a GPU model there, or with Docker Desktop on a Mac (see [Known gaps](limitations.md)).
`python scripts/real_model_check.py` runs the same check on any computer.
