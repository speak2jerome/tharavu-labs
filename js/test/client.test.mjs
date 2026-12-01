// The client against a stand-in for the Studio's API, and the launcher's choice of runner. Run: npm test
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { Studio, StudioError, answerOf } from "../dist/index.js";

const TURN = [
  { seq: 1, type: "turn_start", turn: 1, text: "Summarise" },
  { seq: 2, type: "message_start", turn: 1, msg: "t1m1", aux: false },
  { seq: 3, type: "block_start", msg: "t1m1", index: "0", kind: "thinking" },
  { seq: 4, type: "block_delta", msg: "t1m1", index: "0", text: "let me look" },
  { seq: 5, type: "block_start", msg: "t1m1", index: "1", kind: "tool_call", name: "bash", id: "c1" },
  { seq: 6, type: "message_start", turn: 1, msg: "t1m2", aux: true },
  { seq: 7, type: "block_start", msg: "t1m2", index: "0", kind: "text" },
  { seq: 8, type: "block_delta", msg: "t1m2", index: "0", text: "a title, not the answer" },
  { seq: 9, type: "message_start", turn: 1, msg: "t1m3", aux: false },
  { seq: 10, type: "block_start", msg: "t1m3", index: "0", kind: "text" },
  { seq: 11, type: "block_delta", msg: "t1m3", index: "0", text: "Fee income was **4.2 M** " },
  { seq: 12, type: "block_delta", msg: "t1m3", index: "0", text: "in June." },
  { seq: 13, type: "artifact", turn: 1, path: "outputs/fees.png", kind: "image", bytes: 2048 },
  { seq: 14, type: "turn_end", turn: 1, status: "done", stats: { requests: 2, tool_calls: 1, cost_usd: 0.0123 } },
];

function standIn() {
  const seen = [];
  let sent = false;
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      seen.push({ method: req.method, url: req.url, body, type: req.headers["content-type"] });
      const json = (code, data) => {
        res.writeHead(code, { "content-type": "application/json" });
        res.end(JSON.stringify(data));
      };
      if (req.url === "/api/sessions" && req.method === "POST") return json(200, { id: "s1", title: JSON.parse(body).title ?? "Untitled", model: JSON.parse(body).model ?? null, cost_usd: 0 });
      if (req.url === "/api/sessions/s1/messages") {
        sent = true;
        return json(200, { ok: true, turn: 1 });
      }
      if (req.url === "/api/sessions/s1") return json(200, { session: { id: "s1" }, events: sent ? TURN : [] });
      if (req.url === "/api/models/choices") return json(200, [{ id: "p1", name: "Local", kind: "local", local: true, default: true, price: {} }]);
      if (req.url.startsWith("/api/kb/search")) return json(200, { hits: [], query: new URL(req.url, "http://x").searchParams.get("q") });
      if (req.url === "/api/semantic/query") return json(200, { columns: ["region", "fee_income"], rows: [["West", 270]], sql: "WITH …" });
      if (req.url === "/api/uploads") return json(200, { ok: true, type: req.headers["content-type"] });
      if (req.url === "/api/sessions/nope") return json(404, { detail: "no such session" });
      return json(500, { detail: "unexpected " + req.url });
    });
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve({ server, seen, url: `http://127.0.0.1:${server.address().port}` })));
}

test("the answer of a turn is the last text of the main conversation", () => {
  const a = answerOf(TURN);
  assert.equal(a.text, "Fee income was **4.2 M** in June.");
  assert.equal(a.status, "done");
  assert.deepEqual(a.files, [{ path: "outputs/fees.png", kind: "image", bytes: 2048 }]);
  assert.equal(a.stats.cost_usd, 0.0123);
  assert.equal(answerOf([{ seq: 1, type: "turn_start" }]).status, "error");
});

test("a chat, a question, an answer", async () => {
  const { server, seen, url } = await standIn();
  try {
    const studio = new Studio({ url: url + "/" });
    const chat = await studio.newChat({ title: "Fees", model: "p1", new_workspace: "Q2 review", kb: [], memory: "facts" });
    assert.equal(chat.id, "s1");
    assert.deepEqual(JSON.parse(seen[0].body), { title: "Fees", model: "p1", new_workspace: "Q2 review", kb: [], memory: "facts" });
    const events = [];
    const answer = await studio.ask("s1", "What was fee income in June?", { pollMs: 5, onEvent: (e) => events.push(e.type) });
    assert.equal(answer.text, "Fee income was **4.2 M** in June.");
    assert.equal(events[0], "turn_start");
    assert.equal(events.at(-1), "turn_end");
    const sent = seen.find((r) => r.url === "/api/sessions/s1/messages");
    assert.deepEqual(JSON.parse(sent.body), { text: "What was fee income in June?", attachments: [] });

    assert.equal((await studio.models())[0].name, "Local");
    assert.deepEqual((await studio.metric(["fee_income"], { by: ["region"] })).rows, [["West", 270]]);
    assert.deepEqual(JSON.parse(seen.find((r) => r.url === "/api/semantic/query").body), { metrics: ["fee_income"], by: ["region"] });
    await studio.search("leave policy", { collections: ["kb_a", "kb_b"], k: 3 });
    assert.ok(seen.some((r) => r.url === "/api/kb/search?q=leave+policy&collections=kb_a%2Ckb_b&k=3"));
    const up = await studio.upload("s1", new Blob(["a,b\n1,2\n"]), "t.csv");
    assert.match(up.type, /^multipart\/form-data/);
  } finally {
    server.close();
  }
});

test("the Studio's own message comes through as the error", async () => {
  const { server, url } = await standIn();
  try {
    const studio = new Studio({ url });
    await assert.rejects(() => studio.events("nope"), (e) => e instanceof StudioError && e.status === 404 && e.message === "no such session");
  } finally {
    server.close();
  }
  await assert.rejects(() => new Studio({ url: "http://127.0.0.1:9" }).status(), (e) => e instanceof StudioError && /is it running/.test(e.message));
});

test("the launcher says which runner it would use, and runs it", () => {
  const cli = fileURLToPath(new URL("../dist/cli.js", import.meta.url));
  const node = process.execPath;
  const env = { ...process.env, THARAVU_COMMAND: JSON.stringify([node, "-e", 'console.log(process.argv.slice(1).join("|"))']) };
  let r = spawnSync(node, [cli, "--runner"], { env, encoding: "utf8" });
  assert.match(r.stdout, /^THARAVU_COMMAND: /);
  // every word arrives as it was given, also one with a space or a quote in it (a model's name)
  r = spawnSync(node, [cli, "use", "Qwen 3.8 27B", 'say "hi"', "--json"], { env, encoding: "utf8" });
  assert.equal(r.status, 0, r.stderr);
  assert.equal(r.stdout.trim(), 'use|Qwen 3.8 27B|say "hi"|--json');
  // and the exit code of the command is the exit code of the launcher
  const failing = { ...process.env, THARAVU_COMMAND: JSON.stringify([node, "-e", "process.exit(3)"]) };
  assert.equal(spawnSync(node, [cli, "doctor"], { env: failing }).status, 3);
});

test("the launcher never takes itself for the installed program", () => {
  // npm gives a package's command a name on the PATH: a link to the file (macOS, Linux) or a few lines that start it
  // (Windows). A launcher that found such a name and ran it as "the installed tharavu" started itself, which found
  // the name again: without end, until the machine gave up (CI on Linux, 2026-12-01).
  const cli = fileURLToPath(new URL("../dist/cli.js", import.meta.url));
  const node = process.execPath;
  const win = process.platform === "win32";
  const tmp = mkdtempSync(join(tmpdir(), "tharavu-launcher-"));
  const [itself, linked, real] = ["itself", "linked", "real"].map((d) => join(tmp, d));
  for (const d of [itself, linked, real]) mkdirSync(d);
  try {
    if (win) {
      writeFileSync(join(itself, "tharavu.cmd"), ["@ECHO off", String.raw`node "%~dp0\node_modules\tharavu-labs\dist\cli.js" %*`, ""].join("\r\n"));
      writeFileSync(join(real, "tharavu.cmd"), "@echo real %*\r\n");
    } else {
      writeFileSync(join(itself, "tharavu"), '#!/bin/sh\nexec node "$(dirname "$0")/../lib/node_modules/tharavu-labs/dist/cli.js" "$@"\n', { mode: 0o755 });
      symlinkSync(cli, join(linked, "tharavu"));
      chmodSync(cli, 0o755);
      writeFileSync(join(real, "tharavu"), '#!/bin/sh\necho real "$@"\n', { mode: 0o755 });
    }
    const run = (path, args, more = {}) => {
      const env = { ...process.env, PATH: path.join(delimiter), ...more };
      delete env.THARAVU_COMMAND;
      if (!("THARAVU_LAUNCHER" in more)) delete env.THARAVU_LAUNCHER;
      return spawnSync(node, [cli, ...args], { env, encoding: "utf8", timeout: 20000 });
    };
    // only itself on the PATH: there is nothing to run, and it says so at once
    let r = run([itself, linked], ["--runner"]);
    assert.equal(r.stdout.trim(), "none", r.stderr);
    assert.equal(r.status, 1);
    r = run([itself, linked], ["start"]);
    assert.equal(r.status, 1);
    assert.match(r.stderr, /no way to run one was found/);
    // itself first, the real program after it: the real one is used
    r = run([itself, linked, real], ["--runner"]);
    assert.match(r.stdout.trim(), /^installed: .*real[\\/]tharavu(\.cmd)?$/i, r.stdout + r.stderr);
    r = run([itself, linked, real], ["status", "--json"]);
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stdout.trim(), /^real "?status"? "?--json"?$/);
    // and a launcher that was started by a launcher does not look for an installed one again
    r = run([real], ["--runner"], { THARAVU_LAUNCHER: "1" });
    assert.equal(r.stdout.trim(), "none", r.stderr);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});
