"""Vectorise the CHOSEN symbol locally, and measure the result (owner 2026-11-30).

Tracer: vtracer 1.0.0, MIT OR Apache-2.0 (prices.TRACER). potrace is GPL and was not used.

The tracing-quality criterion (CRITERION) is measured on the real output, never assumed:
  iou            foreground overlap between the sketch and the trace rendered back to pixels (256 px), >= 0.90
  mean_rgb_error mean absolute colour error over every pixel, on a 0-255 scale, <= 24
  paths          number of drawn shapes, <= 120   (a logo is a few shapes; a photograph traced is hundreds)
  bytes          size of the SVG, <= 60 000
  colours        distinct fills, <= 8
When ANY limit fails, `vectorise` does not hand back a bad vector: it returns passed=False with every reason, and
`vectorise_with_fallback` (the build's entry) pays for the vector model once, and records `FALLBACK_PAID_VECTOR` in
the evidence -- loudly, with the reasons that made it necessary.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np
from PIL import Image

from . import svgpath

CRITERION = {'iou_min': 0.90, 'mean_rgb_error_max': 24.0, 'paths_max': 120, 'bytes_max': 60_000, 'colours_max': 8}
WORK_PX = 512
MEASURE_PX = 256
FOREGROUND_DISTANCE = 48.0
BACKGROUND_DISTANCE = 40.0
PALETTE_COLOURS = 6
_KEEP = {'d', 'fill', 'transform', 'x', 'y', 'width', 'height', 'cx', 'cy', 'r', 'rx', 'ry', 'points'}


class TraceFailed(RuntimeError):
    """The local trace did not meet the criterion and no fallback was allowed or available."""


@dataclass
class TraceResult:
    svg: str
    metrics: dict
    passed: bool
    reasons: list = field(default_factory=list)
    method: str = 'vtracer'
    background: tuple = (255, 255, 255)
    evidence: dict = field(default_factory=dict)


def _dist(a, b) -> float:
    return math.sqrt(sum((int(x) - int(y)) ** 2 for x, y in zip(a, b)))


def background_of(img: Image.Image) -> tuple:
    a = np.asarray(img.convert('RGB'))
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    return tuple(int(v) for v in np.median(border, axis=0))


def prepare(png: bytes) -> tuple[Image.Image, Image.Image, tuple]:
    """(original at WORK_PX, flattened to few colours, background). The flat copy is what vtracer reads."""
    src = Image.open(io.BytesIO(png)).convert('RGB').resize((WORK_PX, WORK_PX), Image.LANCZOS)
    bg = background_of(src)
    flat = src.quantize(colors=PALETTE_COLOURS, method=Image.MEDIANCUT, dither=Image.NONE).convert('RGB')
    return src, flat, bg


def _normalise(svg_text: str, bg: tuple) -> tuple[str, int]:
    """The vector as a clean, tight SVG: only drawing attributes, background shapes removed, viewBox = content box."""
    w, h, root, shapes = svgpath.parse(svg_text)
    keep = []
    for sh in shapes:
        pts = [p for sp in sh.subs for p in sp]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        covers = (max(xs) - min(xs)) >= 0.9 * w and (max(ys) - min(ys)) >= 0.9 * h
        if covers and _dist(sh.rgb, bg) <= BACKGROUND_DISTANCE:
            continue                                  # the flat background the model drew; the logo has none
        if _dist(sh.rgb, bg) <= BACKGROUND_DISTANCE and sh.el.tag.endswith('path'):
            continue                                  # cut-out holes in 'cutout' mode are already holes; bg-coloured
        keep.append(sh)                               # islands are the background, not drawing
    if not keep:
        raise TraceFailed('the trace holds no foreground shape')
    allx = [p[0] for sh in keep for sp in sh.subs for p in sp]
    ally = [p[1] for sh in keep for sp in sh.subs for p in sp]
    x0, y0, x1, y1 = min(allx), min(ally), max(allx), max(ally)
    pad = 0.04 * max(x1 - x0, y1 - y0)
    vb = (x0 - pad, y0 - pad, (x1 - x0) + 2 * pad, (y1 - y0) + 2 * pad)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb[0]:.2f} {vb[1]:.2f} {vb[2]:.2f} {vb[3]:.2f}" '
           f'role="img">']
    for sh in keep:
        attrs = ''.join(f' {k}="{v}"' for k, v in sh.el.attrib.items() if k.split('}')[-1] in _KEEP)
        out.append(f'<{sh.el.tag.split("}")[-1]}{attrs}/>')
    out.append('</svg>')
    return ''.join(out), len(keep)


def measure(source: Image.Image, svg_text: str, bg: tuple) -> dict:
    """Render the vector over the background and compare with the sketch, at MEASURE_PX."""
    a = np.asarray(source.convert('RGB').resize((MEASURE_PX, MEASURE_PX), Image.LANCZOS)).astype(float)
    w, h, _r, shapes = svgpath.parse(svg_text)
    vb = re.search(r'viewBox="([^"]+)"', svg_text)
    # the vector keeps the sketch's own coordinates, only the viewBox is tight: render it into the sketch's frame
    frame = svg_text
    if vb:
        frame = re.sub(r'viewBox="[^"]+"', f'viewBox="0 0 {WORK_PX} {WORK_PX}"', svg_text, count=1)
    b = np.asarray(svgpath.render(frame, MEASURE_PX, background=bg).convert('RGB')).astype(float)
    fg_a = np.sqrt(((a - np.array(bg)) ** 2).sum(axis=2)) > FOREGROUND_DISTANCE
    fg_b = np.sqrt(((b - np.array(bg)) ** 2).sum(axis=2)) > FOREGROUND_DISTANCE
    union = int((fg_a | fg_b).sum())
    iou = 1.0 if union == 0 else float((fg_a & fg_b).sum()) / union
    fills = {svgpath.to_hex(sh.rgb) for sh in shapes}
    return {'iou': round(iou, 4), 'mean_rgb_error': round(float(np.abs(a - b).mean()), 2),
            'paths': len(shapes), 'bytes': len(svg_text.encode('utf-8')), 'colours': len(fills)}


def judge(metrics: dict) -> list[str]:
    c, m = CRITERION, metrics
    why = []
    if m['iou'] < c['iou_min']:
        why.append(f"iou {m['iou']} < {c['iou_min']}")
    if m['mean_rgb_error'] > c['mean_rgb_error_max']:
        why.append(f"mean_rgb_error {m['mean_rgb_error']} > {c['mean_rgb_error_max']}")
    if m['paths'] > c['paths_max']:
        why.append(f"paths {m['paths']} > {c['paths_max']}")
    if m['bytes'] > c['bytes_max']:
        why.append(f"bytes {m['bytes']} > {c['bytes_max']}")
    if m['colours'] > c['colours_max']:
        why.append(f"colours {m['colours']} > {c['colours_max']}")
    return why


def vectorise(png: bytes) -> TraceResult:
    """Trace one sketch locally and measure it. Never raises on a poor trace: it says passed=False and why."""
    import vtracer
    src, flat, bg = prepare(png)
    buf = io.BytesIO()
    flat.save(buf, 'PNG')
    cfg = vtracer.Config(mode='spline', hierarchical='cutout', filter_speckle=6, color_precision=5,
                         layer_difference=24, corner_threshold=60, length_threshold=4.0, path_precision=2)
    raw = cfg.convert_bytes(buf.getvalue())
    try:
        svg, _n = _normalise(raw, bg)
    except (TraceFailed, svgpath.UnsupportedSvg) as exc:
        return TraceResult('', {}, False, [f'unusable trace: {exc}'], background=bg)
    metrics = measure(src, svg, bg)
    reasons = judge(metrics)
    return TraceResult(svg, metrics, not reasons, reasons, 'vtracer', bg,
                       {'tracer': 'vtracer 1.0.0', 'criterion': dict(CRITERION),
                        'sketch_sha256': hashlib.sha256(png).hexdigest()})


def vectorise_with_fallback(png: bytes, *, vector_fallback=None) -> TraceResult:
    """The build's entry. `vector_fallback(png) -> (svg_text, evidence)` is the paid vector model (kit.py wires it,
    once per build, through the cap and the ledger). Used ONLY when the local trace misses the criterion."""
    local = vectorise(png)
    if local.passed:
        return local
    if vector_fallback is None:
        raise TraceFailed('the local trace missed the criterion (' + '; '.join(local.reasons) +
                          ') and no paid vector fallback is wired')
    src, _flat, bg = prepare(png)
    raw, paid = vector_fallback(png)
    svg, _n = _normalise(raw, background_of(src))
    metrics = measure(src, svg, bg)
    return TraceResult(svg, metrics, True, [], 'FALLBACK_PAID_VECTOR', bg,
                       {'FALLBACK_PAID_VECTOR': True,
                        'LOUD': 'the local vtracer trace missed the quality criterion; a paid vector model was used',
                        'local_reasons': local.reasons, 'local_metrics': local.metrics, 'paid': paid,
                        'fallback_metrics': metrics, 'criterion': dict(CRITERION)})
