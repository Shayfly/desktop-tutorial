"""What a repair of a free design page may not silently lose (the owner, 2027-01-01). Deterministic, no model, no browser:
the sections, the pictures, the animations and transitions and the type scale of the first version the page's gate saw,
against the version that would ship. It never decides a gate and never loosens one: a loss nothing asked for is recorded,
and with OMNI_SITE_DESIGN_SAFE_REPAIR=owner sent back to the developer once (crew_review.ReviewStage.restore_design).

A loss is EXPLAINED when a finding the developer was sent names the thing (the section's id, the picture's file, the
animation's name, the rule's selector). That is a name match, not a judgement of what the finding asked for."""
from __future__ import annotations

import re

from . import legal as LEGAL

_BRACE = re.compile(r'[{}]')
_STYLE = re.compile(r'<style\b[^>]*>(.*?)</style\s*>', re.I | re.S)
_COMMENT = re.compile(r'/\*.*?\*/|<!--.*?-->', re.S)
_SECTION = re.compile(r'<section\b([^>]*)>', re.I)
_ID = re.compile(r'\bid\s*=\s*["\']([^"\']+)')
_IMG = re.compile(r'<(?:img|source|video)\b[^>]*?\b(?:src|srcset|poster)\s*=\s*["\']([^"\'\s,]+)', re.I)
_CSS_PICTURE = re.compile(r'url\(\s*["\']?([^"\')\s]+\.(?:png|jpe?g|webp|gif|svg|avif))', re.I)
_SVG = re.compile(r'<svg\b', re.I)
_KEYFRAMES = re.compile(r'@(?:-webkit-)?keyframes\s+([\w-]+)', re.I)
_MOVES = re.compile(r'(?:^|;)\s*(animation|transition)(?:-name)?\s*:(?!\s*(?:none\b|0s\b))', re.I)
_SIZE = re.compile(r'(?:^|;)\s*font(?:-size)?\s*:([^;]*)', re.I)
_LENGTH = re.compile(r'(\d+(?:\.\d+)?)(px|rem|em)\b')
SHRINK = 0.85            # the largest type may shrink by up to 15% before it is a loss
MAX_LOSSES = 8


def _rules(text: str):
    """(start, selector, body) of every innermost {...}, in one pass (a pattern for the selector is quadratic on a long
    text without braces)."""
    last, opened = 0, None
    for brace in _BRACE.finditer(text):
        at = brace.start()
        if brace.group() == '{':
            opened = (last, at)
        elif opened is not None:
            start, brace_at = opened
            yield start, text[start:brace_at], text[brace_at + 1:at]
            opened = None
        last = at + 1


def measure(repository: dict) -> dict:
    """JSON-safe: it is kept in the build's record."""
    html = css = ''
    for path in sorted(repository or {}):
        text = repository[path]
        if not isinstance(text, str) or not path.startswith('public/') or path == LEGAL.LEGAL_PAGE:
            continue
        if path.endswith('.html'):
            text = _COMMENT.sub(' ', text)
            html += text + '\n'
            css += '\n'.join(_STYLE.findall(text)) + '\n'
        elif path.endswith('.css'):
            css += _COMMENT.sub(' ', text) + '\n'
    sections = _SECTION.findall(html)
    moving, largest = set(), 0.0
    for _, selector, body in _rules(css):
        selector = ' '.join(selector.split()).rsplit(';', 1)[-1].strip()
        moving.update(f'{kind.lower()} on {selector}' for kind in _MOVES.findall(body))
        for value in _SIZE.findall(body):
            for number, unit in _LENGTH.findall(value):
                largest = max(largest, float(number) * (1 if unit == 'px' else 16))
    return {'section_count': len(sections),
            'sections': sorted({m.group(1) for m in map(_ID.search, sections) if m}),
            'pictures': sorted({src.rsplit('/', 1)[-1] for src in _IMG.findall(html) + _CSS_PICTURE.findall(css + html)}),
            'drawings': len(_SVG.findall(html)),
            'keyframes': sorted(set(_KEYFRAMES.findall(css))),
            'moving': sorted(moving),
            'largest_type_px': largest}


def losses(before: dict, after: dict, asked: str) -> list[str]:
    """What `after` no longer has of `before` and no finding in `asked` names; [] = nothing unexplained."""
    def named(*words) -> bool:
        return any(w and re.search(rf'(?<![\w-]){re.escape(w)}(?![\w-])', asked) for w in words)
    out, gone = [], [s for s in before['sections'] if s not in after['sections']]
    out += [f'the section "{s}" was removed' for s in gone if not named(s)]
    unnamed = before['section_count'] - after['section_count'] - len(gone)
    if unnamed > 0:
        out.append(f'{unnamed} section(s) were removed')
    out += [f'the picture {p} was removed' for p in before['pictures'] if p not in after['pictures'] and not named(p)]
    if after['drawings'] < before['drawings']:
        out.append(f"{before['drawings'] - after['drawings']} inline drawing(s) (svg) were removed")
    out += [f'the animation @keyframes {k} was removed' for k in before['keyframes']
            if k not in after['keyframes'] and not named(k)]
    for entry in before['moving']:
        selector = entry.split(' on ', 1)[1]
        if entry not in after['moving'] and not named(selector, *re.findall(r'[.#]([\w-]+)', selector)):
            out.append(f'the {entry} was removed')
    if after['largest_type_px'] < before['largest_type_px'] * SHRINK:
        out.append(f"the type scale was flattened: the largest type was {before['largest_type_px']:g}px and is now "
                   f"{after['largest_type_px']:g}px")
    return out[:MAX_LOSSES]


def rules_for(repository: dict, message: str) -> list[dict]:
    """The page's own CSS rules for the classes and ids a finding names, with the offset each starts at (a file longer
    than one read is read from there)."""
    wanted = set(re.findall(r'(?<![\w/])(?:[a-z][a-z0-9]*)?([.#][A-Za-z_][\w-]*)', str(message)))
    out = []
    for path in sorted(repository or {}):
        text = repository[path]
        if not wanted or not isinstance(text, str) or not path.startswith('public/') or not path.endswith(('.html', '.css')):
            continue
        for start, before, body in _rules(text):
            selector = re.split(r'<style[^>]*>', before)[-1]
            if any(re.search(re.escape(w) + r'(?![\w-])', selector) for w in wanted):
                out.append({'path': path, 'offset': start + len(before) - len(selector),
                            'rule': ' '.join(f'{selector}{{{body}}}'.split())[:300]})
                if len(out) >= 4:
                    return out
    return out
