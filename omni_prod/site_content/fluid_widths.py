"""A page developer's fixed widths may shrink between a phone and a desktop (track E08, with OMNI_SITE_TABLET only). No model, no refusal.

visual_qa checks 390 and 1440, so `width: 900px` or three columns of 300px pass both and break at 768. After each rule of the developer's
stylesheet that fixes a width, this writes the same rule again inside `@media (min-width: 391px) and (max-width: 1439px)`:

  width | inline-size | min-width | min-inline-size: 900px     ->  min(900px, 100%)
  grid-template-columns: 300px 300px 300px, repeat(3, 300px)   ->  each fixed track is minmax(0, 300px)
                         repeat(3, minmax(300px, 1fr))         ->  repeat(3, minmax(0, 1fr))

At 390 and 1440 the media query does not match, so the page the gates measured is the page as the developer wrote it. Each copy stands right
after its rule, so the order of the cascade is kept. The stored stylesheet (content/design.json) is the developer's own: the edits of a later
round still find their text.

Left alone: anything inside an element that scrolls on purpose (read from the page's own styles), tables, a width with a fixed height
beside it (an icon, a picture), widths under SMALL, columns that fit a tablet, max-width, and any value it does not read. When the longer
stylesheet would pass the page's limit nothing is written.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

from ..g_apple.static import rules_of
from . import css_guard as G

BETWEEN = '@media (min-width: 391px) and (max-width: 1439px)'
SMALL = 160                      # px: an icon, a badge or an avatar
FITS = 640                       # px: fixed columns up to this sum fit the narrowest tablet with its margins
_WIDTHS = ('width', 'inline-size', 'min-width', 'min-inline-size')
_TABLE = {'table', 'thead', 'tbody', 'tr', 'td', 'th', 'col', 'colgroup'}
_LENGTH = re.compile(r'(\d*\.?\d+)(px|rem)', re.I)
_REPEAT = re.compile(r'repeat\(\s*(\d+)\s*,\s*(.+)\)', re.I | re.S)
_MINMAX = re.compile(r'minmax\(\s*([^,()]+?)\s*,\s*([^,()]+?)\s*\)', re.I)


def _px(value: str) -> float | None:
    m = _LENGTH.fullmatch(value.strip())
    return float(m.group(1)) * (16 if m.group(2).lower() == 'rem' else 1) if m else None


def _names(compound: str) -> set[str]:
    """What an element must carry to match: its classes and ids, or its tag when it has none. Empty: this compound says nothing."""
    parts = G._parts(compound)
    return {'.' + c for c in parts['classes']} | {'#' + i for i in parts['ids']} or ({parts['tag']} - {'', '*'})


class _Inside(HTMLParser):
    """The names of every element inside a scroller (and of the scroller's own children)."""
    def __init__(self, scrollers: list[set]):
        super().__init__(convert_charrefs=True)
        self.scrollers, self.stack, self.names = scrollers, [], set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        mine = {tag} | {'.' + c for c in (a.get('class') or '').split()} | ({'#' + a['id']} if a.get('id') else set())
        inside = bool(self.stack) and self.stack[-1][1]
        if inside:
            self.names |= mine
        self.stack.append((tag, inside or any(s <= mine for s in self.scrollers)))      # one with no end tag goes with its parent

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


def _scrolled(pages) -> set[str]:
    out = set()
    for html in pages:
        scrollers = []
        for selector, decls in rules_of(html):
            if any((p in ('overflow', 'overflow-x', 'overflow-inline') and re.search(r'\b(?:auto|scroll)\b', v)) or p == 'scroll-snap-type' for p, v in decls):
                scrollers += [names for one in G._split_top(selector, ',') for names in [_names((G._compounds(one) or [('', '')])[-1][1])] if names]
        reader = _Inside(scrollers)
        reader.feed(html)
        out |= reader.names
    return out


def _track(track: str) -> tuple[float, str]:
    """(the px it cannot go under, the track that can)."""
    fixed, m = _px(track), _MINMAX.fullmatch(track)
    if fixed is not None:
        return fixed, f'minmax(0, {track})'
    low = _px(m.group(1)) if m else None
    return (low, f'minmax(0, {m.group(2)})') if low else (0, track)


def _columns(value: str) -> str | None:
    total, out = 0.0, []
    for part in [p for p in G._split_top(' '.join(value.split()), ' ') if p]:
        m = _REPEAT.fullmatch(part)
        tracks = [_track(t) for t in G._split_top(m.group(2).strip(), ' ') if t] if m else [_track(part)]
        total += sum(low for low, _ in tracks) * (int(m.group(1)) if m else 1)
        new = ' '.join(t for _, t in tracks)
        out.append(f'repeat({m.group(1)}, {new})' if m else new)
    return ' '.join(out) if total > FITS else None


def _copy(selector: str, body: str, scrolled: set[str]) -> str:
    """The declarations of the rule that may shrink, '' when there are none."""
    for one in G._split_top(selector, ','):
        compounds = G._compounds(one)
        names = _names(compounds[-1][1]) if compounds else set()
        if not names or names & scrolled or any(G._parts(c)['tag'] in _TABLE for _, c in compounds):
            return ''
    decls = [(p.strip().lower(), v.strip()) for p, sep, v in (d.partition(':') for d in G._split_top(body, ';')) if sep]
    boxed = any(p in ('height', 'block-size') and _px(v) is not None for p, v in decls)
    out = []
    for prop, value in decls:
        if prop in _WIDTHS and not boxed and (_px(value) or 0) >= SMALL:
            out.append(f'{prop}: min({value}, 100%)')
        elif prop == 'grid-template-columns':
            columns = _columns(value)
            out += [f'{prop}: {columns}'] if columns else []
    return '; '.join(out)


def _written(css: str, scrolled: set[str]) -> str:
    out = []
    for prelude, body in G._blocks(css):
        if re.match(r'@(?:media|supports|container)\b', prelude, re.I):
            out.append(f'{prelude} {{\n{_written(body, scrolled)}\n}}')
            continue
        out.append(f'{prelude} {{{body}}}')
        copy = '' if prelude.startswith('@') else _copy(prelude, body, scrolled)
        if copy:
            out.append(f'{BETWEEN} {{ {prelude} {{ {copy} }} }}')
    return '\n'.join(out)


def fluid(css: str, pages) -> str:
    """The stylesheet with those copies, or `css` itself, byte for byte, when there is nothing to write or no room for it. `pages`: the
    html of the pages it was rendered on."""
    bare = G._strip_comments(css)
    written = _written(bare, _scrolled(pages))
    return written if BETWEEN in written and len(written) <= G.MAX_CHARS else css
