#!/usr/bin/env node
/**
 * `npx tharavu-labs <command>` runs Tharavu Labs' own command, `tharavu <command>`, which is a Python program.
 *
 * It uses, in this order: a `tharavu` that is already installed; `uvx` (uv), which fetches and runs it without
 * installing anything permanently; `pipx run`. When none is there it says how to get one. Nothing is installed
 * behind your back.
 *
 *     npx tharavu-labs doctor        what this computer still needs
 *     npx tharavu-labs start         start the Studio and open it
 *     npx tharavu-labs --runner      which of the above would be used
 */
import { spawnSync } from "node:child_process";

const PACKAGE = "tharavu-labs";
const win = process.platform === "win32";

/** The full path of a program on the PATH, or null. */
function find(program: string): string | null {
  const r = spawnSync(win ? "where" : "which", [program], { encoding: "utf8" });
  if (r.status !== 0) return null;
  const lines = r.stdout.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  // on Windows prefer a real program over a script of the same name: it can be started without a shell
  return lines.find((p) => /\.exe$/i.test(p)) ?? lines[0] ?? null;
}

export interface Runner {
  program: string;
  args: string[];
  how: string;
}

/** The command line that runs `tharavu`, or null when no way to run Python programs was found. */
export function runner(): Runner | null {
  const given = process.env.THARAVU_COMMAND;
  if (given) {
    // a JSON list (["python", "-m", "tharavu_labs.cli"]) or words separated by spaces
    const words: string[] = given.trim().startsWith("[") ? JSON.parse(given) : given.trim().split(/\s+/);
    return { program: words[0], args: words.slice(1), how: "THARAVU_COMMAND" };
  }
  const installed = find("tharavu");
  if (installed) return { program: installed, args: [], how: "installed" };
  const uvx = find("uvx");
  if (uvx) return { program: uvx, args: ["--from", PACKAGE, "tharavu"], how: "uvx" };
  const pipx = find("pipx");
  if (pipx) return { program: pipx, args: ["run", "--spec", PACKAGE, "tharavu"], how: "pipx" };
  return null;
}

function run(r: Runner, argv: string[]): number {
  const args = [...r.args, ...argv];
  // A .cmd or .bat (Windows) can only be started through the shell, which needs every word quoted by hand.
  const script = win && /\.(cmd|bat)$/i.test(r.program);
  const quote = (s: string) => `"${s.replace(/"/g, '\\"')}"`;
  const done = script
    ? spawnSync([quote(r.program), ...args.map(quote)].join(" "), { stdio: "inherit", shell: true })
    : spawnSync(r.program, args, { stdio: "inherit" });
  if (done.error) {
    console.error(`could not run ${r.program}: ${done.error.message}`);
    return 1;
  }
  return done.status ?? 1;
}

function main(argv: string[]): number {
  const r = runner();
  if (argv[0] === "--runner") {
    console.log(r ? `${r.how}: ${[r.program, ...r.args].join(" ")}` : "none");
    return r ? 0 : 1;
  }
  if (!r) {
    console.error(
      [
        "Tharavu Labs is a Python program, and no way to run one was found here.",
        "",
        "Install uv (https://docs.astral.sh/uv/), then either",
        "    uv tool install tharavu-labs     and run:  tharavu start",
        "or run this again: npx tharavu-labs start   (it then uses uvx, without installing anything permanently).",
        "",
        "With pip instead:  pip install tharavu-labs",
      ].join("\n"),
    );
    return 1;
  }
  return run(r, argv);
}

const invoked = (process.argv[1] ?? "").replace(/\\/g, "/");
if (/cli\.js$|tharavu(-labs)?(\.cmd|\.ps1)?$/.test(invoked)) {
  process.exit(main(process.argv.slice(2)));
}
