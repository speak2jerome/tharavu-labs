"""Power BI: semantic-model authoring through Microsoft's Power BI Modeling MCP, and building, seeing and driving
reports in Power BI Desktop through pbidriver.

Why the agent never writes Power Query (M)
------------------------------------------
Power BI Desktop runs on the host, as the user. M is a general data-access language: `File.Contents` reads any
file, `Web.Contents` reaches the network, script visuals run Python. An agent that could put its own M into the
model would have a way around the sandbox. So:

* `da pbi table --from <SQL>` is the only way data enters a model. The gateway runs the SQL in the engine, writes
  the result as a Parquet file inside the project, and generates the M that reads exactly that file.
* `da model call` (the Modeling MCP passthrough) refuses anything that carries M or changes data sources.
* Before any command that could evaluate M or render visuals, the project's files are checked: M that the
  gateway did not generate, dynamic evaluation and script visuals stop the command (`guard_project`).

DAX is safe in this sense (it cannot read files or the network), so measures, calculated columns, calculated
tables and DAX queries are open to the agent.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import commands as _commands
from . import config, guides, pbi_offline
from .approvals import approvals
from .commands import Arg, command, fail, ok, rows_table, table_result
from .connectors import Connector, ConnectorError, Result, register
from .connectors.base import rows_to_arrow
from .engine import EngineError, NAME_RE, engine

PORT = int(os.environ.get("PBIDRIVER_PORT", "9333"))
NOWIN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
# friendly names -> pbidriver / Power BI visual types (the native names are accepted too)
VISUAL_TYPES = {"card": "card", "column": "clusteredColumnChart", "stackedcolumn": "columnChart", "bar": "clusteredBarChart",
                "stackedbar": "barChart", "line": "lineChart", "area": "areaChart", "pie": "pieChart", "donut": "donutChart",
                "table": "tableEx", "matrix": "pivotTable", "slicer": "slicer", "textbox": "textbox", "text": "textbox",
                "kpi": "cardVisual"}
NATIVE_TYPES = {"card", "cardVisual", "columnChart", "clusteredColumnChart", "barChart", "clusteredBarChart", "lineChart",
                "areaChart", "pieChart", "donutChart", "tableEx", "pivotTable", "slicer", "textbox"}


class PbiError(Exception):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ====================================================================== pbidriver (CLI: one JSON object per call)
def _driver_exe() -> str:
    exe = Path(os.sys.executable).parent / "pbidriver.exe"
    return str(exe) if exe.exists() else "pbidriver"


def drv(*args: str, timeout: float = 240, check: bool = True) -> dict:
    why = pbi_offline.reason()
    if why:                                               # nothing below can work: say so instead of failing oddly
        raise PbiError(f"Power BI Desktop is not available here: {why}", "da pbi guide says what works without it")
    try:
        p = subprocess.run([_driver_exe(), *[str(a) for a in args]], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, creationflags=NOWIN, cwd=str(config.STATE / "runtime"))
    except subprocess.TimeoutExpired:
        raise PbiError(f"Power BI did not answer within {int(timeout)} s ({args[0]})",
                       "check for a dialog with: da pbi status") from None
    text = p.stdout.strip()
    # The JSON object starts on a line of its own. Other lines can precede it (pywin32 sometimes prints notes
    # about its COM cache, and those contain braces), so the first "{" in the output is not a safe place to start.
    start = re.search(r"^\{", text, re.M)
    try:
        out = json.loads(text[start.start():]) if start else {}
    except ValueError:
        out = {}
    if not out:
        tail = (p.stderr or text).strip()
        usage = re.search(r"usage: pbidriver[^\n]*", tail)
        if usage or "invalid choice" in tail or "unrecognized arguments" in tail:
            last = tail.splitlines()[-1] if tail else ""
            raise PbiError(f"pbidriver did not accept those arguments: {last[-200:]}",
                           f"da pbi run guide lists the commands; `{args[0]}` is used like: {usage.group(0)[:200] if usage else '?'}")
        raise PbiError(f"pbidriver {args[0]} gave no result: {tail[-300:]}")
    global _last_alerts
    if args and args[0] not in ("instances", "guide", "inventory"):
        _last_alerts = out.get("alerts") or None
    if check and not out.get("ok"):
        alerts = out.get("alerts") or {}
        hint = None
        if alerts.get("blocked"):
            hint = "a dialog is blocking Power BI: da pbi run dialog   then   da pbi run dialog --click \"<button>\""
        raise PbiError(str(out.get("error") or f"pbidriver {args[0]} failed"), hint)
    return out


_last_alerts: dict | None = None


def dialog_text(alerts: dict | None) -> str | None:
    """A blocking dialog as one line: its title, what it says, its buttons."""
    if not alerts or not alerts.get("blocked"):
        return None
    d = alerts.get("dialog") or {}
    title, text = str(d.get("title") or "").strip(), " ".join(str(d.get("text") or "").split())
    if title and text.lower().startswith(title.lower()):
        text = text[len(title):].strip()
    buttons = ", ".join(f'"{b}"' if isinstance(b, str) else f'"{b.get("text") or b.get("name")}"' for b in (d.get("buttons") or [])[:5])
    if not title and not text:          # seen with the user's own report: a dialog whose text the driver could not read
        return ("Power BI is blocked by a dialog whose text could not be read. da pbi shot captures the window so you "
                "can look at it (da look <file>)." + (f" Buttons: {buttons}." if buttons else ""))
    return (f'Power BI is blocked by a dialog{", " + chr(34) + title + chr(34) if title else ""}: {text[:400] or "(no text could be read)"}'
            + (f" Buttons: {buttons}." if buttons else ""))


def _dialog_filter(name: str, result: dict) -> None:
    """Every Power BI command says so when a dialog is in the way. In the first real use a dialog sat on the screen
    for minutes while commands reported success or timed out (ledger/PERFORMANCE.md)."""
    global _last_alerts
    if not name.startswith("pbi ") or name in ("pbi guide", "pbi inspect"):
        return
    alerts, _last_alerts = _last_alerts, None
    line = dialog_text(alerts)
    if not line or "auto recovery" in line.lower():
        return
    line += ' Read it with: da pbi run dialog. Answer it with: da pbi run dialog --click "<button>". If you do not know what it means, tell the user.'
    if result.get("ok"):
        result.setdefault("notes", []).append(line)
    else:
        result["hint"] = (result["hint"] + " | " if result.get("hint") else "") + line


_commands.RESULT_FILTERS.append(_dialog_filter)


# ====================================================================== Modeling MCP (stdio client on its own loop)
def _mcp_exe() -> str:
    base = Path.home() / ".vscode" / "extensions"
    found = sorted(base.glob("analysis-services.powerbi-modeling-mcp-*/server/powerbi-modeling-mcp.exe"),
                   key=lambda p: [int(x) for x in re.findall(r"\d+", p.parent.parent.name)[:3]])
    if not found:
        raise PbiError("the Power BI Modeling MCP is not installed",
                       "install the VS Code extension analysis-services.powerbi-modeling-mcp")
    return str(found[-1])


class ModelingMcp:
    """One long-lived session with Microsoft's Power BI Modeling MCP server."""

    def __init__(self):
        self._loop: asyncio.AbstractEventLoop | None = None
        self._session = None
        self._ready = threading.Event()
        self._error: str | None = None
        self._lock = threading.Lock()
        self._stop: asyncio.Event | None = None
        self.connected_port: int | None = None

    def _run(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def main():
            self._stop = asyncio.Event()
            params = StdioServerParameters(command=_mcp_exe(), args=["--start", "--accept-eula"])
            log = open(config.STATE / "logs" / "powerbi-modeling-mcp.log", "a", encoding="utf-8", errors="replace")
            try:
                async with stdio_client(params, errlog=log) as (r, w):
                    async with ClientSession(r, w) as session:
                        await session.initialize()
                        self._session = session
                        self._ready.set()
                        await self._stop.wait()
            except Exception as e:  # the server could not start or died: surface it on the next call
                self._error = f"{type(e).__name__}: {e}"
            finally:
                self._session = None
                self._ready.set()
                log.close()

        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(main())

    def start(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            if not config.settings().get("powerbi_modeling_eula_accepted"):
                raise PbiError("the Power BI Modeling MCP's licence terms have not been accepted for this project",
                               "the user accepts them in the Studio (Settings) or by setting "
                               "powerbi_modeling_eula_accepted in state/settings.json")
            (config.STATE / "logs").mkdir(parents=True, exist_ok=True)
            self._ready.clear()
            self._error = None
            self.connected_port = None
            threading.Thread(target=self._run, daemon=True, name="pbi-modeling-mcp").start()
            self._ready.wait(60)
            if self._session is None:
                raise PbiError(f"the Power BI Modeling MCP did not start: {self._error or 'timeout'}")

    def stop(self) -> None:
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)

    def _await(self, coro, timeout: float):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def tools(self) -> list[dict]:
        self.start()
        res = self._await(self._session.list_tools(), 30)
        return [t.model_dump(by_alias=True, exclude_none=True) for t in res.tools]

    def call(self, tool: str, request: dict, timeout: float = 180):
        """Call a tool with {"request": …}. Returns parsed JSON when the server answers in JSON, else text."""
        self.start()
        try:
            res = self._await(self._session.call_tool(tool, {"request": request}), timeout)
        except TimeoutError:
            raise PbiError(f"the Modeling MCP did not answer within {int(timeout)} s ({tool})") from None
        d = res.model_dump(by_alias=True, exclude_none=True)
        text = "\n".join(c.get("text", "") for c in d.get("content", []) if c.get("type") == "text").strip()
        try:
            data = json.loads(text)
        except ValueError:
            data = text
        failed = d.get("isError") or (isinstance(data, dict) and data.get("success") is False)
        if failed:
            msg = data.get("message") or data.get("error") or text if isinstance(data, dict) else text
            raise PbiError(f"{tool}: {str(msg)[:700]}")
        return data

    def connect(self, model_port: int) -> None:
        if self.connected_port == model_port and self._session is not None:
            return
        self.call("connection_operations", {"operation": "Connect", "dataSource": f"localhost:{model_port}"})
        self.connected_port = model_port


mcp = ModelingMcp()

# ====================================================================== project state
_state_lock = threading.RLock()


def _state_path() -> Path:
    return config.STATE / "runtime" / "powerbi.json"


def current() -> dict | None:
    with _state_lock:
        try:
            return json.loads(_state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None


def _set_current(rec: dict | None) -> None:
    with _state_lock:
        _state_path().parent.mkdir(parents=True, exist_ok=True)
        if rec is None:
            _state_path().unlink(missing_ok=True)
        else:
            _state_path().write_text(json.dumps(rec, indent=1), encoding="utf-8")


_inst_cache: tuple[float, list] = (0.0, [])
INSTANCE_TTL = 6.0          # every pbidriver call starts a process (about 5 s); do not ask twice for the same thing


def instances(fresh: bool = False) -> list[dict]:
    """Every running Power BI Desktop as pbidriver sees it (pid, file, DevTools port, model port, unsaved)."""
    global _inst_cache
    if not fresh and time.time() - _inst_cache[0] < INSTANCE_TTL:
        return _inst_cache[1]
    try:
        found = drv("instances", timeout=60).get("instances") or []
    except PbiError:
        found = []
    _inst_cache = (time.time(), found)
    return found


def forget_instances() -> None:
    global _inst_cache
    _inst_cache = (0.0, [])


def _ours(i: dict) -> bool:
    return i.get("port") == PORT or i.get("devtools_port") == PORT


def instance(fresh: bool = False) -> dict | None:
    """The Power BI Desktop the current report lives in: the one pbidriver launched for the gateway, or, for an
    attached report, the user's own window."""
    cur = current() or {}
    for i in instances(fresh):
        if cur.get("kind") == "attached":
            if i.get("pid") == cur.get("pid"):
                return i
        elif _ours(i):
            return i
    return None


def others() -> list[dict]:
    """Power BI windows the user opened themselves (not launched by the gateway)."""
    return [i for i in instances() if not _ours(i)]


def target() -> list[str]:
    """How pbidriver addresses the current report: by process id when attached, by DevTools port otherwise."""
    cur = current() or {}
    return ["--pid", str(cur["pid"])] if cur.get("kind") == "attached" and cur.get("pid") else ["--port", str(PORT)]


def kind(cur: dict | None = None) -> str:
    """'project' (a .pbip the gateway can build on), 'pbix' (the user's file, read-only here) or 'attached'."""
    return (cur if cur is not None else current() or {}).get("kind") or "project"


def need_open() -> tuple[dict, dict]:
    cur, inst = current(), instance()
    if cur is None or inst is None:
        if cur is not None and cur.get("kind") == "attached":
            _set_current(None)                                   # the user closed their window
        extra = others()
        hint = "start one with: da pbi new <name>   or open one with: da pbi open <file .pbip or .pbix>"
        if extra:
            hint = (f"the user has {len(extra)} Power BI window(s) open ({', '.join(_title(i) for i in extra[:3])}): "
                    "da pbi attach reads one of them. Or " + hint)
        raise PbiError("no Power BI report is open here", hint)
    return cur, inst


READ_ONLY_HINT = {
    "pbix": "a .pbix is the user's file: it can be read and queried here (da pbi model, da pbi dax, da pbi read, "
            "da pbi shot). To add data, pages or visuals, make a project copy first: da pbi convert (the .pbix stays "
            "as it is)",
    "attached": "this report is open in the user's own Power BI window: it can be read (da pbi model, da pbi dax, "
                "da pbi shot), not changed. To build on it, ask the user to save a copy into the workspace, then "
                "da pbi open <file>",
}


def need_project(what: str) -> tuple[dict, dict]:
    """need_open() for commands that change the report: only a project the gateway may build on qualifies."""
    cur, inst = need_open()
    k = kind(cur)
    if k != "project":
        raise PbiError(f"{what} is not possible on this report", READ_ONLY_HINT[k])
    return cur, inst


def _title(i: dict) -> str:
    f = i.get("file") or i.get("title") or ""
    return Path(str(f)).name if f else f"pid {i.get('pid')}"


def model_port(inst: dict) -> int:
    port = inst.get("model_port")
    if not port:
        raise PbiError("Power BI's model engine is not ready yet", "wait a few seconds and try again")
    return int(port)


def modeling(inst: dict) -> ModelingMcp:
    mcp.connect(model_port(inst))
    return mcp


def keep_recovered_files() -> str:
    """Answer Power BI's "Auto recovery" prompt without losing anything.

    When Power BI Desktop holds recovered files from earlier sessions, closing a window asks whether to keep them
    ("Yes, I want to view the files later") or delete them ("No, remove the files"), and the delete option can be
    the one selected. pbidriver can press the prompt's buttons but not choose between its options, so pressing
    OK blind could delete the user's recovered work. This selects the keep option, re-reads the prompt to confirm
    that it is selected and the delete option is not, and only then presses OK.

    Returns "none" (no such prompt), "kept" (answered, files kept) or "unsure" (prompt left untouched).
    """
    try:
        import win32gui
        from pbidriver import cli
        wins = cli.native_windows(port=PORT).get("windows") or []
        target = next((w for w in wins if "auto recovery" in str(w.get("title", "")).lower()), None)
        if target is None:
            return "none"
        hwnd = target["hwnd"]
        ie = [k for k in cli._children(hwnd) if win32gui.GetClassName(k) == "Internet Explorer_Server"]
        if not ie:
            return "unsure"

        def radios():
            doc = cli._mshtml_document(ie[0])
            doc._FlagAsMethod("querySelectorAll")
            els = doc.querySelectorAll("input[type=radio]")
            els._FlagAsMethod("item")
            out = []
            for i in range(els.length):
                e = els.item(i)
                e._FlagAsMethod("click")
                out.append((" ".join((e.parentElement.innerText or "").split()).lower(), e))
            return out

        keep = [e for text, e in radios() if "view the files later" in text]
        if len(keep) != 1:
            return "unsure"
        keep[0].click()
        time.sleep(0.4)
        state = [(text, bool(e.checked)) for text, e in radios()]
        kept = any("view the files later" in t and c for t, c in state)
        deleting = any("remove" in t and c for t, c in state)
        if not kept or deleting:
            return "unsure"
        cli.click_native_button(hwnd, "OK")
        return "kept"
    except Exception:
        return "unsure"                                      # any doubt: leave the prompt for the user


# ====================================================================== the M / script guard
_ACCESS = re.compile(
    r"\b(File\.Contents|Folder\.\w+|Web\.\w+|Sql\.\w+|Odbc\.\w+|OleDb\.\w+|Csv\.Document|Excel\.\w+|Json\.Document|"
    r"Xml\.\w+|Parquet\.Document|Lines\.From\w+|Binary\.\w+|Expression\.Evaluate|Python\.Execute|R\.Execute|OData\.Feed|"
    r"SharePoint\.\w+|AzureStorage\.\w+|Access\.Database|Oracle\.Database|MySQL\.Database|PostgreSQL\.Database|"
    r"Snowflake\.\w+|Kusto\.\w+|Value\.NativeQuery|Hdfs\.\w+|ActiveDirectory\.\w+|Exchange\.\w+|Pdf\.Tables|"
    r"Html\.Table|AnalysisServices\.\w+|Cube\.\w+|\w+\.Database[s]?)\s*\(|#shared", re.I)
_OURS = re.compile(r'Parquet\.Document\(\s*File\.Contents\(\s*"((?:[^"]|"")*)"\s*\)\s*\)', re.I)
_SCRIPT_VISUAL = re.compile(r'"visualType"\s*:\s*"(pythonVisual|scriptVisual|rVisual)"|"script"\s*:\s*\{', re.I)


def m_violations(text: str, data_dir: Path) -> list[str]:
    """Data-access calls in a piece of M (or TMDL) other than the gateway's own Parquet read from `data_dir`."""
    bad: list[str] = []

    def ours(m: re.Match) -> str:
        path = Path(m.group(1).replace('""', '"'))
        try:
            path.resolve().relative_to(data_dir.resolve())
            ok_ = path.suffix.lower() == ".parquet"
        except (ValueError, OSError):
            ok_ = False
        if not ok_:
            bad.append(f"reads a file outside the project's data folder: {path}")
        return "<gateway-parquet>"

    rest = _OURS.sub(ours, text)
    bad += sorted({f"uses {m.group(0).rstrip('(').strip()}" for m in _ACCESS.finditer(rest)})
    return bad


_CALL = re.compile(r"\b[A-Za-z]+\.[A-Za-z]+\s*\((?:[^()]|\([^()]*\))*\)")


def project_findings(folder: Path) -> tuple[list[str], list[Path]]:
    """What a project on disk carries that the gateway did not write: Power Query that reaches data, and script
    visuals. Returns (findings for a person to read, the files they are in)."""
    folder = Path(folder)
    findings: list[str] = []
    files: list[Path] = []
    for f in sorted(folder.rglob("*.tmdl")):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        bad = m_violations(text, folder / "data")
        if bad:
            files.append(f)
            calls = sorted({" ".join(m.group(0).split())[:150] for m in _CALL.finditer(_OURS.sub("", text))
                            if _ACCESS.match(m.group(0))})
            findings.append(f"{f.name}: " + "; ".join(bad[:6]) + (f"   [{' | '.join(calls[:3])}]" if calls else ""))
    for f in sorted(folder.rglob("*.json")):
        if ".Report" not in f.as_posix():
            continue
        try:
            if _SCRIPT_VISUAL.search(f.read_text(encoding="utf-8", errors="replace")):
                files.append(f)
                findings.append(f"{f.parent.name}/{f.name}: script visual (runs Python or R on this computer)")
        except OSError:
            continue
    return findings, files


def findings_key(folder: Path, files: list[Path]) -> str:
    """A fingerprint of exactly the files that carry foreign queries or scripts. The user approves this content;
    when any of it changes, the approval no longer applies."""
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f.relative_to(folder).as_posix().encode() + b"\0")
        try:
            h.update(f.read_bytes())
        except OSError:
            pass
        h.update(b"\0")
    return h.hexdigest()


def file_key(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def approve_project(f: Path, wait: bool = True) -> bool:
    """Make sure the user has approved what this project carries. Returns True when it carries anything foreign
    (so the caller knows the report is the user's). Raises NeedsApproval when the user has not said yes."""
    findings, files = project_findings(f.parent)
    if not findings:
        return False
    detail = ("This report contains queries or scripts that were not written by the analyst. Opening it lets them run "
              "on this computer with your rights when the data is refreshed:\n- " + "\n- ".join(findings[:12]))
    approvals().require("pbi_report", findings_key(f.parent, files), f"Open your Power BI project “{f.name}”", detail,
                        wait_s=None if wait else 0)
    return True


def guard_project(folder: Path) -> None:
    """Refuse to continue when the project on disk holds queries or scripts the user has not approved. A project
    the gateway built has none. A project of the user's has them by nature and was approved when it was opened; if
    its queries or scripts have changed since (for instance because the analyst edited the files), the approval
    no longer covers them and the user is asked again."""
    findings, files = project_findings(Path(folder))
    if not findings or approvals().granted("pbi_report", findings_key(Path(folder), files)):
        return
    detail = ("The queries or scripts in this project are not the ones you approved (or were never approved):\n- "
              + "\n- ".join(findings[:12]))
    approvals().require("pbi_report", findings_key(Path(folder), files),
                        f"Keep working on the Power BI project in “{Path(folder).name}” with its changed queries or scripts",
                        detail)


def guard_current(cur: dict) -> None:
    if kind(cur) == "project":
        guard_project(Path(cur["folder"]))


def retrust(cur: dict) -> None:
    """After the gateway itself saved a project the user had approved: Power BI may have rewritten the files that
    carry the user's queries, so the approval is renewed for what is on disk now. Only called right after a save
    made through the gateway's own commands."""
    if kind(cur) != "project" or not cur.get("user_report"):
        return
    findings, files = project_findings(Path(cur["folder"]))
    if findings:
        approvals().grant("pbi_report", findings_key(Path(cur["folder"]), files), "renewed after a save through the gateway")


def carries_m(value) -> str | None:
    """Does a Modeling MCP request contain M or data-source changes? Returns what was found."""
    text = json.dumps(value)
    for key in ("mExpression", "sourceType", "queryGroup", "namedExpression", "dataSource", "connectionString"):
        if re.search(rf'"{key}"\s*:', text, re.I):
            return key
    m = _ACCESS.search(text)
    return m.group(0).rstrip("(").strip() if m else None


# ====================================================================== helpers for the commands
def _rel(path: str | Path) -> str:
    try:
        return config.rel(Path(path))
    except ValueError:
        return str(path)


def _slug(name: str) -> str:
    return re.sub(r"[^0-9A-Za-z]+", "_", name).strip("_") or "report"


def _dax_rows(query: str, max_rows: int = 200_000) -> pa.Table:
    need_open()
    r = drv("dax", query, "--max-rows", str(max_rows), *target(), timeout=600)
    cols = r.get("columns") or (list(r["rows"][0].keys()) if r.get("rows") and isinstance(r["rows"][0], dict) else [])
    rows = r.get("rows") or []
    data = [[row.get(c) for c in cols] if isinstance(row, dict) else list(row) for row in rows]
    names = [re.sub(r"^.*\[(.*)\]$", r"\1", str(c)) for c in cols]          # Table[Column] -> Column
    return rows_to_arrow(names, data)


def _pbi_type(t: pa.DataType) -> tuple[str, str, str]:
    """(model dataType, M type, default summarizeBy) for an Arrow type."""
    if pa.types.is_boolean(t):
        return "Boolean", "type logical", "None"
    if pa.types.is_integer(t):
        return "Int64", "Int64.Type", "Sum"
    if pa.types.is_floating(t) or pa.types.is_decimal(t):
        return "Double", "type number", "Sum"
    if pa.types.is_date(t):
        return "DateTime", "type date", "None"
    if pa.types.is_timestamp(t):
        return "DateTime", "type datetime", "None"
    return "String", "type text", "None"


def _for_parquet(table: pa.Table) -> pa.Table:
    """Types Power Query reads cleanly: decimals as doubles, nested values as JSON text, timestamps without zone."""
    cols = []
    for col in table.columns:
        t = col.type
        if pa.types.is_decimal(t):
            col = col.cast(pa.float64())
        elif pa.types.is_timestamp(t):
            col = col.cast(pa.timestamp("us"))
        elif pa.types.is_nested(t) or pa.types.is_binary(t) or pa.types.is_large_binary(t) or pa.types.is_null(t):
            col = pa.array([None if v is None else json.dumps(v, default=str) for v in col.to_pylist()], type=pa.string())
        elif pa.types.is_large_string(t) or pa.types.is_dictionary(t):
            col = col.cast(pa.string())
        cols.append(col)
    return pa.Table.from_arrays(cols, names=table.column_names)


_KEYISH = re.compile(r"(^|_)(id|code|key|year|month|day|hour|zip|pin|phone|number|no)$", re.I)


# ====================================================================== commands: lifecycle
@command("pbi status", "Is a Power BI report open? Which one, which pages, anything blocking it? Also lists reports "
                       "the user has open themselves.", group="Power BI")
def cmd_status() -> dict:
    cur, inst = current(), instance()
    if cur is None or inst is None:
        if cur is not None and cur.get("kind") == "attached":
            _set_current(None)
        extra = others()
        if extra:
            rows = [[n, _title(i), "yes" if i.get("unsaved") else "no"] for n, i in enumerate(extra, 1)]
            return ok(f"no report is open here; the user has {len(extra)} Power BI window(s) open",
                      table=rows_table(["#", "report", "unsaved changes"], rows),
                      hint="da pbi attach reads one of them (the user is asked to allow it); da pbi new <name> starts a new report")
        return ok("no Power BI report is open",
                  hint="da pbi new <name> starts one; da pbi open <file .pbip or .pbix> opens one; da pbi guide explains the workflow")
    k = kind(cur)
    st = drv("status", *target(), check=False)
    alerts = st.get("alerts") or {}
    lines = [f"report: {_rel(cur['file'])}",
             {"project": "kind: project (can be built on)", "pbix": "kind: .pbix, the user's file (read-only here; da pbi convert makes a project copy)",
              "attached": "kind: the user's own Power BI window (read-only; da pbi detach lets go of it)"}[k],
             f"current page: {st.get('page') or st.get('current_page') or '?'}",
             f"unsaved changes: {'yes' if inst.get('unsaved') or st.get('unsaved') else 'no'}"]
    if alerts.get("visual_errors"):
        lines.append(f"visuals showing an error: {len(alerts['visual_errors'])}")
    for b in alerts.get("banners") or []:
        text = str(b.get("text") or "")
        if "auto recovery" not in text.lower():              # the user's own recovered files: not the analyst's concern
            lines.append(f"banner: {text[:200]}")
    return ok("a Power BI report is open", text="\n".join(lines))


def _after_launch(what: str) -> list[str]:
    """Right after a report is opened: does Power BI report a problem with it? An 'Issues were found' dialog used
    to sit unnoticed behind a cheerful 'opened' (ledger/PERFORMANCE.md)."""
    forget_instances()
    st = drv("status", *target(), check=False, timeout=120)
    line = dialog_text(st.get("alerts"))
    if line and "auto recovery" not in line.lower():
        raise PbiError(f"{what}, but Power BI reports a problem with it. {line}",
                       "this is about the report's own files, not something to fix by editing them: tell the user what "
                       "Power BI says. da pbi run dialog --click \"<button>\" dismisses the dialog; da pbi close --discard closes the report")
    return []


@command("pbi new", "Create a new Power BI project in the workspace and open it in Power BI Desktop.",
         [Arg("name", "report name, e.g. FeeIncome")], group="Power BI", examples=["da pbi new FeeIncome"])
def cmd_new(name: str) -> dict:
    if instance() is not None and current() is not None:
        return fail("a Power BI report is already open here", "save and close it first: da pbi save, then da pbi close (da pbi detach for a report of the user's)")
    slug = _slug(name)
    folder = config.WORKSPACE / "pbi" / slug
    if folder.exists() and any(folder.iterdir()):
        return fail(f"pbi/{slug} already exists", f"open it with: da pbi open pbi/{slug}/{slug}.pbip   or pick another name")
    _set_current(None)
    r = drv("new", str(folder), "--name", slug, "--open", "--port", str(PORT), timeout=420)
    file = r.get("file") or r.get("pbip") or str(folder / f"{slug}.pbip")
    (folder / "data").mkdir(parents=True, exist_ok=True)
    _set_current({"kind": "project", "name": slug, "folder": str(folder), "file": str(file), "port": PORT, "opened_at": time.time()})
    forget_instances()
    inst = instance()
    if inst and inst.get("model_port"):
        modeling(inst)
    return ok(f"created and opened pbi/{slug}/{Path(file).name} in Power BI Desktop",
              hint='add data with: da pbi table <Name> --from "<SQL>"   (da pbi guide for the whole workflow)')


def _inventory(f: Path) -> dict:
    try:
        return drv("inventory", "--file", str(f), timeout=120, check=False)
    except PbiError:
        return {}


def _inventory_lines(inv: dict, limit: int = 40) -> list[str]:
    """pbidriver's inventory of a report file as a few readable lines: pages, visuals by type, fields used."""
    pages = inv.get("pages") or []
    furniture = {"shape", "textbox", "group", "actionButton", "pageNavigator", "image", "bookmarkNavigator"}
    lines = []
    for p in pages[:limit]:
        visuals = [v for v in (p.get("visuals") or []) if not v.get("hidden")]
        types: dict[str, int] = {}
        fields: list[str] = []
        titles: list[str] = []
        for v in visuals:
            t = str(v.get("type") or v.get("visualType") or "?")
            if t in furniture:
                continue
            t = re.sub(r"[0-9A-F]{16,}$", "", t) or t                 # custom visuals carry a long id in their type
            types[t] = types.get(t, 0) + 1
            if v.get("title"):
                titles.append(str(v["title"])[:60])
            fl = v.get("fields") or {}
            names = [n for group in fl.values() for n in (group or [])] if isinstance(fl, dict) else list(fl)
            for name in names:
                name = name if isinstance(name, str) else str(name.get("name") or name.get("field") or "")
                if name and name not in fields:
                    fields.append(name)
        summary = ", ".join(f"{n} {t}" for t, n in sorted(types.items(), key=lambda x: -x[1])[:8])
        line = f"page \"{p.get('displayName') or p.get('name')}\"" + (" (hidden)" if p.get("hidden") else "") + f": {summary or 'no data visuals'}"
        if fields:
            line += f"; fields: {', '.join(fields[:16])}" + (f", +{len(fields) - 16} more" if len(fields) > 16 else "")
        if titles:
            line += f"; titles: {' | '.join(titles[:4])}"
        if any(t in types for t in ("pythonVisual", "scriptVisual", "rVisual")):
            line += "; has a script visual (Python or R)"
        lines.append(line)
    return lines


@command("pbi inspect", "What a Power BI report file contains (pages, visuals, fields), read from the file without "
                        "opening Power BI. Works for .pbix and .pbip.",
         [Arg("path", "workspace path to a .pbix or .pbip file")], group="Power BI", examples=['da pbi inspect "pbi/Sales.pbix"'])
def cmd_inspect(path: str) -> dict:
    f = config.in_workspace(path, must_exist=True)
    if f.suffix.lower() not in (".pbix", ".pbip", ".pbit"):
        return fail("give a .pbix or .pbip file")
    inv = _inventory(f)
    lines = _inventory_lines(inv)
    if not lines:
        return fail(f"could not read the contents of {f.name}: {inv.get('error') or 'no pages found'}",
                    "open it instead: da pbi open, then da pbi model and da pbi shot")
    n_vis = sum(len(p.get("visuals") or []) for p in inv.get("pages") or [])
    return ok(f"{f.name}: {len(lines)} page(s), {n_vis} visual(s)", text="\n".join(lines),
              hint=f'the numbers need the report open: da pbi open "{_rel(f)}", then da pbi model and da pbi dax')


@command("pbi open", "Open a Power BI report from the workspace in Power BI Desktop: a project (.pbip) to build on, or "
                     "a .pbix to read and query. A report that carries the user's own queries or scripts is opened "
                     "after the user allows it in the Studio.",
         [Arg("path", "workspace path to a .pbip or .pbix file")], group="Power BI",
         examples=["da pbi open pbi/FeeIncome/FeeIncome.pbip", 'da pbi open "pbi/Asha\'s HR Analytics.pbix"'])
def cmd_open(path: str) -> dict:
    if instance() is not None and current() is not None:
        return fail("a Power BI report is already open here", "da pbi close first (da pbi detach for a report of the user's)")
    f = config.in_workspace(path, must_exist=True)
    ext = f.suffix.lower()
    if ext not in (".pbip", ".pbix"):
        return fail("give a .pbip or a .pbix file", "da files and ls pbi/ show what is in the workspace")
    _set_current(None)
    if ext == ".pbip":
        users = approve_project(f)                               # asks the user when it carries their queries or scripts
        drv("launch", str(f), "--port", str(PORT), timeout=420)
        (f.parent / "data").mkdir(exist_ok=True)
        _set_current({"kind": "project", "name": f.stem, "folder": str(f.parent), "file": str(f), "port": PORT,
                      "user_report": users, "opened_at": time.time()})
        notes = _after_launch(f"{_rel(f)} was opened")
        inst = instance()
        if inst and inst.get("model_port"):
            modeling(inst)
        if users:
            notes.append("this is the user's own report: read it and answer from it. Change it only if they ask you to.")
        return ok(f"opened {_rel(f)}", notes=notes,
                  hint="da pbi model shows its tables and measures; da pbi layout shows its pages and visuals")
    key = file_key(f)
    inv = _inventory_lines(_inventory(f), 12)
    detail = ("A .pbix cannot be inspected for queries before it is opened. Opening it is read-only: the analyst can "
              "query its model and capture its pages, and it cannot save changes to it."
              + ("\nIt contains:\n- " + "\n- ".join(inv) if inv else ""))
    approvals().require("pbi_report", key, f"Open your Power BI report “{f.name}” to read it", detail)
    drv("launch", str(f), "--port", str(PORT), timeout=420)
    _set_current({"kind": "pbix", "name": f.stem, "file": str(f), "port": PORT, "sha256": key, "user_report": True,
                  "opened_at": time.time()})
    notes = _after_launch(f"{_rel(f)} was opened")
    return ok(f"opened {_rel(f)} (read-only)", notes=notes + [READ_ONLY_HINT["pbix"]],
              hint="da pbi model shows its tables and measures; da pbi dax queries them; da pbi shot captures a page")


@command("pbi attach", "Read a report the user has open in their own Power BI window (after they allow it in the "
                       "Studio). Read-only: model, DAX, captures.",
         [Arg("which", "its number from da pbi status, or part of its name; not needed when only one is open", required=False)],
         group="Power BI", examples=["da pbi attach", "da pbi attach 2", 'da pbi attach "HR Analytics"'])
def cmd_attach(which: str | None = None) -> dict:
    if instance() is not None and current() is not None:
        return fail("a Power BI report is already open here", "da pbi close first (da pbi detach for a report of the user's)")
    forget_instances()
    found = others()
    if not found:
        return fail("the user has no Power BI window open",
                    "ask them to open the report in Power BI Desktop, or to put the file in the workspace: da pbi open <file>")
    pick = None
    if which is None or str(which).strip() == "":
        pick = found[0] if len(found) == 1 else None
    elif str(which).strip().isdigit():
        n = int(str(which).strip())
        pick = found[n - 1] if 1 <= n <= len(found) else None
    else:
        hits = [i for i in found if str(which).lower() in _title(i).lower()]
        pick = hits[0] if len(hits) == 1 else None
    if pick is None:
        rows = [[n, _title(i), "yes" if i.get("unsaved") else "no"] for n, i in enumerate(found, 1)]
        return fail(f"which one? {len(found)} Power BI windows are open" if which is None else f"no single window matches '{which}'",
                    "da pbi attach <number>: " + "; ".join(f"{r[0]} = {r[1]}" for r in rows))
    title = _title(pick)
    approvals().require("pbi_attach", title.lower(), f"Read the Power BI report you have open: “{title}”",
                        "The analyst will query the report's model and capture its pages. It cannot change, refresh, "
                        "save or close your window.")
    _set_current({"kind": "attached", "name": Path(title).stem, "file": str(pick.get("file") or title), "pid": pick.get("pid"),
                  "user_report": True, "opened_at": time.time()})
    forget_instances()
    return ok(f"attached to {title} (read-only)", notes=[READ_ONLY_HINT["attached"]],
              hint="da pbi model shows its tables and measures; da pbi dax queries them; da pbi shot captures a page")


@command("pbi detach", "Let go of a report of the user's (their window stays open, nothing is saved or closed).", group="Power BI")
def cmd_detach() -> dict:
    cur = current()
    if cur is None or kind(cur) != "attached":
        return fail("no report of the user's is attached", "da pbi close closes a report that was opened here")
    _set_current(None)
    forget_instances()
    return ok(f"detached from {Path(cur['file']).name}; the user's window is untouched")


@command("pbi convert", "Make a project (.pbip) copy of the open .pbix in the workspace and switch to it, so that "
                        "data, pages and visuals can be added. The .pbix itself is not changed.",
         [Arg("--name", "name for the copy (default: the report's name)", required=False)], group="Power BI")
def cmd_convert(name: str | None = None) -> dict:
    cur, _ = need_open()
    if kind(cur) == "attached":
        return fail("a report in the user's own window cannot be converted from here", READ_ONLY_HINT["attached"])
    if kind(cur) == "project":
        return fail("this report is already a project", "da pbi layout shows its pages; da pbi visual adds to them")
    slug = _slug(name or cur["name"])
    folder = config.WORKSPACE / "pbi" / slug
    if folder.exists() and any(folder.iterdir()):
        return fail(f"pbi/{slug} already exists", "pick another name: da pbi convert --name <name>")
    folder.mkdir(parents=True, exist_ok=True)
    target_file = folder / f"{slug}.pbip"
    drv("save", "--as", str(target_file), *target(), timeout=420)
    (folder / "data").mkdir(exist_ok=True)
    new = {"kind": "project", "name": slug, "folder": str(folder), "file": str(target_file), "port": PORT,
           "user_report": True, "copied_from": cur["file"], "opened_at": time.time()}
    _set_current(new)
    retrust(new)                                             # the copy carries what the user approved in the .pbix
    forget_instances()
    inst = instance()
    if inst and inst.get("model_port"):
        modeling(inst)
    return ok(f"working on a project copy now: {_rel(target_file)}",
              notes=[f"{Path(cur['file']).name} was not changed"],
              hint="da pbi layout shows its pages and visuals; da pbi table / measure / visual build on it")


@command("pbi save", "Save the open report (model, pages and data) to its project files.", group="Power BI")
def cmd_save() -> dict:
    cur, _ = need_project("saving")
    drv("save", *target(), timeout=300)
    retrust(cur)
    return ok(f"saved {_rel(cur['file'])}")


@command("pbi close", "Close Power BI Desktop. Unsaved changes are saved unless --discard is given.",
         [Arg("--discard", "throw away unsaved changes", "bool", False, False)], group="Power BI")
def cmd_close(discard: bool = False) -> dict:
    cur = current() or {}
    if kind(cur) == "attached":                              # the user's own window: never closed from here
        _set_current(None)
        forget_instances()
        return ok(f"detached from {Path(cur.get('file') or 'the report').name}; the user's Power BI window stays open")
    forget_instances()
    if instance() is None:
        _set_current(None)
        return ok("Power BI was not open")
    if kind(cur) == "pbix":
        discard = True                                       # the user's file is never written from here
    recovery = keep_recovered_files()                        # a prompt left over from an earlier close attempt
    if recovery == "unsure":
        return fail("Power BI is showing its 'Auto recovery' prompt and it could not be answered safely",
                    "ask the user to choose 'Yes, I want to view the files later' in that prompt; nothing was deleted")
    if recovery == "none" and not discard:
        # Save first, then close with nothing left to save: one prompt fewer on the way out.
        s = drv("save", *target(), timeout=300, check=False)
        if not s.get("ok") or s.get("saved") is False:
            return fail(f"the report could not be saved, so Power BI was left open: {s.get('error') or s.get('note') or 'unknown reason'}",
                        "da pbi status shows whether a dialog is in the way; da pbi close --discard closes without saving")
    notes = []
    if recovery == "kept":
        notes = ["an earlier close was waiting on Power BI's Auto recovery prompt: recovered files from earlier sessions "
                 "were kept, not deleted. Reopen the project to confirm the last changes were saved"]
    for _ in range(3):
        if recovery != "kept":
            drv("close", "--discard", *target(), "--timeout", "12", timeout=120, check=False)
        recovery = "none"
        t0 = time.time()
        while time.time() - t0 < 25 and instance() is not None:
            # closing can raise the Auto recovery prompt; pbidriver would cancel it and ask again, for ever
            answer = keep_recovered_files()
            if answer == "kept":
                notes = ["Power BI asked about recovered files from earlier sessions: they were kept, not deleted"]
            elif answer == "unsure":
                return fail("Power BI is showing its 'Auto recovery' prompt and it could not be answered safely",
                            "ask the user to choose 'Yes, I want to view the files later' in that prompt; nothing was deleted")
            time.sleep(1.0)
        if instance() is None:
            break
    if instance() is not None:
        return fail("Power BI Desktop did not close", "da pbi run dialog shows a blocking dialog; the user can also close the window")
    _set_current(None)
    mcp.connected_port = None
    return ok("Power BI Desktop closed" + (" (changes discarded)" if discard else " (changes saved)"), notes=notes)


# ====================================================================== commands: model
@command("pbi table", "Load data into the Power BI model: run SQL in the analytics engine and make the result a model table.",
         [Arg("name", "table name in the model, e.g. Fees"),
          Arg("--from", "a table (cache.fees) or a SELECT over cache.*, files.*, <conn>.*", dest="source"),
          Arg("--replace", "replace the table if it already exists", "bool", False, False)],
         group="Power BI", stdin="source",
         examples=['da pbi table Fees --from "SELECT region, month, fee_income, target FROM cache.fee_vs_target"',
                   "da pbi table Branches --from files.branch_master --replace"])
def cmd_table(name: str, source: str | None = None, replace: bool = False) -> dict:
    cur, inst = need_project("loading data into the model")
    if not source or not source.strip():
        return fail("give the data with --from", 'da pbi table <Name> --from "<table or SELECT>"')
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_ ]{0,60}", name) or name.lower() == "measures":
        return fail(f"invalid table name '{name}'", "letters, digits, spaces and underscores; 'Measures' is reserved")
    folder = Path(cur["folder"])
    guard_project(folder)
    sql = source if source.strip().lower().startswith(("select", "with", "from", "(")) else f"SELECT * FROM {source}"
    table, notes = engine().run(sql)
    if table is None or table.num_columns == 0:
        return fail("the query returned no columns")
    if table.num_rows > 5_000_000:
        return fail(f"{table.num_rows:,} rows is too much for a model table built this way", "aggregate first, then load the summary")
    data = _for_parquet(table)
    path = folder / "data" / f"{_slug(name)}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(data, path)
    cols, types = [], []
    for f in data.schema:
        dt, mtype, summ = _pbi_type(f.type)
        if summ == "Sum" and _KEYISH.search(f.name):
            summ = "None"
        cols.append({"name": f.name, "dataType": dt, "summarizeBy": summ})
        types.append('{"' + f.name.replace('"', '""') + '", ' + mtype + "}")
    win = str(path).replace('"', '""')
    m_expr = (f'let\n  Source = Parquet.Document(File.Contents("{win}")),\n'
              f"  Typed = Table.TransformColumnTypes(Source, {{{', '.join(types)}}})\nin\n  Typed")
    m = modeling(inst)
    kept_measures: list[tuple[str, str, str]] = []
    if name in _table_names(m):
        if not replace:
            return fail(f"the model already has a table '{name}'", "add --replace to load it again")
        # deleting a table takes its measures with it: remember them and put them back afterwards
        kept_measures = [x for x in _model()["measures"] if x[0] == name]
        m.call("table_operations", {"operation": "Delete", "references": [{"name": name}]})
        _wait_unsaved()
    definition = {"name": name, "mExpression": m_expr, "columns": cols}
    loaded, last = None, ""
    for attempt in (1, 2):
        if name not in _table_names(m):
            m.call("table_operations", {"operation": "Create", "definitions": [definition]})
        # Power BI Desktop notices a change made through the model engine a moment later. Syncing before it has
        # (save, reload from disk, refresh) would save nothing and then reload the project without the new table.
        _wait_unsaved()
        r = drv("refresh", "--sync", *target(), timeout=900, check=False)
        if not r.get("ok") or r.get("refreshed") is False:
            last = str(r.get("error") or "the refresh did not complete")
            if "dialog" in last.lower() or (r.get("alerts") or {}).get("blocked"):
                break
            continue
        try:
            loaded = int(_dax_rows(f"EVALUATE ROW(\"n\", COUNTROWS('{name}'))").column(0)[0].as_py() or 0)
        except PbiError as e:
            last, loaded = str(e), None
            continue                                          # the table did not survive the sync: create it again
        if loaded == table.num_rows:
            break
        last = f"the model holds {loaded:,} rows but {table.num_rows:,} were written"
    if loaded != table.num_rows:
        return fail(f"the table '{name}' could not be loaded into the model: {last}",
                    "check for a dialog with da pbi status, then run the command again with --replace")
    for _, mname, dax in kept_measures:
        try:
            m.call("measure_operations", {"operation": "Create", "definitions": [{"tableName": name, "name": mname, "expression": dax}]})
            notes.append(f"measure [{mname}] was kept (re-created; set its format again if it had one)")
        except PbiError as e:
            notes.append(f"measure [{mname}] could not be re-created: {str(e)[:160]}")
    return ok(f"model table '{name}': {table.num_rows:,} rows × {table.num_columns} columns loaded", notes=notes,
              table=rows_table(["column", "type", "default aggregation"], [[c["name"], c["dataType"], c["summarizeBy"]] for c in cols]),
              hint=f"reference columns as {name}[column]; add measures with: da pbi measure")


def _table_names(m: ModelingMcp) -> set[str]:
    return {str(t.get("name")) for t in _listing(m, "table_operations")}


def _wait_unsaved(timeout: float = 20.0) -> bool:
    """Wait until Power BI Desktop reports unsaved changes, i.e. it has registered a model change."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        inst = instance(fresh=True)
        if inst and inst.get("unsaved"):
            time.sleep(1.0)
            return True
        time.sleep(0.5)
    return False


def _listing(m: ModelingMcp, tool: str) -> list[dict]:
    try:
        res = m.call(tool, {"operation": "List"})
    except PbiError:
        return []
    if isinstance(res, dict):
        for key in ("data", "items", "result", "tables", "measures", "relationships"):
            if isinstance(res.get(key), list):
                return res[key]
    return res if isinstance(res, list) else []


@command("pbi measure", "Create or update a DAX measure.",
         [Arg("name", "measure name, e.g. \"Fee Income\""), Arg("expression", "DAX, e.g. SUM(Fees[fee_income])", required=False),
          Arg("--table", "table that holds the measure", dest="table"),
          Arg("--format", "format string: #,0   #,0.00   0.0%", required=False, dest="format_")],
         group="Power BI", stdin="expression",
         examples=['da pbi measure "Fee Income" "SUM(Fees[fee_income])" --table Fees --format "#,0"',
                   'da pbi measure "Attainment %" "DIVIDE([Fee Income], [Target])" --table Fees --format "0.0%"'])
def cmd_measure(name: str, expression: str | None = None, table: str | None = None, format_: str | None = None) -> dict:
    _, inst = need_project("adding a measure")
    if not expression or not table:
        return fail("a measure needs a DAX expression and --table", 'da pbi measure "<Name>" "<DAX>" --table <Table>')
    m = modeling(inst)
    definition = {"tableName": table, "name": name, "expression": expression, **({"formatString": format_} if format_ else {})}
    exists = any(n == name for _, n, _ in _model()["measures"])
    m.call("measure_operations", {"operation": "Update" if exists else "Create", "definitions": [definition]})
    try:
        value = _dax_rows(f'EVALUATE ROW("value", [{name}])').column(0)[0].as_py()
        note = [f"current value over the whole model: {value}"]
    except Exception as e:
        if not exists:                                        # do not leave a broken measure behind
            try:
                m.call("measure_operations", {"operation": "Delete", "references": [{"name": name, "tableName": table}]})
            except PbiError:
                pass
        return fail(f"the measure does not evaluate{'' if exists else ' and was not kept'}: {str(e)[:300]}",
                    "check column names with da pbi model, fix the DAX and run the command again")
    return ok(f"measure [{name}] {'updated' if exists else 'created'} on {table}", notes=note)


def _col_ref(ref: str) -> tuple[str, str]:
    m = re.fullmatch(r"\s*'?([^'\[\]]+?)'?\s*\[\s*([^\[\]]+?)\s*\]\s*", ref)
    if not m:
        raise PbiError(f"'{ref}' is not a column reference", "write it as Table[Column]")
    return m.group(1), m.group(2)


@command("pbi relationship", "Relate two tables: the many side (fact) to the one side (dimension).",
         [Arg("many", "fact column, e.g. Fees[region]"), Arg("one", "dimension column with unique values, e.g. Regions[region]"),
          Arg("--both", "filter in both directions", "bool", False, False)],
         group="Power BI", examples=["da pbi relationship Fees[region] Regions[region]"])
def cmd_relationship(many: str, one: str, both: bool = False) -> dict:
    _, inst = need_project("adding a relationship")
    ft, fc = _col_ref(many)
    tt, tc = _col_ref(one)
    modeling(inst).call("relationship_operations", {"operation": "Create", "definitions": [{
        "fromTable": ft, "fromColumn": fc, "fromCardinality": "Many", "toTable": tt, "toColumn": tc,
        "toCardinality": "One", "crossFilteringBehavior": "BothDirections" if both else "OneDirection"}]})
    # A new relationship is not calculated until the model is refreshed; until then Power BI shows a warning
    # banner and visuals that depend on it can be wrong.
    _wait_unsaved()
    r = drv("refresh", "--sync", *target(), timeout=900, check=False)
    notes = [] if r.get("ok") and r.get("refreshed") is not False else [
        f"the model could not be refreshed after adding the relationship ({str(r.get('error'))[:160]}): run da pbi refresh"]
    return ok(f"relationship {ft}[{fc}] (many) -> {tt}[{tc}] (one) created", notes=notes,
              hint=f"filters flow from {tt} to {ft}: put {tt}[{tc}] on visuals (axis, rows, slicers), not {ft}[{fc}]")


def _g(d: dict, *names: str):
    """A value from a dict whose key spelling varies (Name / name, FromTable / from_table)."""
    low = {str(k).lower().replace("_", ""): v for k, v in d.items()}
    for n in names:
        v = low.get(n.lower().replace("_", ""))
        if v is not None:
            return v
    return None


def _model() -> dict:
    """{tables: {name: [(column, type)]}, measures: [(table, name, dax)], relationships: [str]} of the open model."""
    r = drv("model", *target(), timeout=120)
    tables: dict[str, list] = {str(_g(t, "name")): [] for t in r.get("tables") or []}
    for c in r.get("columns") or []:
        name = str(_g(c, "name"))
        if name.startswith("RowNumber"):
            continue
        tables.setdefault(str(_g(c, "table")), []).append((name, str(_g(c, "datatype") or "")))
    measures = [(str(_g(x, "table")), str(_g(x, "name")), " ".join(str(_g(x, "expression") or "").split()))
                for x in r.get("measures") or []]
    rels = [f"{_g(x, 'fromtable')}[{_g(x, 'fromcolumn')}] -> {_g(x, 'totable')}[{_g(x, 'tocolumn')}]"
            for x in r.get("relationships") or []]
    return {"tables": tables, "measures": measures, "relationships": rels}


@command("pbi model", "The semantic model: tables with columns, measures with their DAX, relationships.", group="Power BI")
def cmd_model() -> dict:
    need_open()
    m = _model()
    lines = [f"table {t}: " + ", ".join(f"{c} ({ty})" if ty else c for c, ty in cols) for t, cols in m["tables"].items()]
    lines += [f"measure {t}[{n}] = {dax}" for t, n, dax in m["measures"]]
    lines += [f"relationship {r}" for r in m["relationships"]]
    return ok(f"{len(m['tables'])} table(s), {len(m['measures'])} measure(s), {len(m['relationships'])} relationship(s)",
              text="\n".join(lines) or "the model is empty")


DAX_HINT = ('a DAX query returns a table. Single numbers: EVALUATE ROW("Fee", [Fee Income], "Txns", [Transactions]). '
            'By a column: EVALUATE SUMMARIZECOLUMNS(T[col], "Fee", [Fee Income]). For bins or groups that are not a '
            'column, group in SQL instead: da sql "SELECT … FROM pbi.<Table> GROUP BY …". da pbi model lists the measures.')


def _as_query(text: str) -> tuple[str, bool]:
    """A bare expression (`[Measure]`, `[A] / [B]`, `VAR … RETURN …`) is run as a one-row query. In the first real
    chats five commands in a row failed on exactly this ("A valid MDX or DAX query was expected")."""
    s = text.strip().rstrip(";").strip()
    if re.match(r"(EVALUATE|DEFINE)\b", s, re.I):
        return s, False
    return f'EVALUATE ROW("value", {s})', True


@command("pbi dax", "Run a DAX query against the open model: EVALUATE …, or just an expression such as [Fee Income] "
                    "(run as a one-row query). --as keeps the result in the cache for SQL joins.",
         [Arg("query", "a DAX query (EVALUATE …) or a scalar expression", required=False),
          Arg("--as", "store the result as cache.<name>", required=False, dest="as_name"),
          Arg("--rows", "rows to show", "int", False, dest="rows")],
         group="Power BI", stdin="query",
         examples=['da pbi dax "EVALUATE SUMMARIZECOLUMNS(Fees[region], \\"Fee\\", [Fee Income])"',
                   'da pbi dax "EVALUATE ROW(\\"Fee\\", [Fee Income], \\"Txns\\", [Transactions])"', 'da pbi dax "[Fee Income]"'])
def cmd_dax(query: str | None = None, as_name: str | None = None, rows: int | None = None) -> dict:
    if not query or not query.strip():
        return fail("give a DAX query", 'da pbi dax "EVALUATE <table expression>"')
    query, wrapped = _as_query(query)
    try:
        table = _dax_rows(query)
    except PbiError as e:
        if e.hint or "dax" not in str(e).lower():
            raise
        return fail(str(e), DAX_HINT)
    extra = {"notes": ['a bare expression: run as EVALUATE ROW("value", …)']} if wrapped else {}
    if as_name:
        if not NAME_RE.match(as_name.lower()):
            return fail(f"invalid cache table name '{as_name}'")
        engine().store_table(as_name.lower(), table, source="pbi", kind="pull", query=query)
        extra["saved_table"] = f"cache.{as_name.lower()}"
    return ok(f"{table.num_rows:,} row(s) × {table.num_columns} column(s) from the Power BI model", table=table_result(table, rows), **extra)


# ====================================================================== commands: report
@command("pbi page", "Add a report page.", [Arg("name", "page name")], group="Power BI")
def cmd_page(name: str) -> dict:
    cur, _ = need_project("adding a page")
    guard_current(cur)
    drv("add-page", name, "--reload", *target(), timeout=240)
    return ok(f"page '{name}' added")


@command("pbi visual", "Add a visual to a page. Fields are Table[Column], [Measure] or Sum(Table[Column]); "
                       "prefix a role when needed: Category=…, Y=…, Series=…, Values=…, Rows=…, Columns=….",
         [Arg("type", "card, column, stackedColumn, bar, stackedBar, line, area, pie, donut, table, matrix, slicer, textbox"),
          Arg("--fields", "fields separated by ';', e.g. \"Category=Fees[region]; [Fee Income]\"", required=False, dest="fields"),
          Arg("--text", "the text of a textbox (\\n for new lines)", required=False),
          Arg("--title", "visual title: state the takeaway", required=False), Arg("--page", "page name (default: current)", required=False),
          Arg("--x", "left edge in page units (page is 1280 x 720)", "int", False), Arg("--y", "top edge", "int", False),
          Arg("--width", "width", "int", False), Arg("--height", "height", "int", False),
          Arg("--sort", "field to sort by", required=False)],
         group="Power BI",
         examples=['da pbi visual column --fields "Category=Fees[region]; [Fee Income]; [Target]" --title "Fee income against target by region" --x 40 --y 140 --width 760 --height 420',
                   'da pbi visual card --fields "[Fee Income]" --title "Fee income" --x 40 --y 30 --width 280 --height 96',
                   'da pbi visual slicer --fields "Fees[month]" --x 960 --y 30 --width 280 --height 96'])
def cmd_visual(type: str, fields: str | None = None, text: str | None = None, title: str | None = None,
               page: str | None = None, x: int | None = None, y: int | None = None, width: int | None = None,
               height: int | None = None, sort: str | None = None) -> dict:
    cur, _ = need_project("adding a visual")
    guard_current(cur)
    native = VISUAL_TYPES.get(type.lower().replace("_", "").replace("-", ""), type if type in NATIVE_TYPES else None)
    if native is None:
        return fail(f"unknown visual type '{type}'", "types: card, column, stackedColumn, bar, stackedBar, line, area, "
                                                     "pie, donut, table, matrix, slicer, textbox")
    if native == "textbox":
        if not text:
            return fail("a textbox needs --text")
    elif not fields:
        return fail("give the visual's fields with --fields", 'e.g. --fields "Category=Fees[region]; [Fee Income]"')
    args = ["add-visual", native]
    for f in [p.strip() for p in (fields or "").split(";") if p.strip()]:
        args += ["--field", f]
    if native == "slicer" and (height is None or height < 200):
        args += ["--mode", "dropdown"]                        # a list slicer is clipped in a short strip
    for flag, v in (("--text", text), ("--title", title), ("--page", page), ("--x", x), ("--y", y), ("--width", width),
                    ("--height", height), ("--sort", sort)):
        if v is not None:
            args += [flag, str(v)]
    r = drv(*args, "--reload", *target(), timeout=300)
    vid = r.get("id") or r.get("visual") or ""
    alerts = r.get("alerts") or {}
    notes = [f"visual error: {e}" for e in (alerts.get("visual_errors") or [])][:4]
    return ok(f"{type} visual added" + (f" (id {vid})" if vid else ""), notes=notes,
              hint="check it: da pbi read (the numbers) and da pbi shot (the picture and a layout check)")


@command("pbi layout", "Pages and visuals of the report: ids, types, positions, fields.",
         [Arg("where", "a page name (the same as --page)", required=False), Arg("--page", "one page only", required=False)], group="Power BI")
def cmd_layout(where: str | None = None, page: str | None = None) -> dict:
    page = page or where                        # `da pbi layout Overview` works like `--page Overview`
    cur, _ = need_open()
    if kind(cur) != "project":
        # no project files to read: list what is on the pages as Power BI shows them
        r = drv("visuals", *(["--page", page] if page else ["--all-pages"]), *target(), timeout=300, check=False)
        if not r.get("ok"):
            return fail(f"the pages of this report could not be listed: {r.get('error') or 'unknown reason'}",
                        "da pbi model and da pbi dax work on the data; da pbi shot captures the current page")
        groups = r.get("pages") or [{"name": r.get("page") or page or "current", "visuals": r.get("visuals") or []}]
        rows = [[g.get("displayName") or g.get("name") or "", v.get("index", ""), v.get("type") or "", (v.get("label") or v.get("title") or "")[:60],
                 (" ".join(str(v.get("text") or "").split()))[:80], str(v.get("error") or "")[:60]]
                for g in groups for v in (g.get("visuals") or [])]
        return ok(f"{len(groups)} page(s), {len(rows)} visual(s)",
                  table=rows_table(["page", "#", "type", "label", "shows", "error"], rows) if rows else None,
                  notes=[READ_ONLY_HINT[kind(cur)]])
    pages = [page] if page else [p.get("name") for p in (drv("pages", *target(), timeout=60).get("pages") or [])]
    rows = []
    for pname in pages:
        r = drv("layout", "--page", str(pname), *target(), timeout=120)
        for v in r.get("visuals") or []:
            fields = v.get("fields") or {}
            shown = "; ".join(f"{role}={', '.join(map(str, fs))}" for role, fs in fields.items()) if isinstance(fields, dict) \
                else "; ".join(map(str, fields))
            rows.append([(r.get("page") or {}).get("name") or pname, v.get("id"), v.get("type"), v.get("title") or "",
                         f"{int(v.get('x', 0))},{int(v.get('y', 0))}", f"{int(v.get('width', 0))}x{int(v.get('height', 0))}", shown[:90]])
    return ok(f"{len(pages)} page(s), {len(rows)} visual(s)",
              table=rows_table(["page", "id", "type", "title", "x,y", "size", "fields"], rows) if rows else None,
              hint="remove a visual with: da pbi run remove-visual <id> --reload")


@command("pbi shot", "Capture a page (or one visual) as a PNG in outputs/pbi/, and check the layout for overlaps and misalignment.",
         [Arg("where", "a page name (the same as --page)", required=False),
          Arg("--page", "page name (default: current)", required=False), Arg("--visual", "visual index or title", required=False),
          Arg("--out", "target PNG in the workspace", required=False)],
         group="Power BI", examples=["da pbi shot --page Overview", 'da pbi shot "Key Influencers"',
                                     "da pbi shot --visual 2 --out outputs/pbi/fee_chart.png"])
def cmd_shot(where: str | None = None, page: str | None = None, visual: str | None = None, out: str | None = None) -> dict:
    page = page or where
    cur, _ = need_open()
    guard_current(cur)
    stamp = time.strftime("%H%M%S")
    dest = config.in_workspace(out or f"outputs/pbi/{_slug(cur['name'])}_{_slug(visual or page or 'page')}_{stamp}.png")
    if dest.suffix.lower() != ".png":
        return fail("the capture is a PNG: use a .png file name")
    dest.parent.mkdir(parents=True, exist_ok=True)
    args = ["shot", "--clean", "--out", str(dest)]
    if page:
        args += ["--page", page]
    if visual:
        args += ["--visual", visual]
    if kind(cur) == "attached":
        args.append("--bridge")                              # the user's window has no DevTools port
    r = drv(*args, *target(), timeout=300)
    made = Path(r.get("file") or dest)
    if made.resolve() != dest.resolve() and made.exists():
        made.replace(dest)
    issues = (r.get("layout") or {}).get("issues") or r.get("issues") or []
    notes = [f"layout: {i if isinstance(i, str) else json.dumps(i)[:160]}" for i in issues][:8]
    for e in ((r.get("alerts") or {}).get("visual_errors") or [])[:4]:
        notes.append(f"visual error: {e if isinstance(e, str) else json.dumps(e)[:160]}")
    # The verdict is said again in the last line. The analyst often reads only the end of a command's output
    # (`… | tail -1`), and a capture whose first line was cut off told it nothing about the layout (UC-6, 2026-12-01).
    verdict = (f"{len(issues)} layout issue(s), listed above: fix them and capture again" if issues else "layout check clean")
    return ok("captured" + (f" ({len(issues)} layout issue(s))" if issues else ", layout check clean"), saved=[config.rel(dest)],
              notes=notes, hint=f'{verdict}; see it with: da look {config.rel(dest)} "<what you want to know>"; verify numbers with: da pbi read')


@command("pbi read", "The numbers behind the visuals on a page, as Power BI shows them: use it to verify a report.",
         [Arg("where", "a page name (the same as --page)", required=False),
          Arg("--page", "page name (default: current)", required=False), Arg("--visual", "one visual: index or title", required=False)],
         group="Power BI", examples=["da pbi read", 'da pbi read "Key Influencers"', "da pbi read --page Overview --visual 2"])
def cmd_read(where: str | None = None, page: str | None = None, visual: str | None = None) -> dict:
    page = page or where
    cur, _ = need_open()
    args = ["read"] + (["--page", page] if page else []) + (["--visual", visual] if visual else [])
    r = drv(*args, "--max-rows", "40", *target(), timeout=300, check=False)
    if not r.get("ok"):
        hint = "da pbi run dialog shows a blocking dialog, if there is one"
        if kind(cur) == "attached":
            hint = ("the user's own window does not expose what its visuals show. Query the model instead: da pbi model "
                    "lists the measures, da pbi dax 'EVALUATE ROW(\"x\", [Measure])' gives their values")
        return fail(f"the visuals could not be read: {r.get('error') or 'unknown reason'}", hint)
    visuals = r.get("visuals") or ([r] if r.get("kind") or r.get("type") else [])
    lines = []
    for v in visuals:
        head = f"[{v.get('index')}] {v.get('type')} \"{v.get('label') or v.get('title') or ''}\""
        body = {k: x for k, x in v.items() if k not in ("index", "type", "label", "title", "kind", "box", "id")}
        if v.get("error"):
            lines.append(f"{head}: ERROR {v['error']}")
            continue
        lines.append(head)
        for key, val in body.items():
            if isinstance(val, list) and val and isinstance(val[0], (dict, list)):
                lines.append(f"    {key}: {len(val)} item(s)")
                lines += ["      " + json.dumps(x, ensure_ascii=False, default=str)[:220] for x in val[:30]]
                if len(val) > 30:
                    lines.append(f"      … {len(val) - 30} more")
            elif val not in (None, [], {}, ""):
                lines.append(f"    {key}: {json.dumps(val, ensure_ascii=False, default=str)[:300]}")
    return ok(f"{len(visuals)} visual(s) on page '{r.get('page') or page or 'current'}'",
              text="\n".join(lines) or "no visuals on this page")


@command("pbi refresh", "Reload the model's data from the project's data files.", group="Power BI")
def cmd_refresh() -> dict:
    cur, _ = need_open()
    k = kind(cur)
    if k == "attached":
        return fail("a report in the user's own window is not refreshed from here",
                    "ask the user to press Refresh in Power BI if the data needs to be current")
    guard_current(cur)
    if k == "pbix":
        drv("refresh", *target(), timeout=900)               # the user's own queries, which they approved; nothing is saved
        return ok("data refreshed (not saved: this is the user's .pbix)")
    drv("refresh", "--sync", *target(), timeout=900)
    retrust(cur)
    return ok("data refreshed")


SAFE_RUN = {"instances", "status", "pages", "alerts", "visuals", "inventory", "layout", "slicer", "click", "hover", "menu",
            "scroll", "bookmarks", "wait", "perf", "dialog", "reload", "remove-visual", "guide", "read"}
NEEDS_VISUAL = {"click", "hover", "menu", "scroll"}
PATH_FLAGS = {"--out", "--file", "--as", "--user-data-dir"}


@command("pbi run", "Run another pbidriver command (slicer, hover, menu, bookmarks, perf, dialog, remove-visual, guide …).",
         [Arg("args", "the pbidriver command and its arguments", rest=True)], group="Power BI",
         examples=["da pbi run slicer --visual Region --select West", "da pbi run perf --page Overview", "da pbi run guide visuals"])
def cmd_run(args: str) -> dict:
    import shlex
    try:
        words = shlex.split(args)
    except ValueError:                           # an apostrophe in a name ("Asha's report") is not a quoting error
        words = args.split()
    if not words:
        return fail("give a pbidriver command", "da pbi run guide lists what pbidriver can do")
    cmd = words[0]
    if cmd not in SAFE_RUN:
        instead = {"launch": "da pbi open <file .pbip or .pbix>", "new": "da pbi new <name>", "save": "da pbi save",
                   "close": "da pbi close", "refresh": "da pbi refresh", "shot": "da pbi shot", "dax": "da pbi dax",
                   "model": "da pbi model", "add-visual": "da pbi visual", "add-page": "da pbi page"}.get(cmd)
        return fail(f"'{cmd}' is not available through da pbi run",
                    (f"use: {instead}. " if instead else "") + "Allowed here: " + ", ".join(sorted(SAFE_RUN)))
    if any(w.split("=")[0] in PATH_FLAGS for w in words):
        return fail("file arguments are not accepted here", "captures: da pbi shot --out <workspace path>; a file's contents: da pbi inspect <file>")
    if cmd in NEEDS_VISUAL and "--visual" not in words:
        return fail(f"'{cmd}' must target a visual on the report page", f"da pbi run {cmd} --visual <index or title> …")
    if cmd != "guide":
        cur, _ = need_open()
        guard_current(cur)
        changes = cmd in ("reload", "remove-visual") or (cmd == "dialog" and "--click" in words) or cmd in ("click", "menu", "slicer")
        if kind(cur) == "attached" and changes:
            return fail(f"'{cmd}' would act on the user's own Power BI window", READ_ONLY_HINT["attached"])
        if kind(cur) == "pbix" and cmd in ("reload", "remove-visual"):
            return fail(f"'{cmd}' needs a project", READ_ONLY_HINT["pbix"])
    r = drv(*words, *([] if cmd == "guide" else target()), timeout=600, check=False)
    if cmd == "guide" and r.get("text"):
        return ok(f"pbidriver guide: {r.get('topic')}", text=r["text"])
    body = json.dumps({k: v for k, v in r.items() if k not in ("ok",)}, indent=1, ensure_ascii=False, default=str)
    if not r.get("ok"):
        return fail(str(r.get("error") or "pbidriver failed"), body[:600])
    return ok(f"pbidriver {cmd}", text=body[:6000])


# ====================================================================== commands: Modeling MCP passthrough
BLOCKED_TOOLS = {"partition_operations", "named_expression_operations", "connection_operations", "database_operations",
                 "query_group_operations", "accept_eula", "trace_operations"}


@command("model help", "The Power BI Modeling MCP's tools, or the full help of one (operations and request fields).",
         [Arg("tool", "tool name, e.g. measure_operations", required=False)], group="Power BI")
def cmd_model_help(tool: str | None = None) -> dict:
    if not tool:
        rows = [[t["name"], (t.get("description") or "").split(". ")[0][:110]] for t in mcp.tools() if t["name"] not in BLOCKED_TOOLS]
        return ok(f"{len(rows)} Modeling MCP tools", table=rows_table(["tool", "what it does"], rows),
                  hint='da model help <tool> for its operations; da model call <tool> \'{"operation": "…", …}\' to use it')
    if tool in BLOCKED_TOOLS:
        return fail(f"{tool} is not available to the analyst", "data sources are managed by the gateway: da pbi table --from")
    _, inst = need_project("the Modeling MCP")
    res = modeling(inst).call(tool, {"operation": "Help"})
    return ok(f"help: {tool}", text=(res if isinstance(res, str) else json.dumps(res, indent=1))[:9000])


@command("model call", "Call a Power BI Modeling MCP tool directly (measures, columns, relationships, calculation groups, "
                       "hierarchies, roles, DAX queries …). The request is the tool's JSON `request` object.",
         [Arg("tool", "tool name"), Arg("request", "JSON request, e.g. '{\"operation\": \"List\"}'", "json", required=False)],
         group="Power BI", stdin="request",
         examples=["da model call measure_operations '{\"operation\": \"List\"}'",
                   "da model call column_operations '{\"operation\": \"Update\", \"definitions\": [{\"tableName\": \"Fees\", \"name\": \"month\", \"sortByColumn\": \"month_no\"}]}'"])
def cmd_model_call(tool: str, request: dict | None = None) -> dict:
    if tool in BLOCKED_TOOLS:
        return fail(f"{tool} is not available to the analyst", "data sources are managed by the gateway: da pbi table --from")
    if not isinstance(request, dict) or not request.get("operation") and not request.get("Operation"):
        return fail('the request must be a JSON object with an "operation"', f"da model help {tool}")
    found = carries_m(request)
    if found:
        return fail(f"requests that define data sources or Power Query ({found}) are not allowed here",
                    'load data with: da pbi table <Name> --from "<SQL>"; calculated tables may use "daxExpression"')
    _, inst = need_project("changing the model")
    res = modeling(inst).call(tool, request)
    text = res if isinstance(res, str) else json.dumps(res, indent=1, ensure_ascii=False, default=str)
    return ok(f"{tool} {request.get('operation') or request.get('Operation')}", text=text[:8000])


# ====================================================================== Power BI as a source for the engine
class PowerBIModel(Connector):
    """The open Power BI model as a source: `pbi.<Table>` in SQL copies that model table into the cache."""
    type, label, category = "powerbi", "Power BI model (open report)", "Power BI"
    internal = True                # not a connection the user adds: it is whatever report is open
    query_language = "DAX"
    query_help = "DAX: EVALUATE <table expression>. Model tables are also usable in SQL as pbi.<Table>."
    fields = []

    def test(self) -> str:
        if pbi_offline.active():
            cur = pbi_offline.current()
            if cur is None:
                raise ConnectorError("no Power BI report is the current one (da pbi open <file .pbix or .pbip>)")
            return f"{Path(cur['file']).name}, read from the file"
        cur, inst = need_open()
        return f"Power BI Desktop, {Path(cur['file']).name}"

    def _tables(self) -> dict:
        """{table: [(column, type)]} of the open report, or where there is no Power BI Desktop of the current file."""
        if pbi_offline.active():
            try:
                return pbi_offline.model()["tables"]
            except (FileNotFoundError, ValueError) as e:
                raise ConnectorError(str(e)) from None
        need_open()
        return _model()["tables"]

    def objects(self):
        return [{"schema": None, "name": t, "kind": "table", "rows": None} for t in self._tables()]

    def columns(self, schema, name):
        for t, cols in self._tables().items():
            if t.lower() == name.lower():
                return [{"name": c, "type": ty} for c, ty in cols]
        return []

    def _real_name(self, name: str) -> str:
        for o in self.objects():
            if str(o["name"]).lower() == name.lower():
                return o["name"]
        raise ConnectorError(f"the Power BI model has no table '{name}' (da pbi model lists them)")

    def _file_rows(self, name: str) -> pa.Table:
        try:
            return pbi_offline.table(self._real_name(name))
        except (FileNotFoundError, ValueError) as e:
            raise ConnectorError(str(e)) from None

    def count(self, schema, name):
        if pbi_offline.active():
            return self._file_rows(name).num_rows
        t = _dax_rows(f"EVALUATE ROW(\"n\", COUNTROWS('{self._real_name(name)}'))")
        return int(t.column(0)[0].as_py() or 0)

    def read_object(self, schema, name, max_rows):
        if pbi_offline.active():
            t = self._file_rows(name)
            return Result(t.slice(0, max_rows), t.num_rows > max_rows)
        t = _dax_rows(f"EVALUATE '{self._real_name(name)}'", max_rows + 1)
        return Result(t.slice(0, max_rows), t.num_rows > max_rows)

    def query(self, query, max_rows):
        if pbi_offline.active():
            raise ConnectorError("DAX cannot be evaluated without Power BI Desktop: read a table as pbi.<Table> in SQL, or import "
                                 "the report's measures (da sem import-pbi <file>) and use da sem query")
        t = _dax_rows(query, max_rows + 1)
        return Result(t.slice(0, max_rows), t.num_rows > max_rows)


register(PowerBIModel)


def status_line() -> str:
    why = pbi_offline.reason()
    if why:
        cur = pbi_offline.current()
        return ("Power BI: " + (f"{_rel(cur['file'])} is the current report, read from its file" if cur else "no report is the current one")
                + f" (Power BI Desktop is not available here: reports are read from their files; da pbi guide)")
    cur = current()
    if cur:
        what = {"project": "", "pbix": " (the user's .pbix, read-only)", "attached": " (the user's own window, read-only)"}[kind(cur)]
        return f"Power BI: {_rel(cur['file'])} is the current report{what} (da pbi status)"
    return "Power BI: no report open here (da pbi status also lists reports the user has open)"


_desktop_seen: tuple[float, bool] = (0.0, True)


def _desktop_running() -> bool:
    """Is any Power BI Desktop process alive? Cheap and cached: the Studio asks every few seconds."""
    global _desktop_seen
    if time.time() - _desktop_seen[0] > 5:
        try:
            import psutil
            alive = any((p.info.get("name") or "").lower() == "pbidesktop.exe" for p in psutil.process_iter(["name"]))
        except Exception:                                  # when in doubt, believe the record
            alive = True
        _desktop_seen = (time.time(), alive)
    return _desktop_seen[1]


def service_status() -> dict:
    why = pbi_offline.reason()
    if why:
        cur = pbi_offline.current()
        return {"id": "powerbi", "label": "Power BI", "state": "up" if cur else "idle", "mode": "files",
                "detail": (Path(cur["file"]).name + " · read from its file" if cur else "reports are read from their files"), "note": why}
    cur = current()
    if cur and not _desktop_running():                     # the window was closed outside the Studio: do not claim it is open
        cur = None
    label = {"project": "", "pbix": " · read-only", "attached": " · your window, read-only"}[kind(cur)] if cur else ""
    return {"id": "powerbi", "label": "Power BI Desktop", "state": "up" if cur else "idle",
            "detail": Path(cur["file"]).name + label if cur else "no report open"}


POWERBI_GUIDE = """\
# Power BI: build a report, check it, capture it

Power BI Desktop runs on the host. You drive it with `da pbi …`; you never see its window, so you verify with
numbers (`da pbi read`, `da pbi dax`) and with the layout check that `da pbi shot` returns.

## Workflow

1. Prepare the data first with `da pull` / `da sql`: one tidy table per subject, already filtered and joined, with
   clear column names. Keep facts and dimensions separate when there is more than one grain.
2. `da pbi new <Name>`: creates the project in /workspace/pbi/<Name>/ and opens Power BI Desktop (takes a minute).
3. `da pbi table <Table> --from "<SQL or table>"`: loads the result into the model. Repeat per table.
   This is the only way data enters a model: you cannot write Power Query, and sources are never connected directly.
4. `da pbi relationship Fact[key] Dim[key]` when there is more than one table. Filters flow from the dimension to
   the fact, so visuals group by the dimension's column (`Dim[key]`), never by the fact's copy of it.
5. `da pbi measure "<Name>" "<DAX>" --table <Table> --format "#,0"`: every number on a visual should be a measure.
6. `da pbi visual <type> --fields "…" --title "…" --x --y --width --height`: the page is 1280 x 720.
7. `da pbi read`: compare the numbers on the visuals with what `da sql` gave you. They must agree.
8. `da pbi shot`: saves a PNG in outputs/pbi/ (for the user and for decks) and reports overlaps and misalignment.
9. `da pbi save`. Leave Power BI open for the user unless asked to close it.

## Fields for visuals

`Table[Column]` for a category, `[Measure]` for a value, `Sum(Table[Column])` for a quick aggregate.
Add a role when a visual needs it: `Category=`, `Y=`, `Series=`, `Values=`, `Rows=`, `Columns=`.

| Visual | Fields |
|---|---|
| card | `[Measure]` |
| column / bar / line / area | `Category=T[col]; [Measure]` (+ `Series=T[col]`, or several measures) |
| pie / donut | `Category=T[col]; [Measure]` (at most 5 slices) |
| table / matrix | `T[col]; T[col]; [Measure]` (matrix: `Rows=…; Columns=…; Values=…`) |
| slicer | `T[col]` |

## A page that reads well (1280 x 720)

- Top strip y=24, height 96: three or four cards (KPIs) left, a slicer right.
- Body from y=140: one main chart, about 760 wide, with a smaller chart or table beside it.
- 40 px margins, 20 px gaps, shared left edges and widths. Titles state the takeaway, not the field names.
- One page per question. Add pages with `da pbi page <name>`.

## A report the user already has

| The report is | Do | What you can do with it |
|---|---|---|
| open in the user's own Power BI window | `da pbi status` lists it; `da pbi attach` | read: `da pbi model`, `da pbi dax`, `da pbi layout`, `da pbi shot` |
| a .pbix file in the workspace | `da pbi inspect <file>` (no Power BI needed), `da pbi open <file>` | read, as above, plus `da pbi read` and `da pbi refresh` |
| a .pbip project in the workspace | `da pbi open <file>` | everything, as with a report you built |

The user is asked in the Studio to allow it the first time; if the command says it needs approval, tell the user
and end your turn. For "what does this report say": `da pbi model` for the measures, then one `da pbi dax` query
that evaluates the main measures (overall and by the report's main dimension), then answer. Do not unzip, parse or
edit the file. To build on a .pbix: `da pbi convert` makes a project copy and leaves the .pbix alone.

DAX for a quick read:  da pbi dax 'EVALUATE SUMMARIZECOLUMNS(Dim[Column], "Value", [Measure])'

## Also

- `da pbi model` shows tables, measures and relationships; `da pbi layout` shows pages and visual ids.
- `da pbi dax "EVALUATE …" --as <name>` brings model results back into the cache; `pbi.<Table>` in `da sql`
  reads a model table (small tables only: aggregate big ones with DAX first).
- `da pbi run <pbidriver command>` for slicers, hover, menus, bookmarks, performance: `da pbi run guide`.
- `da model help` / `da model call` reach the Power BI Modeling MCP for anything else in the model
  (sort-by columns, hierarchies, calculation groups, roles).
- If a command says Power BI is blocked by a dialog, the dialog's text is in the command's output. Dismiss it with
  `da pbi run dialog --click "<button>"` when it is routine; when it reports a problem with the report, tell the user.
"""
guides.register("powerbi", POWERBI_GUIDE)
_commands.GUARDS["Power BI"] = pbi_offline.handle        # where there is no Power BI Desktop, the commands read files


@command("pbi guide", "How to build and verify a Power BI report from here.", group="Power BI")
def cmd_guide() -> dict:
    return ok("guide: powerbi", text=POWERBI_GUIDE)
