"""Brand assets from the logo's source picture (docs/brand/logo-source.png).

    python scripts/brand_assets.py

The source is the app-icon picture the owner chose (generated with ChatGPT on 2026-12-01: a "T" made of rising data
bars that ends in a glowing node, in the Studio's orange, gold and brown). Everything else is cut from it here, so a
new source picture means one command:

    docs/brand/logo.png, logo-512.png … logo-32.png   the tile with transparent corners
    docs/brand/favicon.ico                            16 … 256 px
    docs/brand/social-card.png                        1280 x 640, for the repository's social preview
    ui/public/favicon.png, ui/public/logo.png         what the Studio shows in the tab and in its header
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "docs" / "brand"
INK, GOLD, MUTED = (28, 25, 23), (245, 196, 81), (168, 162, 153)        # the Studio's dark background, its gold, its muted text


def tile_box(im: Image.Image) -> tuple[int, int, int, int]:
    """Where the rounded tile is in the picture: the first and last column and row that differ from the corner's
    colour by more than a little."""
    g = im.convert("L")
    w, h = g.size
    base = g.getpixel((4, 4))
    px = g.load()

    def first(points) -> int:
        return next((i for i, v in points if abs(v - base) > 7), 0)

    mid_y, mid_x = h // 2, w // 2
    left = first((x, px[x, mid_y]) for x in range(w))
    right = first((x, px[x, mid_y]) for x in range(w - 1, -1, -1))
    top = first((y, px[mid_x, y]) for y in range(h))
    bottom = first((y, px[mid_x, y]) for y in range(h - 1, -1, -1))
    return left, top, right + 1, bottom + 1


def tile(im: Image.Image) -> Image.Image:
    """The tile alone, square, with transparent rounded corners."""
    l, t, r, b = tile_box(im)
    side = max(r - l, b - t)
    cx, cy = (l + r) // 2, (t + b) // 2
    box = (cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side)
    cut = im.convert("RGBA").crop(box)
    big = 4                                                    # the mask is drawn large and reduced: a smooth edge
    mask = Image.new("L", (side * big, side * big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side * big - 1, side * big - 1), radius=int(side * big * 0.235), fill=255)
    cut.putalpha(mask.resize((side, side), Image.LANCZOS))
    return cut


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for name in (("segoeuib.ttf", "seguisb.ttf") if bold else ("segoeui.ttf",)) + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def main() -> int:
    src = Image.open(BRAND / "logo-source.png").convert("RGB")
    icon = tile(src)
    icon.resize((1024, 1024), Image.LANCZOS).save(BRAND / "logo.png", optimize=True)
    for n in (512, 256, 192, 128, 64, 32):
        icon.resize((n, n), Image.LANCZOS).save(BRAND / f"logo-{n}.png", optimize=True)
    icon.resize((256, 256), Image.LANCZOS).save(BRAND / "favicon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

    public = ROOT / "ui" / "public"
    icon.resize((64, 64), Image.LANCZOS).save(public / "favicon.png", optimize=True)
    icon.resize((192, 192), Image.LANCZOS).save(public / "logo.png", optimize=True)

    # the social card: the mark, the name, one line
    card = Image.new("RGB", (1280, 640), INK)
    glow = Image.new("RGB", card.size, INK)
    ImageDraw.Draw(glow).ellipse((90, 40, 650, 600), fill=(96, 52, 18))
    card = ImageChops.lighter(card, glow.filter(ImageFilter.GaussianBlur(120)))
    mark = icon.resize((400, 400), Image.LANCZOS)
    card.paste(mark, (120, 120), mark)
    d = ImageDraw.Draw(card)
    d.text((580, 196), "Tharavu Labs", font=font(92, bold=True), fill=(245, 240, 232))
    d.text((584, 318), "A private AI data analyst that runs", font=font(38), fill=MUTED)
    d.text((584, 368), "on your own computer.", font=font(38), fill=MUTED)
    d.text((584, 452), "pip install tharavu-labs", font=font(32), fill=GOLD)
    card.save(BRAND / "social-card.png", optimize=True)
    print("tile found at", tile_box(src), "of", src.size)
    for p in sorted(BRAND.glob("*.*")) + sorted(public.glob("*.png")):
        print(f"  {p.stat().st_size:>9}  {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
