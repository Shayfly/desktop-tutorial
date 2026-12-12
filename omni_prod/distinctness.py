"""How alike are two finished pages? A measurement, with no model and no network (plan "natural agents", section 5, PR 1).

The question the owner asks of a built site is "could this page belong to any other business?". The section library
composes every page from the same fixed parts, so two different businesses can come out with the same skeleton and
almost the same stylesheet. This module measures that, so a later change (the art director, the crew) is judged by a
number and not by a feeling.

    signature(html) -> dict        skeleton, classes, css_rules, colours, fonts, words      (one page)
    compare(a, b)   -> dict        skeleton, css, palette_delta_e, copy, fonts              (two signatures)
    score(pages)    -> dict        passed, pairs, failed, unparseable, reasons              (a set of pages)

Fail closed (CLAUDE.md section 3): a page that cannot be measured -- not a string, empty, no <body>, no element, no
visible word -- raises DistinctnessError from signature() and is listed under `unparseable` by score(), which then
does not pass. A set with fewer than two pages has no pair to compare and does not pass either. A threshold that is
unknown, missing or not a number raises; nothing is defaulted silently.

What it does not see: an external stylesheet or image (only the page's own <style> blocks and text are read; a page
with no rule of its own is refused, not scored as different), the rendered layout (that needs a browser; the plan
measures it in a later PR), and facts versus platform sentences. The dominant colours are counted by how often the
stylesheet uses them, not by the area they cover in a screenshot (plan 5.2 measures area, a later PR). Copy and fonts are
REPORTED but not part of the verdict: copy because a shared platform sentence (a footer, a label) cannot be told from a
shared template until facts and platform sentences are stripped (plan 5.2); fonts because PR 1 has no font row.
"""
from __future__ import annotations

import colorsys
import difflib
import math
import re
from collections import Counter
from html.parser import HTMLParser

__all__ = ['DistinctnessError', 'THRESHOLDS', 'signature', 'compare', 'score', 'library_pages']


class DistinctnessError(ValueError):
    """A page, or a threshold, that cannot be measured."""


# The thresholds are CALIBRATED, not guessed (plan section 5.2 calls the plan's numbers opening hypotheses, to be fixed in
# PR 1 against two anchors). Anchor 1 (must fail): the section library's own pages for the ten fixed briefs
# (tests/fixtures/distinctness/briefs_he.json, 45 pairs). Anchor 2 (must pass): three pages written by hand, each from
# scratch for a different business (tests/fixtures/distinctness/good/, 3 pairs). Measured on main c188539b:
#
#   dimension          hand-written (3 pairs)   section library (45 pairs)        threshold
#   skeleton ratio     0.045 .. 0.063           0.798 .. 0.977 (median 0.900)     <= 0.55
#   css rule jaccard   0.000 .. 0.000           0.518 .. 0.847 (median 0.700)     <= 0.35
#   palette delta E    24.4 .. 42.2             0.0 .. 30.3 (median 16.9)         close below 20
#   copy trigram jac.  0.000 .. 0.000           0.013 .. 0.043 (median 0.025)     reported, no threshold
#
# Skeleton and css carry the verdict: each threshold sits between the worst hand-written pair and the best library pair
# (the plan's opening numbers, inside a wide gap), and tests/test_distinctness.py re-derives that on every run; an anchor
# that moves (the library changes, a hand-written page is edited) fails there and the calibration is redone on purpose.
# Copy is NOT in the verdict: the separation above comes from how the pass anchor was built (pages sharing no sentence),
# and one shared 8-word platform footer puts honest pages at 0.029-0.038, inside the library's own range; it is judged
# when facts and platform sentences are stripped first (plan 5.2). `python scripts/distinctness_report.py --library`
# prints these numbers again. The palette is judged on the set: at most 2 of 45 pairs (the plan's share) may have
# dominant colours closer than the palette threshold.
# OPEN (CLAUDE.md section 4, plan 5.4): these constants are read from the branch under test. Nothing in the product
# imports this module in PR 1, so that is acceptable here; the PR that first applies the verdict to crew output moves the
# thresholds to main (a file on main, read by the test) and names itself in its description.
THRESHOLDS = {
    'skeleton_max': 0.55,            # tag.class sequence ratio (difflib); a pair above this has one skeleton
    'css_max': 0.35,                 # Jaccard of the normalised CSS rules; a pair above this has one design code
    'palette_close_delta_e': 20.0,   # CIE76 distance between the dominant colours of two pages; below it the palettes are one
    'palette_close_share': 2 / 45,   # share of the pairs that may have close palettes (the plan: at most 2 of 45)
}
_UNIT = frozenset({'skeleton_max', 'css_max', 'palette_close_share'})      # similarities and shares: 0..1
_THRESHOLD_KEYS = frozenset(THRESHOLDS)

_GENERIC_FONTS = frozenset({'serif', 'sans-serif', 'monospace', 'cursive', 'fantasy', 'system-ui', 'ui-sans-serif',
                            'ui-serif', 'ui-monospace', 'inherit', 'initial', 'unset', 'revert', '-apple-system',
                            'blinkmacsystemfont', 'segoe ui', 'arial', 'helvetica', 'times new roman'})
_VOID = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'})
_WORD = re.compile(r"[A-Za-zא-ת][A-Za-zא-ת'\"׳״־-]*")
_HEX = re.compile(r'#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b')
_RGB = re.compile(r'rgba?\(\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*[, ]\s*(\d{1,3})')
_VAR = re.compile(r'var\(\s*(--[\w-]+)')
_MIN_WORDS = 3


# ---- one page ---------------------------------------------------------------------------------------------------
class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.body_seen = False
        self.in_body = 0
        self.skeleton: list[str] = []
        self.classes: set[str] = set()
        self.styles: list[str] = []
        self.text: list[str] = []
        self._skip = 0          # inside <script>, <style>, <svg>, <noscript>
        self._svg = 0
        self._in_style = False
        self._stack: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == 'body':
            self.body_seen = True
            self.in_body += 1
        if tag == 'style':
            self._in_style = True
            self.styles.append('')
        if not self.in_body or self._svg:
            if tag == 'svg' and self.in_body:
                self._svg += 1
            if tag not in _VOID:
                self._stack.append(tag)
            return
        cls = dict(attrs).get('class') or ''
        names = sorted(set(cls.split()))
        if tag == 'svg':
            self.skeleton.append('svg')
            self._svg += 1
        elif tag not in ('script', 'style', 'noscript') and tag != 'body':
            self.skeleton.append(tag + ('.' + '.'.join(names) if names else ''))
            self.classes.update(names)
        if tag in ('script', 'style', 'noscript'):
            self._skip += 1
        if tag not in _VOID:
            self._stack.append(tag)

    def handle_endtag(self, tag):
        if tag == 'style':
            self._in_style = False
        if tag in ('script', 'style', 'noscript') and self._skip:
            self._skip -= 1
        if tag == 'svg' and self._svg:
            self._svg -= 1
        if tag == 'body' and self.in_body:
            self.in_body -= 1
        if tag in self._stack:
            while self._stack and self._stack.pop() != tag:
                pass

    def handle_data(self, data):
        if self._in_style and self.styles:
            self.styles[-1] += data
        elif self.in_body and not self._skip and not self._svg:
            self.text.append(data)


def _strip_comments(css: str) -> str:
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def _normalise(css: str) -> str:
    css = _strip_comments(css)
    css = re.sub(r'\s+', ' ', css)
    css = re.sub(r'\s*([{}:;,>+~])\s*', r'\1', css)
    return css.replace(';}', '}').strip()


def _rules(css: str) -> set[str]:
    """The normalised CSS rules of a stylesheet. A rule inside an at-rule (@media ...) is kept with its prelude, so
    the same rule at two breakpoints is two rules; @font-face and @keyframes are one rule each."""
    css = _normalise(css)
    out: set[str] = set()

    def walk(text: str, prefix: str) -> None:
        i, n = 0, len(text)
        while i < n:
            j = text.find('{', i)
            if j < 0:
                break
            prelude, depth, k = text[i:j].strip(), 1, j + 1
            while k < n and depth:
                depth += (text[k] == '{') - (text[k] == '}')
                k += 1
            body = text[j + 1:k - 1]
            if prelude.startswith('@') and '{' in body and not prelude.startswith(('@font-face', '@keyframes')):
                walk(body, prefix + prelude + '|')
            elif prelude:
                out.add(prefix + prelude + '{' + body + '}')
            i = k

    walk(css, '')
    return out


def _hex6(h: str) -> str | None:
    h = h.lstrip('#').lower()
    if len(h) in (3, 4):
        h = ''.join(c * 2 for c in h[:3])
    elif len(h) == 8:
        h = h[:6]
    return '#' + h if len(h) == 6 else None


def _colours_in(value: str) -> list[str]:
    found = [c for c in (_hex6(m.group(0)) for m in _HEX.finditer(value)) if c]
    found += ['#%02x%02x%02x' % tuple(min(255, int(x)) for x in m.groups()) for m in _RGB.finditer(value)]
    return found


def _custom_props(css: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for m in re.finditer(r'(--[\w-]+)\s*:\s*([^;}]+)', _strip_comments(css)):
        props.setdefault(m.group(1), m.group(2).strip())
    return props


def _resolve(value: str, props: dict[str, str], depth: int = 0) -> str:
    """A CSS value with each var(--x) replaced by the custom property's value (bounded depth; unknown: empty)."""
    if depth > 5 or 'var(' not in value:
        return value
    return re.sub(r'var\(\s*(--[\w-]+)\s*(?:,[^)]*)?\)', lambda m: _resolve(props.get(m.group(1), ''), props, depth + 1), value)


def _paper(h: str) -> bool:
    """White and near-white (S below 0.12, V above 0.95): the page's paper, shared by almost every page."""
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    _, sat, val = colorsys.rgb_to_hsv(r, g, b)
    return sat < 0.12 and val > 0.95


def _dominant(css: str, props: dict[str, str]) -> list[str]:
    """The three most used colours of a stylesheet, paper (white, near-white) left out: a colour counts once for each place it is written and once
    for each var() that reads it. Paper is on every page and says nothing about this one."""
    count: Counter = Counter()
    body = _strip_comments(css)
    for m in _VAR.finditer(body):
        for c in _colours_in(_resolve('var(' + m.group(1) + ')', props)):
            count[c] += 1
    plain = re.sub(r'(--[\w-]+)\s*:\s*[^;}]+', '', body)
    for c in _colours_in(plain):
        count[c] += 1
    ranked = sorted((c for c in count if not _paper(c)), key=lambda c: (-count[c], c))
    return ranked[:3]


def _fonts(css: str, props: dict[str, str]) -> set[str]:
    """The first named family of every font-family stack, and the first quoted family of every `font:` shorthand."""
    names: set[str] = set()
    body = _strip_comments(css)
    stacks = [_resolve(m.group(1), props).split(',')[0] for m in re.finditer(r'font-family\s*:\s*([^;}]+)', body)]
    stacks += [m.group(1) for m in (re.search(r"""['"]([^'"]+)['"]""", _resolve(v, props))
                                    for v in re.findall(r'(?<![\w-])font\s*:\s*([^;}]+)', body)) if m]
    for first in stacks:
        first = first.strip().strip('\'"').lower()
        if first and first not in _GENERIC_FONTS and '--' not in first:
            names.add(first)
    return names


def signature(html: str) -> dict:
    """The measurable parts of one page: skeleton (the tag.class sequence of the body, scripts removed, each svg one
    token), classes, css_rules (normalised, at-rules kept with their prelude), colours (the three dominant colours, paper
    left out, most used first), fonts (first named family of each font stack), words (visible words, in order).
    A page that cannot be measured raises DistinctnessError."""
    if not isinstance(html, str) or not html.strip():
        raise DistinctnessError('the page is empty or not a string')
    parser = _Page()
    try:
        parser.feed(html)
        parser.close()
    except Exception as exc:                     # html.parser rarely raises; any failure is an unmeasurable page
        raise DistinctnessError(f'the page cannot be parsed: {exc}') from exc
    if not parser.body_seen:
        raise DistinctnessError('the page has no <body>')
    if not parser.skeleton:
        raise DistinctnessError('the page has no element in its <body>')
    words = _WORD.findall(' '.join(parser.text))
    if len(words) < _MIN_WORDS:
        raise DistinctnessError(f'the page shows {len(words)} words: nothing to compare')
    css = '\n'.join(parser.styles)
    rules = _rules(css)
    if not rules:
        raise DistinctnessError('the page has no CSS rule of its own (an external stylesheet is not read): '
                                'its design code cannot be measured, and absence is not difference')
    props = _custom_props(css)
    return {'skeleton': parser.skeleton, 'classes': sorted(parser.classes), 'css_rules': sorted(rules),
            'colours': _dominant(css, props), 'fonts': sorted(_fonts(css, props)), 'words': words}


# ---- two pages ---------------------------------------------------------------------------------------------------
def _jaccard(a, b) -> float:
    a, b = set(a), set(b)
    union = a | b
    return len(a & b) / len(union) if union else 1.0      # two empty sets are identical: nothing sets them apart


def _lab(h: str) -> tuple[float, float, float]:
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(int(h[i:i + 2], 16)) for i in (1, 3, 5))
    x, y, z = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b, (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def _delta_e(a: str, b: str) -> float:
    la, lb = _lab(a), _lab(b)
    return sum((p - q) ** 2 for p, q in zip(la, lb)) ** 0.5


def _palette_distance(a: list[str], b: list[str]) -> float:
    """Mean over both directions of the distance from each dominant colour to the nearest dominant colour of the other
    page (CIE76 delta E). Two pages with the same colours: 0. A page with no colour of its own (all paper) is not
    distinct in colour from anything: 0.0, never a pass by absence."""
    if not a or not b:
        return 0.0
    ab = [min(_delta_e(x, y) for y in b) for x in a]
    ba = [min(_delta_e(y, x) for x in a) for y in b]
    return (sum(ab) / len(ab) + sum(ba) / len(ba)) / 2


def _trigrams(words: list[str]) -> set[tuple[str, str, str]]:
    return {tuple(words[i:i + 3]) for i in range(len(words) - 2)}      # _WORD matches letters only: no number is a word


def compare(a: dict, b: dict) -> dict:
    """{skeleton, css, fonts, palette_delta_e, copy} of two signatures: the first three and `copy` are similarities
    (0 different, 1 identical); palette_delta_e is a distance (0 the same colours, larger more different)."""
    for sig in (a, b):
        missing = {'skeleton', 'css_rules', 'colours', 'fonts', 'words'} - set(sig if isinstance(sig, dict) else ())
        if missing:
            raise DistinctnessError(f'not a signature: missing {sorted(missing)}')
    skeleton = difflib.SequenceMatcher(None, a['skeleton'], b['skeleton'], autojunk=False).ratio()
    return {'skeleton': round(skeleton, 4), 'css': round(_jaccard(a['css_rules'], b['css_rules']), 4),
            'fonts': round(_jaccard(a['fonts'], b['fonts']), 4),
            'palette_delta_e': round(_palette_distance(a['colours'], b['colours']), 2),
            'copy': round(_jaccard(_trigrams(a['words']), _trigrams(b['words'])), 4)}


# ---- a set of pages ----------------------------------------------------------------------------------------------
def _check_thresholds(t: dict) -> None:
    if not isinstance(t, dict) or set(t) != _THRESHOLD_KEYS:
        raise DistinctnessError(f'thresholds need exactly {sorted(_THRESHOLD_KEYS)}, got '
                                f'{sorted(t) if isinstance(t, dict) else type(t).__name__}')
    for k, v in t.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise DistinctnessError(f'threshold {k} must be a finite non-negative number, got {v!r}')
        if k in _UNIT and v > 1:
            raise DistinctnessError(f'threshold {k} is a similarity or a share, at most 1, got {v!r}')


def score(pages: dict, thresholds: dict | None = None) -> dict:
    """Judge a set of pages `{name: html}` against each other. {passed, reasons, pairs, failed, unparseable,
    close_palette_pairs, close_palette_allowed, thresholds}. A pair fails when its skeleton or css similarity is above
    the threshold (copy and fonts are reported, not judged); palettes are judged on the set (a share of the pairs may be close). `passed` is true only when
    there are at least two pages, every page could be measured, no pair failed and the close palettes are within the
    allowance; any other case is a failure with its reason."""
    t = THRESHOLDS if thresholds is None else thresholds
    _check_thresholds(t)
    t = dict(t)
    if not isinstance(pages, dict):
        raise DistinctnessError('pages must be {name: html}')
    if not all(isinstance(k, str) for k in pages):
        raise DistinctnessError('page names must be strings')
    sigs, unparseable = {}, {}
    for name in sorted(pages):
        try:
            sigs[name] = signature(pages[name])
        except DistinctnessError as exc:
            unparseable[name] = str(exc)
    names = sorted(sigs)
    pairs = []
    for i, x in enumerate(names):
        for y in names[i + 1:]:
            m = compare(sigs[x], sigs[y])
            bad = [k for k, over in (('skeleton', m['skeleton'] > t['skeleton_max']), ('css', m['css'] > t['css_max'])) if over]
            pairs.append({'a': x, 'b': y, **m, 'close_palette': m['palette_delta_e'] < t['palette_close_delta_e'],
                          'failed': bad})
    close = sum(p['close_palette'] for p in pairs)
    allowed = int(len(pairs) * t['palette_close_share'])
    failed = [p for p in pairs if p['failed']]
    reasons = []
    if unparseable:
        reasons.append(f'{len(unparseable)} page(s) cannot be measured: {sorted(unparseable)}')
    if len(sigs) < 2 or not pairs:
        reasons.append(f'{len(sigs)} measurable page(s): no pair to compare')
    if failed:
        reasons.append(f'{len(failed)} of {len(pairs)} pairs are too alike')
    if close > allowed:
        reasons.append(f'{close} pairs have a close palette, {allowed} allowed')
    return {'passed': not reasons, 'reasons': reasons, 'pairs': pairs, 'failed': failed, 'unparseable': unparseable,
            'close_palette_pairs': close, 'close_palette_allowed': allowed, 'thresholds': t}


# ---- the library side of the anchor ------------------------------------------------------------------------------
def library_pages(briefs: list[dict]) -> dict:
    """{brief id: html}: each brief's hand-written content document rendered by the real section library, offline
    (no model, no network). The palette, direction and image placement are the ones the platform itself picks for the
    brief's business type (vertical_palettes.identify, section_library.direction_for), the contract is G-APPLE's."""
    from . import section_library as L
    from . import vertical_palettes as VP
    from .g_apple import contract as C
    out = {}
    for b in briefs:
        found = VP.identify(b['business_type'] + ' ' + b['brief'])
        palette, colours = VP.palette_for(found['palette_category'])
        entry = L.direction_for(palette)
        design = ("\n--- Approved project brief\nDesign: style clean; primary colour %s; palette %s, %s, %s, %s "
                  "(primary, accent, background, text: %s); font 'Heebo', system-ui, sans-serif (load it from Google Fonts); "
                  "display font %s" % (colours['primary'], colours['primary'], colours['accent'], colours['background'],
                                       colours['ink'], palette, entry['display']))
        content = dict(b['content'], direction=entry['direction'], placement=L.placement_for(entry), motion='scroll')
        out[b['id']], _ = L.page(content, C.build(design))
    return out
