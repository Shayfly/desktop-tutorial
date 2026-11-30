"""Finalise ONLY the chosen logo, and build the brand kit (owner 2026-11-30).

  sketch chosen  -> trace locally (trace.py, vtracer) -> palette from the symbol -> kit
  logo uploaded  -> the upload as it is (the existing LogoExecutor keeps it in the page) -> palette from its pixels -> kit
Nothing here asks the image model for anything except the one paid vector fallback of a failed trace, and that is
capped (SketchCap.vector_fallbacks), ledgered and written to the evidence as FALLBACK_PAID_VECTOR.

The kit's files (paths relative to the site, bytes):
  brand/logo-light.svg  brand/logo-dark.svg  brand/symbol.svg   (sketch route; the upload route keeps brand/logo-original.*)
  brand/icon-512.png  brand/icon-192.png  brand/icon-180.png    the app icon (the "icon" deliverable), apple-touch = 180
  brand/favicon.svg  favicon-16.png  favicon-32.png  favicon-48.png  favicon.ico
  brand/og-image.png (1200x630)  brand/palette.json  brand/manifest.json (evidence)
"""
from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass, field

from PIL import Image

from ..g_apple import contract as C
from . import compose, palette as palette_mod, prices, svgpath, trace, wordmark
from .sketcher import LogoBrief, SketchCap, Sketch

ICON_SIZES = (512, 192, 180)
FAVICON_SIZES = (16, 32, 48)
OG_SIZE = (1200, 630)
SAFE_ZONE = 0.62                       # the symbol fills this share of an icon: a maskable icon keeps its mark inside it
LOGO_MARKER = '148ai-asset://logo'


class VectorFallbackRefused(RuntimeError):
    """The local trace failed and the build's paid-vector cap is used up (or none is wired): loud, not silent."""


@dataclass
class Kit:
    route: str                                   # 'sketch' | 'upload'
    files: dict
    palette: dict
    evidence: dict
    deliverables: dict = field(default_factory=dict)

    def contract(self, fonts: dict | None = None) -> dict:
        """The site's design contract with the logo's colours: the --color-* tokens the page is built from."""
        return palette_mod.contract(self.palette, fonts)

    def design_line(self) -> str:
        return palette_mod.design_line(self.palette)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return buf.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pick_tile(fills: list[str], palette: dict) -> str:
    """The icon's tile: the candidate colour the symbol reads on best (the worst of its fills decides)."""
    cands = [palette['light']['background'], palette['dark']['background'], '#ffffff', '#111111']
    def worst(tile):
        return min((C.contrast(f, tile) for f in fills), default=21.0)
    return max(cands, key=worst)


def _fills(svg: str) -> list[str]:
    import re
    return sorted(set(m.lower() for m in re.findall(r'fill="(#[0-9a-fA-F]{6})"', svg)))


def _icon_svg_symbol(symbol_svg: str, tile: str) -> str:
    vx, vy, vw, vh = compose._viewbox(symbol_svg)
    s = 512 * SAFE_ZONE / max(vw, vh)
    ox, oy = (512 - vw * s) / 2, (512 - vh * s) / 2
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" fill="{tile}"/>'
            f'<g transform="translate({ox:.2f},{oy:.2f}) scale({s:.5f}) translate({-vx:.2f},{-vy:.2f})">'
            f'{compose._inner(compose.adapt_svg(symbol_svg, tile))}</g></svg>')


def _icons_from_svg(symbol_svg: str, palette: dict) -> tuple[dict, str]:
    tile = _pick_tile(_fills(symbol_svg), palette)
    icon = _icon_svg_symbol(symbol_svg, tile)
    files = {f'brand/icon-{n}.png': _png(svgpath.render(icon, n, background=None).convert('RGB')) for n in ICON_SIZES}
    return files, tile


def _favicons_from_svg(symbol_svg: str, palette: dict) -> dict:
    light = palette['light']['background']
    fav_svg = compose.adapt_svg(symbol_svg, light)
    files = {'brand/favicon.svg': fav_svg.encode()}
    ims = {}
    for n in FAVICON_SIZES:
        im = svgpath.render(fav_svg, n * 4)
        canvas = Image.new('RGBA', (n * 4, n * 4), (0, 0, 0, 0))
        canvas.paste(im, ((n * 4 - im.width) // 2, (n * 4 - im.height) // 2), im)
        ims[n] = canvas.resize((n, n), Image.LANCZOS)
        files[f'brand/favicon-{n}.png'] = _png(ims[n])
    ico = io.BytesIO()
    ims[48].save(ico, 'ICO', sizes=[(n, n) for n in FAVICON_SIZES])
    files['brand/favicon.ico'] = ico.getvalue()
    return files


def _og(lockup_light: Image.Image | None, raster: Image.Image | None, palette: dict) -> bytes:
    bg = palette['light']['background']
    canvas = Image.new('RGB', OG_SIZE, tuple(int(bg[i:i + 2], 16) for i in (1, 3, 5)))
    art = lockup_light if lockup_light is not None else raster
    box_w, box_h = int(OG_SIZE[0] * 0.7), int(OG_SIZE[1] * 0.55)
    k = min(box_w / art.width, box_h / art.height)
    art = art.resize((max(1, int(art.width * k)), max(1, int(art.height * k))), Image.LANCZOS)
    canvas.paste(art, ((OG_SIZE[0] - art.width) // 2, (OG_SIZE[1] - art.height) // 2), art if art.mode == 'RGBA' else None)
    return _png(canvas)


def _finish(route: str, files: dict, palette: dict, evidence: dict) -> Kit:
    files['brand/palette.json'] = json.dumps(palette, indent=1, ensure_ascii=False, sort_keys=True).encode()
    contract = palette_mod.contract(palette)
    evidence = dict(evidence, route=route, design_contract_fingerprint=contract['fingerprint'],
                    tokens={k: contract['tokens'][k] for k in ('--color-primary', '--color-bg', '--color-text')},
                    licences={'tracer': prices.TRACER, 'models': {m: {k: prices.ROWS[m][k] for k in ('licence', 'licence_source', 'source')}
                                                                   for m in prices.ROWS},
                              'fonts': 'SIL OFL 1.1, bundled unmodified, set as outlines (fonts/fonts.json)'},
                    files={p: {'sha256': _sha(b), 'bytes': len(b)} for p, b in sorted(files.items())})
    files['brand/manifest.json'] = json.dumps(evidence, indent=1, ensure_ascii=False, sort_keys=True, default=str).encode()
    deliverables = {'icon': {'app_icon': {n: f'brand/icon-{n}.png' for n in ICON_SIZES},
                             'apple_touch': 'brand/icon-180.png',
                             'favicons': sorted(p for p in files if p.startswith('brand/favicon'))},
                    'logo': sorted(p for p in files if p.startswith('brand/logo') or p == 'brand/symbol.svg'),
                    'og_image': 'brand/og-image.png', 'palette': 'brand/palette.json'}
    return Kit(route, files, palette, evidence, deliverables)


# ---- the chosen sketch ------------------------------------------------------------------------------------------------
def finalize(*, sketch: Sketch, brief: LogoBrief, spend: dict | None = None, vector_fallback=None,
             cap: SketchCap | None = None) -> Kit:
    """Vectorise THIS sketch (and only this one) and build the kit. `vector_fallback(sketch) -> (svg, evidence)` is the
    paid vector model, tried at most `cap.vector_fallbacks` times, only when the trace misses trace.CRITERION."""
    cap = cap or SketchCap()
    used = {'n': 0}

    def paid(_png_bytes):
        if vector_fallback is None or used['n'] >= cap.vector_fallbacks:
            raise VectorFallbackRefused('the trace missed the criterion and no paid vector fallback is allowed '
                                        f'(cap {cap.vector_fallbacks}, wired: {vector_fallback is not None})')
        used['n'] += 1
        return vector_fallback(sketch)

    traced = trace.vectorise_with_fallback(sketch.png, vector_fallback=paid)
    symbol = traced.svg
    rgba = svgpath.render(symbol, 384)
    pal = palette_mod.from_image(rgba)
    fam = wordmark.pair_for_logo(category=brief.category, direction=sketch.direction, business=brief.name)['display']['family']
    light_bg, dark_bg = pal['light']['background'], pal['dark']['background']
    light = compose.lockup_svg(compose.adapt_svg(symbol, light_bg), name=brief.name, family=fam, ink=pal['light']['ink'])
    dark = compose.lockup_svg(compose.adapt_svg(symbol, dark_bg), name=brief.name, family=fam, ink=pal['dark']['ink'])
    files = {'brand/logo-light.svg': light.encode(), 'brand/logo-dark.svg': dark.encode(),
             'brand/symbol.svg': symbol.encode()}
    icons, tile = _icons_from_svg(symbol, pal)
    files.update(icons)
    files.update(_favicons_from_svg(symbol, pal))
    files['brand/og-image.png'] = _og(svgpath.render(light, 1400), None, pal)
    evidence = {'chosen_sketch': {'id': sketch.id, 'sha256': sketch.sha256, 'direction': sketch.direction,
                                  'model': sketch.model, 'revision_of': sketch.revision_of},
                'vectorised_sketches': 1, 'trace': {'method': traced.method, 'metrics': traced.metrics,
                                                    'passed': traced.passed, 'criterion': trace.CRITERION, **traced.evidence},
                'wordmark': {'family': fam, 'by': 'outlines from the bundled library font'},
                'icon_tile': tile, 'spend': spend or {}, 'vector_fallback_calls': used['n']}
    if traced.method != 'vtracer':
        evidence['FALLBACK_PAID_VECTOR'] = True
        evidence['needs_customer_reconfirm'] = ('the paid vector model drew the symbol again from the same brief: it can '
                                                'differ from the sketch the customer chose, so the customer is shown it')
    return _finish('sketch', files, pal, evidence)


def finalize_from_session(session, sketch_id: str, *, brief: LogoBrief, vector_fallback=None) -> Kit:
    """The customer picked `sketch_id`: finalise that one. Every other sketch stays a sketch, untouched."""
    sketch = session.sketches[sketch_id]
    return finalize(sketch=sketch, brief=brief, spend=session.evidence(), vector_fallback=vector_fallback, cap=session.cap)


# ---- an uploaded logo ---------------------------------------------------------------------------------------------------
def from_upload(*, data: bytes, mime: str, sha256: str, brief_name: str = '') -> Kit:
    """The customer's own logo, as it is. The page keeps showing the original (uploaded_assets.LogoExecutor requires an
    <img src="148ai-asset://logo">); the palette comes from its pixels, and the icons, favicons and share image are
    made from it. No image model is asked, no sketch is made, nothing is redrawn."""
    if _sha(data) != sha256:
        raise ValueError('approved logo integrity mismatch')
    ext = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}.get(mime)
    if ext is None:
        raise ValueError(f'an uploaded logo of type {mime!r} is not supported')
    img = Image.open(io.BytesIO(data))
    img.load()
    rgba = img.convert('RGBA')
    pal = palette_mod.from_image(rgba)
    has_alpha = (Image.Image.getchannel(rgba, 'A').getextrema()[0] < 250)
    if has_alpha:
        tile = _pick_tile([x['hex'] for x in pal['logo_colours']], pal)
        mark = rgba
    else:                                   # a flat picture: its own background is the tile, so the box disappears
        from .trace import background_of
        bgc = background_of(rgba)
        tile = '#%02x%02x%02x' % bgc
        mark = rgba
    files = {f'brand/logo-original.{ext}': data}
    tile_rgb = tuple(int(tile[i:i + 2], 16) for i in (1, 3, 5))

    def on_tile(w, h, share):
        canvas = Image.new('RGB', (w, h), tile_rgb)
        k = min(w * share / mark.width, h * share / mark.height)
        m = mark.resize((max(1, int(mark.width * k)), max(1, int(mark.height * k))), Image.LANCZOS)
        canvas.paste(m, ((w - m.width) // 2, (h - m.height) // 2), m)
        return canvas
    for n in ICON_SIZES:
        files[f'brand/icon-{n}.png'] = _png(on_tile(n, n, SAFE_ZONE))
    ims = {}
    for n in FAVICON_SIZES:
        canvas = Image.new('RGBA', (n, n), (0, 0, 0, 0))
        k = min(n / mark.width, n / mark.height)
        m = mark.resize((max(1, int(mark.width * k)), max(1, int(mark.height * k))), Image.LANCZOS)
        canvas.paste(m, ((n - m.width) // 2, (n - m.height) // 2), m)
        ims[n] = canvas
        files[f'brand/favicon-{n}.png'] = _png(canvas)
    ico = io.BytesIO()
    ims[48].save(ico, 'ICO', sizes=[(n, n) for n in FAVICON_SIZES])
    files['brand/favicon.ico'] = ico.getvalue()
    og_bg = pal['light']['background']
    og = Image.new('RGB', OG_SIZE, tuple(int(og_bg[i:i + 2], 16) for i in (1, 3, 5)))
    k = min(OG_SIZE[0] * 0.6 / mark.width, OG_SIZE[1] * 0.6 / mark.height)
    m = mark.resize((max(1, int(mark.width * k)), max(1, int(mark.height * k))), Image.LANCZOS)
    og.paste(m, ((OG_SIZE[0] - m.width) // 2, (OG_SIZE[1] - m.height) // 2), m)
    files['brand/og-image.png'] = _png(og)
    evidence = {'uploaded_logo': {'sha256': sha256, 'mime': mime, 'marker': LOGO_MARKER},
                'vectorised_sketches': 0, 'sketch_calls': 0, 'spend': {'calls': 0, 'spent_usd': '0'},
                'icon_tile': tile, 'note': 'the uploaded logo wins: no model was asked and nothing was redrawn',
                'light_dark': 'the original is used on both; a raster cannot be recoloured without changing the customer\'s logo'}
    return _finish('upload', files, pal, evidence)
