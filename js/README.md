<p align="center">
  <img src="https://raw.githubusercontent.com/speak2jerome/tharavu-labs/main/docs/brand/logo-256.png" width="112" height="112" alt="Tharavu Labs">
</p>

<h1 align="center">Tharavu Labs</h1>

<p align="center"><b>A private AI data analyst for sensitive data.<br>It runs on your computer, on a model you run.</b></p>

<p align="center"><a href="https://speak2jerome.github.io/tharavu-labs/">Website</a> · <a href="https://speak2jerome.github.io/tharavu-labs/docs/guide/">User guide</a> · <a href="https://speak2jerome.github.io/tharavu-labs/docs/api/">API</a> · <a href="https://github.com/speak2jerome/tharavu-labs">GitHub</a></p>

<p align="center">
  <a href="https://github.com/speak2jerome/tharavu-labs/actions/workflows/ci.yml?query=branch%3Amain"><img src="https://github.com/speak2jerome/tharavu-labs/actions/workflows/ci.yml/badge.svg?branch=main&event=push" alt="CI"></a>
  <a href="https://github.com/speak2jerome/tharavu-labs/releases/latest"><img src="https://img.shields.io/badge/release-v0.7.1-e8a15c" alt="Latest release"></a>
  <a href="https://pypi.org/project/tharavu-labs/"><img src="https://img.shields.io/badge/PyPI-v0.7.1-e8a15c" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/tharavu-labs"><img src="https://img.shields.io/badge/npm-v0.7.1-e8a15c" alt="npm"></a>
  <a href="https://speak2jerome.github.io/tharavu-labs/"><img src="https://img.shields.io/badge/docs-speak2jerome.github.io-b9571f" alt="Documentation"></a>
  <a href="https://github.com/speak2jerome/tharavu-labs/blob/main/LICENSE"><img src="https://img.shields.io/badge/licence-MIT-b9571f" alt="MIT licence"></a>
  <img src="https://img.shields.io/badge/Python-3.12%20%7C%203.13-b9571f" alt="Python 3.12 and 3.13">
  <br>
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-7a6a5a" alt="Windows, Linux and macOS">
  <img src="https://img.shields.io/badge/arch-x86--64%20%7C%20Apple%20Silicon-7a6a5a" alt="x86-64 and Apple Silicon">
</p>

Tharavu Labs is an AI analyst for data that should not leave your hands: customer and patient records, finance,
payroll, anything under contract or regulation (*tharavu* is Tamil for *data*). Ask in plain language. It connects
to your databases and files, works the answer out in SQL and Python, computes each number the way your business
defines it, quotes your own documents, and delivers the result as a report, a deck, a workbook or a Power BI
report. On a local model, your data, your credentials and the answers stay on your machine.

![A finished answer in the Studio: the finding, a table, and the chart where it is discussed](https://raw.githubusercontent.com/speak2jerome/tharavu-labs/main/docs/screenshots/answer_light.jpg)

**This package is its Node side:** `npx tharavu-labs` to run it, and a typed client for the Studio's API, for
scripts and services on the same computer.

## What you need

- **Python 3.12 or newer**, through [uv](https://docs.astral.sh/uv/) or pipx: the analyst is a Python program, and
  `npx tharavu-labs` runs it with whichever is there.
- **[Docker](https://www.docker.com/)**: the analyst's code runs in an offline sandbox.
- **[LLMDyno](https://github.com/speak2jerome/llmdyno) 0.7 or later** (`uv tool install llmdyno && llmdyno setup`): llama.cpp for
  your hardware, and a model sized to your graphics card before anything is downloaded. 0.9 or later runs local
  models about twice as fast.
- Node.js 20 or newer for this package.

## Start it

```sh
npx tharavu-labs doctor     # what this computer still needs, and how to get it
npx tharavu-labs start      # start the Studio at http://127.0.0.1:8790 and open it
npx tharavu-labs stop
```

`npx tharavu-labs …` runs the `tharavu …` command with whatever is there: an installed `tharavu`, else `uvx`, else
`pipx`. Nothing is installed behind your back; `npx tharavu-labs --runner` says which one it would use. To install
it for good: `uv tool install tharavu-labs`. The first time the Studio opens, it checks the computer, finds the
model that fits and sets you up in a few steps.

## Talk to it

```sh
npm install tharavu-labs
```

```ts
import { Studio } from "tharavu-labs";

const studio = new Studio();                                   // http://127.0.0.1:8790
const chat = await studio.newChat({ title: "Fee income", new_workspace: "Q2 review" });

const answer = await studio.ask(chat.id, "What was fee income by region in June? Chart it.", {
  onEvent: (e) => e.type === "tool_result" && console.log("…", e.name),
});
console.log(answer.text);            // Markdown
console.log(answer.files);           // [{ path: "outputs/fee_by_region.png", kind: "image", bytes: … }]
console.log(answer.stats.cost_usd);  // 0 on a local model

// follow a chat live (Node 22+, browsers)
const stop = studio.stream(chat.id, (e) => console.log(e.type));

// the semantic layer and the knowledge base, without the analyst
const fees = await studio.metric(["fee_income"], { by: ["region"], where: "month = '2026-06'" });
const hits = await studio.search("what is the leave policy for contractors?");
```

Everything else the Studio's pages can do is one call away: `studio.call("GET", "/api/…")`. The whole API is in
the [API reference](https://speak2jerome.github.io/tharavu-labs/docs/api/). Types are included.

The Studio answers on this computer only, so this client is for scripts and services on the same machine. It holds
no credentials: a source's secrets and a provider's key can be set through the API, never read.

## Why it is built this way

- **Local first.** The model runs on your machine, on llama.cpp. A cloud model (Anthropic, OpenAI, Gemini, Bedrock
  and others) is there per conversation, on your own key, and the Studio says plainly what is then sent.
- **Secure by design.** The agent works in an offline Docker sandbox with no internet, no route to your databases
  and no credentials; the host runs the queries, read-only. Keys are encrypted (AES-256-GCM).
- **Your numbers, your definitions.** A semantic layer holds what your business means by *fee income* or *active
  customer*, and the analyst computes from it.

More: the [website](https://speak2jerome.github.io/tharavu-labs/), [security](https://speak2jerome.github.io/tharavu-labs/docs/security/),
[models](https://speak2jerome.github.io/tharavu-labs/docs/models/), [changelog](https://speak2jerome.github.io/tharavu-labs/docs/changelog/).

MIT licence.
