"""Start Tharavu Labs from a checkout:  .venv/Scripts/python.exe run.py [--open]   (installed: `tharavu serve`)"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from da_server.main import main  # noqa: E402

if __name__ == "__main__":
    main()
