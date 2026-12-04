"""Symbol + business name, as SVG (owner 2026-11-30). The name is set from a real Hebrew font as outlines (wordmark.py);
the image model never drew it. `option_svg` is the chat's preview of one sketch (the raster sketch embedded, the name
beside it); `lockup_svg` is the final vector lockup (traced symbol + name), in one colour for the name."""
from __future__ import annotations

import base64
import html
import io
import re

from PIL import Image

from ..g_apple import contract as C
from . import svgpath, wordmark

LABELS_HE = {'minimal': 'מינימליסטי', 'illustrated': 'מאויר', 'classic': 'קלאסי'}
LOCKUP_H = 120.0
GAP = 28.0
PAD = 24.0


def _viewbox(svg: str) -> tuple[float, float, float, float]:
    m = re.search(r'viewBox="([^"]+)"', svg)
    if not m:
        raise ValueError('the symbol has no viewBox')
    x, y, w, h = (float(v) for v in m.group(1).split())
    return x, y, w, h


def _inner(svg: str) -> str:
    return re.sub(r'^<svg[^>]*>|</svg>\s*$', '', svg.strip())


def adapt_svg(svg: str, background: str, minimum: float = 3.0) -> str:
    """Every fill that does not reach `minimum`:1 against `background` is moved toward the readable end -- so the same
    symbol reads on a light page and on a dark one."""
    def fix(m):
        colour = m.group(1)
        return f'fill="{C._readable(colour.lower(), background, minimum)}"'
    return re.sub(r'fill="(#[0-9a-fA-F]{6})"', fix, svg)


def _text_group(name: str, family: str, ink: str, target_h: float):
    o = wordmark.outline(name, family, size=100.0)
    k = target_h / max(o['height'], 1.0)
    return o, k, ink


def lockup_svg(symbol_svg: str, *, name: str, family: str, ink: str, background: str | None = None) -> str:
    """The symbol on the right, the name on its left (a right-to-left lockup), one SVG, no font and no network."""
    vx, vy, vw, vh = _viewbox(symbol_svg)
    s = LOCKUP_H / vh
    sym_w = vw * s
    o = wordmark.outline(name, family, size=100.0)
    k = min(0.42 * LOCKUP_H / max(o['height'], 1.0), 1.6)
    text_w = o['width'] * k
    W = PAD + text_w + GAP + sym_w + PAD
    H = LOCKUP_H + 2 * PAD
    tx = PAD
    ty = PAD + LOCKUP_H / 2 - (o['ymin'] + o['height'] / 2) * k
    sx = PAD + text_w + GAP
    bg = f'<rect x="0" y="0" width="{W:.1f}" height="{H:.1f}" fill="{background}"/>' if background else ''
    label = html.escape(name, quote=True)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" role="img" aria-label="{label}">'
            f'<title>{label}</title>{bg}'
            f'<g transform="translate({sx:.2f},{PAD:.2f}) scale({s:.5f}) translate({-vx:.2f},{-vy:.2f})">{_inner(symbol_svg)}</g>'
            f'<path transform="translate({tx:.2f},{ty:.2f}) scale({k:.5f})" fill="{ink}" d="{o["d"]}"/></svg>')


def option_svg(sketch, *, name: str, family: str, ink: str = '#1f2933') -> str:
    """One option of the pick grid: the raster sketch (small) with the name beside it. For the chat only."""
    im = Image.open(io.BytesIO(sketch.png)).convert('RGB').resize((256, 256), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, 'PNG', optimize=True)
    uri = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
    o = wordmark.outline(name, family, size=100.0)
    k = min(0.42 * LOCKUP_H / max(o['height'], 1.0), 1.6)
    text_w = o['width'] * k
    W = PAD + text_w + GAP + LOCKUP_H + PAD
    H = LOCKUP_H + 2 * PAD
    ty = PAD + LOCKUP_H / 2 - (o['ymin'] + o['height'] / 2) * k
    label = html.escape(name, quote=True)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" role="img" aria-label="{label}">'
            f'<title>{label}</title><rect width="{W:.1f}" height="{H:.1f}" fill="#ffffff"/>'
            f'<image x="{PAD + text_w + GAP:.1f}" y="{PAD}" width="{LOCKUP_H}" height="{LOCKUP_H}" href="{uri}"/>'
            f'<path transform="translate({PAD},{ty:.2f}) scale({k:.5f})" fill="{ink}" d="{o["d"]}"/></svg>')


def pick_grid(session) -> dict:
    """What the chat shows after the first round: the options and the ways to answer. Pure data; the chat renders it."""
    brief = session.brief
    options = []
    for sk in session.sketches.values():
        if any(o2.revision_of == sk.id for o2 in session.sketches.values()):
            continue                                              # superseded by a later change of the same sketch
        fam = wordmark.pair_for_logo(category=brief.category, direction=sk.direction, business=brief.name)['display']['family']
        options.append({'id': sk.id, 'direction': sk.direction, 'label_he': LABELS_HE[sk.direction], 'font': fam,
                        'svg': option_svg(sk, name=brief.name, family=fam), 'sketch_sha256': sk.sha256,
                        'revision_of': sk.revision_of})
    return {'type': 'logo_pick_grid', 'options': options,
            'actions': [{'kind': 'pick', 'label_he': 'בחרתי'}, {'kind': 'change', 'label_he': 'שינוי (למשל: יותר עגול)'}],
            'remaining': {'revisions': session.cap.revisions - session.revision_calls},
            'note_he': 'כל שינוי עולה סקיצה זולה אחת; הלוגו הסופי נבנה רק לסקיצה שתבחרו.'}
