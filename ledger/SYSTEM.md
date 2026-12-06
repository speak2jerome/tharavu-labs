# System

Surveyed 2026-11-29. Hardware figures are from `llmdyno specs` and Windows.

## Hardware

| | |
|---|---|
| CPU | AMD Ryzen 9 9900X3D, 12 cores / 24 threads, AVX2 + AVX-512 |
| RAM | 61.6 GB (about 43 GB free during the survey) |
| GPU | NVIDIA GeForce RTX 5080, 16,303 MiB VRAM, driver 616.64, CUDA 13.4 |
| VRAM already in use | about 2.3–2.6 GB by the desktop (browser, apps, Parsec virtual display) → **about 13.3 GB free** |
| Integrated GPU | AMD Radeon (not used) |
| OS | Windows 11 Pro, build 26200 |

The VRAM already in use matters: LLMDyno's best-scoring profile needs 14.8 GB and would spill into shared memory
here (5–20× slower, silently). See [MODEL_SELECTION.md](MODEL_SELECTION.md).

Video memory as measured on 2026-11-30 (T-030, T-033, T-035), model with its vision projector on the CPU:

| Situation | Video memory in use | Decode speed |
|---|---|---|
| Model loaded, one chat (64k context) | 13.6–13.7 GB of 15.9 | 60–64 tok/s |
| The same with Power BI Desktop open | 14.2 GB peak | 56–62 tok/s; slowest single response 51 tok/s at 40–50k of context |
| Two chats at once, 32k context each | 14.7 GB | 58 tok/s each |
| Two chats at once, 64k context each | 15.8 GB plus 0.6 GB spilled to system RAM | 52 tok/s each; the pair 2.4× slower |

So one chat with Power BI open leaves about 1.7 GB of headroom, and two full-size chats do not fit (D-035).

## Disks

| Drive | Free (2026-11-29) | Used for |
|---|---|---|
| H: | 19.0 GB (was 6.6 GB) | the project: code, venv, workspace |
| C: | ~598 GB | models, LLMDyno data, llama.cpp, Docker images → `C:\LocalDA` |
| D: | ~187 GB | not used |

## Software found

| Tool | Version | Notes |
|---|---|---|
| Power BI Desktop | 2.159.1231.0 (Microsoft Store) | the build pbidriver's authoring targets |
| Power BI Modeling MCP | 1.0.1 (VS Code extension `analysis-services.powerbi-modeling-mcp`) | exe under `%USERPROFILE%\.vscode\extensions\…\server\powerbi-modeling-mcp.exe`; 0.4.0 also present |
| VS Code | installed | also has `gerhardbrueckl.powerbi-vscode` 2.13.0 |
| Docker Desktop | 29.6.1, WSL2, 24 CPUs / 30 GB | needed a repair on first start (R-003) |
| Python | 3.12.10 (Microsoft Store) | not used for the project (see D-002) |
| uv | 0.10.7 | manages the project's Python 3.12.12 and the LLMDyno tool install |
| Node / npm | installed (`C:\Program Files\nodejs`) | frontend build |
| Ollama | 0.20.5 | none of its 11 models suit this job (D-005) |
| PowerPoint, Excel | installed (COM available) | PowerPoint COM is used for `.pptx` → `.pdf` |
| ODBC drivers | SQL Server (legacy), PostgreSQL | not relied on; connectors use Python drivers |
| git | installed | |

Not installed, not needed: LM Studio, LibreOffice, duckdb / sqlite3 CLIs.

## Installed by this project

| What | Where | How |
|---|---|---|
| LLMDyno 0.7.1 (0.6.3 until 2026-12-07, R-031) | `uv tool` (`%APPDATA%\uv\tools\llmdyno`), command `llmdyno` | `uv tool install llmdyno` |
| LLMDyno data folder | `C:\LocalDA\llmdyno` (set per command with `LLMDYNO_DATA`) | models, runs, database |
| llama.cpp b12844 (CUDA 13) | `C:\LocalDA\llmdyno\bin\llama.cpp\b12844-cuda-13` | `llmdyno setup --llama-cpp` |
| Python 3.12.12 (uv-managed) | `%APPDATA%\uv\python\cpython-3.12-windows-x86_64-none` | `uv python install 3.12` |
| Project venv | `H:\Python\Local DA\.venv` | `uv venv --managed-python` |
| pbidriver 0.3.1, mcp SDK | project venv | `uv pip install` |
| GGUF models | `C:\LocalDA\llmdyno\models` | `llmdyno download-model` (see MODEL_SELECTION) |

Added in the second and third round (2026-11-30):

| What | Where | How |
|---|---|---|
| The model's vision projector, `mmproj-F16.gguf` (0.86 GB) | `C:\LocalDA\llmdyno\models\unsloth__Qwen3.8-27B-GGUF` | `scripts/get_vision_projector.py`, with the user's consent (Q-3) |
| `ddgs` 9.16.1, `trafilatura` 2.4.0, `lxml` 6.2.0, `pypdfium2` 5.15.2 | project venv | `uv pip install` (web search and reading, PDF pages as images) |
| `scikit-learn` 1.9.1, `joblib` 1.6.0, `scipy` 1.18.1 | project venv | already present for tests; now runtime dependencies (decision models) |
| A git repository | the project folder; remote `tharavu-labs` on GitHub (private) | `git init`, `gh repo create` |
| Tailscale 1.102.2 (was installed; signed in on 2026-11-30, R-008) | machine `jerrys-pc`, `100.105.30.31`, `jerrys-pc.tail4e5f8c.ts.net`; not in unattended mode | `tailscale up`, Google sign-in in Chrome on this PC |
| Scheduled task "Tharavu Labs" (user ADMIN, least privilege; at sign-in and every 5 minutes) | runs `.venv\Scripts\pythonw.exe scripts\keeper.py`; logs in `state\logs\keeper.log`, `server.log` | `scripts/autostart.py`; remove with `--remove` (R-010, D-042) |
| A Tailscale forwarder to the Studio | `http://jerrys-pc.tail4e5f8c.ts.net:8790` → `127.0.0.1:8790`, tailnet only | `tailscale serve --bg --http=8790 http://127.0.0.1:8790`; remove with `tailscale serve --http=8790 off` |

Models on disk (2026-11-30): Qwen3.8-27B UD-IQ3_XXS 10.2 GB (in use) with its projector 0.9 GB; Qwen3.6-35B-A3B
UD-IQ3_XXS 12.3 GB (the fast alternative of D-020); Qwen3.8-27B UD-Q2_K_XL 9.3 GB (benchmarked, not chosen).
The last two are not in use; whether to keep them is the user's call (OPEN_QUESTIONS L-1). C: has 547 GB free.

Cloud providers set up in LLMDyno's store (2026-12-01), keys encrypted with DPAPI, the default model still the
local one: **OpenAI** (budget $3.00; model GPT-6 Luna; R-013, L-7) and **Anthropic** (budget $100.00; models Claude
Haiku 5.5, Sonnet 5.5, Opus 5.5; R-014, L-8). The key files the keys came from are in `Keys\`, which git ignores.

npm's command line is signed in as `speak2jerome` since 2026-12-01 (R-015; npm's web sign-in with the user's
security key, the token in the user's `.npmrc`). `npm logout` signs it out.

## Docker images already present (from earlier LLMDyno use)

`llmdyno-sandbox:1`, `llmdyno-quality:1`, `llmdyno-polyglot:1`, and all seven harness images:
`llmdyno-harness-pi:1.4.0`, `-opencode:1.19.4`, `-codex:0.164.0`, `-qwen-code:0.26.1`, `-crush:0.98.2`,
`-aider:0.86.2`, `-mini-swe-agent:2.4.6`. Also `postgres:16-alpine`.

## Ports (all bound to 127.0.0.1)

Since R-008, Tailscale's forwarder also listens on port 8790 of the machine's tailnet address (100.105.30.31)
and passes requests to the Studio; nothing listens on the LAN address. Power plan: sleep and hibernate are set to
never, on mains and on battery (read, not changed).

| Port | Service |
|---|---|
| 8790 | Studio: UI + UI API (FastAPI) |
| 8791 | Agent API (FastAPI) — the only host service the sandbox can reach |
| 18180 | llama-server (LLMDyno's default) |
| 9333 | Power BI Desktop DevTools (pbidriver default) |
| 9444 | a second Power BI Desktop window standing in for "the user's own", in tests and in UC-12 only |
| 18181 | the scripted stand-in for the model that the test suite starts |
| 18755 | llama-server started by hand by `scripts/measure_parallel.py` |
| 8777 | LLMDyno dashboard, when started |
| 33061 / 54321 / 14331 / 15211 / 9042 / 27017 | test databases: MySQL / PostgreSQL / SQL Server / Oracle / Cassandra / MongoDB |

## Context cost of the Power BI tool servers (measured 2026-11-29, `scripts/inspect_mcp.py`)

| Server | Tools | Schema size |
|---|---|---|
| Power BI Modeling MCP 1.0.1 | 22 | 88,169 chars ≈ 24.5k tokens |
| pbidriver 0.3.1 (`pbidriver mcp`) | 35 | 41,946 chars ≈ 11.7k tokens |
| both | 57 | ≈ 36k tokens — over half of a 64k context |

This is why the agent does not get the raw tool lists (D-008).
