"""Install, remove or show what keeps Tharavu Labs running from sign-in on (ledger D-042). The work is in
da_server/autostart.py; the command for it is `tharavu autostart install | remove | status`.

    .venv\\Scripts\\python.exe scripts\\autostart.py            install (or update) and start it
    .venv\\Scripts\\python.exe scripts\\autostart.py --status   what the system knows about it
    .venv\\Scripts\\python.exe scripts\\autostart.py --remove   stop it and take it out
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tharavu_labs.cli import main  # noqa: E402

if __name__ == "__main__":
    action = "remove" if "--remove" in sys.argv else "status" if "--status" in sys.argv else "install"
    sys.exit(main(["autostart", action]))
