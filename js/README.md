<p align="center">
  <img src="https://raw.githubusercontent.com/speak2jerome/tharavu-labs/main/docs/brand/logo-256.png" width="112" height="112" alt="Tharavu Labs">
</p>

# tharavu-labs (npm)

[Tharavu Labs](https://github.com/speak2jerome/tharavu-labs) is a local AI data analyst: a sandboxed agent on a model
on your computer or a cloud one, an encrypted vault for your data sources, a semantic layer, a knowledge base, and
deliverables (Power BI, decks, documents, workbooks), with a web Studio.

This package gives you two things from Node:

## Start it

```sh
npx tharavu-labs doctor     # what this computer still needs (Docker, LLMDyno, a model)
npx tharavu-labs start      # start the Studio and open it
npx tharavu-labs stop
```

The server is a Python program. `npx tharavu-labs …` runs its command (`tharavu …`) with whatever is there: an
installed `tharavu`, else `uvx` ([uv](https://docs.astral.sh/uv/)), else `pipx`. Nothing is installed behind your
back; `npx tharavu-labs --runner` says which one it would use. To install it for good: `uv tool install tharavu-labs`.

## Talk to it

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

Everything else the Studio's pages can do is one call away: `studio.call("GET", "/api/…")`. The API is described in
[docs/api.md](https://github.com/speak2jerome/tharavu-labs/blob/main/docs/api.md).

The Studio answers on this computer only, so this client is for scripts and services on the same machine. It holds
no credentials: a source's secrets and a provider's key can be set through the API, never read.

MIT licensed.
