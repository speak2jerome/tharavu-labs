"""Tile slide images into one picture for a quick visual review.

    python scripts/contact_sheet.py <folder of slide_NN.png> <out.png> [columns] [first] [last]
"""
import sys
from pathlib import Path

from PIL import Image

folder, out = Path(sys.argv[1]), Path(sys.argv[2])
cols = int(sys.argv[3]) if len(sys.argv) > 3 else 3
files = sorted(folder.glob("slide_*.png"))
first = int(sys.argv[4]) if len(sys.argv) > 4 else 1
last = int(sys.argv[5]) if len(sys.argv) > 5 else len(files)
files = files[first - 1:last]
tile_w = 1900 // cols
ims = []
for f in files:
    im = Image.open(f).convert("RGB")
    ims.append(im.resize((tile_w, int(tile_w * im.height / im.width)), Image.LANCZOS))
tile_h = ims[0].height
rows = -(-len(ims) // cols)
pad = 14
sheet = Image.new("RGB", (cols * tile_w + (cols + 1) * pad, rows * tile_h + (rows + 1) * pad), "#8a8a8a")
for i, im in enumerate(ims):
    sheet.paste(im, (pad + (i % cols) * (tile_w + pad), pad + (i // cols) * (tile_h + pad)))
out.parent.mkdir(parents=True, exist_ok=True)
sheet.save(out)
print(out, sheet.size)
