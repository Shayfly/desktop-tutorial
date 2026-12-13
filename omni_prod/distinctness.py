"""How alike are two finished pages? A measurement, with no model and no network (plan "natural agents", section 5, PR 1).

The question the owner asks of a built site is "could this page belong to any other business?". The section library
composes every page from the same fixed parts, so two different businesses can come out with the same skeleton and
almost the same stylesheet. This module measures that, so a later change (the art director, the crew) is judged by a
number and not by a feeling.

    signature(html) -> dict        skeleton, tags, classes, css_rules, css_blocks, colours, fonts, words   (one page)
    compare(a, b)   -> dict        skeleton, tags, css, css_blocks, palette_delta_e, copy, fonts           (two signatures)
    score(pages)    -> dict        passed, pairs, failed, unparseable, reasons              (a set of pages)

Fail closed (CLAUDE.md section 3): a page that cannot be measured -- not a string, empty, no <body>, no element, no
visible word -- raises DistinctnessError from signature() and is listed under `unparseable` by score(), which then
does not pass. A set with fewer than two pages has no pair to compare and does not pass either. A threshold that is
unknown, missing or not a number raises; nothing is defaulted silently.

What it does not see: an external stylesheet or image (only the page's own <style> blocks and text are read; a page
with no rule of its own is refused, not scored as different), the rendered layout (that needs a browser; the plan
measures it in a later PR), and facts versus platform sentences. A page that links a stylesheet other than Google Fonts
and the platform's own phone-menu sheet (PLATFORM_STYLESHEETS), or @imports one, is refused: its design code cannot be
read, and a page does not become different by hiding its CSS in a file. Only Hebrew and ASCII letters are words: a page
in Arabic, Russian or another script is refused for having too few words, loudly (the library writes Hebrew only).
Colours are read as hex and rgb()/rgba(); hsl(), oklch() and named colours are not read, so such a page has fewer
dominant colours and counts as close in palette (fail closed). A page of more than MAX_ELEMENTS elements is refused (the
sequence comparison is worse than quadratic: 8000 elements took 48 s). The dominant colours are counted by how often the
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
# PR 1 against anchors). Anchor 1 (must fail): the section library's own pages for the ten fixed briefs
# (tests/fixtures/distinctness/briefs_he.json, 45 pairs). Anchor 2 (must pass): three pages written by hand, each from
# scratch (tests/fixtures/distinctness/good/, 3 pairs). Anchor 3 (must fail): anchor 1 disguised four ways that change no
# design: every class renamed per page, declarations reordered, one recolour per page, an empty span before each heading
# (tests/test_distinctness.py builds it). Measured on main c188539b:
#
#   dimension              hand-written (3)   section library (45)            disguised library (45)   threshold
#   skeleton (tag.class)   0.084 .. 0.213     0.798 .. 0.977 (median 0.900)   0.501 .. 0.587           <= 0.55
#   tags (tag only)        0.116 .. 0.252     0.817 .. 0.997 (median 0.920)   0.817 .. 0.997           <= 0.55
#   css (rules)            0.000 .. 0.000     0.518 .. 0.847 (median 0.700)   0.038 .. 0.050           <= 0.35
#   css_blocks (no sel.)   0.000 .. 0.000     0.614 .. 0.861 (median 0.744)   0.614 .. 0.861           <= 0.35
#   palette delta E        24.4 .. 42.2       0.0 .. 30.3 (median 16.9)       recoloured: all apart    close below 20
#   copy (trigrams)        0.000 .. 0.000     0.013 .. 0.043 (median 0.025)   -                        reported, no threshold
#
# Skeleton, tags, css and css_blocks carry the verdict, so a page that only renames its classes, reorders its
# declarations or pads its markup is still the same page: the disguise lowers the dimensions that read names and order
# and leaves the ones that do not. Each threshold sits between the worst hand-written pair and the best library pair (the
# plan's opening numbers, inside a wide gap), and tests/test_distinctness.py re-derives that on every run; an anchor that
# moves (the library changes, a hand-written page is edited) fails there and the calibration is redone on purpose.
# Copy is NOT in the verdict: the separation above comes from how the pass anchor was built (pages sharing no sentence),
# and one shared 8-word platform footer puts honest pages at 0.029-0.038, inside the library's own range; it is judged
# when facts and platform sentences are stripped first (plan 5.2). `python scripts/distinctness_report.py --library`
# prints these numbers again. The palette is judged on the set: at most 2 of 45 pairs (the plan's share) may have
# dominant colours closer than the palette threshold.
# OPEN (CLAUDE.md section 4, plan 5.4): these constants are read from the branch under test. Nothing in the product
# imports this module in PR 1, so that is acceptable here; the PR that first applies the verdict to crew output moves the
# thresholds to main (a file on main, read by the test) and names itself in its description.
THRESHOLDS = {
    'skeleton_max': 0.55,            # tag.class and tag-only sequence ratio (difflib, larger direction); above this: one skeleton
    'css_max': 0.35,                 # Jaccard of the normalised CSS rules, and of their selector-free blocks; above this: one design code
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
_KEEP_VOID = frozenset({'img', 'input'})       # a void element that is content by itself; br, hr and the rest are decoration
_FONT_LINK = re.compile(r'^(https?:)?//fonts\.googleapis\.com/', re.I)
PLATFORM_STYLESHEETS = frozenset({'assets/menu.css'})   # the library's own phone-menu sheet: the same few rules on every page, no design
MAX_ELEMENTS = 2000                           # the skeleton comparison costs more than the square of this; a bigger page is refused


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.body_seen = False
        self.in_body = 0
        self.items: list[dict] = []          # one per body element: token, tag, parent, own content, in document order
        self.classes: set[str] = set()
        self.styles: list[str] = []
        self.text: list[str] = []
        self.external: list[str] = []        # stylesheets the page links and this module cannot read
        self._skip = 0          # inside <script>, <style>, <svg>, <noscript>
        self._svg = 0
        self._in_style = False
        self._stack: list[tuple[str, int | None]] = []     # (tag, index of its item, or None)

    def _parent(self) -> int | None:
        for _, idx in reversed(self._stack):
            if idx is not None:
                return idx
        return None

    def _add(self, token: str, tag: str, content: bool) -> int:
        self.items.append({'token': token, 'tag': tag, 'parent': self._parent(), 'content': content})
        if len(self.items) > MAX_ELEMENTS:
            raise DistinctnessError(f'the page has more than {MAX_ELEMENTS} elements: refused, not sampled')
        return len(self.items) - 1

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'link' and 'stylesheet' in (a.get('rel') or '').lower().split() and not _FONT_LINK.match(a.get('href') or '') \
                and (a.get('href') or '') not in PLATFORM_STYLESHEETS:
            self.external.append(a.get('href') or '')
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
                self._stack.append((tag, None))
            return
        names = sorted(set((a.get('class') or '').split()))
        idx = None
        if tag == 'svg':
            idx = self._add('svg', 'svg', True)
            self._svg += 1
        elif tag not in ('script', 'style', 'noscript') and tag != 'body':
            idx = self._add(tag + ('.' + '.'.join(names) if names else ''), tag, tag in _KEEP_VOID)
            self.classes.update(names)
        if tag in ('script', 'style', 'noscript'):
            self._skip += 1
        if tag not in _VOID:
            self._stack.append((tag, idx))

    def handle_endtag(self, tag):
        if tag == 'style':
            self._in_style = False
        if tag in ('script', 'style', 'noscript') and self._skip:
            self._skip -= 1
        if tag == 'svg' and self._svg:
            self._svg -= 1
        if tag == 'body' and self.in_body:
            self.in_body -= 1
        if any(t == tag for t, _ in self._stack):
            while self._stack and self._stack.pop()[0] != tag:
                pass

    def handle_data(self, data):
        if self._in_style and self.styles:
            self.styles[-1] += data
        elif self.in_body and not self._skip and not self._svg:
            self.text.append(data)
            if data.strip():
                idx = self._parent()
                if idx is not None:
                    self.items[idx]['content'] = True

    def tags(self) -> list[str]:
        """The tags of the elements that carry something: text, an image, an input, an svg, or an element that does.
        An empty span, or a div around nothing, is decoration and is not in the sequence."""
        live = [it['content'] for it in self.items]
        for i in range(len(self.items) - 1, -1, -1):
            parent = self.items[i]['parent']
            if live[i] and parent is not None:
                live[parent] = True
        return [it['tag'] for it, ok in zip(self.items, live) if ok]


def _strip_comments(css: str) -> str:
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def _normalise(css: str) -> str:
    css = _strip_comments(css)
    css = re.sub(r'\s+', ' ', css)
    css = re.sub(r'\s*([{}:;,>+~])\s*', r'\1', css)
    return css.replace(';}', '}').strip()


def _rules(css: str) -> tuple[set[str], set[str]]:
    """(rules, blocks) of a stylesheet. A rule is its selector list (sorted) and its declarations (sorted, lower case):
    the order in which a stylesheet is written changes nothing. A block is the declarations alone, without the selector:
    a page that renames every class keeps its blocks. A rule inside an at-rule (`@media` ...) is kept with its prelude,
    so the same rule at two breakpoints is two rules; `@font-face` and `@keyframes` are one rule each."""
    css = _normalise(css)
    rules: set[str] = set()
    blocks: set[str] = set()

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
                decls = ';'.join(sorted(d.strip() for d in body.lower().split(';') if d.strip()))
                selector = prelude if prelude.startswith('@') else ','.join(sorted(prelude.split(',')))
                rules.add(prefix + selector + '{' + decls + '}')
                if decls:
                    blocks.add(prefix + '{' + decls + '}')
            i = k

    walk(css, '')
    return rules, blocks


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
    out = re.sub(r'var\(\s*(--[\w-]+)\s*(?:,[^)]*)?\)', lambda m: _resolve(props.get(m.group(1), ''), props, depth + 1), value)
    return out[:2000]                      # a custom property that names itself many times does not grow without bound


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
    token), tags (the same sequence by tag alone, decorative empty elements left out: a page that renames every class or
    adds empty wrappers keeps it), classes, css_rules (selector and sorted declarations; at-rules kept with their
    prelude), css_blocks (the declarations alone, without selectors), colours (the three dominant colours, paper
    left out, most used first), fonts (first named family of each font stack), words (visible words, in order).
    A page that cannot be measured raises DistinctnessError."""
    if not isinstance(html, str) or not html.strip():
        raise DistinctnessError('the page is empty or not a string')
    parser = _Page()
    try:
        parser.feed(html)
        parser.close()
    except DistinctnessError:
        raise
    except Exception as exc:                     # html.parser rarely raises; any failure is an unmeasurable page
        raise DistinctnessError(f'the page cannot be parsed: {exc}') from exc
    if not parser.body_seen:
        raise DistinctnessError('the page has no <body>')
    if not parser.items:
        raise DistinctnessError('the page has no element in its <body>')
    if parser.external:
        raise DistinctnessError(f'the page links a stylesheet this module cannot read ({parser.external[0][:60]}): '
                                'its design code cannot be measured, and absence is not difference')
    words = _WORD.findall(' '.join(parser.text))
    if len(words) < _MIN_WORDS:
        raise DistinctnessError(f'the page shows {len(words)} words: nothing to compare')
    css = '\n'.join(parser.styles)
    if '@import' in css.lower():
        raise DistinctnessError('the stylesheet imports another one this module cannot read')
    rules, blocks = _rules(css)
    if not rules:
        raise DistinctnessError('the page has no CSS rule of its own (an external stylesheet is not read): '
                                'its design code cannot be measured, and absence is not difference')
    props = _custom_props(css)
    return {'skeleton': [it['token'] for it in parser.items], 'tags': parser.tags(), 'classes': sorted(parser.classes),
            'css_rules': sorted(rules), 'css_blocks': sorted(blocks), 'colours': _dominant(css, props),
            'fonts': sorted(_fonts(css, props)), 'words': words}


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


def _sequence(x: list, y: list) -> float:
    """Sequence similarity, the larger of both directions: difflib's ratio depends on which side is first, and a
    verdict must not depend on the order of two page names."""
    return max(difflib.SequenceMatcher(None, x, y, autojunk=False).ratio(),
               difflib.SequenceMatcher(None, y, x, autojunk=False).ratio())


def compare(a: dict, b: dict) -> dict:
    """{skeleton, tags, css, css_blocks, fonts, palette_delta_e, copy} of two signatures. All are similarities
    (0 different, 1 identical) except palette_delta_e, a distance (0 the same colours, larger more different). Symmetric:
    compare(a, b) == compare(b, a). skeleton is the tag.class sequence, tags the tag sequence without decoration,
    css the sorted-declaration rules, css_blocks the declaration blocks without their selectors."""
    for sig in (a, b):
        missing = {'skeleton', 'tags', 'css_rules', 'css_blocks', 'colours', 'fonts', 'words'} - set(sig if isinstance(sig, dict) else ())
        if missing:
            raise DistinctnessError(f'not a signature: missing {sorted(missing)}')
    return {'skeleton': round(_sequence(a['skeleton'], b['skeleton']), 4), 'tags': round(_sequence(a['tags'], b['tags']), 4),
            'css': round(_jaccard(a['css_rules'], b['css_rules']), 4),
            'css_blocks': round(_jaccard(a['css_blocks'], b['css_blocks']), 4),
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
            bad = [k for k, over in (('skeleton', m['skeleton'] > t['skeleton_max']), ('tags', m['tags'] > t['skeleton_max']),
                                     ('css', m['css'] > t['css_max']), ('css_blocks', m['css_blocks'] > t['css_max'])) if over]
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
