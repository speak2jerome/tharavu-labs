"""Start Local DA Studio from anywhere:  .venv\\Scripts\\python.exe run.py [--open]"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from da_server.main import main  # noqa: E402

if __name__ == "__main__":
    main()
