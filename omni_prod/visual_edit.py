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
from bisect import bisect_left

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


_NON_CONTENT = frozenset(('head', 'script', 'style', 'template', 'noscript'))
_TEXT_BOUNDARY = frozenset(('address', 'article', 'aside', 'blockquote', 'br', 'dd', 'div', 'dl', 'dt',
                            'figcaption', 'figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
                            'header', 'hr', 'li', 'main', 'nav', 'ol', 'p', 'pre', 'section', 'table', 'ul'))
_P_END_START = _TEXT_BOUNDARY - {'br', 'dd', 'dt', 'figcaption', 'figure'}
_P_EXPLICIT_PARENT = frozenset(('a', 'audio', 'del', 'ins', 'map', 'noscript', 'video'))
_LI_PARENTS = frozenset(('ol', 'ul', 'menu'))


class _VisualSource(HTMLParser):
    """Map actual source elements to opening offsets and comparable text."""

    def __init__(self, sel, wanted=None):
        super().__init__(convert_charrefs=True)
        self.sel = sel
        self.wanted = wanted
        self.stack = []
        self.path = []
        self.nodes = []
        self.active = []
        self.asset_depth = 0
        self.valid = True

    def _text(self, text):
        if any(tag in _NON_CONTENT for tag, _, _ in self.stack):
            return
        for _, node in self.active:
            node['text'].append(text)
            if node['asset_depth'] == self.asset_depth:
                node['without_assets'].append(text)

    def _pop(self):
        if self.active and self.active[-1][0] == len(self.stack):
            self.active.pop()
        tag, marked, asset = self.stack.pop()
        self.asset_depth -= asset
        if marked:
            self.path.pop()
        if tag in _TEXT_BOUNDARY:
            self._text(' ')

    def _start(self, tag, attrs, closed=False):
        # HTML ends a paragraph before a block and a list item before the next
        # item. Only supported omissions are recovered; other mismatches fail.
        if self.stack and self.stack[-1][0] == 'p' and tag in _P_END_START:
            self._pop()
        if self.stack and self.stack[-1][0] == 'li' and tag == 'li':
            self._pop()
        if tag in _TEXT_BOUNDARY:
            self._text(' ')
        values = {key: value or '' for key, value in attrs}
        if any(sum(key == k for key, _ in attrs) > 1 for k in (*_MARKERS, 'id')):
            self.valid = False
        mark = _marker(tag, values)
        asset = 'data-148-asset' in values
        if mark:
            self.path.append(mark)
        nested = not closed and tag not in _VOID
        if nested:
            self.stack.append((tag, mark is not None, asset))
            self.asset_depth += asset
        if (tag == self.sel['tag'] and tag not in _NON_CONTENT
                and not any(t in _NON_CONTENT for t, _, _ in self.stack)
                and (self.wanted is None or self.path == self.wanted)):
            node = {'pos': self.getpos(), 'opening': self.get_starttag_text(), 'values': values,
                    'marked': mark is not None, 'text': [], 'without_assets': [], 'asset_depth': self.asset_depth}
            self.nodes.append(node)
            if nested:
                self.active.append((len(self.stack), node))
        if not nested and mark:
            self.path.pop()

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, closed=True)

    def handle_data(self, data):
        self._text(data)

    def handle_endtag(self, tag):
        while len(self.stack) >= 2 and self.stack[-1][0] != tag:
            parent, child = self.stack[-2][0], self.stack[-1][0]
            if child == 'p' and ((parent == tag and parent not in _P_EXPLICIT_PARENT and '-' not in parent)
                                 or (parent == 'li' and tag in _LI_PARENTS)):
                self._pop()
            elif child == 'li' and parent == tag and tag in _LI_PARENTS:
                self._pop()
            else:
                break
        if not self.stack or self.stack[-1][0] != tag:
            self.valid = False
            return
        self._pop()

    def close(self):
        super().close()
        while self.stack and self.stack[-1][0] in ('li', 'p'):
            self._pop()

    def class_peers(self, nodes):
        classes = set(self.sel['classes'])
        peers = [(node, classes & set((node['values'].get('class') or
                                       node['values'].get('classname') or '').split())) for node in nodes]
        peers = [(node, common) for node, common in peers if common]
        moving = len({frozenset(common) for _, common in peers}) > 1
        return [node for node, _ in peers], moving

    def matching(self, nodes, *, use_classes=True):
        sel = self.sel
        text, attrs, classes = sel['text'], sel['attrs'], set(sel['classes'])
        has_content_anchor = bool(text or attrs or sel['id'])
        if not has_content_anchor and not classes:
            return nodes
        class_peers, moving_class = self.class_peers(nodes)
        if moving_class and not sel['id']:
            return class_peers
        if not has_content_anchor and classes:
            return class_peers
        matches, case_matches = [], []
        for node in nodes:
            values = node['values']
            if sel['id'] and values.get('id') != sel['id']:
                continue
            if any(_s(values.get(key), 200).rstrip() != value for key, value in attrs.items()):
                continue
            compared = [_visible_text(node[key], sel.get('text_transform')) for key in ('text', 'without_assets')]
            if not text or text in compared:
                matches.append(node)
            elif not sel.get('text_transform') and text.isupper() and any(source.upper() == text for source in compared):
                case_matches.append(node)
        matches = matches or case_matches
        # Classes may be added by the page's own script. They can distinguish
        # otherwise equal source matches or anchor a selection with no text.
        with_classes = [n for n in matches if classes <= set(
            (n['values'].get('class') or n['values'].get('classname') or '').split())]
        if has_content_anchor and not use_classes:
            return matches
        return with_classes or (matches if has_content_anchor else [])


def _visible_text(chunks, transform):
    text = ' '.join(''.join(chunks).split())
    if transform == 'uppercase':
        text = text.upper()
    elif transform == 'lowercase':
        text = text.lower()
    elif transform == 'capitalize':
        text = re.sub(r'(^| )([^ ])', lambda m: m[1] + m[2].upper(), text)
    return text[:160].rstrip()


def _parse_source(source, sel, wanted=None):
    parser = _VisualSource(sel, wanted)
    parser.feed(source)
    parser.close()
    return parser if parser.valid and not parser.stack else None


def _site_route(repository: dict) -> str:
    try:
        manifest = json.loads(repository.get('.omni/project.json') or '{}')
        return str(manifest.get('site_route') or '') if isinstance(manifest, dict) else ''
    except (TypeError, ValueError):
        return ''


def _static_page(page, site_route):
    if page in ('/', '/index.html'):
        return 'public/index.html'
    if page == '/legal.html':
        return 'public/legal.html'
    if site_route != 'full_page/1' and re.fullmatch(r'/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.html', page):
        return 'public' + page
    return None


def _source_candidate(file, lines, node):
    line, col = node['pos']
    return {'file': file, 'line': line, 'column': col + 1, 'snippet': node['opening'][:600],
            'tag_match': True, 'context': _context(lines, line),
            'page': file.rsplit('/', 1)[-1].rsplit('.', 1)[0]}


def _separate_locations(candidates):
    # A partial list could omit the actual selection. The picker cannot
    # distinguish two candidates with the same file and line.
    counts = {}
    for candidate in candidates:
        key = (candidate['file'], candidate['line'])
        counts[key] = counts.get(key, 0) + 1
    if len(counts) != len(candidates) or len(candidates) > MAX_CANDIDATES:
        return []
    return candidates[:MAX_CANDIDATES]


def _live_exceeds_source(selection, name, count):
    observed = selection.get(name)
    return type(observed) is int and observed > count


def _result(sel, anchor, candidates, *, live_duplicate=False):
    total = len(candidates)
    if live_duplicate:
        return {'status': 'AMBIGUOUS', 'candidates': [], 'anchor': anchor, 'total': total, 'selection': sel}
    status = 'UNIQUE' if total == 1 else 'AMBIGUOUS' if total else 'NOT_FOUND'
    return {'status': status, 'candidates': _separate_locations(candidates), 'anchor': anchor,
            'total': total, 'selection': sel}


def _marker_result(repository, files, sel, wanted, selection, *, site_route):
    if wanted[-1]['tag'] != sel['tag']:
        raise SelectionInvalid('component marker does not name the selected tag')
    file = _static_page(sel['page'], site_route)
    lines = dict(files).get(file)
    if lines is None:
        return _result(sel, 'marker_path', [])
    parser = _parse_source(repository[file], sel, wanted)
    if parser is None:
        return _result(sel, 'marker_path', [])
    matches = parser.nodes
    if not matches:
        return _result(sel, 'marker_path', [])
    if _live_exceeds_source(selection, 'marker_peers', len(matches)):
        return _result(sel, 'marker_path', [], live_duplicate=True)
    if len(matches) > 1:
        narrowed = parser.matching(matches, use_classes=not _live_exceeds_source(selection, 'fallback_matches', 1))
        matches = narrowed or matches
        candidates = [_source_candidate(file, lines, node) for node in matches]
        return _result(sel, 'marker_path', candidates,
                       live_duplicate=_live_exceeds_source(selection, 'fallback_matches', len(matches)))
    candidate = _source_candidate(file, lines, matches[0])
    identity = json.dumps([file, wanted], sort_keys=True, ensure_ascii=True, separators=(',', ':'))
    candidate.update(component_id='ve1:' + hashlib.sha256(identity.encode('utf-8')).hexdigest(),
                     marker_path=wanted)
    return _result(sel, 'marker_path', [candidate])


def _unmarked_result(repository, files, sel, selection, site_route='full_page/1'):
    public_file = _static_page(sel['page'], site_route)
    for file, lines in files:
        if file != public_file:
            continue
        parser = _parse_source(repository[file], sel)
        if parser is None:
            break
        if sel['id'] or not (sel['text'] or sel['classes'] or sel['attrs']):
            break
        # Marked elements require their semantic path even in a mixed page.
        unmarked = [node for node in parser.nodes if not node['marked']]
        hits = parser.matching(unmarked, use_classes=not _live_exceeds_source(selection, 'fallback_matches', 1))
        if selection.get('fallback_ambiguous') is True:
            observed = selection.get('fallback_matches')
            if type(observed) is not int or observed <= 1 or observed > len(hits):
                return _result(sel, 'unmarked', [], live_duplicate=True)
        candidates = [_source_candidate(file, lines, node) for node in hits]
        return _result(sel, 'unmarked', candidates)
    return _result(sel, 'unmarked', [])


# JSX permits string literal attributes written as name={"phone"}. Replacing
# only the braces with spaces keeps source offsets and leaves expressions as-is.
_JSX_LITERAL_ATTR = re.compile(r"""(=\s*)(\{)(\s*(?:"[^"\n]*"|'[^'\n]*'|`[^`\n\$]*`)\s*)(\})""")
_TEMPLATE_SOURCE_EXT = ('.js', '.mjs', '.ts', '.jsx', '.tsx')


_JSX_TOKEN = re.compile(r""" "(?:\\.|[^"\\])*" | '(?:\\.|[^'\\])*' | `(?:\\.|[^`\\])*` |
                            /\*.*?\*/ | [{}<>] """, re.X | re.S)


def _jsx_opening(source, start, end):
    """Read a JSX opening, ignoring operators inside braced expressions."""
    depth, expressions = 0, []
    for token in _JSX_TOKEN.finditer(source, end):
        char = token[0]
        if char == '{':
            if not depth:
                expr_start = token.start()
            depth += 1
        elif char == '}' and depth:
            depth -= 1
            if not depth:
                expressions.append((expr_start, token.end()))
        elif not depth and char == '<':
            return None
        elif not depth and char == '>':
            stop = token.end()
            parts, cursor = [], start
            for left, right in expressions:
                parts.append(source[cursor:left])
                value = source[left:right]
                literal = _JSX_LITERAL_ATTR.fullmatch('=' + value)
                if literal and source[start:left].rstrip().endswith('='):
                    parts.append(' ' + literal[3] + ' ')
                else:
                    # A dynamic attribute cannot establish its literal value.
                    parts.append('""' if source[start:left].rstrip().endswith('=') else ' ')
                cursor = right
            return stop, ''.join(parts) + source[cursor:stop]
    return None


def _template_nodes(source, sel):
    """Read selected-tag JSX/template fragments, leaving surrounding JS out of HTMLParser."""
    tag = re.escape(sel['tag'])
    tokens = re.compile(r'</' + tag + r'\s*>|(?<![\w$])<' + tag + r'(?=[\s/>])', re.I)
    newlines = [m.start() for m in re.finditer('\n', source)]
    parser = _VisualSource(sel)
    stack, spans = [], []
    for token in tokens.finditer(source):
        if token[0].startswith('</'):
            if stack:
                start, end, opening = stack.pop()
                spans.append((start, end, opening, token.start(), token.end()))
            continue
        opened = _jsx_opening(source, token.start(), token.end())
        if opened is None:
            continue
        end, opening = opened
        if opening.endswith('/>') or sel['tag'] in _VOID:
            spans.append((token.start(), end, opening, end, end))
        else:
            stack.append((token.start(), end, opening))
    for start, end, opening, close, stop in sorted(spans):
        parsed = _parse_source(opening + source[end:stop], sel)
        if parsed is None or not parsed.nodes:
            continue
        node = parsed.nodes[0]
        offset = bisect_left(newlines, start)
        line_start = newlines[offset - 1] + 1 if offset else 0
        node.update(pos=(offset + 1, start - line_start), opening=source[start:end],
                    dynamic_text='{' in source[end:close])
        parser.nodes.append(node)
    return parser


def _legacy_class_result(repository, files, sel, selection, site_route):
    """Check class peers before legacy line matching can discard one."""
    if sel['id'] or not sel['classes']:
        return None
    class_only = not (sel['text'] or sel['attrs'])
    public_file = _static_page(sel['page'], site_route)
    scoped = public_file in dict(files)
    candidates, moving_class = [], False
    for file, lines in files:
        if file == public_file or (not scoped and file.lower().endswith(('.html', '.htm'))):
            parser = _parse_source(repository[file], sel)
        elif file.lower().endswith(_TEMPLATE_SOURCE_EXT):
            parser = _template_nodes(repository[file], sel)
        else:
            continue
        if parser is None:
            continue
        peers, moving = parser.class_peers(parser.nodes)
        moving_class |= moving
        matches = peers if class_only or moving else []
        located = [_source_candidate(file, lines, node) for node in matches]
        if located and file == public_file:
            candidates = located
            break
        candidates.extend(located)
    if candidates and (class_only or moving_class):
        return _result(sel, 'classes', candidates,
                       live_duplicate=_live_exceeds_source(selection, 'fallback_matches', len(candidates)))
    return None


def _legacy_exact_candidates(repository, files, sel, hits, anchor):
    if not (sel['id'] or sel['text'] or sel['attrs'] or sel['classes']):
        return None
    candidates = []
    for file, lines in files:
        relevant = {line for name, line in hits if name == file}
        if not relevant:
            continue
        source = repository[file]
        template = file.lower().endswith(_TEMPLATE_SOURCE_EXT)
        if template:
            parser = _template_nodes(source, sel)
        elif file.lower().endswith(('.html', '.htm')):
            parser = _parse_source(source, sel)
        else:
            return None
        if parser is None:
            return None
        nodes = parser.nodes if template else [n for n in parser.nodes if n['pos'][0] in relevant]
        if anchor == 'id' or anchor in sel['attrs']:
            # Main treats the strongest literal attribute as authoritative.
            nodes = [n for n in nodes if _s(n['values'].get(anchor), 200).rstrip()
                     == (sel['id'] if anchor == 'id' else sel['attrs'][anchor])]
            if len(nodes) > 1:
                nodes = parser.matching(nodes) or nodes
        else:
            matched = {id(node) for node in parser.matching(nodes)}
            nodes = [n for n in nodes if id(n) in matched or
                     (template and sel['text'] and n.get('dynamic_text') and not sel['attrs'])]
        nodes = [n for n in nodes if not n['marked'] or
                 (anchor == 'id' and not set(n['values']) & set(_MARKERS))]
        if not nodes or (not template and {n['pos'][0] for n in nodes} != relevant):
            return None
        candidates.extend(_source_candidate(file, lines, node) for node in nodes)
    return candidates or None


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
    transform = selection.get('text_transform')
    if transform in ('uppercase', 'lowercase', 'capitalize'):
        sel['text_transform'] = transform
    if 'marker_path' in selection or full_page:
        raw_path = selection.get('marker_path', [])
        if raw_path is None:
            return _result(sel, 'marker_path', [], live_duplicate=True)
        wanted = _clean_marker_path(raw_path)
        if full_page and not wanted:
            return _unmarked_result(repository, files, sel, selection)
        if wanted:
            file = _static_page(sel['page'], site_route)
            if site_route in ('full_page/1', 'section_library/1') or file in dict(files):
                sel['marker_path'] = wanted
                marked = _marker_result(repository, files, sel, wanted, selection, site_route=site_route)
                shell_id = (site_route not in ('full_page/1', 'section_library/1')
                            and wanted[-1]['attrs'] == {'id': sel['id']} and bool(sel['id'])
                            and all(set(step['attrs']) == {'id'} for step in wanted))
                if marked['status'] != 'NOT_FOUND' or not shell_id:
                    return marked
                sel.pop('marker_path')
                files = [(name, lines) for name, lines in files if name.lower().endswith(_TEMPLATE_SOURCE_EXT)]
            if _live_exceeds_source(selection, 'marker_peers', 1):
                return _result(sel, 'marker_path', [], live_duplicate=True)
    class_result = _legacy_class_result(repository, files, sel, selection, site_route)
    if class_result is not None:
        return class_result
    cols: dict = {}
    by_anchor = [(name, _find(files, pat, cols)) for name, pat in _anchors(sel)]
    by_anchor = [(n, h) for n, h in by_anchor if h]
    if not by_anchor:
        return {'status': 'NOT_FOUND', 'candidates': [], 'anchor': None, 'selection': sel}
    # Strongest anchor first; narrow its hits with every other anchor that
    # points at the same place (same file, within 3 lines).
    first_name, hits = by_anchor[0]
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
    first_pattern = dict(_anchors(sel))[first_name]
    if selection.get('fallback_ambiguous') is True:
        exact = _legacy_exact_candidates(repository, files, sel, by_anchor[0][1], first_name) or []
        observed = selection.get('fallback_matches')
        template_source = bool(exact) and all(c['file'].lower().endswith(_TEMPLATE_SOURCE_EXT) for c in exact)
        if template_source and type(observed) is int and observed > 1:
            return _result(sel, '+'.join(used), exact)
        return _result(sel, '+'.join(used), exact,
                       live_duplicate=type(observed) is not int or observed <= 1 or observed > len(exact))
    if _same_line_collision(files, hits, first_pattern, sel['tag']):
        exact = _legacy_exact_candidates(repository, files, sel, hits, first_name)
        if exact is not None:
            return _result(sel, '+'.join(used), exact)
        return _result(sel, '+'.join(used), [], live_duplicate=True)
    if len(hits) > MAX_CANDIDATES:
        return {'status': 'AMBIGUOUS', 'candidates': [], 'anchor': '+'.join(used), 'total': len(hits),
                'selection': sel}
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
