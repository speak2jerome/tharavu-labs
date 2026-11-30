"""Keeps Tharavu Labs running. The scheduled task "Tharavu Labs" starts this file; the work is in da_server/keeper.py
(the same on Windows, macOS and Linux: `python -m da_server.keeper`)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from da_server.keeper import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
