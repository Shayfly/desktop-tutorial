"""A small, strict SVG reader and rasteriser for the logo flow.

It exists because the trace quality must be MEASURED (trace.py) and the kit's PNGs (favicons, app icons, the share
image) must be drawn from the same SVG paths the customer gets, with no browser and no system library. It reads only
what vtracer, our own composer and fontTools write -- <svg>, <g>, <path>, <rect>, <circle>, <ellipse>, <polygon> with a
plain fill -- and RAISES on anything else (script, image, use, style, filter, text): a vector that comes back from a
model is data, never markup we run, and an element we cannot draw is an element we cannot judge.
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from collections import namedtuple

import numpy as np
from PIL import Image, ImageDraw

ALLOWED = {'svg', 'g', 'path', 'rect', 'circle', 'ellipse', 'polygon', 'title', 'desc'}
_NS = '{http://www.w3.org/2000/svg}'
MAX_BYTES = 400_000
MAX_NODES = 5000
CURVE_STEPS = 14
_NUM = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')
_CMD = re.compile(r'([MmLlHhVvCcQqZz])')
_NAMED = {'white': (255, 255, 255), 'black': (0, 0, 0)}


Shape = namedtuple('Shape', 'subs rgb el mat')


class UnsupportedSvg(ValueError):
    """The SVG has something this reader will not draw or run."""


def parse_colour(value: str):
    v = (value or '').strip().lower()
    if v in ('none', 'transparent'):
        return None
    if v in _NAMED:
        return _NAMED[v]
    m = re.fullmatch(r'#([0-9a-f]{6})', v)
    if m:
        return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4))
    m = re.fullmatch(r'#([0-9a-f]{3})', v)
    if m:
        return tuple(int(c * 2, 16) for c in m.group(1))
    m = re.fullmatch(r'rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)', v)
    if m and all(int(g) <= 255 for g in m.groups()):
        return tuple(int(g) for g in m.groups())
    raise UnsupportedSvg(f'fill {value!r} is not a plain colour')


def to_hex(rgb) -> str:
    return '#%02x%02x%02x' % tuple(int(c) for c in rgb)


def path_subpaths(d: str) -> list[list[tuple[float, float]]]:
    """Flatten a path's d into polylines. M m L l H h V v C c Q q Z z only; anything else raises."""
    parts = _CMD.split(d or '')
    subs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    x = y = sx = sy = 0.0
    i = 1
    if (parts[0] or '').strip():
        raise UnsupportedSvg('path data does not start with a command')
    while i < len(parts):
        cmd, args = parts[i], [float(n) for n in _NUM.findall(parts[i + 1])]
        i += 2
        rel = cmd.islower()
        c = cmd.upper()
        if c == 'Z':
            if cur:
                subs.append(cur)
            cur, x, y = [], sx, sy
            continue
        step = {'M': 2, 'L': 2, 'H': 1, 'V': 1, 'C': 6, 'Q': 4}[c]
        if not args or len(args) % step:
            raise UnsupportedSvg(f'path command {cmd} has {len(args)} numbers')
        for k in range(0, len(args), step):
            a = args[k:k + step]
            if c == 'M':
                nx, ny = (x + a[0], y + a[1]) if rel else (a[0], a[1])
                if cur:
                    subs.append(cur)
                cur, x, y, sx, sy = [(nx, ny)], nx, ny, nx, ny
                c = 'L'
            elif c == 'L':
                x, y = (x + a[0], y + a[1]) if rel else (a[0], a[1])
                cur.append((x, y))
            elif c == 'H':
                x = x + a[0] if rel else a[0]
                cur.append((x, y))
            elif c == 'V':
                y = y + a[0] if rel else a[0]
                cur.append((x, y))
            elif c == 'C':
                p = [(x, y)] + [((x + a[j], y + a[j + 1]) if rel else (a[j], a[j + 1])) for j in (0, 2, 4)]
                for s in range(1, CURVE_STEPS + 1):
                    t = s / CURVE_STEPS
                    u = 1 - t
                    cur.append((u**3 * p[0][0] + 3 * u * u * t * p[1][0] + 3 * u * t * t * p[2][0] + t**3 * p[3][0],
                                u**3 * p[0][1] + 3 * u * u * t * p[1][1] + 3 * u * t * t * p[2][1] + t**3 * p[3][1]))
                x, y = p[3]
            elif c == 'Q':
                p = [(x, y)] + [((x + a[j], y + a[j + 1]) if rel else (a[j], a[j + 1])) for j in (0, 2)]
                for s in range(1, CURVE_STEPS + 1):
                    t = s / CURVE_STEPS
                    u = 1 - t
                    cur.append((u * u * p[0][0] + 2 * u * t * p[1][0] + t * t * p[2][0],
                                u * u * p[0][1] + 2 * u * t * p[1][1] + t * t * p[2][1]))
                x, y = p[2]
    if cur:
        subs.append(cur)
    return subs


def _matrix(text: str | None):
    m = np.eye(3)
    for name, args in re.findall(r'(\w+)\s*\(([^)]*)\)', text or ''):
        a = [float(n) for n in _NUM.findall(args)]
        t = np.eye(3)
        if name == 'translate' and len(a) in (1, 2):
            t[0, 2], t[1, 2] = a[0], (a[1] if len(a) == 2 else 0.0)
        elif name == 'scale' and len(a) in (1, 2):
            t[0, 0], t[1, 1] = a[0], (a[1] if len(a) == 2 else a[0])
        elif name == 'matrix' and len(a) == 6:
            t = np.array([[a[0], a[2], a[4]], [a[1], a[3], a[5]], [0, 0, 1]])
        else:
            raise UnsupportedSvg(f'transform {name} is not supported')
        m = m @ t
    return m


def parse(svg_text: str):
    """(width, height, root, shapes) with shapes = [Shape(subs in canvas space, rgb, element, matrix)] in paint order.
    Raises UnsupportedSvg."""
    if len(svg_text.encode('utf-8')) > MAX_BYTES:
        raise UnsupportedSvg(f'svg is over {MAX_BYTES} bytes')
    if re.search(r'<!DOCTYPE|<!ENTITY', svg_text, re.I):
        raise UnsupportedSvg('svg declares a DOCTYPE or an entity')
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise UnsupportedSvg(f'svg does not parse: {exc}') from None
    if root.tag not in (_NS + 'svg', 'svg'):
        raise UnsupportedSvg('root element is not <svg>')
    vb = root.get('viewBox')
    if vb:
        _, _, w, h = [float(n) for n in _NUM.findall(vb)]
    else:
        w, h = (float(_NUM.findall(root.get(k, ''))[0]) for k in ('width', 'height'))
    shapes, count = [], [0]

    def walk(el, mat):
        count[0] += 1
        if count[0] > MAX_NODES:
            raise UnsupportedSvg('svg has too many elements')
        tag = el.tag.replace(_NS, '')
        if tag not in ALLOWED:
            raise UnsupportedSvg(f'element <{tag}> is not allowed')
        for attr in el.attrib:
            name = attr.split('}')[-1]
            if name.startswith('on') or name in ('style', 'href', 'filter', 'mask', 'clip-path'):
                raise UnsupportedSvg(f'attribute {name} is not allowed')
        mat = mat @ _matrix(el.get('transform'))
        if tag in ('path', 'rect', 'circle', 'ellipse', 'polygon'):
            fill = parse_colour(el.get('fill', '#000000'))
            if tag == 'path':
                subs = path_subpaths(el.get('d', ''))
            elif tag == 'rect':
                rx, ry, rw, rh = (float(el.get(k, 0)) for k in ('x', 'y', 'width', 'height'))
                subs = [[(rx, ry), (rx + rw, ry), (rx + rw, ry + rh), (rx, ry + rh)]]
            elif tag == 'polygon':
                n = [float(v) for v in _NUM.findall(el.get('points', ''))]
                subs = [list(zip(n[0::2], n[1::2]))]
            else:
                cx, cy = float(el.get('cx', 0)), float(el.get('cy', 0))
                rx = float(el.get('rx', el.get('r', 0)))
                ry = float(el.get('ry', el.get('r', 0)))
                subs = [[(cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 73)]]
            if fill is not None:
                moved = [[(mat[0, 0] * px + mat[0, 1] * py + mat[0, 2], mat[1, 0] * px + mat[1, 1] * py + mat[1, 2])
                          for px, py in sp] for sp in subs]
                shapes.append(Shape(moved, fill, el, mat))
        for child in el:
            walk(child, mat)

    walk(root, np.eye(3))
    return w, h, root, shapes


def render(svg_text: str, size: int, *, background=None, supersample: int = 3) -> Image.Image:
    """The SVG as an RGBA image `size` px wide (height by its aspect), even-odd fills, painter's order."""
    w, h, _root, shapes = parse(svg_text)
    out_w, out_h = size, max(1, round(size * h / w))
    ss = supersample
    k = out_w * ss / w
    canvas = Image.new('RGBA', (out_w * ss, out_h * ss), (0, 0, 0, 0) if background is None else tuple(background) + (255,))
    for shape in shapes:
        subs, rgb = shape.subs, shape.rgb
        mask = np.zeros((out_h * ss, out_w * ss), dtype=bool)
        for sp in subs:
            if len(sp) < 3:
                continue
            layer = Image.new('1', canvas.size, 0)
            ImageDraw.Draw(layer).polygon([(px * k, py * k) for px, py in sp], fill=1)
            mask ^= np.asarray(layer, dtype=bool)
        if mask.any():
            fill = Image.new('RGBA', canvas.size, tuple(rgb) + (255,))
            canvas.paste(fill, (0, 0), Image.fromarray((mask * 255).astype('uint8'), 'L'))
    return canvas.resize((out_w, out_h), Image.LANCZOS)
