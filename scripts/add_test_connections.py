"""Register the six Docker test databases (docker/testdbs) as connections in the real vault, and test each.

    .venv\\Scripts\\python.exe scripts\\add_test_connections.py            add (or update) and test
    .venv\\Scripts\\python.exe scripts\\add_test_connections.py --remove   take them out again

They are the demo sources of the synthetic "Meridian Bank": erp (SQL Server), crm (PostgreSQL), lending (MySQL),
fin (Oracle), telemetry (Cassandra), digital (MongoDB). The accounts are the read-only `da_reader` ones written to
testdata/sources.json by testdata/load_sources.py. Real sources are added in the Studio, under Connections.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

NAMES = {"sqlserver": "erp", "postgres": "crm", "mysql": "lending", "oracle": "fin", "cassandra": "telemetry",
         "mongodb": "digital"}
NOTES = {"erp": "Core banking: accounts and transactions", "crm": "Customers and complaints",
         "lending": "Loan book", "fin": "Finance: fee targets, products, fee schedule, branch costs",
         "telemetry": "Branch footfall time series", "digital": "Mobile app events"}


def main() -> int:
    from da_server import config
    from da_server.connectors import test_connection, validate
    from da_server.vault import vault

    config.ensure_dirs()
    if "--remove" in sys.argv:
        for name in NAMES.values():
            if vault().exists(name):
                vault().delete(name)
                print(f"removed {name}")
        return 0
    path = ROOT / "testdata" / "sources.json"
    if not path.exists():
        print("testdata/sources.json is missing: start docker/testdbs and run testdata/load_sources.py", file=sys.stderr)
        return 1
    raw = json.loads(path.read_text(encoding="utf-8"))
    bad = 0
    for kind, name in NAMES.items():
        rec = raw.get(kind)
        if not rec:
            print(f"{name:<10} not in sources.json")
            continue
        params, secrets = validate(rec["type"], rec["params"], rec["secrets"])
        if vault().exists(name):
            vault().delete(name)
        vault().put(name, rec["type"], params, secrets)
        r = test_connection(name)
        bad += 0 if r["ok"] else 1
        print(f"{name:<10} {rec['type']:<10} {'ok' if r['ok'] else 'FAILED'}  {r['detail'] or r['error']}  "
              f"({r['latency_ms']} ms)  — {NOTES[name]}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
