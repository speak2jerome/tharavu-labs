"""Probe: drive the Power BI module against a live Power BI Desktop and print what pbidriver and the Modeling MCP
actually return. Uses its own state and workspace in the system's temporary folder, so nothing real is touched.

    .venv\\Scripts\\python.exe scripts\\probe_powerbi.py <step> [<step> ...]
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = Path(tempfile.gettempdir()) / "tharavu_pbi_probe"
os.environ["THARAVU_STATE"] = str(BASE / "state")
os.environ["THARAVU_WORKSPACE"] = str(BASE / "ws")
os.environ["THARAVU_SANDBOX_HOME"] = str(BASE / "home")
sys.path.insert(0, str(ROOT))

from da_server import config  # noqa: E402

config.ensure_dirs()
for f in (ROOT / "workspace" / "data").glob("*"):
    if f.is_file() and not (config.WORKSPACE / "data" / f.name).exists():
        shutil.copy(f, config.WORKSPACE / "data" / f.name)
config.save_settings({"powerbi_modeling_eula_accepted": True})

from da_server import powerbi as pbi  # noqa: E402
from da_server.commands import dispatch  # noqa: E402


def show(label, value, limit=1600):
    text = value if isinstance(value, str) else json.dumps(value, indent=1, ensure_ascii=False, default=str)
    print(f"\n=== {label} ===\n{text[:limit]}{' …' if len(text) > limit else ''}", flush=True)


def da(command_, **args):
    t0 = time.time()
    r = dispatch(command_, args)
    show(f"da {command_} {args}  [{time.time() - t0:.1f}s]", r)
    return r


steps = sys.argv[1:] or ["status"]
if "adopt" in steps:                       # adopt the Power BI window that `pbidriver new` already opened
    folder = BASE / "Probe"
    (folder / "data").mkdir(exist_ok=True)
    pbi._set_current({"name": "Probe", "folder": str(folder), "file": str(folder / "Probe.pbip"), "port": pbi.PORT,
                      "opened_at": time.time()})
if "status" in steps:
    da("pbi status")
    show("instance()", pbi.instance())
if "tools" in steps:
    show("mcp tools", [t["name"] for t in pbi.mcp.tools()])
if "table" in steps:
    da("pbi table", name="Plan", source="files.regional_plan", replace=True)
if "sync" in steps:                        # the pieces of `pbi table`, one at a time, with raw output
    inst = pbi.instance()
    m = pbi.modeling(inst)
    p = (BASE / "Probe" / "data" / "Plan.parquet")
    expr = f'let\n  Source = Parquet.Document(File.Contents("{p}"))\nin\n  Source'
    try:
        show("mcp create", m.call("table_operations", {"operation": "Create", "definitions": [{"name": "Plan", "mExpression": expr, "columns": [
            {"name": "region", "dataType": "String"}, {"name": "deposit_growth_target_pct", "dataType": "Double"},
            {"name": "headcount_plan", "dataType": "Int64"}, {"name": "new_branches_planned", "dataType": "Int64"},
            {"name": "region_head", "dataType": "String"}]}]}))
    except Exception as e:
        show("mcp create failed", str(e))
    show("mcp list after create", m.call("table_operations", {"operation": "List"}), 900)
    show("raw save", pbi.drv("save", "--port", str(pbi.PORT), check=False), 1500)
    show("tmdl after save", sorted(str(f.relative_to(BASE)) for f in (BASE / "Probe").rglob("*.tmdl")))
    show("raw refresh --sync", pbi.drv("refresh", "--sync", "--port", str(pbi.PORT), check=False, timeout=900), 3000)
    show("tmdl after refresh", sorted(str(f.relative_to(BASE)) for f in (BASE / "Probe").rglob("*.tmdl")))
    show("raw dax", pbi.drv("dax", "EVALUATE Plan", "--max-rows", "3", "--port", str(pbi.PORT), check=False))
if "raw" in steps:
    show("raw dax", pbi.drv("dax", "EVALUATE Plan", "--max-rows", "3", "--port", str(pbi.PORT)))
    show("raw model", pbi.drv("model", "--port", str(pbi.PORT)), 2600)
    show("raw mcp table list", pbi.mcp.call("table_operations", {"operation": "List"}), 1200)
if "measure" in steps:
    da("pbi measure", name="Headcount Plan", expression="SUM(Plan[headcount_plan])", table="Plan", format_="#,0")
    da("pbi measure", name="Broken", expression="SUM(Plan[nope])", table="Plan")
if "visual" in steps:
    da("pbi visual", type="column", fields="Category=Plan[region]; [Headcount Plan]", title="Headcount plan by region",
       x=40, y=140, width=760, height=420)
    da("pbi visual", type="card", fields="[Headcount Plan]", title="Headcount plan", x=40, y=24, width=280, height=96)
    da("pbi visual", type="slicer", fields="Plan[region]", x=960, y=24, width=280, height=96)
if "rawview" in steps:
    show("raw read", pbi.drv("read", "--max-rows", "10", "--port", str(pbi.PORT)), 3000)
    show("raw layout", pbi.drv("layout", "--port", str(pbi.PORT)), 2600)
if "view" in steps:
    da("pbi read")
    da("pbi layout")
    da("pbi shot")
    da("pbi model")
if "dax" in steps:
    da("pbi dax", query='EVALUATE SUMMARIZECOLUMNS(Plan[region], "hc", [Headcount Plan])', as_name="pbi_plan")
    da("sql", query="SELECT p.region, p.headcount_plan, m.tier_count FROM pbi.Plan p JOIN (SELECT upper(left(trim(region),1)) || "
                    "lower(substr(trim(region),2)) AS region, count(*) AS tier_count FROM files.branch_master GROUP BY 1) m USING (region) ORDER BY 1")
if "guard" in steps:
    da("model call", tool="table_operations", request={"operation": "Create", "definitions": [
        {"name": "Leak", "mExpression": 'let s = Lines.FromBinary(File.Contents("C:\\\\Windows\\\\win.ini")) in s'}]})
    da("model call", tool="partition_operations", request={"operation": "List"})
    da("model call", tool="measure_operations", request={"operation": "List"})
    da("pbi run", args="click --text Refresh")
    da("pbi run", args="launch C:\\x.pbix")
if "save" in steps:
    da("pbi save")
if "close" in steps:
    da("pbi close")
