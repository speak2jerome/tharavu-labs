"""da: the sandbox-side client of the Tharavu Labs gateway.

As a command:    da sql "SELECT …"      da pull erp "SELECT …" --as txns      da --help
As a module:     import da;  df = da.sql("SELECT …");  da.save(df, "my_table");  da.call("conn list")

The gateway runs on the host and holds everything the sandbox must not: credentials, database drivers, Power BI.
This client only sends a command name and arguments, and prints or returns the result. Standard library only.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

URL = os.environ.get("DA_URL", "http://127.0.0.1:8791").rstrip("/")
TOKEN = os.environ.get("DA_TOKEN", "")
WORKSPACE = os.environ.get("DA_WORKSPACE", "/workspace")
TIMEOUT = float(os.environ.get("DA_TIMEOUT", "1200"))
_SPEC_CACHE = os.path.join(os.environ.get("TMPDIR", "/tmp"), "da_commands.json")


class DaError(RuntimeError):
    """A command the gateway refused or could not complete. `.hint` says what to try next, when there is one."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message + (f"\nhint: {hint}" if hint else ""))
        self.message, self.hint = message, hint


# ---------------------------------------------------------------------------------------------- transport
def _request(path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never through an HTTP proxy
    try:
        with opener.open(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        return {"ok": False, "error": f"the gateway answered HTTP {e.code}: {detail}"}
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        return {"ok": False, "error": f"cannot reach the analytics gateway at {URL}: {getattr(e, 'reason', e)}",
                "hint": "the Studio on the host may be stopped; tell the user"}


def commands(refresh: bool = False) -> list[dict]:
    """The gateway's command registry (cached briefly, so help and parsing stay fast)."""
    if not refresh:
        try:
            if time.time() - os.path.getmtime(_SPEC_CACHE) < 120:
                with open(_SPEC_CACHE, encoding="utf-8") as f:
                    return json.load(f)
        except (OSError, ValueError):
            pass
    r = _request("/agent/commands")
    if "commands" not in r:
        raise DaError(r.get("error") or "the gateway did not return its commands", r.get("hint"))
    try:
        with open(_SPEC_CACHE, "w", encoding="utf-8") as f:
            json.dump(r["commands"], f)
    except OSError:
        pass
    return r["commands"]


# ---------------------------------------------------------------------------------------------- Python API
def call(command: str, check: bool = False, **args) -> dict:
    """Run any da command; returns its result as a dict. With check=True a failure raises DaError."""
    r = _request("/agent/call", {"command": command, "args": {k: v for k, v in args.items() if v is not None}})
    if check and not r.get("ok"):
        raise DaError(r.get("error", "command failed"), r.get("hint"))
    return r


def _read(rel_path: str):
    import pandas as pd
    return pd.read_parquet(os.path.join(WORKSPACE, rel_path))


def sql(query: str, save_as: str | None = None):
    """Run DuckDB SQL at the gateway (cache.*, files.*, <conn>.<schema>.<table>, pbi.*) -> pandas DataFrame."""
    out = f"cache/results/py_{uuid.uuid4().hex[:12]}.parquet"
    r = call("sql", check=True, query=query, out=out, save_as=save_as, rows=1)
    if not r.get("saved"):
        import pandas as pd
        return pd.DataFrame()
    try:
        return _read(out)
    finally:
        try:
            os.remove(os.path.join(WORKSPACE, out))
        except OSError:
            pass


def pull(conn: str, query: str, name: str | None = None, refresh: bool = False):
    """Run a query at a source (in the source's language), cache it, and return it as a DataFrame."""
    r = call("pull", check=True, conn=conn, query=query, as_name=name, refresh=refresh)
    return sql(f"SELECT * FROM {r['saved_table']}")


def table(name: str):
    """A whole table as a DataFrame: 'cache.txns', 'files.branch_master', 'erp.core.accounts'."""
    return sql(f"SELECT * FROM {name}")


def save(df, name: str) -> str:
    """Store a DataFrame in the local cache as cache.<name>, so SQL, Power BI and decks can use it."""
    tmp = f"cache/results/up_{uuid.uuid4().hex[:12]}.parquet"
    full = os.path.join(WORKSPACE, tmp)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    df.to_parquet(full, index=False)
    try:
        call("sql", check=True, query=f"SELECT * FROM '/workspace/{tmp}'", save_as=name, rows=1)
    finally:
        try:
            os.remove(full)
        except OSError:
            pass
    return f"cache.{name}"


# ---------------------------------------------------------------------------------------------- rendering
def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v != v:
            return ""
        if v == int(v) and abs(v) < 1e15:
            return str(int(v))
        return f"{v:.6g}" if abs(v) < 1e-3 or abs(v) >= 1e15 else f"{v:.4f}".rstrip("0").rstrip(".")
    if isinstance(v, (list, dict)):
        v = json.dumps(v, ensure_ascii=False, default=str)
    s = str(v).replace("\r", " ").replace("\n", " ").replace("|", "¦")
    return s if len(s) <= 120 else s[:117] + "…"


def render(r: dict) -> str:
    """The result as text for a terminal: a status line, an optional table, then note / saved / hint lines."""
    # `attention` is the gateway's watchdog speaking to the analyst (running long, repeating itself, a refusal):
    # printed last, so it is the freshest thing read
    attention = [f"attention: {a}" for a in r.get("attention") or []]
    if not r.get("ok"):
        out = [f"error: {r.get('error', 'unknown error')}"]
        if r.get("text"):                   # what exactly is wrong (a check's list of things to fix): without it
            out.append(r["text"].rstrip())  # "3 things to fix" leaves the analyst guessing which three
        out += [f"note: {n}" for n in r.get("notes") or []]
        if r.get("hint"):
            out.append(f"hint: {r['hint']}")
        return "\n".join(out + attention)
    out = [f"ok: {r.get('summary', 'done')}"]
    if r.get("text"):
        out += ["", r["text"].rstrip()]
    t = r.get("table")
    if t and t.get("columns"):
        out.append(" | ".join(_cell(c) for c in t["columns"]))
        out += [" | ".join(_cell(v) for v in row) for row in t.get("rows", [])]
        if t.get("total_rows", 0) > t.get("shown", 0):
            out.append(f"(showing {t['shown']} of {t['total_rows']:,} rows)")
    for n in r.get("notes") or []:
        out.append(f"note: {n}")
    if r.get("saved_table"):
        out.append(f"table: {r['saved_table']}")
    for s in r.get("saved") or []:
        out.append(f"saved: {s}")
    if r.get("hint"):
        out.append(f"hint: {r['hint']}")
    return "\n".join(out + attention)


# ---------------------------------------------------------------------------------------------- command line
def _usage(spec: dict) -> str:
    parts = [f"da {spec['name']}"]
    for a in spec["args"]:
        if a["name"].startswith("-"):
            item = a["name"] if a["kind"] == "bool" else f"{a['name']} <{a['key']}>"
        else:
            item = f"<{a['name']}>"
        parts.append(item if a["required"] and a["default"] is None else f"[{item}]")
    lines = ["usage: " + " ".join(parts), "", spec["summary"], ""]
    for a in spec["args"]:
        lines.append(f"  {a['name']:<12} {a['help']}" + (f" (default {a['default']})" if a["default"] not in (None, False) else ""))
    if spec.get("stdin"):
        lines.append(f"  The {spec['stdin']} can also come on standard input, e.g.  da {spec['name']} <<'Q'\\n…\\nQ")
    if spec.get("examples"):
        lines += ["", "examples:"] + ["  " + e for e in spec["examples"]]
    return "\n".join(lines)


def _overview(specs: list[dict]) -> str:
    lines = ["da: data sources, analytics engine, Power BI and decks, through the host gateway.",
             "usage: da <command> [arguments]     da <command> --help     da guide     (add --json for raw JSON)", ""]
    groups: dict[str, list[dict]] = {}
    for s in specs:
        groups.setdefault(s["group"], []).append(s)
    for g, items in groups.items():
        lines.append(f"{g}:")
        for s in items:
            first = s["summary"].split(". ")[0].rstrip(".")
            lines.append(f"  {s['name']:<16} {first if len(first) <= 96 else first[:95] + '…'}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _group_help(head: str, specs: list[dict]) -> str:
    """`da pbi --help`: the commands of one family, a line each. (In the first real chats the analyst asked for
    exactly this and got "unknown command".)"""
    lines = [f"ok: da {head}: {len(specs)} commands"]
    width = max(len(s["name"]) for s in specs) + 3
    for s in specs:
        first = s["summary"].split(". ")[0].rstrip(".")
        lines.append(f"  {'da ' + s['name']:<{width + 3}} {first if len(first) <= 100 else first[:99] + '…'}")
    lines.append(f"hint: da {head} <command> --help shows one command's arguments and examples")
    return "\n".join(lines)


def _match(argv: list[str], specs: list[dict]) -> tuple[dict | None, list[str]]:
    best = None
    for s in specs:
        words = s["name"].split()
        if argv[:len(words)] == words and (best is None or len(words) > len(best["name"].split())):
            best = s
    return best, (argv[len(best["name"].split()):] if best else argv)


def _parse(spec: dict, rest: list[str]) -> dict:
    flags = {a["name"]: a for a in spec["args"] if a["name"].startswith("-")}
    positional = [a for a in spec["args"] if not a["name"].startswith("-")]
    out: dict = {}
    words: list[str] = []
    i = 0
    while i < len(rest):
        tok = rest[i]
        name, eq, val = tok.partition("=")
        if tok in flags or (eq and name in flags):
            a = flags[name if eq else tok]
            if a["kind"] == "bool":
                out[a["key"]] = True if not eq else val.lower() in ("1", "true", "yes", "on")
            elif eq:
                out[a["key"]] = val
            else:
                i += 1
                if i >= len(rest):
                    raise DaError(f"{tok} needs a value", _usage(spec).splitlines()[0])
                out[a["key"]] = rest[i]
        elif tok.startswith("--") and len(tok) > 2 and not words and name not in flags and " " not in tok:
            raise DaError(f"unknown option {name} for 'da {spec['name']}'", _usage(spec).splitlines()[0])
        else:
            words.append(tok)
        i += 1
    for n, a in enumerate(positional):
        if not words:
            break
        if a.get("rest"):
            # a pass-through command line: keep each word a word ("Asha's report.pbix" must survive the trip)
            import shlex
            out[a["key"]] = shlex.join(words)
            words = []
        elif n == len(positional) - 1:
            out[a["key"]] = " ".join(words)
            words = []
        else:
            out[a["key"]] = words.pop(0)
    if words:
        raise DaError(f"unexpected argument(s): {' '.join(words)[:80]}", _usage(spec).splitlines()[0])
    return out


def skill_dirs() -> list[str]:
    """Where analysis recipes live: the ones that come with da, then the ones plugins add (mounted read-only)."""
    return [os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills"),
            os.path.join(os.environ.get("DA_EXT", "/opt/da_ext"), "skills")]


def run_skill(name: str, rest: list[str]) -> int:
    """Run an analysis recipe in this sandbox's Python."""
    import re
    import subprocess
    dirs = skill_dirs()
    path = next((os.path.join(d, name + ".py") for d in dirs if os.path.isfile(os.path.join(d, name + ".py"))), None)
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or path is None:
        have = sorted({f[:-3] for d in dirs if os.path.isdir(d) for f in os.listdir(d) if f.endswith(".py") and not f.startswith("_")})
        print(f"error: there is no skill '{name}'")
        print("hint: skills: " + (", ".join(have) or "none installed") + "   (da skill list describes them)")
        return 2
    # a plugin's skill may use the helpers of the built-in ones (`from _common import …`)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(x for x in (dirs[0], os.environ.get("PYTHONPATH", "")) if x)}
    return subprocess.call([sys.executable, path, *rest], env=env)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    raw_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    try:
        specs = commands()
    except DaError as e:
        print(f"error: {e.message}" + (f"\nhint: {e.hint}" if e.hint else ""))
        return 1
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(_overview(specs))
        return 0
    if argv[:2] == ["skill", "run"] and len(argv) >= 3 and not argv[2].startswith("-"):
        return run_skill(argv[2], argv[3:])          # skills are Python here in the sandbox, not gateway commands
    spec, rest = _match(argv, specs)
    if spec is None:
        specs = commands(refresh=True)
        spec, rest = _match(argv, specs)
    if spec is None:
        group = [s for s in specs if s["name"].split()[0] == argv[0]]
        if group and (len(argv) == 1 or argv[1] in ("-h", "--help", "help", "list", "commands")):
            print(_group_help(argv[0], group))       # `da pbi --help`: what the group can do, one line each
            return 0
        family = [s["name"] for s in group]
        print(f"error: unknown command 'da {' '.join(argv[:2])}'")
        print("hint: " + ("did you mean: " + ", ".join("da " + f for f in family) if family else "da --help lists the commands"))
        return 2
    if any(a in ("-h", "--help") for a in rest):
        print(_usage(spec))
        return 0
    try:
        args = _parse(spec, rest)
    except DaError as e:
        print(f"error: {e.message}" + (f"\nhint: {e.hint}" if e.hint else ""))
        return 2
    key = spec.get("stdin")
    if key and (args.get(key) in (None, "", "-")) and not sys.stdin.isatty():
        args[key] = sys.stdin.read()
    result = call(spec["name"], **args)
    print(json.dumps(result, ensure_ascii=False, default=str) if raw_json else render(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
