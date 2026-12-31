"""Visual edit: from a selected element (or a marked screenshot region) to a
focused change through the EXISTING modification pipeline.

Founder directive 2026-10-11, task 3. No new build engine:
  selection (preview inspector, postMessage) --> locate() in the stored version
  --> UNIQUE: compose a targeted instruction --> POST .../modifications
      (classifier -> candidate -> verification -> accept/reject -> version)
  --> AMBIGUOUS / NOT_FOUND: ask the person; never change a guessed element.

locate() is deterministic and free: it searches the exact stored repository of
the version shown in the preview for the element's strongest anchors (id, test
id, name/aria-label/placeholder, visible text, class list).
"""
from __future__ import annotations

import html
import re

import hashlib
import json
from html.parser import HTMLParser

ATTR_KEYS = ('name', 'type', 'href', 'src', 'placeholder', 'aria-label', 'data-testid', 'role', 'title', 'alt', 'for')
SOURCE_EXT = ('.html', '.htm', '.jinja', '.jinja2', '.j2', '.jsx', '.tsx', '.js', '.ts', '.vue', '.svelte', '.py', '.mjs')
SKIP_DIRS = ('node_modules/', '.omni/', 'dist/', 'build/', '.git/', 'vendor/', 'static/vendor/')
MAX_FILE = 400_000
MAX_CANDIDATES = 6


class SelectionInvalid(ValueError):
    pass


def _s(v, n) -> str:
    return ' '.join(str(v or '').split())[:n]


def clean_selection(raw) -> dict:
    """The inspector runs inside the generated app (untrusted page): accept only
    a small, typed description and bound every field."""
    if not isinstance(raw, dict):
        raise SelectionInvalid('selection must be an object')
    tag = str(raw.get('tag') or '').lower()
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,30}', tag):
        raise SelectionInvalid('selection.tag is invalid')
    el_id = _s(raw.get('id'), 120)
    if el_id and not re.fullmatch(r'[A-Za-z_][\w:.-]{0,119}', el_id):
        el_id = ''
    classes = [c for c in (raw.get('classes') or [])[:8] if isinstance(c, str) and re.fullmatch(r'[A-Za-z_-][\w-]{0,60}', c)]
    attrs = {}
    for k, v in (raw.get('attrs') or {}).items() if isinstance(raw.get('attrs'), dict) else ():
        if k in ATTR_KEYS and isinstance(v, str) and v.strip():
            attrs[k] = _s(v, 200)
    rect = raw.get('rect') if isinstance(raw.get('rect'), dict) else {}
    try:
        rect = {k: round(float(rect.get(k, 0)), 1) for k in ('x', 'y', 'w', 'h')}
    except (TypeError, ValueError):
        rect = {}
    return {'tag': tag, 'id': el_id, 'classes': classes, 'attrs': attrs, 'text': _s(raw.get('text'), 160),
            'path': _s(raw.get('path'), 300), 'html': str(raw.get('html') or '')[:400], 'rect': rect,
            'page': _s(raw.get('page'), 200)}


def _source_files(repository: dict) -> list[tuple[str, list[str]]]:
    out = []
    for path, content in sorted(repository.items()):
        p = path.lower()
        if not p.endswith(SOURCE_EXT) or any(p.startswith(d) or f'/{d}' in p for d in SKIP_DIRS):
            continue
        if not isinstance(content, str) or len(content) > MAX_FILE:
            continue
        if p.endswith(('.min.js', '.bundle.js')):
            continue
        out.append((path, content.splitlines()))
    return out


def _find(files, pattern: re.Pattern, cols: dict | None = None) -> set[tuple[str, int]]:
    hits = set()
    for path, lines in files:
        for i, line in enumerate(lines, 1):
            m = pattern.search(line)
            if m:
                hits.add((path, i))
                if cols is not None:
                    cols.setdefault((path, i), m.start())
    return hits


_OPEN_TAG = re.compile(r'<\s*([A-Za-z][\w-]*)')


def _enclosing_tag(lines: list[str], line_no: int, col: int) -> str | None:
    """The last opening tag before the anchor (same line first, then up to two lines above)."""
    before = lines[line_no - 1][:col]
    for text in [before] + [lines[i] for i in range(line_no - 2, max(-1, line_no - 4), -1)]:
        tags = _OPEN_TAG.findall(text)
        if tags:
            return tags[-1].lower()
    return None


def _anchors(sel: dict) -> list[tuple[str, re.Pattern]]:
    q = re.escape
    out = []
    if sel['id']:
        out.append(('id', re.compile(r'''\bid\s*=\s*\{?\s*["'`]''' + q(sel['id']) + r'''["'`]''')))
    for key in ('data-testid', 'name', 'aria-label', 'placeholder', 'for', 'title', 'alt'):
        v = sel['attrs'].get(key)
        if v:
            out.append((key, re.compile(r'''\b''' + q(key) + r'''\s*=\s*\{?\s*["'`]''' + q(v) + r'''["'`]''')))
    text = sel['text']
    if 2 <= len(text) <= 120:
        variants = {text, html.escape(text, quote=False)}
        out.append(('text', re.compile('|'.join(q(v) for v in sorted(variants)))))
    href = sel['attrs'].get('href')
    if href and len(href) < 150:
        out.append(('href', re.compile(r'''\bhref\s*=\s*["'`]''' + q(href) + r'''["'`]''')))
    if sel['classes']:
        cls = sel['classes'][:4]
        out.append(('classes', re.compile(r'class(Name)?\s*=\s*\{?\s*["\'`][^"\'`]*' +
                                          ''.join(f'(?=[^"\'`]*\\b{q(c)}\\b)' for c in cls))))
    return out


def _near(a: tuple[str, int], hits: set[tuple[str, int]], span: int = 3) -> bool:
    return any(f == a[0] and abs(l - a[1]) <= span for f, l in hits)


# E1: identities name the marked component, not its current line, text or CSS.
# The existing free-page contract provides these markers; id is a fallback for
# a named section. data-148-fn is a function, not an instance identifier.
_MARKERS = ('data-148-part', 'data-148-item', 'data-148-field', 'data-148-asset')
_MARKER_DEPTH = 32
_MARKER_VALUE = 200
_MARKER_CHARS = 4096
_VOID = frozenset('area base br col embed hr img input link meta param source track wbr'.split())


def _marker(tag: str, attrs: dict) -> dict | None:
    fields = {k: attrs[k] for k in _MARKERS if k in attrs}
    if not fields and attrs.get('id'):
        fields = {'id': attrs['id']}
    return {'tag': tag, 'attrs': fields} if fields else None


def _clean_marker_path(raw) -> list[dict]:
    # Never truncate or normalize identity values: that could alias two nodes.
    if not isinstance(raw, list) or len(raw) > _MARKER_DEPTH:
        raise SelectionInvalid('invalid component marker path')
    path, size = [], 0
    for step in raw:
        if not isinstance(step, dict) or set(step) != {'tag', 'attrs'}:
            raise SelectionInvalid('invalid component marker')
        tag, attrs = step['tag'], step['attrs']
        if not isinstance(tag, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,30}', tag):
            raise SelectionInvalid('invalid component tag')
        if not isinstance(attrs, dict) or not attrs or not set(attrs) <= {*_MARKERS, 'id'}:
            raise SelectionInvalid('invalid component attributes')
        if 'id' in attrs and (len(attrs) != 1 or not attrs['id']):
            raise SelectionInvalid('invalid component id marker')
        for value in attrs.values():
            if not isinstance(value, str) or len(value) > _MARKER_VALUE:
                raise SelectionInvalid('invalid component marker value')
            size += len(value)
        path.append({'tag': tag, 'attrs': dict(attrs)})
    if size > _MARKER_CHARS:
        raise SelectionInvalid('component marker path is too large')
    return path


class _MarkedSource(HTMLParser):
    """Conservative static HTML source map; each hit has its own opening offset.

    Unsupported or unbalanced markup is not guessed. Browser-created instances
    that have no single matching source element are not editable by identity.
    """

    def __init__(self, wanted: list[dict]):
        super().__init__(convert_charrefs=True)
        self.wanted = wanted
        self.stack = []
        self.path = []
        self.matches = []
        self.valid = True

    def _start(self, tag, attrs, closed=False):
        values = {key: value if value is not None else '' for key, value in attrs}
        if any(sum(key == k for key, _ in attrs) > 1 for k in (*_MARKERS, 'id')):
            self.valid = False
        mark = _marker(tag, values)
        if mark is not None:
            self.path.append(mark)
            if self.path == self.wanted:
                self.matches.append((*self.getpos(), self.get_starttag_text()))
        if closed or tag in _VOID:
            if mark is not None:
                self.path.pop()
        else:
            self.stack.append((tag, mark is not None))

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1][0] != tag:
            self.valid = False
            return
        _, marked = self.stack.pop()
        if marked:
            self.path.pop()


def _site_route(repository: dict) -> str:
    try:
        manifest = json.loads(repository.get('.omni/project.json') or '{}')
        return str(manifest.get('site_route') or '') if isinstance(manifest, dict) else ''
    except (TypeError, ValueError):
        return ''


def _marker_result(repository, files, sel, wanted, *, site_route):
    result = {'status': 'NOT_FOUND', 'candidates': [], 'anchor': 'marker_path', 'total': 0, 'selection': sel}
    if not wanted:
        return result
    if wanted[-1]['tag'] != sel['tag']:
        raise SelectionInvalid('component marker does not name the selected tag')
    # The two existing static site runtimes serve public/index.html at /
    # and named .html pages at their own paths. Do not guess a dynamic route
    # or search another page for the same marker.
    public_file = {'/': 'public/index.html', '/index.html': 'public/index.html',
                   '/legal.html': 'public/legal.html'}.get(sel['page'])
    if site_route == 'section_library/1' and public_file is None:
        if re.fullmatch(r'/[A-Za-z0-9_-]+\.html', sel['page']):
            public_file = 'public' + sel['page']
    if site_route not in ('full_page/1', 'section_library/1') or public_file is None:
        return result
    matches = []
    for file, lines in files:
        if file != public_file:
            continue
        parser = _MarkedSource(wanted)
        parser.feed(repository[file])
        parser.close()
        if not parser.valid or parser.stack:
            # Cannot establish uniqueness over an incompletely parsed source.
            return result
        for line, col, opening in parser.matches:
            matches.append((file, lines, line, col, opening))
    result['total'] = len(matches)
    if len(matches) > 1:
        result['status'] = 'AMBIGUOUS'
        return result  # no line-only candidate can safely disambiguate these
    if not matches:
        return result
    file, lines, line, col, opening = matches[0]
    identity = json.dumps([file, wanted], sort_keys=True, ensure_ascii=True, separators=(',', ':'))
    component_id = 've1:' + hashlib.sha256(identity.encode('utf-8')).hexdigest()
    result.update(status='UNIQUE', candidates=[{
        'file': file, 'line': line, 'column': col + 1, 'component_id': component_id,
        'marker_path': wanted, 'snippet': opening[:600], 'tag_match': True,
        'context': _context(lines, line), 'page': file.rsplit('/', 1)[-1].rsplit('.', 1)[0],
    }])
    return result


# E1 regression: a free-page child need not have its own semantic marker.
# Count actual elements, not matching lines or text in unrelated source files.
class _UnmarkedSource(_MarkedSource):
    def __init__(self, sel):
        super().__init__([])
        self.sel = sel
        self.nodes = []
        self.active = []

    def _start(self, tag, attrs, closed=False):
        super()._start(tag, attrs, closed)
        values = {k: v or '' for k, v in attrs}
        if tag != self.sel['tag'] or any(t in ('head', 'script', 'style', 'template', 'noscript') for t, _ in self.stack):
            return
        if any(_s(values.get(k), 200) != v for k, v in self.sel['attrs'].items()):
            return
        if not set(self.sel['classes']) <= set(values.get('class', '').split()):
            return
        node = {'pos': self.getpos(), 'opening': self.get_starttag_text(),
                'marked': _marker(tag, values) is not None, 'text': []}
        self.nodes.append(node)
        if not closed and tag not in _VOID:
            self.active.append((len(self.stack), node))

    def handle_data(self, data):
        if not any(t in ('script', 'style', 'template', 'noscript') for t, _ in self.stack):
            for _, node in self.active:
                node['text'].append(data)

    def handle_endtag(self, tag):
        if self.active and self.active[-1][0] == len(self.stack):
            self.active.pop()
        super().handle_endtag(tag)

    def matching(self):
        text = self.sel['text']
        return [node for node in self.nodes if not text or _s(''.join(node['text']), 160) == text]


def _unmarked_result(repository, files, sel, selection):
    result = {'status': 'NOT_FOUND', 'candidates': [], 'anchor': 'unmarked', 'total': 0, 'selection': sel}
    if selection.get('fallback_ambiguous') is True:
        result['status'] = 'AMBIGUOUS'
        return result
    # Same anchors as the existing locator, with src for otherwise unlabelled
    # images. All supplied attributes/classes/text must agree on ONE element.
    if sel['id'] or not (_anchors(sel) or sel['attrs'].get('src')):
        return result
    public_file = {'/': 'public/index.html', '/index.html': 'public/index.html',
                   '/legal.html': 'public/legal.html'}.get(sel['page'])
    for file, lines in files:
        if file != public_file:
            continue
        parser = _UnmarkedSource(sel)
        parser.feed(repository[file])
        parser.close()
        if not parser.valid or parser.stack:
            return result
        hits = parser.matching()
        result['total'] = len(hits)
        if len(hits) > 1:
            result['status'] = 'AMBIGUOUS'
            return result
        if not hits or hits[0]['marked']:
            return result  # never use fallback to bypass a semantic identity
        node = hits[0]
        line, col = node['pos']
        result.update(status='UNIQUE', candidates=[{
            'file': file, 'line': line, 'column': col + 1, 'snippet': node['opening'][:600],
            'tag_match': True, 'context': _context(lines, line),
            'page': file.rsplit('/', 1)[-1].rsplit('.', 1)[0],
        }])
        return result
    return result


def _legacy_exact_text_candidate(repository, files, sel, hits, pattern):
    """Recover a single proven text element, not a line containing its siblings.

    The legacy caller has no semantic path. Only a sole text-anchor hit in
    well-formed static HTML can disambiguate an otherwise shared source line.
    Repeated anchors, marked elements and uncertain markup stay refused.
    """
    if len(hits) != 1:
        return None
    file, line = next(iter(hits))
    if not file.lower().endswith(('.html', '.htm')):
        return None
    lines = dict(files)[file]
    if sum(1 for _ in pattern.finditer(lines[line - 1])) != 1:
        return None
    parser = _UnmarkedSource(sel)
    parser.feed(repository[file])
    parser.close()
    if not parser.valid or parser.stack:
        return None
    nodes = parser.matching()
    if len(nodes) != 1 or nodes[0]['marked'] or nodes[0]['pos'][0] != line:
        return None
    node = nodes[0]
    return {'file': file, 'line': line, 'column': node['pos'][1] + 1,
            'snippet': node['opening'][:600], 'tag_match': True,
            'context': _context(lines, line), 'page': file.rsplit('/', 1)[-1].rsplit('.', 1)[0]}


def _same_line_collision(files, hits, pattern, tag):
    # Legacy regex hits are keyed by (file, line). More than one matching
    # anchor or opening tag on that line makes that coordinate unsafe.
    lines_of = dict(files)
    opening = re.compile(r'<\s*' + re.escape(tag) + r'(?=[\s/>])', re.I)
    return any(sum(1 for _ in pattern.finditer(lines_of[f][l - 1])) > 1
               or len(opening.findall(lines_of[f][l - 1])) > 1 for f, l in hits)


def locate(repository: dict, selection: dict) -> dict:
    """{'status': UNIQUE|AMBIGUOUS|NOT_FOUND, 'candidates': [...], 'anchor': str}"""
    sel = clean_selection(selection)
    files = _source_files(repository)
    site_route = _site_route(repository)
    full_page = site_route == 'full_page/1'
    if 'marker_path' in selection or full_page:
        raw_path = selection.get('marker_path', [])
        if raw_path is None:  # inspector could not establish a unique DOM instance
            return {'status': 'AMBIGUOUS', 'candidates': [], 'anchor': 'marker_path', 'selection': sel}
        wanted = _clean_marker_path(raw_path)
        if full_page and not wanted:
            return _unmarked_result(repository, files, sel, selection)
        if full_page or (wanted and site_route == 'section_library/1') or any(
                set(step['attrs']) & set(_MARKERS) for step in wanted):
            sel['marker_path'] = wanted
            return _marker_result(repository, files, sel, wanted, site_route=site_route)
    cols: dict = {}
    by_anchor = [(name, _find(files, pat, cols)) for name, pat in _anchors(sel)]
    by_anchor = [(n, h) for n, h in by_anchor if h]
    if not by_anchor:
        return {'status': 'NOT_FOUND', 'candidates': [], 'anchor': None, 'selection': sel}
    # Strongest anchor first; narrow its hits with every other anchor that
    # points at the same place (same file, within 3 lines).
    first_name, hits = by_anchor[0]
    first_pattern = dict(_anchors(sel))[first_name]
    if _same_line_collision(files, hits, first_pattern, sel['tag']):
        if first_name == 'text' and not sel['id'] and selection.get('fallback_ambiguous') is not True:
            exact = _legacy_exact_text_candidate(repository, files, sel, hits, first_pattern)
            if exact is not None:
                return {'status': 'UNIQUE', 'candidates': [exact], 'anchor': first_name,
                        'total': 1, 'selection': sel}
        return {'status': 'AMBIGUOUS', 'candidates': [], 'anchor': first_name, 'selection': sel}
    used = [first_name]
    for name, other in by_anchor[1:]:
        if len(hits) <= 1:
            break
        narrowed = {h for h in hits if _near(h, other)}
        if narrowed:
            hits, used = narrowed, used + [name]
    lines_of = dict(files)

    def tagged(h):
        f, l = h
        return _enclosing_tag(lines_of[f], l, cols.get(h, len(lines_of[f][l - 1]))) == sel['tag']
    if len(hits) > 1:
        with_tag = {h for h in hits if tagged(h)}
        if with_tag and len(with_tag) < len(hits):
            hits, used = with_tag, used + ['tag']
    cands = []
    for f, l in sorted(hits)[:MAX_CANDIDATES]:
        lines = lines_of[f]
        lo, hi = max(1, l - 2), min(len(lines), l + 2)
        cands.append({'file': f, 'line': l, 'snippet': '\n'.join(lines[lo - 1:hi])[:600], 'tag_match': tagged((f, l)),
                      'context': _context(lines, l), 'page': f.rsplit('/', 1)[-1].rsplit('.', 1)[0]})
    status = 'UNIQUE' if len(hits) == 1 else 'AMBIGUOUS'
    return {'status': status, 'candidates': cands, 'anchor': '+'.join(used), 'total': len(hits), 'selection': sel}


_HEADING = re.compile(r'<(h[1-6]|legend|label|title)\b[^>]*>(.*?)</\1\s*>', re.I | re.S)
_TAGS = re.compile(r'<[^>]+>')


def _context(lines: list[str], line_no: int) -> str:
    """The nearest heading above the element, in words a customer recognises."""
    text = '\n'.join(lines[max(0, line_no - 40):line_no])
    found = [m for m in _HEADING.finditer(text)]
    for m in reversed(found):
        words = ' '.join(html.unescape(_TAGS.sub(' ', m.group(2))).split())
        if 1 < len(words) <= 80:
            return words
    return ''


def choose(located: dict, chosen: dict | None) -> dict:
    """The candidate a change may target: the unique one, or the one the person
    picked from the listed candidates. Anything else is refused (no guessing)."""
    cands = located.get('candidates') or []
    if chosen:
        if not isinstance(chosen, dict):
            raise SelectionInvalid('invalid candidate')
        try:
            line = int(chosen.get('line', -1))
        except (TypeError, ValueError):
            raise SelectionInvalid('invalid candidate line') from None
        same_location = [c for c in cands if c['file'] == chosen.get('file') and c['line'] == line]
        if len(same_location) > 1:
            raise SelectionInvalid('several components share that source line')
        if same_location and any(key in chosen and chosen[key] != same_location[0].get(key)
                                 for key in ('component_id', 'column')):
            raise SelectionInvalid('the chosen component identity does not match')
    if chosen:
        for c in cands:
            if c['file'] == chosen.get('file') and int(c['line']) == int(chosen.get('line', -1)):
                return c
        raise SelectionInvalid('the chosen element is not one of the located candidates')
    if located.get('status') == 'UNIQUE' and len(cands) == 1:
        return cands[0]
    raise SelectionInvalid('the selection does not identify one element; pick a candidate or describe it')


def describe(sel: dict) -> str:
    bits = [f'<{sel["tag"]}']
    if sel['id']:
        bits.append(f'id="{sel["id"]}"')
    if sel['classes']:
        bits.append(f'class="{" ".join(sel["classes"])}"')
    for k in ('name', 'aria-label', 'placeholder', 'type'):
        if sel['attrs'].get(k):
            bits.append(f'{k}="{sel["attrs"][k]}"')
    out = ' '.join(bits) + '>'
    if sel['text']:
        out += f' "{sel["text"]}"'
    return out


def compose_followup(instruction: str, *, target: dict | None, selection: dict | None,
                     attachments: list[dict] | None = None, region: dict | None = None) -> str:
    """The instruction the existing modification classifier/engine receives:
    the person's words first, then the exact location, then a scope rule."""
    instruction = (instruction or '').strip()
    parts = [instruction]
    if target and selection:
        parts.append('\n[Visual edit target — change only this element unless the instruction says otherwise]\n'
                     f'File: {target["file"]} (around line {target["line"]})\n'
                     f'Element: {describe(selection)}\n'
                     f'Current source:\n{target["snippet"]}\n'
                     + (f'Page: {selection["page"]}\n' if selection.get('page') else '')
                     + 'Keep every other part of the product unchanged.')
    if target and selection and target.get('column') and not target.get('component_id'):
        parts.append(f'\nExact source column: {target["column"]} (unique unmarked element in this version).')
    if target and selection and target.get('component_id'):
        parts.append(f'\nExact component: {target["component_id"]}; source column: {target["column"]}\n'
                     f'Marker path: {json.dumps(target["marker_path"], ensure_ascii=False, sort_keys=True)}')
    if attachments:
        lines = []
        for a in attachments:
            regions = (a.get('annotation') or {}).get('regions') or []
            note = (a.get('annotation') or {}).get('note')
            lines.append(f'- {a["kind"]} {a["id"]} ({a["width"]}x{a["height"]})'
                         + (f'; marked regions (px): {regions}' if regions else '')
                         + (f'; note: {note}' if note else ''))
        parts.append('\n[Attached images — not analyzed automatically (no vision budget enabled); '
                     'rely on the text and the marked regions]\n' + '\n'.join(lines))
    if region and not target:
        parts.append(f'\n[Marked area on the preview screenshot: {region}]')
    return '\n'.join(parts)[:12000]
