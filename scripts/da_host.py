"""Call a gateway command from the host exactly as the sandbox would (through the agent API of the running Studio).

    .venv\\Scripts\\python.exe scripts\\da_host.py look outputs/chart.png "Do labels overlap?"
    .venv\\Scripts\\python.exe scripts\\da_host.py web search "duckdb pivot"

For trying commands and for diagnosing what the analyst sees. It uses the `da` client itself, pointed at the
Studio's agent port, so output and exit codes are the ones the analyst gets.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "da_client"))


def main() -> int:
    from da_server import config
    os.environ["DA_URL"] = f"http://127.0.0.1:{config.AGENT_PORT}"
    os.environ["DA_TOKEN"] = config.agent_token()
    os.environ["DA_WORKSPACE"] = str(config.WORKSPACE)
    os.environ["TMPDIR"] = str(config.STATE / "runtime")
    import da
    return da.main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
