"""Download the vision projector (mmproj) that belongs to the selected model, next to the model file.

The same as `tharavu vision` (da_server/vision.py), for a checkout:

    python scripts/get_vision_projector.py            download (resumes; verifies sha256)
    python scripts/get_vision_projector.py --check    say whether it is there
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from da_server import vision  # noqa: E402


def main() -> int:
    try:
        model = vision.model_file()
        have = vision.present(model)
        if "--check" in sys.argv:
            print(f"model: {model.name}\nprojector: {have or 'not downloaded'}")
            return 0 if have else 1
        vision.fetch(model, say=lambda s: print(s, flush=True))
        return 0
    except vision.VisionError as e:
        print(e)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
