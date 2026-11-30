"""Deck themes: colours, typefaces and the style of the furniture (how a title is set, what a cover looks like,
whether cards are soft, flat or outlined).

A theme is data, so there can be many and the analyst can make its own: `"theme": {"base": "ocean", "colors":
{"accent": "#7A1F5C"}, "fonts": {"heading": "Georgia"}, "style": {"header": "underline"}}`. Plugins add themes
with `register`.

Typefaces are ones that come with Windows and Office; elsewhere the presentation program substitutes.
"""
from __future__ import annotations

import re

HEX = re.compile(r"#?[0-9A-Fa-f]{6}")

# what each style knob accepts; the first value is what a theme gets when it does not say
STYLE = {
    "header": ("bar", "underline", "band", "side", "plain"),       # how a content slide's title is set
    "cover": ("stripe", "band", "split", "center", "frame"),       # the title and closing slides
    "section": ("fill", "left", "number"),                         # section dividers
    "cards": ("soft", "flat", "outline"),                          # panels: KPI tiles, side notes, comparison columns
    "align": ("left", "center"),                                   # titles
}
COLOR_KEYS = ("bg", "fg", "muted", "faint", "panel", "line", "accent", "accent2", "on_accent", "good", "bad")
FONT_KEYS = ("heading", "body", "heading_bold")

_LIGHT_SERIES = ["2C6AA3", "4A9D7A", "8E5BA8", "C2453A", "6B7280", "D9A441"]
_DARK_SERIES = ["6FB1E8", "7ED6A8", "C59AE0", "F08878", "A8B0BC", "F0C674"]

THEMES: dict[str, dict] = {
    "light": {
        "about": "Warm white with a burnt-orange accent. The quiet default: analytical readouts, internal reviews.",
        "colors": {"bg": "FFFFFF", "fg": "1F1D1A", "muted": "655F57", "faint": "9A948A", "panel": "F5F3EF", "line": "DDD8CF",
                   "accent": "B9571F", "accent2": "2C6AA3", "on_accent": "FFFFFF", "good": "2B7A4B", "bad": "B93A2B"},
        "fonts": {"heading": "Segoe UI", "heading_bold": "Segoe UI Semibold", "body": "Segoe UI"},
        "style": {"header": "bar", "cover": "stripe", "section": "fill", "cards": "soft", "align": "left"},
        "series": _LIGHT_SERIES},
    "dark": {
        "about": "Charcoal with an amber accent. Presenting on a screen in a dim room; product and tech audiences.",
        "colors": {"bg": "1B1A18", "fg": "EDEAE4", "muted": "A8A299", "faint": "7A756C", "panel": "272522", "line": "3B3833",
                   "accent": "E8A15C", "accent2": "6FB1E8", "on_accent": "1B1A18", "good": "67C08A", "bad": "F08878"},
        "fonts": {"heading": "Segoe UI", "heading_bold": "Segoe UI Semibold", "body": "Segoe UI"},
        "style": {"header": "bar", "cover": "stripe", "section": "fill", "cards": "soft", "align": "left"},
        "series": _DARK_SERIES},
    "ink": {
        "about": "Black on white, serif headlines, one red. Editorial and serious: board papers, audit, findings that must be read.",
        "colors": {"bg": "FFFFFF", "fg": "111111", "muted": "4F4F4F", "faint": "8C8C8C", "panel": "F3F3F3", "line": "D4D4D4",
                   "accent": "C8102E", "accent2": "111111", "on_accent": "FFFFFF", "good": "1E7B4A", "bad": "C8102E"},
        "fonts": {"heading": "Georgia", "body": "Calibri"},
        "style": {"header": "underline", "cover": "center", "section": "number", "cards": "outline", "align": "left"},
        "series": ["111111", "C8102E", "7A7A7A", "2C6AA3", "B8B8B8", "D9A441"]},
    "ocean": {
        "about": "Navy and teal on a cool white, titles on a band. Corporate and confident: finance, banking, strategy.",
        "colors": {"bg": "F7FAFC", "fg": "0F2A43", "muted": "4A6274", "faint": "8CA0AE", "panel": "E6EEF4", "line": "C9D7E2",
                   "accent": "0B5C85", "accent2": "12A594", "on_accent": "FFFFFF", "good": "1C8C6B", "bad": "C2453A"},
        "fonts": {"heading": "Calibri", "body": "Calibri"},
        "style": {"header": "band", "cover": "split", "section": "left", "cards": "soft", "align": "left"},
        "series": ["0B5C85", "12A594", "F2A33A", "7A5BA8", "6B7C8C", "C2453A"]},
    "forest": {
        "about": "Deep green and ochre on cream, serif headlines. Calm and grounded: sustainability, operations, long-term plans.",
        "colors": {"bg": "FBF9F3", "fg": "1E2B22", "muted": "566458", "faint": "93A096", "panel": "EEF0E4", "line": "D5DACB",
                   "accent": "2F6B4F", "accent2": "C28A2B", "on_accent": "FFFFFF", "good": "2F6B4F", "bad": "B4472E"},
        "fonts": {"heading": "Cambria", "body": "Calibri"},
        "style": {"header": "side", "cover": "band", "section": "fill", "cards": "flat", "align": "left"},
        "series": ["2F6B4F", "C28A2B", "5B8FA8", "8C5A3C", "7D8C6E", "B4472E"]},
    "sunset": {
        "about": "Coral and gold on a warm white, rounded shapes. Energetic and friendly: marketing, growth, customer stories.",
        "colors": {"bg": "FFF8F3", "fg": "2B1B17", "muted": "6E5750", "faint": "A5928B", "panel": "FBE9DD", "line": "EFD3C2",
                   "accent": "D9532B", "accent2": "F2A33A", "on_accent": "FFFFFF", "good": "3D8B5F", "bad": "B5281C"},
        "fonts": {"heading": "Trebuchet MS", "body": "Trebuchet MS"},
        "style": {"header": "bar", "cover": "split", "section": "fill", "cards": "soft", "align": "left", "radius": 0.16},
        "series": ["D9532B", "F2A33A", "8E5BA8", "2C8C99", "A5928B", "5C7AEA"]},
    "slate": {
        "about": "Blue-grey with a cyan highlight, square and tidy, titles on a band. Consulting-style: recommendations, operating reviews.",
        "colors": {"bg": "FFFFFF", "fg": "1F2933", "muted": "52606D", "faint": "9AA5B1", "panel": "F0F3F6", "line": "D5DBE1",
                   "accent": "334E68", "accent2": "2CB1BC", "on_accent": "FFFFFF", "good": "27855A", "bad": "C2453A"},
        "fonts": {"heading": "Arial", "body": "Arial"},
        "style": {"header": "band", "cover": "band", "section": "left", "cards": "flat", "align": "left", "radius": 0.0},
        "series": ["334E68", "2CB1BC", "F0B429", "9F7AEA", "829AB1", "E66A6A"]},
    "mono": {
        "about": "Near-black on off-white with one yellow mark, outlined cards, lots of space. Minimal: design, product, a single strong idea.",
        "colors": {"bg": "FAFAFA", "fg": "18181B", "muted": "52525B", "faint": "A1A1AA", "panel": "F0F0F1", "line": "D4D4D8",
                   "accent": "18181B", "accent2": "EAB308", "on_accent": "FAFAFA", "good": "15803D", "bad": "B91C1C"},
        "fonts": {"heading": "Century Gothic", "body": "Calibri"},
        "style": {"header": "plain", "cover": "frame", "section": "number", "cards": "outline", "align": "left", "radius": 0.0},
        "series": ["18181B", "EAB308", "71717A", "2563EB", "A1A1AA", "DC2626"]},
    "paper": {
        "about": "Brick red on warm paper, all serif, ruled titles. Reflective and literary: research notes, history, narrative reports.",
        "colors": {"bg": "F6F1E7", "fg": "2A2622", "muted": "6B6358", "faint": "A39A8C", "panel": "ECE4D4", "line": "D8CDB9",
                   "accent": "8C3B2A", "accent2": "3C6E71", "on_accent": "F6F1E7", "good": "3C6E71", "bad": "8C3B2A"},
        "fonts": {"heading": "Georgia", "body": "Georgia"},
        "style": {"header": "underline", "cover": "center", "section": "fill", "cards": "flat", "align": "left", "radius": 0.0},
        "series": ["8C3B2A", "3C6E71", "C28A2B", "5E548E", "8B8378", "2A2622"]},
    "midnight": {
        "about": "Deep navy with cyan and magenta. Vivid on a big screen: launches, technology, data science results.",
        "colors": {"bg": "0B1626", "fg": "E6EDF5", "muted": "9FB0C3", "faint": "6B7D92", "panel": "13233A", "line": "22374F",
                   "accent": "4CC9F0", "accent2": "F72585", "on_accent": "0B1626", "good": "5BD6A0", "bad": "FF8A80"},
        "fonts": {"heading": "Segoe UI", "heading_bold": "Segoe UI Semibold", "body": "Segoe UI"},
        "style": {"header": "side", "cover": "split", "section": "left", "cards": "soft", "align": "left"},
        "series": ["4CC9F0", "F72585", "FFD166", "8AE99C", "9FB0C3", "B388FF"]},
    "berry": {
        "about": "Plum and orange on a soft white, rounded. Warm and distinctive: people, retail, brand and culture topics.",
        "colors": {"bg": "FFFBFD", "fg": "2A1326", "muted": "6A4E66", "faint": "A590A2", "panel": "F6E9F2", "line": "E7D0E0",
                   "accent": "9C1C6B", "accent2": "F08A24", "on_accent": "FFFFFF", "good": "2E8B6A", "bad": "C0392B"},
        "fonts": {"heading": "Calibri", "body": "Calibri"},
        "style": {"header": "bar", "cover": "band", "section": "fill", "cards": "soft", "align": "left", "radius": 0.16},
        "series": ["9C1C6B", "F08A24", "4F6DB8", "2E8B6A", "A590A2", "D94F70"]},
    "sand": {
        "about": "Terracotta and sage on beige, ruled titles. Earthy and unhurried: property, agriculture, regional and field reports.",
        "colors": {"bg": "FAF6EF", "fg": "2E2A24", "muted": "6F675B", "faint": "A69D8F", "panel": "F0E8DA", "line": "DDD2BF",
                   "accent": "B5651D", "accent2": "5B7C6A", "on_accent": "FFFFFF", "good": "5B7C6A", "bad": "A63D2F"},
        "fonts": {"heading": "Calibri", "body": "Calibri"},
        "style": {"header": "underline", "cover": "stripe", "section": "left", "cards": "flat", "align": "left"},
        "series": ["B5651D", "5B7C6A", "3F6C8C", "A8894F", "8F8778", "7A4E7E"]},
    "carbon": {
        "about": "Black with acid green, outlined, hard edges. Bold and technical: engineering, security, performance numbers.",
        "colors": {"bg": "141414", "fg": "F4F4F4", "muted": "B3B3B3", "faint": "7D7D7D", "panel": "222222", "line": "3A3A3A",
                   "accent": "B6F23B", "accent2": "4CC9F0", "on_accent": "141414", "good": "7BE495", "bad": "FF8A80"},
        "fonts": {"heading": "Segoe UI", "heading_bold": "Segoe UI Semibold", "body": "Segoe UI"},
        "style": {"header": "plain", "cover": "frame", "section": "number", "cards": "outline", "align": "left", "radius": 0.0},
        "series": ["B6F23B", "4CC9F0", "FFB454", "F472B6", "B3B3B3", "A78BFA"]},
}


# ---------------------------------------------------------------------------------------------- colour arithmetic
def clean_hex(v) -> str:
    return str(v).lstrip("#").upper()


def _rgb(h: str) -> tuple[int, int, int]:
    h = clean_hex(h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def luminance(h: str) -> float:
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(h)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def mix(a: str, b: str, t: float) -> str:
    """`a` moved the fraction `t` of the way to `b`."""
    ra, rb = _rgb(a), _rgb(b)
    return "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ra, rb))


def is_dark(h: str) -> bool:
    return luminance(h) < 0.30


def on(bg: str, theme: dict) -> dict:
    """The theme's colours as they have to be on another background (a slide that sets its own, a card)."""
    bg = clean_hex(bg)
    c = theme["colors"]
    dark = is_dark(bg)
    fg = "FFFFFF" if dark else ("1B1B1B" if is_dark(c["fg"]) or not is_dark(c["bg"]) else c["bg"])
    if contrast(fg, bg) < 4.5:
        fg = "FFFFFF" if dark else "111111"
    accent = c["accent"] if contrast(c["accent"], bg) >= 2.6 else (c["accent2"] if contrast(c["accent2"], bg) >= 2.6 else fg)
    return {**c, "bg": bg, "fg": fg, "muted": mix(fg, bg, 0.28), "faint": mix(fg, bg, 0.48), "panel": mix(bg, fg, 0.09),
            "line": mix(bg, fg, 0.2), "accent": accent, "on_accent": "FFFFFF" if contrast("FFFFFF", accent) >= contrast("111111", accent) else "111111",
            "good": c["good"] if contrast(c["good"], bg) >= 2.6 else fg, "bad": c["bad"] if contrast(c["bad"], bg) >= 2.6 else fg}


# ---------------------------------------------------------------------------------------------- resolving a spec's theme
def problems(theme) -> list[str]:
    """What is wrong with the "theme" of a spec, in words."""
    if theme is None or isinstance(theme, str):
        if theme is not None and theme not in THEMES:
            return [f'"theme" must be one of: {", ".join(THEMES)} (da deck themes describes them), or an object '
                    '{"base": "<theme>", "colors": {…}, "fonts": {…}, "style": {…}}']
        return []
    if not isinstance(theme, dict):
        return ['"theme" must be a theme name or an object {"base", "colors", "fonts", "style"}']
    out = []
    extra = set(theme) - {"base", "colors", "fonts", "style", "series"}
    if extra:
        out.append(f'"theme" has unknown key(s) {sorted(extra)}; allowed: base, colors, fonts, style, series')
    if theme.get("base", "light") not in THEMES:
        out.append(f'"theme.base" must be one of: {", ".join(THEMES)}')
    for k, v in (theme.get("colors") or {}).items():
        if k not in COLOR_KEYS:
            out.append(f'"theme.colors" has no "{k}"; colours: {", ".join(COLOR_KEYS)}')
        elif not HEX.fullmatch(str(v)):
            out.append(f'"theme.colors.{k}" must be a hex colour such as "#0B5C85"')
    for k, v in (theme.get("fonts") or {}).items():
        if k not in FONT_KEYS or not isinstance(v, str) or not v.strip():
            out.append(f'"theme.fonts" takes "heading" and "body", each a typeface name such as "Georgia"')
    for k, v in (theme.get("style") or {}).items():
        if k == "radius":
            if not isinstance(v, (int, float)) or not 0 <= v <= 0.5:
                out.append('"theme.style.radius" is a number from 0 (square) to 0.5 (pill)')
        elif k not in STYLE:
            out.append(f'"theme.style" has no "{k}"; knobs: {", ".join(STYLE)}, radius')
        elif v not in STYLE[k]:
            out.append(f'"theme.style.{k}" must be one of: {", ".join(STYLE[k])}')
    if "series" in theme and not (isinstance(theme["series"], list) and 2 <= len(theme["series"]) <= 10
                                  and all(HEX.fullmatch(str(x)) for x in theme["series"])):
        out.append('"theme.series" is a list of 2 to 10 hex colours for chart series')
    if not out:
        t = resolve(theme)
        c = t["colors"]
        if contrast(c["fg"], c["bg"]) < 4.5:
            out.append(f'the theme\'s text colour (#{c["fg"]}) is too close to its background (#{c["bg"]}) to read: '
                       'pick a darker "fg" on a light "bg", or a lighter one on a dark "bg"')
        if contrast(c["accent"], c["bg"]) < 1.6:
            out.append(f'the theme\'s accent (#{c["accent"]}) disappears on its background (#{c["bg"]})')
    return out


def resolve(theme, accent: str | None = None) -> dict:
    """A complete theme from a name or a custom object: {"name", "colors", "fonts", "style", "series"}."""
    if isinstance(theme, dict):
        base = THEMES[theme.get("base", "light")]
        colors = {**base["colors"], **{k: clean_hex(v) for k, v in (theme.get("colors") or {}).items()}}
        given = theme.get("colors") or {}
        if "bg" in given:                               # a background of one's own: what was not given follows it
            derived = on(colors["bg"], {"colors": colors})
            for k in ("fg", "muted", "faint", "panel", "line"):
                if k not in given:
                    colors[k] = derived[k]
            for k in ("good", "bad", "accent2"):
                if k not in given and contrast(colors[k], colors["bg"]) < 3.0:
                    colors[k] = mix(colors[k], colors["fg"], 0.5)
        if "accent" in given and "on_accent" not in given:
            colors["on_accent"] = "FFFFFF" if contrast("FFFFFF", colors["accent"]) >= contrast("111111", colors["accent"]) else "111111"
        fonts = {**base["fonts"], **(theme.get("fonts") or {})}
        if "heading" in (theme.get("fonts") or {}) and "heading_bold" not in (theme.get("fonts") or {}):
            fonts.pop("heading_bold", None)
        style = {**base["style"], **(theme.get("style") or {})}
        series = [clean_hex(x) for x in theme.get("series") or base["series"]]
        name = "custom (" + theme.get("base", "light") + ")"
    else:
        base = THEMES[theme or "light"]
        colors, fonts, style, series, name = dict(base["colors"]), dict(base["fonts"]), dict(base["style"]), list(base["series"]), theme or "light"
    if accent:
        colors["accent"] = clean_hex(accent)
        colors["on_accent"] = "FFFFFF" if contrast("FFFFFF", colors["accent"]) >= contrast("111111", colors["accent"]) else "111111"
    for k, options in STYLE.items():
        style.setdefault(k, options[0])
    style.setdefault("radius", {"soft": 0.06, "flat": 0.0, "outline": 0.0}[style["cards"]])
    palette = [colors["accent"]] + [s for s in series if s != colors["accent"]]
    return {"name": name, "colors": colors, "fonts": fonts, "style": style, "series": palette}


def register(name: str, theme: dict) -> None:
    """Add a theme (plugins). `theme`: {"about", "colors", "fonts", "style", "series"}; anything missing comes
    from "light"."""
    base = THEMES["light"]
    THEMES[name] = {"about": theme.get("about") or "A theme added by a plugin.",
                    "colors": {**base["colors"], **{k: clean_hex(v) for k, v in (theme.get("colors") or {}).items()}},
                    "fonts": {**{k: v for k, v in base["fonts"].items() if k != "heading_bold" or "heading" not in (theme.get("fonts") or {})},
                              **(theme.get("fonts") or {})},
                    "style": {**base["style"], **(theme.get("style") or {})},
                    "series": [clean_hex(x) for x in theme.get("series") or base["series"]]}
