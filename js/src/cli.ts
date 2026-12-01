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
 *
 * The package's only command is `tharavu-labs`: `tharavu` is the Python program's own name and stays its alone.
 */
import { spawnSync } from "node:child_process";
import { accessSync, constants, readFileSync, realpathSync, statSync } from "node:fs";
import { delimiter, join } from "node:path";
import { fileURLToPath } from "node:url";

const PACKAGE = "tharavu-labs";
const win = process.platform === "win32";
/** Set for whatever this launcher starts: a launcher that finds it set was started by a launcher. */
const STARTED = "THARAVU_LAUNCHER";

const SELF = (() => {
  try {
    return realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return "";
  }
})();

/**
 * Is the program at `path` this launcher under another name: a link to this file, or the few lines npm writes to
 * start it? Taking it for the installed `tharavu` starts this program again, which finds it again, without end
 * (found by CI on Linux, 2026-12-01, where it took the machine down).
 */
export function isThisLauncher(path: string): boolean {
  try {
    if (SELF && realpathSync(path) === SELF) return true;
    if (statSync(path).size > 8192) return false; // npm's own scripts are a few lines; a real program is not
    return /node_modules[\\/]+tharavu-labs[\\/]/.test(readFileSync(path, "utf8"));
  } catch {
    return false;
  }
}

/** Every program of this name on the PATH, in the PATH's order. */
function all(program: string): string[] {
  const dirs = (process.env.PATH ?? "").split(delimiter).filter(Boolean);
  const endings = win ? (process.env.PATHEXT ?? ".COM;.EXE;.BAT;.CMD").split(";").filter(Boolean) : [""];
  const out: string[] = [];
  for (const dir of dirs) {
    for (const ending of endings) {
      const path = join(dir, program + ending);
      try {
        if (!statSync(path).isFile()) continue;
        if (!win) accessSync(path, constants.X_OK);
        out.push(path);
      } catch {
        // not there, or not a program
      }
    }
  }
  return out;
}

/** The full path of a program on the PATH, or null. Never this launcher itself. */
function find(program: string): string | null {
  const found = all(program).filter((p) => !isThisLauncher(p));
  // on Windows prefer a real program over a script of the same name: it can be started without a shell
  return found.find((p) => /\.exe$/i.test(p)) ?? found[0] ?? null;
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
  // started by a launcher already: whatever `tharavu` is on the PATH led back here, so it is not used again
  const installed = process.env[STARTED] ? null : find("tharavu");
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
  const env = { ...process.env, [STARTED]: "1" };
  const done = script
    ? spawnSync([quote(r.program), ...args.map(quote)].join(" "), { stdio: "inherit", shell: true, env })
    : spawnSync(r.program, args, { stdio: "inherit", env });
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
if (/cli\.js$|tharavu-labs(\.cmd|\.ps1)?$/.test(invoked)) {
  process.exit(main(process.argv.slice(2)));
}
