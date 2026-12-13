<p align="center">
  <img src="https://raw.githubusercontent.com/speak2jerome/tharavu-labs/main/docs/brand/logo-256.png" width="128" height="128" alt="Tharavu Labs">
</p>

<h1 align="center">Tharavu Labs</h1>

<p align="center"><b>A private AI data analyst for sensitive data.<br>It runs on your computer, on a model you run.</b></p>

<p align="center"><a href="https://speak2jerome.github.io/tharavu-labs/">Website</a> · <a href="https://speak2jerome.github.io/tharavu-labs/docs/guide/">User guide</a> · <a href="https://speak2jerome.github.io/tharavu-labs/docs/">Documentation</a></p>

<p align="center">
  <a href="https://github.com/speak2jerome/tharavu-labs/actions/workflows/ci.yml?query=branch%3Amain"><img src="https://github.com/speak2jerome/tharavu-labs/actions/workflows/ci.yml/badge.svg?branch=main&event=push" alt="CI"></a>
  <a href="https://github.com/speak2jerome/tharavu-labs/releases/latest"><img src="https://img.shields.io/badge/release-v0.7.0-e8a15c" alt="Latest release"></a>
  <a href="https://pypi.org/project/tharavu-labs/"><img src="https://img.shields.io/badge/PyPI-v0.7.0-e8a15c" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/tharavu-labs"><img src="https://img.shields.io/badge/npm-v0.7.0-e8a15c" alt="npm"></a>
  <a href="https://speak2jerome.github.io/tharavu-labs/"><img src="https://img.shields.io/badge/docs-speak2jerome.github.io-b9571f" alt="Documentation"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-b9571f" alt="MIT licence"></a>
  <img src="https://img.shields.io/badge/Python-3.12%20%7C%203.13-b9571f" alt="Python 3.12 and 3.13">
  <br>
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-7a6a5a" alt="Windows, Linux and macOS">
  <img src="https://img.shields.io/badge/arch-x86--64%20%7C%20Apple%20Silicon-7a6a5a" alt="x86-64 and Apple Silicon">
</p>

Tharavu Labs is an AI analyst for data that should not leave your hands: customer and patient records, finance,
payroll, anything under contract or regulation (*tharavu* is Tamil for *data*). Ask in plain language. It
connects to your databases and files, works the answer out in SQL and Python, computes each number the way your
business defines it, quotes your own documents, and delivers the result as a report, a deck, a workbook or a
Power BI report. You see every step it takes.

| While it works | The answer |
|---|---|
| ![A turn in progress: the work folded into one line per step, a queued message, and the task list above the message box](docs/screenshots/working_dark.jpg) | ![A finished answer: the finding, a table, and the chart where it is discussed](docs/screenshots/answer_light.jpg) |

## Built on three ideas

**Local first.** The model runs on your machine, on llama.cpp. Your data, your questions and the answers stay
there; the one thing that goes out is a web lookup for documentation, through a guarded and logged gateway that
you can switch off. A cloud model is available when a task calls for one: per conversation, on your own key, and
the Studio says plainly what is then sent to the provider.

**Secure by design.** The agent works in an offline Docker sandbox with no internet, no route to your databases and
no credentials. It knows each source by name only; the gateway on the host runs the queries, read-only, and scrubs
secrets from whatever comes back. Credentials and API keys are encrypted (AES-256-GCM) with a key your operating
system keeps. What this protects and what it does not: [Security](SECURITY.md).

**Your numbers, your definitions.** A semantic layer holds what your business means by *fee income* or *active
customer*: datasets, dimensions, metrics and rules, versioned, with measures imported from Power BI. The analyst
computes from those instead of guessing, cross-checks key results a second way, and cites the document and page
behind an answer drawn from your knowledge base.

## What it is for

| Work | Ask |
|---|---|
| Analysis of confidential data | "Is there seasonality in monthly withdrawals? Find anomalous branch-days and chart them." |
| Questions across systems | "Fee income by region for 2026: transactions are in the ERP, the branch list is a CSV. Check the total against the source." |
| One definition of a number | "Fee income per transaction by region": computed from your metric, with the SQL it compiled to |
| Your own documents | "What does the fee policy say about waivers for basic savings accounts?": answered with the document and page |
| Finished deliverables | A Power BI report, a board deck, a Word report, an Excel workbook with live formulas, numbers checked first |
| Recurring reports | "Send me this every weekday at 9": a schedule you approve, results by e-mail |

It is made for analysts and for finance, risk, audit and operations teams whose data policy rules out uploading
to AI services, and for consultants working on client data under NDA.

**Work in your own folders.** Like a coding agent's project folder, a workspace is any folder you open: its files
are the data, wherever they are in it, and what the analyst makes goes in its outputs/ folder (Tharavu keeps its
own working files in a hidden .tharavu/). Open it read-only and the analyst can only add files. One folder is the
default, asked for the first time the Studio opens, which also checks the computer, finds the model that fits
and sets you up in a few steps.

**Tell it what to keep.** "Remember that our financial year starts in April", "fee income means posted fees only",
"add this file to the knowledge base", "forget that": the analyst saves it in memory, your semantic layer or your
knowledge base, and asks first when it is yours to change. Drop documents into the knowledge base and choose how
they are cut into parts and searched, with a preview.

Sources: PostgreSQL, MySQL, SQL Server, Oracle, MongoDB, Cassandra, REST APIs, SQLite, and files (CSV, Excel,
JSON, Parquet, PDF, Word), with plugins for more. Power BI Desktop and Microsoft Office are used where they are
installed; elsewhere reports are read from their files and LibreOffice does the conversions.

## Models: local by default, sized by LLMDyno

The hard part of running a model locally is picking one that fits. [LLMDyno](https://github.com/speak2jerome/llmdyno)
does it: it installs llama.cpp for your hardware (CUDA, Metal, Vulkan or CPU), and **before anything is
downloaded** it reads a model file's header from Hugging Face and tells you whether it fits your graphics card at
the context size you want. It also runs the model the fast way: a model's built-in draft head writes ahead and
llama.cpp checks every token, and a mixture of experts too big for the card keeps a cache of its busiest experts
there. On a 16 GB RTX 5080, Qwen3.8-27B writes about 135 tokens a second and Qwen4-35B-A3B about 150–160
([measured](docs/evidence/model_selection/2026-12-13_local_speed.md)). In the Studio that is **Models**: search,
*Will it fit*, download, use, remove. Models
from **Ollama** work too: search its library, pull, and use them with a context fit for an analyst. **Benchmark**
runs models and harnesses on the analyst's own tasks and ranks them for your computer.

Cloud models are there when the need calls for one: Anthropic, OpenAI, Google Gemini, Amazon Bedrock, Microsoft
Foundry, Vertex AI, DeepSeek, Kimi, Mistral, OpenRouter and any OpenAI-compatible endpoint. Keys are encrypted and
added to requests by a proxy outside the sandbox, so the agent never sees one; spending limits apply per provider,
per day and per request. More: [Models](docs/models.md).

The analyst's steps are run by an agent harness: **Pi** by default, or **OpenCode** or **Qwen Code**. Like the model,
the harness can be chosen per chat, and changed in the middle of one: the new harness is handed what was said
so far.

## Install

You need Python 3.12 or newer, [Docker](https://www.docker.com/) and [LLMDyno](https://github.com/speak2jerome/llmdyno)
0.7 or later; 0.9 or later runs local models about twice as fast (`uv tool upgrade llmdyno` updates an older one,
and `tharavu doctor` says when yours is older).

```sh
uv tool install llmdyno && llmdyno setup      # llama.cpp for this machine, the sandbox images
uv tool install tharavu-labs                  # or: pip install tharavu-labs
tharavu doctor                                # what this computer still needs, and how to get it
tharavu start                                 # starts the Studio at http://127.0.0.1:8790 and opens it
```

The first time the Studio opens it checks the computer, finds the model that fits and sets you up in a few steps
([what that looks like](https://speak2jerome.github.io/tharavu-labs/#start)). Then add a database under **Sources** (or work in any
folder of files) and ask. The [user guide](docs/guide.md) covers the rest.

From Node, `npx tharavu-labs start` does the same, and `npm install tharavu-labs` gives you a typed client for the
Studio's API ([js/](js/)).

## How it compares

Many products put AI on data. This is where Tharavu Labs sits among them (December 2026; they change quickly).

| Alternative | Good at | Where Tharavu Labs differs |
|---|---|---|
| **Cloud chat with file uploads**: ChatGPT, Claude, Gemini, Julius | The strongest models, nothing to install | On a local model nothing is uploaded. It queries live databases, and data, credentials and answers stay on your machine. |
| **Assistants inside a data platform**: Snowflake Cortex Analyst, Databricks Genie, Copilot in Power BI | Data that already lives in that platform, under its governance, for many users | It works across the systems you already have, without moving data into a platform, on a model you run. |
| **Open-source text-to-SQL**: WrenAI, Vanna | Questions in plain language over a database, for a team | It is a whole analyst: Python and statistics, joins across sources and files, documents, finished deliverables. |
| **Local model apps**: LM Studio, Ollama, Open WebUI | A chat interface for local models, with documents and tools | It adds database connections, a credential vault, a semantic layer, an offline sandbox for the code it runs, and checked deliverables. |
| **Coding agents and notebook assistants** | General programming | Nothing runs on your host and no credential is in reach. Its tools are made for analysis: a data map, metrics, answers shaped as reports. |

Something else is the better choice when:

- your data already lives in one cloud platform and may be processed there: use that platform's assistant;
- a team needs shared dashboards: use a BI tool. Tharavu Labs is a single-user desktop application that works on
  one chat at a time;
- the data is not sensitive and you want the strongest model with nothing to set up: use a cloud assistant, or
  Tharavu Labs on a cloud model;
- there is no GPU: a local model on the CPU is slow (a small one writes a few words a second on four cores).

## Status

Alpha. It is built and used daily on Windows with a local GPU model. macOS and Linux are tested by CI on every
push, including a real model answering a checked question end to end on Linux and the whole suite in the sandbox
on a Mac, but not yet by hand ([Windows, macOS and Linux](docs/platforms.md)). Two cloud providers are tested with real
accounts (OpenAI and Anthropic). A loosely worded question can still get a confident wrong number, so write the
definitions that matter down once. All known gaps: [Known gaps](docs/limitations.md).

## Documentation

| | |
|---|---|
| [Website](https://speak2jerome.github.io/tharavu-labs/) | the overview, questions and answers, and all of the documentation below as web pages |
| [User guide](docs/guide.md) | start and stop, sources, the semantic layer, knowledge, deliverables, schedules, use from a phone |
| [Models](docs/models.md) | local models through LLMDyno, cloud providers, keys, spending limits |
| [Security](SECURITY.md) | what is protected, how, and what is not |
| [Platforms](docs/platforms.md) · [Troubleshooting](docs/troubleshooting.md) | Windows, macOS and Linux; when something goes wrong |
| [API](docs/api.md) · [Plugins](docs/plugins.md) | the Studio's API and Python client; new source types, commands and themes |
| [Development](docs/development.md) | a checkout, the demo data, the tests, releases |
| [Changelog](CHANGELOG.md) · [Ledger](ledger/) | what changed; every request, decision and test run |

MIT licence.
