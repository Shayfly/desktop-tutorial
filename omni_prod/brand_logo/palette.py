"""The brand palette taken from the logo, and fed into the site's design tokens (owner 2026-11-30).

`from_image` reads the logo's own pixels (the uploaded file, or the chosen symbol rendered): its dominant colours
decide the primary and the accent; the page background and the text colour are derived from them. The result has the
same shape as a vertical_palettes palette (primary, accent, background, ink, and the declared `dark` and `light`
variants) and must pass the same WCAG AA check (vertical_palettes.contrast_findings) -- a palette that does not read
RAISES, it is never shipped.

`design_line` writes the brief's Design colour clause, and `contract` builds the REAL g_apple design contract from it:
the site's --color-* tokens are that contract's, so what the logo gives is what the page shows.
"""
from __future__ import annotations

import colorsys
import io

import numpy as np
from PIL import Image

from ..g_apple import contract as C
from .. import vertical_palettes as VP


class PaletteUnreadable(ValueError):
    """The logo has no colour a page can be built from, or the palette derived from it fails contrast."""


def _hex(rgb) -> str:
    return '#%02x%02x%02x' % tuple(int(round(c)) for c in rgb)


def _sat(rgb) -> float:
    return colorsys.rgb_to_hsv(*(c / 255 for c in rgb))[1]


def dominant(img: Image.Image, count: int = 6) -> list[tuple[tuple, float]]:
    """[(rgb, share)] of the logo's drawn pixels, largest first. RGBA: opaque pixels only. RGB: the pixels that are not
    the flat background (border median)."""
    rgba = img.convert('RGBA')
    a = np.asarray(rgba)
    if (a[..., 3] < 250).any():
        keep = a[..., 3] > 128
    else:
        border = np.concatenate([a[0, :, :3], a[-1, :, :3], a[:, 0, :3], a[:, -1, :3]])
        bg = np.median(border, axis=0)
        keep = np.sqrt(((a[..., :3].astype(float) - bg) ** 2).sum(axis=2)) > 40
    px = a[..., :3][keep]
    if len(px) < 20:
        raise PaletteUnreadable('the logo has no drawn pixels to take a palette from')
    px = px[:: max(1, len(px) // 40000)]
    small = Image.fromarray(px.reshape(-1, 1, 3).astype('uint8'), 'RGB')
    q = small.quantize(colors=count, method=Image.MEDIANCUT, dither=Image.NONE)
    pal = q.getpalette()[:count * 3]
    counts = np.bincount(np.asarray(q).ravel(), minlength=count)
    total = counts.sum()
    out = [((pal[i * 3], pal[i * 3 + 1], pal[i * 3 + 2]), counts[i] / total) for i in range(count) if counts[i]]
    return sorted(out, key=lambda t: -t[1])


def _choose(colours):
    lively = [(c, s) for c, s in colours if _sat(c) >= 0.2 and min(c) < 235]
    pool = lively or [(c, s) for c, s in colours if min(c) < 235] or colours
    primary = max(pool, key=lambda t: t[1] * (0.4 + _sat(t[0])))[0]
    others = [c for c, _ in pool if sum(abs(a - b) for a, b in zip(c, primary)) > 90]
    return primary, (others[0] if others else None)


def _variant(primary: str, accent: str, *, dark: bool) -> dict:
    if dark:
        bg = C._mix(primary, '#000000', 0.88)
        ink = C._mix(primary, '#ffffff', 0.94)
    else:
        bg = C._mix(primary, '#ffffff', 0.95)
        ink = C._mix(primary, '#000000', 0.82)
    ink = C._readable(ink, bg, 7.0)
    return {'primary': C._readable(primary, bg, 4.5), 'accent': C._readable(accent, bg, 4.5), 'background': bg, 'ink': ink}


def from_colours(colours) -> dict:
    primary_rgb, accent_rgb = _choose(colours)
    primary = _hex(primary_rgb)
    if accent_rgb is None:                       # a one-colour logo: the accent is the same hue, lighter
        accent = C._mix(primary, '#ffffff', 0.35)
    else:
        accent = _hex(accent_rgb)
    light = _variant(primary, accent, dark=False)
    dark = _variant(primary, accent, dark=True)
    palette = {**light, 'dark': dark, 'light': dict(light),
               'source': 'the logo\'s own pixels (omni_prod/brand_logo/palette.py)',
               'logo_colours': [{'hex': _hex(c), 'share': round(float(s), 4)} for c, s in colours]}
    low = VP.contrast_findings('logo', palette)
    if low:
        raise PaletteUnreadable(f'the palette taken from the logo is below WCAG AA: {low}')
    return palette


def from_image(png_or_img) -> dict:
    img = png_or_img if isinstance(png_or_img, Image.Image) else Image.open(io.BytesIO(png_or_img))
    return from_colours(dominant(img))


def colours_clause(palette: dict) -> str:
    """The colour part of the Design line: four colours, so the brief locks a real design contract (g_apple)."""
    p = palette
    return (f"primary colour {p['primary']}; palette {p['primary']}, {p['accent']}, {p['background']}, {p['ink']} "
            "(primary, accent, background, text: taken from the logo)")


def design_line(palette: dict, *, style: str = 'clean', font: str = 'system-ui, sans-serif') -> str:
    """The approved brief's Design line (discovery.requirements_text writes the same shape) with the logo's colours."""
    return (f"--- Approved project brief\nDesign: style {style}; {colours_clause(palette)}; "
            f"font {font} (load it from Google Fonts with a system fallback)")


def contract(palette: dict, fonts: dict | None = None) -> dict:
    """The real design contract of a page whose colours come from the logo (g_apple.contract.build)."""
    return C.build(design_line(palette), fonts)
