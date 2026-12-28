"""The page side of the customer's own pictures (own_pictures.py): which places a site's pages hold, and putting a
picture at one of them.

No model writes anything here. The platform reads the pages it serves, finds the named part, and changes only that
part: an existing picture's tag (src, alt, size), or one added figure or album. The picture is a file under assets/
(repository_assets), converted and without metadata (web_rendition), and recorded in .omni/own_pictures.json and, on a
page of the site engine (docs/design/site-engine.md), in the site record's asset list.

The same function serves the build (a repository transform after generation and after every repair) and a change after
it, so there is one rule for where a picture goes and one check that it is there (problems()).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from html.parser import HTMLParser

from . import own_pictures as OP
from . import repository_assets as RA

RECORDS = '.omni/own_pictures.json'
PROJECT = '.omni/project.json'
ACCEPTANCE_ID = 'own-picture-at-its-place'
_VOID = frozenset('area base br col embed hr img input link meta source track wbr'.split())
_LEVEL = {'h1': 1, 'h2': 2, 'h3': 3, 'h4': 4, 'h5': 5, 'h6': 5, 'summary': 3}
_UNIT = ('li', 'article', 'section', 'details', 'tr', 'figure')
_CHROME = ('nav', 'header', 'footer', 'script', 'style', 'template', 'form')
_SKIP = ('node_modules/', '.omni/', 'dist/', 'build/', 'vendor/', 'tests/')


class PlaceError(ValueError):
    def __init__(self, code: str, detail: str = ''):
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code = code


class Node:
    __slots__ = ('tag', 'attrs', 'start', 'open_end', 'close_start', 'end', 'children', 'parent', 'texts')

    def __init__(self, tag, attrs, start, open_end, parent):
        self.tag, self.attrs, self.start, self.open_end, self.parent = tag, attrs, start, open_end, parent
        self.close_start, self.end, self.children, self.texts = None, None, [], []

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def text(self) -> str:
        return ' '.join(' '.join([t for n in self.walk() if n.tag not in ('script', 'style') for t in n.texts]).split())

    def up(self):
        n = self.parent
        while n is not None and n.tag != '#root':
            yield n
            n = n.parent


class _Tree(HTMLParser):
    def __init__(self, source: str):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.lines = [0] + [m.end() for m in re.finditer('\n', source)]
        self.root = Node('#root', {}, 0, 0, None)
        self.stack = [self.root]
        self.feed(source)
        self.close()
        for n in self.stack:
            n.close_start = n.end = len(source)

    def _at(self) -> int:
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        at = self._at()
        node = Node(tag, {k: v or '' for k, v in attrs}, at, at + len(self.get_starttag_text()), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag in _VOID or self.get_starttag_text().rstrip().endswith('/>'):
            node.close_start = node.end = node.open_end
        else:
            self.stack.append(node)

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        at = self._at()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                gt = self.source.find('>', at)
                for n in self.stack[i:]:
                    n.close_start = at
                    n.end = gt + 1 if n is self.stack[i] else at
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].texts.append(data)


def parse(source: str) -> Node:
    return _Tree(source).root


def pages(repository: dict) -> list[str]:
    """The HTML pages the site serves, the home page first."""
    out = [p for p, t in repository.items()
           if p.lower().endswith(('.html', '.htm')) and isinstance(t, str) and not RA.is_envelope(t)
           and not any(p.startswith(d) or f'/{d}' in p for d in _SKIP)
           and p.rsplit('/', 1)[-1] not in ('legal.html', 'terms.html', 'privacy.html')]
    return sorted(out, key=lambda p: (not p.endswith('index.html'), p))


def _named_field(node: Node) -> str:
    for n in node.walk():
        if n.attrs.get('data-148-field') in ('name', 'title'):
            return n.text()
    for n in node.walk():
        if n.tag in _LEVEL:
            return n.text()
    return node.attrs.get('aria-label', '')


def _container(heading: Node) -> Node:
    """The part a heading names: up to the first list entry, article or section, never past a part that holds another
    heading of the same or a higher rank."""
    level, at = _LEVEL[heading.tag], heading
    for parent in heading.up():
        if parent.tag in ('body', 'main', 'html'):
            break
        if any(n is not heading and n.tag in _LEVEL and _LEVEL[n.tag] <= level for n in parent.walk()):
            break
        at = parent
        if parent.tag in _UNIT or 'data-148-item' in parent.attrs or 'data-148-part' in parent.attrs:
            break
    return at


def _name_ok(name: str) -> bool:
    return 2 <= len(name) <= OP.MAX_NAME and len(name.split()) <= 8 and bool(OP.key(name))


def spots(source: str) -> list[tuple[str, Node]]:
    """(name, element) for every named part of one page, outside the menu, header, footer and forms."""
    root = parse(source)
    out, taken = [], set()

    def add(name: str, node: Node) -> None:
        name = ' '.join(name.split()).strip(' :')
        if _name_ok(name) and node.tag != '#root' and (OP.key(name), node.start) not in taken \
                and not any(a.tag in _CHROME for a in (node, *node.up())):
            taken.add((OP.key(name), node.start))
            out.append((name, node))
    nodes = list(root.walk())
    for n in nodes:
        if 'data-148-item' in n.attrs or (n.attrs.get('data-148-part') or '') not in ('', 'header', 'nav', 'footer'):
            add(_named_field(n), n)
    marked = [n for _, n in out]
    for n in nodes:
        if n.tag in _LEVEL and not any(a in marked and 'data-148-item' in a.attrs for a in n.up()):
            add(n.text(), _container(n))
    for n in nodes:
        if n.tag in ('li', 'tr', 'dt') and not any(c.tag in _LEVEL for c in n.walk()):
            first = next((c.text() for c in n.children if c.text()), '') or ' '.join(n.texts)
            add(first, n)
    return out


def _parent_of(node: Node, found: list) -> str:
    """The name of the nearest named part that holds this one."""
    holds = [(outer.end - outer.start, name) for name, outer in found
             if outer.start <= node.start and node.end <= outer.end and (outer.start, outer.end) != (node.start, node.end)]
    return min(holds)[1] if holds else ''


def page_places(repository: dict) -> list[dict]:
    """The places of the built site: {'name', 'aliases', 'within'}. One name that two different parts hold under two
    different parents is two places, each named "parent › name"."""
    seen: list[tuple] = []                                   # (name, parent, aliases, every part around it)
    for path in pages(repository):
        source = repository[path]
        found = spots(source)
        labels = {}
        for n in parse(source).walk():
            if n.tag == 'a' and n.attrs.get('href', '').startswith('#') and n.text():
                labels[n.attrs['href'][1:]] = n.text()
        for name, node in found:
            if any(other is not node and OP.key(n2) == OP.key(name) and node.start <= other.start and other.end <= node.end
                   for n2, other in found):
                continue                                     # a section and its only card of that name: the card
            around = [n2 for n2, outer in found if outer is not node and outer.start <= node.start and node.end <= outer.end
                      and (outer.start, outer.end) != (node.start, node.end) and OP.key(n2) != OP.key(name)]
            parent = _parent_of(node, [(n2, o) for n2, o in found if OP.key(n2) != OP.key(name)])
            seen.append((name, parent, [labels.get(node.attrs.get('id', ''))], around))
    out: dict[str, dict] = {}
    for name, parent, aliases, around in seen:
        twice = len({OP.key(p) for n, p, _, _ in seen if OP.key(n) == OP.key(name) and p}) > 1
        full = f'{parent}{OP.UNDER}{name}' if twice and parent else name
        p = out.setdefault(OP.key(full), {'name': full, 'aliases': [], 'within': []})
        for alias in aliases:
            if alias and OP.key(alias) != OP.key(name) and alias not in p['aliases']:
                p['aliases'].append(alias)
        p['within'] += [a for a in ([parent] if parent else []) + around if a not in p['within']]
    return list(out.values())


def _spots_of(source: str, place: str) -> list[Node]:
    every = spots(source)
    *parents, name = place.split(OP.UNDER)
    found = [node for n, node in every if OP.key(n) == OP.key(name)] or [node for n, node in every if OP.same_name(n, name)]
    if parents:
        found = [node for node in found if OP.same_name(_parent_of(node, [(n, o) for n, o in every if OP.key(n) != OP.key(name)]),
                                                        parents[-1])]
    # one part inside another of the same name (a section and its only card): the inner one
    return [n for n in found if not any(m is not n and n.start <= m.start and m.end <= n.end and (m.start, m.end) != (n.start, n.end)
                                        for m in found)]


def _decorative(img: Node) -> bool:
    a = img.attrs
    return (a.get('aria-hidden') == 'true' or a.get('role') == 'presentation' or ('alt' in a and not a['alt'])
            or 'brand-logo' in a.get('class', '') or (a.get('width', '').isdigit() and int(a['width']) <= 64))


def _an_item(node: Node, title: Node | None = None) -> bool:
    if 'data-148-item' in node.attrs or node.tag in ('li', 'article', 'tr') and bool(_named_field(node) or node.text()):
        return True
    # a card written any other way: words and a picture of its own (an img or a CSS background), and not the holder of
    # the part's title. In doubt it is an entry: a picture is then added beside it, never put over it unasked.
    inside = list(node.walk())
    return title not in inside and bool(node.text()) and any(
        n.tag == 'img' and not _decorative(n) or _DRAWN.search(n.attrs.get('style', '')) for n in inside)


def _own_nodes(node: Node, title: Node | None = None):
    """The part itself, without the entries inside it: a section is not its items."""
    title = title or next((n for n in node.walk() if n.tag in _LEVEL), None)
    yield node
    for c in node.children:
        if not (_an_item(c, title) and c.tag != 'figure'):
            yield from _own_nodes(c, title)


def _our_background(n: Node) -> bool:
    return n.tag == 'img' and 'data-148-own' in n.attrs and 'position:absolute' in n.attrs.get('style', '')


def content_pictures(node: Node) -> list[Node]:
    """The pictures that are this part's own (not an entry's inside it, not the background we put behind it)."""
    return [n for n in _own_nodes(node) if n.tag == 'img' and not _decorative(n) and not _our_background(n)]


_DRAWN = re.compile(r'background(-image)?\s*:[^;]*url\(')


def css_pictures(node: Node) -> list[Node]:
    """The part's own elements that draw a picture with an inline CSS background."""
    return [n for n in _own_nodes(node) if _DRAWN.search(n.attrs.get('style', ''))]


def every_picture(node: Node) -> list[Node]:
    """All the pictures inside a place, in its entries too: what "replace" can mean. Our own background is not one."""
    inside = list(node.walk())
    return [n for n in inside if n.tag == 'img' and not _decorative(n) and not _our_background(n)] \
        + [n for n in inside if _DRAWN.search(n.attrs.get('style', ''))]


def shows(node: Node) -> int:
    return len(content_pictures(node)) + len(css_pictures(node))


def _attr(v) -> str:
    return html.escape(str(v), quote=True)


def _tag(name: str, attrs: dict) -> str:
    return f'<{name} ' + ' '.join(k if v is None else f'{k}="{_attr(v)}"' for k, v in attrs.items()) + '>'


def _img_attrs(item: dict) -> dict:
    size = {k: item[k] for k in ('width', 'height') if item.get(k)}
    return {'data-148-own': item['mark'], 'data-148-asset': item['asset_id'], 'src': item['path'], 'alt': item['alt'],
            **size, 'loading': 'lazy', 'decoding': 'async'}


_PICTURE_STYLE = 'display:block;width:100%;height:auto;aspect-ratio:4/3;object-fit:cover'
_ALBUM_STYLE = 'display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:.75rem;margin:.75rem 0'
_BACK_STYLE = 'position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:.28;z-index:-1'


def _figure(item: dict) -> str:
    return f'<figure style="margin:0">{_tag("img", {**_img_attrs(item), "style": _PICTURE_STYLE})}</figure>'


# one declaration of an inline style: a ";" inside url(...) or a quoted text is part of it
_DECLARATION = re.compile(r'''(?:url\([^)]*\)|"[^"]*"|'[^']*'|[^;])+''')


def _without_background(style: str) -> str:
    return ';'.join(x.strip() for x in _DECLARATION.findall(style) if x.strip() and not re.match(r'\s*background(-image)?\s*:', x)
                    and x.strip() != 'position:relative' and x.strip() != 'isolation:isolate')


def put(source: str, node: Node, items: list[dict], *, mode: str = 'picture', op: str = 'add') -> str:
    """One page with the pictures at this element; nothing else changes. Pictures already there stay as they are.
    `op`: 'replace' puts one picture in the place of the one that is the part's own; 'swap' (the customer asked to
    replace) in the place of the only one anywhere inside it; 'add' adds beside what it shows."""
    there = {n.attrs.get('data-148-own') for n in node.walk() if n.tag == 'img'}            # as problems() looks
    items = [i for i in items if i['mark'] not in there]
    if not items:
        return source
    edits: list[tuple[int, int, str]] = []
    shown = content_pictures(node)
    album = next((n for n in _own_nodes(node) if 'data-148-album' in n.attrs), None)
    inside = every_picture(node) if op == 'swap' and len(items) == 1 else []
    only = inside[0] if len(inside) == 1 else None          # the one picture the customer asked to replace
    drawn = only is not None and bool(_DRAWN.search(only.attrs.get('style', '')))
    if mode == 'background':
        # one background: the one before (a picture of ours, or a CSS one) goes
        edits += [(n.start, n.end, '') for n in node.children if _our_background(n)]
        style = _without_background(node.attrs.get('style', ''))
        style = ';'.join(x for x in (style, 'position:relative;isolation:isolate;background-image:none') if x)
        edits.append((node.start, node.open_end, _tag(node.tag, {**node.attrs, 'style': style})
                      + ''.join(_tag('img', {**_img_attrs(i), 'style': _BACK_STYLE}) for i in items[-1:])))
    elif op == 'replace' and len(shown) == 1 and len(items) == 1 or only is not None and not drawn:
        old, item = shown[0] if only is None else only, items[0]            # several are never replaced: added beside
        kept = {k: v for k, v in old.attrs.items()                             # no other file may stay named on the tag
                if not ('src' in k or 'sizes' in k or k in ('alt', 'width', 'height', 'data-original', 'data-lazy'))}
        new = {**kept, **_img_attrs(item)}
        if old.attrs.get('data-148-asset'):
            new['data-148-asset'] = old.attrs['data-148-asset']          # the same asset record, a new file
            item['asset_id'] = old.attrs['data-148-asset']
        edits.append((old.start, old.open_end, _tag('img', new)))
        if old.parent.tag == 'picture':                                  # a <source> would still show the old picture
            edits += [(c.start, c.end, '') for c in old.parent.children if c.tag == 'source']
    elif drawn and only.start != node.start:                  # a picture drawn by CSS inside: ours stands where it stood
        style = _without_background(only.attrs.get('style', ''))
        edits.append((only.start, only.open_end, _tag(only.tag, {**only.attrs, 'style': style}) + _figure(items[0])))
    elif album is not None:
        edits.append((album.close_start, album.close_start, ''.join(map(_figure, items))))
    elif node.tag in ('li', 'article', 'tr') or 'data-148-item' in node.attrs:
        at = node
        if node.tag == 'tr':
            at = next((c for c in node.children if c.tag in ('td', 'th')), node)
        if len(items) == 1:
            block = (f'<figure class="item-img" data-148-album style="margin:0 0 .5rem">'
                     f'{_tag("img", {**_img_attrs(items[0]), "style": _PICTURE_STYLE})}</figure>')
        else:
            block = f'<div data-148-album style="{_ALBUM_STYLE}">{"".join(map(_figure, items))}</div>'
        where = shown[-1].parent.end if shown and shown[-1].parent is not at else (shown[-1].end if shown else at.open_end)
        edits.append((where, where, block))
    else:
        at = node
        kids = [c for c in node.children]
        if len(kids) == 1 and kids[0].tag == 'div':                      # the section's one inner column
            at = kids[0]
        edits.append((at.close_start, at.close_start,
                      f'<div data-148-album style="{_ALBUM_STYLE}">{"".join(map(_figure, items))}</div>'))
    if mode != 'background' and (op == 'replace' and not shown or drawn and only.start == node.start):   # replaced, not stacked
        for n in css_pictures(node):
            style = _without_background(n.attrs.get('style', ''))
            edits.append((n.start, n.open_end, _tag(n.tag, {**n.attrs, 'style': style})))
    for start, end, text in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        source = source[:start] + text + source[end:]
    return source


def _part_id(name: str) -> str:
    return f'own-{hashlib.sha256(name.encode()).hexdigest()[:8]}'


def add_part(source: str, name: str, *, build: bool = False) -> str:
    """A part the customer asked for that the page does not have: a headed section at the end of the main content.
    `build`: the platform adds it again after every generation and repair, so it is marked and no model reads it."""
    mark = ' data-148-own-section' if build else ''
    block = (f'\n<section data-148-part="{_part_id(name)}"{mark} aria-label="{_attr(name)}">'
             f'<div class="wrap" style="max-width:72rem;margin-inline:auto;padding:2rem 1rem">'
             f'<h2 dir="auto">{html.escape(name)}</h2></div></section>\n')
    if build:
        block = block.strip()                    # what is taken out again for a model leaves the page as it was
    for closing in ('</main>', '<footer', '</body>'):
        at = source.rfind(closing)
        if at >= 0:
            return source[:at] + block + source[at:]
    return source + block


# ---------------------------------------------------------------------------------------------- files and records
def item(data: bytes, mime: str, *, attachment: str, place: str, mode: str = 'picture', new: bool = False,
         op: str = 'add', index: int = 1) -> dict:
    """One picture ready for the page: converted, upright, without metadata, sized for its use."""
    from .web_rendition import rendition
    r = rendition(data, mime, place='hero' if mode == 'background' else 'products', label=f'own picture {index}')
    sha = hashlib.sha256(r['data']).hexdigest()
    return {'data': r['data'], 'mime': r['mime'], 'sha256': sha, 'mark': sha[:12], 'asset_id': f'own-{sha[:12]}',
            'width': r['width'], 'height': r['height'], 'attachment': attachment, 'place': place, 'mode': mode,
            'new': new, 'op': op, 'alt': OP.leaf(place)}


def _file(repository: dict, it: dict) -> str:
    """The picture's path: the file that already holds these bytes, else the next free name."""
    body = RA.envelope(it['data'], it['mime'])
    n = 1
    while True:
        path = RA.asset_path('own', n, it['mime'])
        stem = path.rsplit('.', 1)[0]
        there = [p for p in repository if p.rsplit('.', 1)[0] == stem]
        if not there:
            return path
        if path in repository and repository[path] == body:
            return path
        n += 1


def _record(repository: dict, items: list[dict]) -> None:
    rows = json.loads(repository.get(RECORDS) or '[]')
    fields = ('place', 'sha256', 'alt', 'width', 'height', 'attachment', 'mode')
    for it in items:
        rows = [r for r in rows if r['id'] != it['asset_id']]
        rows.append({'id': it['asset_id'], 'file': it['file'], 'source': 'uploaded', **{k: it[k] for k in fields}})
    repository[RECORDS] = json.dumps(rows, ensure_ascii=False, indent=1) + '\n'
    try:
        manifest = json.loads(repository.get(PROJECT) or '')
        assets = manifest['site']['assets']
    except (ValueError, KeyError, TypeError):
        return                                                       # a site without the engine's record
    for it in items:
        row = next((a for a in assets if a.get('id') == it['asset_id']), None)
        if row is None:
            row = {'id': it['asset_id'], 'role': 'own', 'subject': it['place']}
            assets.append(row)
        row.update({k: it[k] for k in ('file', 'sha256', 'alt', 'width', 'height')}, source='uploaded')
    repository[PROJECT] = json.dumps(manifest, ensure_ascii=False, indent=1) + '\n'


def _placed_at(source: str, place: str) -> list[Node]:
    """The named parts, else the section the platform itself added for these words (a title no heading rule reads)."""
    return _spots_of(source, place) or [n for n in parse(source).walk() if n.attrs.get('data-148-part') == _part_id(place)]


def apply(repository: dict, items: list[dict], *, create: bool = True, own_section: bool = False) -> tuple[dict, list[dict]]:
    """(the repository with every picture at its place, the pictures whose place the pages do not have). Only the pages
    holding a named place, the picture files and the two records change. `create`: a place the customer asked to add,
    and that no page has, is added to the home page. `own_section` (a build, after the money was spent): every place
    the pages do not have gets its own small section under the customer's words; missing is only what cannot be placed
    at all (no page)."""
    out, missing, placed = dict(repository), [], []
    groups: dict = {}
    for it in items:
        groups.setdefault((OP.key(it['place']), it['mode'], it['op']), []).append(it)
    for (_, mode, op), group in groups.items():
        group = group[-1:] if mode == 'background' else group            # a place has one background: the last
        place = group[0]['place']
        where = [(p, len(_placed_at(out[p], place))) for p in pages(out)]
        where = [(p, n) for p, n in where if n]
        if not where and create and any(i['new'] for i in group) and pages(out):
            home = pages(out)[0]
            out[home] = add_part(out[home], place, build=own_section)
            where = [(home, len(_placed_at(out[home], place)))]
        if not where and own_section and pages(out):
            home = pages(out)[0]
            out[home] = add_part(out[home], place, build=True)
            where = [(home, len(_placed_at(out[home], place)))]
        if not where:
            missing += group
            continue
        for it in group:
            it['file'] = it.get('file') or _file(out, it)
            out[it['file']] = RA.envelope(it['data'], it['mime'])
        for path, count in where:
            # one element at a time, read again after each change (offsets move)
            for i in range(count):
                found = _placed_at(out[path], place)
                if i < len(found):
                    # relative to where this page is served from: a page in a folder reaches up to assets/
                    prefix = '/' if re.search(r'<img[^>]+src="/assets/', out[path]) \
                        else '../' * path.removeprefix('public/').count('/')
                    shown = [{**it, 'path': prefix + it['file']} for it in group]
                    out[path] = put(out[path], found[i], shown, mode=mode, op=op)
                    for it, s in zip(group, shown):
                        it['asset_id'] = s['asset_id']
        placed += group
    if placed:
        _record(out, placed)
    return out, missing


def _hidden(node: Node) -> bool:
    """Not seen by its own tag (a stylesheet's rules are not read)."""
    return 'hidden' in node.attrs or bool(re.search(r'display\s*:\s*none|visibility\s*:\s*hidden', node.attrs.get('style', '')))


def in_closed_parts(repository: dict, items: list[dict]) -> list[str]:
    """Places whose picture stands only inside a part that is hidden in its tag (a tab, a drawer): said, not failed."""
    out = []
    for it in items:
        imgs = [n for p in pages(repository) for n in parse(repository[p]).walk()
                if n.tag == 'img' and n.attrs.get('data-148-own') == it['mark']]
        if imgs and all(any(_hidden(a) for a in img.up()) for img in imgs):
            out.append(it['place'])
    return list(dict.fromkeys(out))


def problems(repository: dict, items: list[dict]) -> list[str]:
    """What is wrong, as sentences; [] is a pass: each picture is a visible <img> with an alt, inside the named place,
    and its file is in the product with the bytes the record names."""
    out = []
    behind = {OP.key(it['place']): it['mark'] for it in items if it.get('mode') == 'background'}
    for it in items:
        if it.get('mode') == 'background' and behind[OP.key(it['place'])] != it['mark']:
            continue                                                       # replaced by a later background
        label = f'the customer\'s picture for "{it["place"]}"'
        found = [(p, n) for p in pages(repository) for n in _placed_at(repository[p], it['place'])]
        if not found:
            out.append(f'{label} has no place: add a heading or an entry named exactly "{it["place"]}"')
            continue
        imgs = [i for _, node in found for i in node.walk() if i.tag == 'img' and i.attrs.get('data-148-own') == it['mark']]
        if not imgs:
            out.append(f'{label} is not shown there')
            continue
        if all(_hidden(img) for img in imgs):                 # a closed tab or drawer around it is not a failure
            out.append(f'{label} is hidden')
        for img in imgs:
            if not img.attrs.get('alt', '').strip():
                out.append(f'{label} has no alt text')
            path = img.attrs.get('src', '').lstrip('./').lstrip('/')
            body = repository.get(path)
            if not body or not RA.is_envelope(body) or hashlib.sha256(RA.decode(path, body)).hexdigest() != it['sha256']:
                out.append(f'{label}: the file {path!r} is missing or is another picture')
    return list(dict.fromkeys(out))


class PicturesExecutor:
    """Nothing is accepted until every one of the customer's pictures is shown at its place."""

    def __init__(self, inner, items: list[dict], transform=None):
        self._inner, self.items = inner, items
        self.transform = transform          # a build's: what it could not place anywhere is reported, not failed

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from .autonomous_core import AcceptanceFailure, ExecutionReport
        report = self._inner.execute(repository=repository, spec=spec)
        impossible = [i['mark'] for i in getattr(self.transform, 'missing', ())]
        found = problems(repository, [i for i in self.items if i['mark'] not in impossible])
        if not found:
            return report
        return ExecutionReport(False, tuple(report.failures) + tuple(AcceptanceFailure(ACCEPTANCE_ID, f) for f in found),
                               report.build_log)


class Transform:
    """The pictures at their places after generation and after every repair; taken out again for what a model reads."""
    own_section = False

    def __init__(self, inner, items: list[dict]):
        self._inner, self.items = inner, items
        self.missing: list[dict] = []
        self._carried = [RA.CarriedImage(f'148ai-asset://own/{i}', RA.asset_path('own', i, it['mime']), it['data'], it['mime'])
                         for i, it in enumerate(items, 1)]
        for c, it in zip(self._carried, items):
            it['file'] = c.path                                      # fixed names, so a repair cannot move a picture

    def __call__(self, repo):
        repo = self._inner(repo) if self._inner is not None else repo
        out, missing = apply(repo, self.items, own_section=self.own_section)
        self.missing = missing
        return out

    def redact(self, repo):
        out = {p: t for p, t in repo.items() if p != RECORDS and p not in {i['file'] for i in self.items}}
        for path in pages(out):
            out[path] = without_own(out[path])
        inner = getattr(self._inner, 'redact', None)
        return inner(out) if inner else out

    def redact_text(self, text):
        for carried in self._carried:
            text = carried.redact_text(text)
        inner = getattr(self._inner, 'redact_text', None)
        return inner(text) if inner else text

    def __getattr__(self, name):
        if self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


def without_own(source: str) -> str:
    """The page without what the platform added: its albums, and any other picture tag it marked."""
    while True:
        nodes = list(parse(source).walk())
        hit = next((n for n in nodes if 'data-148-own-section' in n.attrs or 'data-148-album' in n.attrs), None) \
            or next((n for n in nodes if n.tag == 'img' and 'data-148-own' in n.attrs), None)
        if hit is None:
            return source
        source = source[:hit.start] + source[hit.end:]
