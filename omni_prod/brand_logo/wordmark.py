"""The business name as outlines, set in a real Hebrew font of the typography library (owner 2026-11-30).

The image model never draws the name (guard.py). Here it is set from the library's display face
(omni_prod/typography.pairs) as SVG paths, so the logo needs no font file at view time and the letters are exactly
the font's. Only the families listed in fonts/fonts.json (static TTFs, SIL OFL, bundled unmodified) can set a logo;
any other raises FontFileUnavailable. Not done, said plainly: kerning (GPOS) and vowel marks are not applied.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata
from functools import lru_cache
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

from .. import typography

HERE = Path(__file__).resolve().parent / 'fonts'
MANIFEST = json.loads((HERE / 'fonts.json').read_text(encoding='utf-8'))['families']
DIRECTION_TONES = {'minimal': 'bold', 'illustrated': 'warm', 'classic': 'elegant'}


class FontFileUnavailable(LookupError):
    """The library family has no bundled font file, or the file is not the one the manifest pins."""


def pair_for_logo(*, category: str, direction: str, business: str) -> dict:
    """The library pair of this business for this direction: its tone, then the business name picks one of the pairs
    whose display face is bundled -- the same business, the same face, every time (like typography.pair_for)."""
    tone = DIRECTION_TONES[direction]
    eligible = sorted((p for p in typography.pairs('hebrew') if tone in p['tones'] and p['display']['family'] in MANIFEST),
                      key=lambda p: p['id'])
    if not eligible:
        raise FontFileUnavailable(f'no pair of tone {tone!r} has a bundled display face')
    key = ' '.join((business or '').split()).casefold()
    if not key or not (category or '').strip():
        raise ValueError('a logo pair needs the business name and its category')
    digest = hashlib.sha256('|'.join(('hebrew', category.strip(), direction, key)).encode('utf-8')).digest()
    return eligible[int.from_bytes(digest[:8], 'big') % len(eligible)]


@lru_cache(maxsize=16)
def _font(family: str) -> TTFont:
    entry = MANIFEST.get(family)
    if entry is None:
        raise FontFileUnavailable(f'{family!r} has no bundled font file (bundled: {sorted(MANIFEST)})')
    data = (HERE / entry['file']).read_bytes()
    if hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise FontFileUnavailable(f'{entry["file"]} does not match the sha256 in fonts.json')
    return TTFont(str(HERE / entry['file']))


def _visual_order(text: str) -> str:
    """Base direction RTL: Hebrew runs reversed, Latin/digit runs kept in reading order, runs placed right to left."""
    runs, cur, kind = [], '', None
    for ch in text:
        k = 'r' if unicodedata.bidirectional(ch) in ('R', 'AL') else ('n' if unicodedata.bidirectional(ch) in ('WS', 'ON', 'CS', 'B', 'S') else 'l')
        k = kind if k == 'n' and kind else ('r' if k == 'n' else k)
        if kind is not None and k != kind:
            runs.append((kind, cur))
            cur = ''
        kind, cur = k, cur + ch
    if cur:
        runs.append((kind, cur))
    return ''.join((run[::-1] if kind == 'r' else run) for kind, run in reversed(runs))


def outline(text: str, family: str, *, size: float = 100.0) -> dict:
    """{'d': path data in a box with y down, 'width', 'height', 'family', 'font_sha256'} for the text on one line."""
    text = ' '.join((text or '').split())
    if not text:
        raise ValueError('the business name is empty')
    font = _font(family)
    cmap, gs, hmtx, upm = font.getBestCmap(), font.getGlyphSet(), font['hmtx'], font['head'].unitsPerEm
    scale = size / upm
    x, pieces, ymin, ymax = 0.0, [], 0.0, 0.0
    for ch in _visual_order(text):
        name = cmap.get(ord(ch))
        if name is None:
            raise FontFileUnavailable(f'{family} has no glyph for U+{ord(ch):04X} ({ch!r})')
        pen = SVGPathPen(gs)
        gs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x, 0)))        # y flipped: SVG grows downwards
        if pen.getCommands():
            pieces.append(pen.getCommands())
            bp = BoundsPen(gs)
            gs[name].draw(bp)
            if bp.bounds:
                ymin, ymax = min(ymin, -bp.bounds[3] * scale), max(ymax, -bp.bounds[1] * scale)
        x += hmtx[name][0] * scale
    return {'d': ' '.join(pieces), 'width': x, 'ymin': ymin, 'ymax': ymax, 'height': ymax - ymin, 'family': family,
            'font_sha256': MANIFEST[family]['sha256'], 'licence': MANIFEST[family]['licence']}
