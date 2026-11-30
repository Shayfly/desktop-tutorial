"""A small badge or icon is a glyph with a label, never a generated picture (the owner, 2026-11-30).

Production, 2026-11-30 15:51 UTC (bld_0e1609ea, the owner's ice-cream site): the brief said "אייקון טבעוני ללימון-נענע
ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח." -- two small badges. media_pipeline took the word "אייקון" as a request
for the PRODUCT icon, so the capability plan asked the image generator for a required picture whose subject was the
badge's own words; the generator drew strawberries and leaves, the vision check said "lemon is missing", and the build
stopped at "מכינים תמונות ואייקון". A vegan badge is a leaf and a word; nothing about it needs a picture model.

Here, in one place (law 9):
  * product_icon_asked(text): does the customer's own text ask for the PRODUCT's icon or logo (the only icon the image
    generator makes)? The word "אייקון" alone is a UI or badge icon; it asks for the product's only with a qualifier
    ("אייקון לאפליקציה", "אייקון האתר", "אייקון המותג", "app icon", "favicon"). Logo, emblem, mascot and branding words
    are unchanged.
  * badges(text): the badge/icon clauses of the request, each with its label and a glyph hint from a fixed table.
  * prompt_block(text): the instruction that goes to the code generator -- inline SVG (or an icon-set glyph) beside a
    visible text label, no <img> and no generated file.
"""
from __future__ import annotations

import logging
import re

_LOG = logging.getLogger(__name__)

# The words that name an icon, matched as whole words (a Hebrew one-letter prefix allowed), never inside another word.
_ICON_ONLY = re.compile(r'(?<![\w֐-׿])[הובלמכש]{0,2}(?:אייקון(?:ים|ס)?|icons?)(?![\w֐-׿])', re.I)

# What makes an icon the PRODUCT's own: the word after "אייקון" / "icon" names the app, the site or the brand.
_PRODUCT_QUALIFIER = re.compile(
    r'^\s*(?:של\s+|ל|מ|(?:for|of)\s+(?:the\s+|our\s+|my\s+)?)?(?:ה)?(?:אפליקציה|אפליקצייה|אפליקציית|אפ|אתר|מותג|עסק|חברה|מוצר|ראשי|brand|app|site|'
    r'website|product|company|business|main)(?![\w֐-׿])', re.I)
_PRODUCT_BEFORE = re.compile(r'(?:app|application|brand|site|website|product|company)\s*$', re.I)
# brand words that are the product's identity whatever else the text says (these were always generated)
_BRAND_WORDS = ('logo', 'favicon', 'brand identity', 'branding', 'mascot', 'לוגו', 'סמליל', 'מיתוג')

# label words -> the glyph the generator is told to draw as inline SVG. A fixed table: the glyph is a hint, the label is
# the customer's own words.
GLYPHS = (
    (('טבעוני', 'vegan'), 'a leaf'),
    (('צמחוני', 'vegetarian'), 'a leaf in a circle'),
    (('גלוטן', 'gluten'), 'a wheat ear with a diagonal strike'),
    (('כשר', 'kosher'), 'a circle with a check mark'),
    (('חריף', 'spicy'), 'a chili pepper'),
    (('חדש', 'new'), 'a small star'),
    (('אורגני', 'organic'), 'a sprout'),
    (('סוכר', 'sugar'), 'a cube with a diagonal strike'),
    (('אלרג', 'allerg'), 'an exclamation mark in a triangle'),
    (('משלוח', 'delivery'), 'a delivery scooter'),
    (('חלב', 'dairy', 'lactose', 'לקטוז'), 'a milk drop'),
)
DEFAULT_GLYPH = 'a simple shape that fits the label'


def _normal(text: str) -> str:
    return ' '.join((text or '').split())


def customer_text(prompt: str) -> str:
    """The customer's own words: before the approved-brief block (which repeats them in English)."""
    return (prompt or '').split('--- Approved project brief', 1)[0]


def _sentences(text: str):
    for line in text.splitlines():
        for part in re.split(r'(?<=[.!?;])\s+|\s+[-—]\s+', line):
            part = _normal(part)
            if part:
                yield part


def _is_product_icon(sentence: str, match: re.Match) -> bool:
    after = sentence[match.end():]
    before = sentence[:match.start()]
    return bool(_PRODUCT_QUALIFIER.match(after) or _PRODUCT_BEFORE.search(before))


def product_icon_asked(text: str) -> bool:
    """True when the customer asks for the PRODUCT's icon or logo, the one icon the image generator makes."""
    said = customer_text(text)
    low = _normal(said).lower()
    if any(word in low for word in _BRAND_WORDS):
        return True
    for sentence in _sentences(said):
        for match in _ICON_ONLY.finditer(sentence):
            if _is_product_icon(sentence, match):
                return True
    return False


def is_badge_clause(clause: str) -> bool:
    """True when `clause` (text starting at an icon word) asks for a small badge or UI icon, not the product's icon."""
    sentence = _normal(clause)
    match = _ICON_ONLY.match(sentence)            # the clause STARTS at its icon word (generated_images.describe)
    return bool(match) and not _is_product_icon(sentence, match)


def _glyph_for(label: str) -> str:
    low = label.lower()
    for words, glyph in GLYPHS:
        if any(w in low for w in words):
            return glyph
    return DEFAULT_GLYPH


def badges(text: str) -> list[dict]:
    """Every small badge or UI icon the customer asked for: {'label': the customer's words, 'glyph': a hint}. In the
    order of the request, without repeats. The loop is bounded by the request's own sentences."""
    out, seen = [], set()
    for sentence in _sentences(customer_text(text)):
        match = _ICON_ONLY.search(sentence)
        if not match or _is_product_icon(sentence, match):
            continue
        label = sentence[match.end():].strip(' "\'-:,.!?;')
        if not label or label in seen:
            continue
        seen.add(label)
        out.append({'label': label[:120], 'glyph': _glyph_for(label)})
    return out


def prompt_block(text: str) -> str:
    """The instruction for the code generator, '' when the request asks for no badge or icon."""
    found = badges(text)
    if not found:
        return ''
    lines = ['Badges and small icons the customer asked for (148AI, 2026-11-30). Each one is drawn as an INLINE <svg> '
             '(or an icon-set glyph already on the page) placed next to a visible text label in the customer\'s own '
             'words. Never an <img>, never a generated picture, never a placeholder box. The SVG is decorative '
             '(aria-hidden="true") and the label is the accessible name. Keep the glyphs simple, one colour of the '
             'page palette, about 24px.']
    for badge in found:
        lines.append(f'- label "{badge["label"]}": glyph {badge["glyph"]}')
    return '\n'.join(lines)


def install(prompt: str, *, source: str | None = None) -> tuple[str, list[dict]]:
    """The build prompt with the badge instruction added, and the badges (for the evidence). `source`: the text the
    badges are read from, when it is not the prompt itself. Unchanged when the request has no badge. When the customer
    bound badges to items, the binding table follows the instruction (table_block)."""
    found = badges(source if source is not None else prompt)
    if not found:
        return prompt, []
    block = prompt_block(source if source is not None else prompt)
    table = table_block(badge_table(prompt if source is None else source, brief_items(prompt)))
    return f'{prompt}\n\n{block}' + (f'\n\n{table}' if table else ''), found


# ---------------------------------------------------------------------------------------------------------------------
# The per-item badge table (the owner, 2026-11-30, bld_28fdcdc4): "אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל
# הטעמים חוץ מקרמל מלוח" binds each badge to ITEMS. A badge on the wrong item is a wrong dietary claim, so the table goes
# to the generator as a fact and the finished page is compared to it (BadgeTableExecutor); a mismatch fails the build.
# ---------------------------------------------------------------------------------------------------------------------
ACCEPTANCE_ID = 'badge-table'
_LABEL_HEAD = re.compile(r'^(?:(?:ללא|בלי|without|free of)\s+[^\s,]+|[^\s,]+)', re.I)
_EXCEPT = re.compile(r'\s+(?:חוץ\s+מ|מלבד\s*|פרט\s+ל|except(?:\s+for)?\s+|but\s+not\s+)(.+)$', re.I)
_FOR_ALL = re.compile(r'^(?:ל?כל(?:\s|$)|לכולם|לכולן|(?:for\s+)?(?:all|every)\b)', re.I)
_PREFIX = '[הובלמכש]{0,3}'
_SPLIT_ITEMS = re.compile(r'\s*(?:,|\sו(?=\S)|\sand\s|\s&\s)\s*')
_BOUNDARY = ('html', 'body', 'main', 'section', 'ul', 'ol', 'table', 'tbody', 'nav', 'header', 'footer', 'form')


def _fold(text: str) -> str:
    """Case, hyphens and white space folded: a label is found whether the page writes "ללא גלוטן" or "ללא-גלוטן"."""
    return ' '.join(re.sub(r'[-־–—_]+', ' ', (text or '').lower()).split())


def _mentions(item: str, text: str) -> bool:
    """The item is named in `text`: whole word, with the Hebrew one-to-three letter prefix ("ללימון-נענע", "ולתות")."""
    return bool(re.search(r'(?<![\w֐-׿])' + _PREFIX + re.escape(_fold(item)) + r'(?![\w֐-׿])', _fold(text)))


def _names(text: str) -> list[str]:
    return [p.strip(' "\'.') for p in _SPLIT_ITEMS.split(text.strip()) if p.strip(' "\'.')]


def _strip_prefix(name: str) -> str:
    m = re.match(r'^(?:ול|ל|ו)(?=\S{2})', name)
    return name[m.end():] if m else name


def brief_items(source: str) -> tuple[str, ...]:
    """The items the approved brief lists (capability_planner._brief_items, the same reader the per-item pictures use).
    () when the brief lists none."""
    from .capability_planner import _brief_items
    return tuple(_brief_items(source or ''))


def badge_table(text: str, items: tuple[str, ...] | None = None) -> dict:
    """The binding table of badges to items, from the customer's own words. `items`: every item of the page (the brief's
    list; read from `text` when None).

      {'rules':  [{'label', 'scope': 'items'|'all', 'items': [...], 'except': [...]}],
       'items':  the universe (may be empty),
       'rows':   [{'item', 'badges': [labels it must show], 'forbidden': [labels it must NOT show]}],
       'complete': True when the universe is known, so every item has a row}

    A badge with no item named ("אייקון טבעוני" alone) binds to nothing and is not in the table. "for all except Y" is
    every item of the universe but Y; an explicit list ("ללימון-נענע ולתות") is exactly those items, and the badge
    is forbidden on every other item (a dietary claim the customer did not make). The loops are bounded by the
    request's sentences and by the brief's items."""
    universe = tuple(items) if items is not None else brief_items(text)
    rules = []
    for badge in badges(text):
        label_text = badge['label']
        head = _LABEL_HEAD.match(label_text)
        if not head:
            continue
        label, rest = head.group(0), label_text[head.end():].strip()
        excepted: list[str] = []
        found = _EXCEPT.search(' ' + rest)
        if found:
            excepted = [_strip_prefix(n) for n in _names(found.group(1))]
            rest = (' ' + rest)[:found.start()].strip()
        if _FOR_ALL.match(rest):
            scope, named = 'all', []
        elif rest:
            scope, named = 'items', [_strip_prefix(n) for n in _names(rest)]
        else:
            continue                                   # no item named: nothing to bind
        if universe:
            named = [i for i in universe if _mentions(i, rest)] or named
            excepted = [i for i in universe if any(_mentions(i, e) or _fold(e) in _fold(i) for e in excepted)] or excepted
        if scope == 'items' and not named:
            continue
        rules.append({'label': label.strip(), 'scope': scope, 'items': named, 'except': excepted,
                      'said': label_text})
    labels = list(dict.fromkeys(r['label'] for r in rules))
    names = list(universe) if universe else list(dict.fromkeys(i for r in rules for i in r['items'] + r['except']))
    rows = []
    for item in names:
        shows = [r['label'] for r in rules if (item in r['items'] if r['scope'] == 'items' else
                                               item not in r['except'] and bool(universe))]
        row = {'item': item, 'badges': list(dict.fromkeys(shows))}
        row['forbidden'] = [l for l in labels if l not in row['badges']
                            and (bool(universe) or any(item in r['except'] for r in rules if r['label'] == l))]
        rows.append(row)
    return {'rules': rules, 'items': list(universe), 'rows': rows, 'complete': bool(universe)}


def table_block(table: dict) -> str:
    """The table as a fact for the code generator ('' when the customer bound no badge to an item)."""
    if not table.get('rows'):
        return ''
    lines = ['Badge table (binding, read by 148AI from the customer\'s own words; the finished page is compared to it and '
             'a wrong badge fails the build). A badge on the wrong item is a wrong dietary claim:']
    for row in table['rows']:
        shows = ', '.join(f'"{b}"' for b in row['badges']) or 'no badge'
        line = f'- {row["item"]}: {shows}'
        if row['forbidden']:
            line += '; must NOT show ' + ', '.join(f'"{b}"' for b in row['forbidden'])
        lines.append(line)
    lines.append('Each badge sits INSIDE the card of its item, as an inline SVG next to its visible label text, written '
                 'exactly as above. Never show a badge on an item the table does not list for it, and never add a badge the '
                 'table does not contain.')
    if not table.get('complete'):
        lines.append('The list of items was not given, so only the items above are bound. For the other items the '
                     "customer's own words rule:")
        for rule in table['rules']:
            lines.append(f'- badge "{rule["label"]}": "{rule["said"]}"'
                         + (' (only on the items it names; on no other item)' if rule['scope'] == 'items' else ''))
    return '\n'.join(lines)


# ---- the finished page against the table: a small tree of the page's HTML, the card of each item, the labels it shows

from html.parser import HTMLParser

_VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}


class _Node:
    __slots__ = ('tag', 'attrs', 'children', 'parent', 'own', '_text')

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children, self.own, self._text = tag, attrs, parent, [], [], None

    def text(self) -> str:
        if self._text is None:
            said = [self.attrs.get(k, '') for k in ('aria-label', 'title', 'alt', 'data-badge') if self.attrs.get(k)]
            parts = said + self.own + [c.text() for c in self.children]
            self._text = ' '.join(parts)
        return self._text


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node('#root', {}, None)
        self.cur = self.root
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, {k: (v or '') for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if tag not in _VOID:
            self.cur = node

    def handle_endtag(self, tag):
        node = self.cur
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is not self.root:
            self.cur = node.parent

    def handle_data(self, data):
        if self.cur.tag not in ('script', 'style') and data.strip():
            self.cur.own.append(data)


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def _cards(root: _Node, item: str, others: list[str]) -> list[_Node]:
    """The card of each place the page names `item`: the deepest element that names it, lifted until its parent holds
    another item, is a boundary of the page, or the element has same-looking siblings (one card of a repeated list)."""
    every = [item] + others

    def names(node, what):
        """`node` names `what`, not as part of a longer item ("תות" inside "תות שדה")."""
        text = _fold(node.text())
        for o in every:
            if _fold(what) in _fold(o) and _fold(o) != _fold(what):
                text = text.replace(_fold(o), ' ')
        return _mentions(what, text)

    out = []
    for node in _walk(root):
        if node.tag in ('script', 'style', 'head', '#root') or not names(node, item):
            continue
        if any(names(c, item) for c in node.children):
            continue
        card = node
        while card.parent is not None and card.parent.tag not in _BOUNDARY + ('#root',):
            siblings = [s for s in card.parent.children if s is not card and s.tag == card.tag
                        and s.attrs.get('class') == card.attrs.get('class')]
            if siblings or any(names(card.parent, o) for o in others):
                break
            card = card.parent
        out.append(card)
    return out


def check_page(pages: list[tuple[str, str]], table: dict, sources: list[tuple[str, str]] | None = None) -> dict:
    """Compare the table to the finished page. {'problems': [text], 'checked': [...rows...], 'not_checked': [item]}.
    A problem is a wrong badge on an item, a badge missing from its item, or an item the page does not show at all. An
    item the HTML does not show but a script file names (its cards are built in the browser) is `not_checked`, said in
    the evidence and the log -- never a silent pass."""
    problems, checked, not_checked = [], [], []
    trees = []
    for path, html in pages:
        tree = _Tree()
        tree.feed(html)
        trees.append((path, tree.root))
    every = [r['item'] for r in table['rows']] + list(table.get('items') or ())
    for row in table['rows']:
        others = [o for o in dict.fromkeys(every) if _fold(o) != _fold(row['item'])]
        cards = [c for _, root in trees for c in _cards(root, row['item'], others)]
        if not cards:
            if any(_mentions(row['item'], text) for _, text in (sources or ())):
                not_checked.append(row['item'])
                continue
            problems.append(f'Badge table: the item "{row["item"]}" is not on the page, so its badges '
                            f'{row["badges"] or "(none)"} cannot be shown. Show every item of the request.')
            continue
        shown = {l for l in row['badges'] + row['forbidden'] if any(_fold(l) in _fold(c.text()) for c in cards)}
        for label in row['forbidden']:
            if label in shown:
                problems.append(f'Badge table: "{row["item"]}" shows the badge "{label}" but the customer did not ask for '
                                f'it on this item (a wrong claim). Remove the "{label}" badge from the card of '
                                f'"{row["item"]}".')
        for label in row['badges']:
            if label not in shown:
                problems.append(f'Badge table: "{row["item"]}" must show the badge "{label}" (inline SVG with the visible '
                                f'text "{label}" inside its card) and does not.')
        checked.append({'item': row['item'], 'cards': len(cards), 'shown': sorted(shown)})
    return {'problems': problems, 'checked': checked, 'not_checked': not_checked}


class BadgeTableExecutor:
    """Wraps the engine's executor: after it runs, the generated page is compared to the badge table and every mismatch
    is an acceptance failure (repair rounds, then a failed build; never a silent pass)."""

    def __init__(self, inner, table: dict):
        self._inner, self.table, self.last = inner, table, None

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from .autonomous_core import AcceptanceFailure, ExecutionReport
        from .skill_units.gate import pages, sources_of
        report = self._inner.execute(repository=repository, spec=spec)
        self.last = check_page(pages(repository), self.table, sources_of(repository))
        if self.last['not_checked']:
            _LOG.warning('BADGE_TABLE_NOT_CHECKED items=%s: the page builds them in the browser', self.last['not_checked'])
        if not self.last['problems']:
            return report
        return ExecutionReport(False, tuple(report.failures) + tuple(
            AcceptanceFailure(ACCEPTANCE_ID, p) for p in self.last['problems']), report.build_log)


def install_acceptance(engine, table: dict) -> bool:
    """Put the badge-table check on the engine's executor. False (nothing installed) when the table binds no badge."""
    if not table.get('rows'):
        return False
    core = getattr(engine, 'core', engine)
    core.badge_checker = core.executor = BadgeTableExecutor(core.executor, table)
    core.badge_table = table
    return True
