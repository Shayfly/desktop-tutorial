"""The catalog of any business, read from the customer's own text (owner order 2026-11-29).

A menu, a shop's products, a salon's services, listings, courses, rental items: one shape. categories -> items; an item
has a name, a price ONLY when the customer wrote one (as the customer wrote it: "58 ₪", "מ-120 ₪", "120–180 ₪"), a
description, options (groups such as "פנה/פטוצ'יני לבחירה" or "צבע: שחור/לבן", a choice may carry an extra cost "+5 ₪"),
tags the customer wrote from a closed vocabulary (TAGS) and an optional image. Nothing is invented: a price, an item, an
option or a tag the text does not hold is never on the page. The words "תפריט", "קטלוג", "מחירון", "מוצרים", "שירותים"
... choose the label; nothing here is specific to one trade.

What `parse(text)` reads (deterministic, no model; `text` is facts.customer_text):
  inline    `פסטות: אליו אוליו 58 ₪, רוזה 58 ₪ (פנה/פטוצ'יני לבחירה)`   category, colon, items split by , ; •
  block     `פסטות:` then one item per line (a bullet - • * – or a plain line) until a blank line or the next header
  item      `name [– description] [price] [(options)] [(tags)]`; several prices make variants ("גדול 15 ₪")
  a priceless piece after an item that has a dash description continues that description ("ביצים, עגבניות")
Brief lines of 148AI's own ("Screens:", "Audience:" ...) are never read; "Initial content:" is read without its prefix.

A catalog needs at least two categories holding at least three items between them, and a sign that the customer means
a catalog: one of the words תפריט / קטלוג / מחירון / menu / catalog, or prices on half of the items. Otherwise
`parse(text).catalog` is None and the text stays on the one-page route. Anything the text holds that the pages cannot show
(too many categories, a name longer than a heading) is a PROBLEM, named: the build goes to the old path with that reason,
never a cut name. An empty category is never a page. Two categories of one name are one category.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field

from .. import typography as T

PAGE_SIZE = 24                  # items on one catalog page; a category with more is paged ("pasta.html", "pasta-2.html")
MAX_CATEGORIES = 24
MAX_ITEMS = 400
_H = T.script('hebrew')['heading_max_chars']
TITLE_MAX = min(_H['h1'], _H['h3'])        # a category title is an h1 on its page and an h3 on a card
NAME_MAX = _H['h2']                          # an item's name is an h2 on its category page
CHOICE_MAX = 40
BRIEF_PREFIXES = ('Customer facts', 'Audience:', 'Main action:', 'Screens:', "Page details (the customer's")
INITIAL = 'Initial content:'

# label word -> directory of the catalog's pages
LABELS = {'תפריט': 'menu', 'קטלוג': 'catalog', 'מחירון': 'prices', 'מוצרים': 'products', 'שירותים': 'services',
          'נכסים': 'properties', 'קורסים': 'courses', 'דירות': 'listings', 'טיפולים': 'treatments'}
STRONG = ('תפריט', 'קטלוג', 'מחירון')
_ENGLISH_LABEL = {'menu': 'תפריט', 'catalog': 'קטלוג', 'catalogue': 'קטלוג'}
DEFAULT_LABEL = 'קטלוג'

# the tags a customer may write (canonical text, spellings); the page shows the canonical text
TAGS = {'טבעוני': ('טבעוני', 'טבעונית', 'טבעוניים', 'vegan'), 'צמחוני': ('צמחוני', 'צמחונית', 'vegetarian'),
        'ללא גלוטן': ('ללא גלוטן', 'בלי גלוטן', 'ללא-גלוטן', 'gluten free', 'gluten-free'),
        'חריף': ('חריף', 'חריפה', 'spicy'), 'חדש': ('חדש', 'חדשה', 'חדשים', 'new'),
        'מומלץ': ('מומלץ', 'מומלצת', 'מומלצים', 'המלצת הבית', 'המלצת השף'), 'מבצע': ('מבצע',),
        'עונתי': ('עונתי', 'עונתית'), 'אזל מהמלאי': ('אזל', 'אזל מהמלאי', 'אזלה', 'אזל במלאי', 'out of stock'),
        'בקרוב': ('בקרוב', 'זמין בקרוב')}
CHOOSERS = ('לבחירה', 'לבחירתכם', 'לבחירתך', 'to choose')
_TAG_OF = {s.casefold(): canon for canon, spellings in TAGS.items() for s in spellings}
SOLD_OUT = 'אזל מהמלאי'

_NUM = r'(?:\d[\d,.]*\d|\d)(?!\d|:\d)'        # never the start or the end of a clock time ("09:00")
_CUR = r'(?:₪|\$|ש["״]ח|שקלים|שקל|NIS)'
_SYM = r'[₪$]'
_ONE = r'(?:' + _SYM + r'\s*' + _NUM + r'|' + _NUM + r'\s*' + _CUR + r')'
# a range is ONE price, shown as written: "120–180 ₪", "50 ₪ - 80 ₪", "50 עד 80 ₪", "מ-50 עד 80 ₪", "50-80₪". A spaced
# dash joins two numbers only when the first has its currency too: "חבילה 1 – 250 ₪" is the item "חבילה 1" at 250 ₪.
_RANGE = (r'(?:' + _NUM + r'\s*' + _CUR + r'(?:\s*[–—\-]\s*|\s+עד\s+)(?:' + _SYM + r'\s*)?' + _NUM + r'\s*' + _CUR
          + r'|' + _NUM + r'(?:[–—\-]|\s+עד\s+)(?:' + _SYM + r'\s*)?' + _NUM + r'\s*' + _CUR
          + r'|' + _SYM + r'\s*' + _NUM + r'(?:\s*[–—\-]\s*|\s+עד\s+)' + _SYM + r'?\s*' + _NUM + r')')
PRICE = re.compile(r'(?<![\w:])(?:(?:החל\s+מ|מ)-?\s*|עד\s+)?(?:' + _RANGE + '|' + _ONE + ')', re.I)
# one price token as the fact sheet reads it (facts._PRICE): a range holds two
_TOKEN = re.compile(_SYM + r'\s*' + _NUM + r'|' + _NUM + r'\s*' + _CUR, re.I)
_EXTRA = re.compile(r'^\s*\+\s*(' + PRICE.pattern + r')\s*', re.I)
_DURATION = re.compile(r'^\d+(?:\s*[–\-]\s*\d+)?\s*(?:דקות|דק׳|דק\'|דקה|שעות|שעה|ימים|יום|שבועות|שבוע|חודשים|חודש)$')
_BULLET = re.compile(r'^\s*(?:[-•*–—▪●]|\d{1,2}[.)])\s+')
_SPLIT = re.compile(r'[,،;•|]')
_DASH = re.compile(r'\s[–—-]\s')
_OPT_SPLIT = re.compile(r'\s*(?:/|,|،|\||\sאו\s)\s*')
_HEADER = re.compile(r'^(?P<title>(?:[^:\n]|(?<=\d):(?=\d)){2,80}?)\s*(?:(?<!\d):|:(?!\d))\s*(?P<rest>.*)$')      # a clock's colon is no header's
_FACT_LABEL = re.compile(r'«[^»]+»')
# a header whose title is one of these is the customer's contact or business line, never a category
_NOT_CATEGORY = ('טלפון', 'נייד', 'כתובת', 'מייל', 'אימייל', 'דוא"ל', 'דוא״ל', 'וואטסאפ', 'ווטסאפ', 'whatsapp', 'שעות',
                 'שעות פתיחה', 'שעות פעילות', 'שם העסק', 'שם', 'אתר', 'ביקורות', 'המלצות', 'הערות', 'הערה', 'קהל יעד',
                 'צבעים', 'סגנון', 'עיצוב', 'לוגו', 'phone', 'address', 'email', 'name', 'hours', 'style', 'colors')


class CatalogProblem(ValueError):
    """The text holds a catalog the pages cannot show whole; the build leaves the route by this name."""


def _spans(text: str) -> list[str]:
    return [' '.join(m.group(0).split()) for m in PRICE.finditer(text or '')]


@dataclass(frozen=True)
class Choice:
    text: str
    extra: str | None = None            # "+5 ₪" as the customer wrote it


@dataclass(frozen=True)
class OptionGroup:
    label: str | None                   # "צבע", "לבחירה" ... or None
    choices: tuple[Choice, ...]


@dataclass(frozen=True)
class Item:
    name: str
    price: str | None = None            # the first price as written (also a range or "מ-120 ₪")
    variants: tuple[tuple[str | None, str], ...] = ()      # every price with the words written before it
    desc: str | None = None
    options: tuple[OptionGroup, ...] = ()
    tags: tuple[str, ...] = ()
    meta: tuple[str, ...] = ()          # a duration "45 דקות"
    image: dict | None = None

    @property
    def sold_out(self) -> bool:
        return SOLD_OUT in self.tags

    def prices(self) -> list[str]:
        """Every price the item shows: its own, the extra cost of an option, a price written in an option's words
        ("קטן 10 ₪ / גדול 15 ₪") and one written in the description ("3 ב-10 ₪")."""
        out = [p for _, p in self.variants]
        for g in self.options:
            for c in g.choices:
                if c.extra:
                    out.append(c.extra.lstrip('+ '))
                out += _spans(c.text)
        return out + _spans(self.desc or '')


@dataclass(frozen=True)
class Category:
    title: str
    slug: str
    items: tuple[Item, ...]

    def pages(self) -> list[tuple[str, tuple[Item, ...]]]:
        """[(file name, items)]: PAGE_SIZE items per page; the first is '<slug>.html', then '<slug>-2.html' ..."""
        chunks = [self.items[i:i + PAGE_SIZE] for i in range(0, len(self.items), PAGE_SIZE)]
        return [(f'{self.slug}.html' if n == 0 else f'{self.slug}-{n + 1}.html', chunk) for n, chunk in enumerate(chunks)]


@dataclass(frozen=True)
class Catalog:
    label: str                          # the customer's word: תפריט, קטלוג, מחירון, מוצרים ...
    dir: str                            # 'menu', 'catalog' ... the directory of its pages
    categories: tuple[Category, ...]

    def prices(self) -> set[str]:
        """Every price span the catalog shows (the pieces a sheet price is part of)."""
        return {p for c in self.categories for i in c.items for p in i.prices()}

    def tokens(self) -> set[str]:
        """The single price tokens the pages show (a range holds two): what a price of the customer's sheet is matched
        against whole -- "2 ₪" is not shown by "12 ₪"."""
        return {' '.join(t.group(0).split()) for p in self.prices() for t in _TOKEN.finditer(p)}

    def to_dict(self) -> dict:
        def item(i: Item) -> dict:
            return {'name': i.name, 'variants': [list(v) for v in i.variants], 'desc': i.desc, 'meta': list(i.meta),
                    'options': [{'label': g.label, 'choices': [[c.text, c.extra] for c in g.choices]} for g in i.options],
                    'tags': list(i.tags), 'sold_out': i.sold_out, 'image': i.image}
        return {'label': self.label, 'dir': self.dir,
                'categories': [{'title': c.title, 'slug': c.slug, 'count': len(c.items),
                                'pages': [{'file': f, 'items': [item(i) for i in chunk]} for f, chunk in c.pages()]}
                               for c in self.categories]}


@dataclass
class Result:
    catalog: Catalog | None = None
    problems: list[str] = field(default_factory=list)       # includes 'price_not_read: ...' for a priced piece not read


# ---- slugs ----------------------------------------------------------------------------------------------------------------
# Common words, so that a page of an ordinary business has a readable address (/menu/pasta.html). Any other title -- another
# trade, another language -- gets "c-" and six hex digits of its own text: stable, ASCII, and never a collision of two
# titles (a second one of the same slug takes a number).
WORDS = {'פסטות': 'pasta', 'פיצות': 'pizza', 'מאפים': 'pastries', 'כריכים': 'sandwiches', 'סלטים': 'salads',
         'קינוחים': 'desserts', 'שתייה': 'drinks', 'שתיה': 'drinks', 'משקאות': 'drinks', 'קפה': 'coffee', 'עוגות': 'cakes',
         'ארוחות': 'meals', 'בוקר': 'breakfast', 'צהריים': 'lunch', 'ערב': 'dinner', 'ילדים': 'kids', 'מנות': 'dishes',
         'עיקריות': 'mains', 'ראשונות': 'starters', 'תוספות': 'sides', 'מוצרים': 'products', 'שירותים': 'services',
         'טיפולים': 'treatments', 'נשים': 'women', 'גברים': 'men', 'חשמל': 'electric', 'תאורה': 'lighting', 'כבלים': 'cables',
         'סוללות': 'batteries', 'מטענים': 'chargers', 'דירות': 'apartments', 'משרדים': 'offices', 'קורסים': 'courses',
         'סדנאות': 'workshops', 'השכרה': 'rental', 'חבילות': 'packages', 'מבצעים': 'sales', 'חדשים': 'new'}


PHRASES = {'ארוחות בוקר': 'breakfast', 'ארוחות צהריים': 'lunch', 'ארוחות ערב': 'dinner', 'מנות עיקריות': 'mains',
           'מנות ראשונות': 'starters', 'משקאות חמים': 'hot-drinks', 'משקאות קרים': 'cold-drinks'}


def slug_for(title: str) -> str:
    t = ' '.join(title.split())
    if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 \-_&]*', t):
        s = re.sub(r'[^a-z0-9]+', '-', t.lower()).strip('-')
        return s[:40].strip('-') or 'c-' + hashlib.sha1(t.encode('utf-8')).hexdigest()[:6]
    if t in PHRASES:
        return PHRASES[t]
    words = t.split()
    if words and all(w in WORDS for w in words):
        return '-'.join(WORDS[w] for w in words)
    return 'c-' + hashlib.sha1(t.casefold().encode('utf-8')).hexdigest()[:6]


# ---- reading one item -------------------------------------------------------------------------------------------------------
def _tag_of(part: str) -> str | None:
    return _TAG_OF.get(' '.join(part.split()).casefold().strip('.!'))


def _strip(text: str) -> str:
    return ' '.join(text.split()).strip(' -–—:·/|,،;')


def _group(content: str, tags: list, meta: list, notes: list, options: list, variants: list) -> None:
    """One parenthesised or bracketed group: tags, a duration, an option group -- or a note kept as the customer wrote."""
    g = ' '.join(content.split())
    if not g:
        return
    whole = _tag_of(g)
    if whole:
        tags.append(whole)
        return
    label = None
    m = re.match(r'^([^:/,]{1,20}):\s*(.+)$', g)
    if m:
        label, g = m.group(1).strip(), m.group(2)
    parts = [p for p in _OPT_SPLIT.split(g) if p.strip()]
    if all(_tag_of(p) for p in parts) and parts and label is None:
        tags += [_tag_of(p) for p in parts]
        return
    # a list is tags only when EVERY option is a tag word; "(טונה/טבעוני/חריף)" is a choice of three, never "vegan"
    if len(parts) == 1 and _DURATION.match(parts[0]) and label is None:
        meta.append(parts[0])
        return
    chooser = None
    last = parts[-1] if parts else ''
    for word in ('לבחירה', 'לבחירתכם', 'לבחירתך', 'to choose'):
        if last.endswith(word) and len(last) > len(word):
            parts[-1], chooser = last[:-len(word)].strip(), word
        elif last.strip() == word and len(parts) > 1:
            parts, chooser = parts[:-1], word
    if (len(parts) >= 2 or (parts and chooser) or label) and parts and all(len(p.strip()) <= CHOICE_MAX for p in parts):
        choices = []
        for p in parts:
            p = p.strip()
            extra = None
            em = re.search(r'\+\s*(' + PRICE.pattern + r')', p, re.I)
            if em:
                extra, p = ' '.join(em.group(0).split()), (p[:em.start()] + p[em.end():]).strip(' :-–')
            if p:
                choices.append(Choice(p, extra))
        if choices:
            options.append(OptionGroup(label or chooser, tuple(choices)))
            return
    pm = re.fullmatch(r'(.{0,30}?)\s*(' + PRICE.pattern + r')', g, re.I)
    if pm and label is None and not _OPT_SPLIT.search(g) and '+' not in g:
        variants.append((_strip(pm.group(1)) or None, ' '.join(pm.group(2).split())))
        return
    notes.append(f'({content.strip()})')


def read_item(seg: str, check: bool = True) -> Item | None:
    """One item from its text; None for a piece with no name. Raises CatalogProblem for a name longer than a heading."""
    text = ' '.join(seg.split())
    text = _BULLET.sub('', text)
    text = re.sub(r'^([^:\d()]{1,40}?)\s*:\s+(?=\S)', r'\1 – ', text)       # "אליו: שום ושמן 58 ₪": the name, then its words
    tags, meta, notes, options, grouped = [], [], [], [], []
    for m in re.finditer(r'\(([^()]*)\)|\[([^\[\]]*)\]', text):
        _group(m.group(1) if m.group(1) is not None else m.group(2), tags, meta, notes, options, grouped)
    text = ' '.join(re.sub(r'\([^()]*\)|\[[^\[\]]*\]', ' ', text).split())
    prices = list(PRICE.finditer(text))
    if prices and not text[:prices[0].start()].strip(' -–—:·'):
        # the price first ("12 ₪ אספרסו", "₪16 מקיאטו"): the name is what follows it. Two prices on such a line are
        # not guessed at -- the piece is not read, and the caller reports it.
        if len(prices) > 1 or not text[prices[0].end():].strip(' -–—:·'):
            return None
        text = f'{text[prices[0].end():].strip(" -–—:·")} {prices[0].group(0)}'
        prices = list(PRICE.finditer(text))
    # "+2 ₪ גבינה": a price with a plus before it is an add-on, not another price of the item
    addon = [n for n in range(1, len(prices)) if text[prices[n - 1].end():prices[n].start()].strip() == '+']
    first = prices[0].start() if prices else len(text)
    head = text[:first]
    tail = text[prices[-1].end():] if prices else ''
    desc_bits = []
    dash = _DASH.search(head)
    if dash:
        head, desc_bits = head[:dash.start()], [head[dash.end():]]
    name = _strip(head)
    # "פיצה ב-50 ₪", "ארוחה במחיר 50 ₪": the word that joins the price is not part of the name
    deal = None
    joined = re.sub(r'\s(?:ב|במחיר|מחיר|בסך)$', '', name) if prices and name else name
    if prices and joined != name:
        q = re.match(r'^(.*\S)\s+(\d+)$', joined)
        if q:                                                  # "סופגניה 3 ב-10 ₪": a deal, never a price of one
            joined, deal = q.group(1), f'{q.group(2)} ב-{prices[0].group(0)}'
        name = joined
    variants = []
    for n, m in enumerate(prices):
        if n in addon:
            label = _strip(text[m.end():prices[n + 1].start() if n + 1 < len(prices) else len(text)])
            if n == len(prices) - 1:
                tail = ''
            if label:
                options.append(OptionGroup(None, (Choice(label, '+' + ' '.join(m.group(0).split())),)))
            else:
                desc_bits.append('+' + ' '.join(m.group(0).split()))
            continue
        if n == 0 and deal:
            desc_bits.insert(0, deal)
            continue
        label = None
        if n:
            between = _strip(text[prices[n - 1].end():m.start()])
            label = between or None
        variants.append((label, ' '.join(m.group(0).split())))
    # the words after the last price: a description, or bare tag words ("טבעוני")
    rest = _strip(tail)
    if rest:
        words = rest.split()
        while check and words and _tag_of(words[-1]):
            tags.insert(0, _tag_of(words.pop()))
        rest = ' '.join(words)
        if rest:
            desc_bits.append(rest)
    # tag words written straight after the name of an item with no price ("חדש" at the end)
    nm = name.split()
    while check and len(nm) > 1 and _tag_of(nm[-1]):
        tags.append(_tag_of(nm.pop()))
    name = ' '.join(nm)
    clock = re.search(r'\s(\d{1,2}:\d{2}(?:\s*[–-]\s*\d{1,2}:\d{2})?)$', name)       # "ברנץ שבת 10:00-14:00 80 ₪"
    if clock and len(name) > len(clock.group(0)):
        desc_bits.insert(0, clock.group(1))
        name = name[:clock.start()].strip()
    dur = re.search(r'\s(\d+(?:\s*[–-]\s*\d+)?\s*(?:דקות|דקה|שעות|שעה|ימים|יום))$', name)
    if dur and len(name) > len(dur.group(0)):
        meta.append(' '.join(dur.group(1).split()))
        name = name[:dur.start()].strip()
    if not name:
        return None
    variants += grouped
    if check and len(name) > NAME_MAX:
        raise CatalogProblem(f'item_name_longer_than_a_heading: {name[:30]}')
    desc = _strip(' – '.join(b for b in desc_bits if _strip(b)) + ' ' + ' '.join(notes)) or None
    return Item(name=name, price=variants[0][1] if variants else None, variants=tuple(variants), desc=desc,
                options=tuple(options), tags=tuple(dict.fromkeys(tags)), meta=tuple(meta))


def _split_top(text: str) -> list[str]:
    """Split on , ; • | outside brackets, never inside a number ("1,200 ₪")."""
    out, depth, cur = [], 0, []
    for i, ch in enumerate(text):
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth = max(0, depth - 1)
        if depth == 0 and _SPLIT.match(ch):
            if ch == ',' and 0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit():
                cur.append(ch)
                continue
            out.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append(''.join(cur))
    return [s for s in out if s.strip()]


def _account(seg: str, item: Item | None, lost: list[str]) -> None:
    """Every price written in a piece is on its item, or the piece is recorded (never dropped without a word)."""
    want = Counter(_spans(seg))
    if want and not want <= Counter(item.prices() if item else []):
        lost.append(' '.join(seg.split())[:60])


def _inline_items(rest: str, lost: list[str] | None = None) -> list[Item]:
    lost = [] if lost is None else lost
    items: list[Item] = []
    continuing = False                    # the last item has a dash description: a priceless piece continues it
    for seg in _split_top(rest):
        has_price = bool(PRICE.search(seg))
        if items and continuing and not has_price:
            last, more = items[-1], read_item(seg, check=False)
            if more is not None:
                text = more.name + (f' – {more.desc}' if more.desc else '')
                items[-1] = Item(**{**last.__dict__, 'desc': _strip(f'{last.desc}, {text}' if last.desc else text),
                                    'tags': tuple(dict.fromkeys(last.tags + more.tags)),
                                    'options': last.options + more.options})
            continue
        item = read_item(seg)
        _account(seg, item, lost)
        if item is None:
            continue
        items.append(item)
        continuing = bool(_DASH.search(re.sub(r'\([^()]*\)|\[[^\[\]]*\]', ' ', seg)))
    # "אליו אוליו 58 ₪, רוזה 58 ₪ (פנה/פטוצ'יני לבחירה)": a choice written at the end of a line ("לבחירה") is the line's
    # -- every item of that line without a choice of its own offers it (the owner's example, 2026-11-29)
    if len(items) >= 2 and items[-1].options and items[-1].options[-1].label in CHOOSERS:
        shared = items[-1].options[-1]
        items = [i if i.options else Item(**{**i.__dict__, 'options': (shared,)}) for i in items]
    return items


# ---- reading the text ---------------------------------------------------------------------------------------------------------
def _lines(text: str) -> list[str]:
    out = []
    body = (text or '').split('--- Approved project brief', 1)[0]      # a whole prompt: its request only
    for raw in body.splitlines():
        ln = raw.strip()
        if ln.startswith(INITIAL):
            ln = ln[len(INITIAL):].strip()
        elif ln.startswith(BRIEF_PREFIXES):
            continue
        out.append(ln)
    return out


_DAY = r'(?:יום\s+)?(?:ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת)'
_DAY_EN = r'(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\.?'
_DAYS = re.compile(r'^(?:' + _DAY + r'|' + _DAY_EN + r"|[א-ו][׳'])(?:\s*(?:[–—\-]|עד|ו)\s*(?:" + _DAY + r'|' + _DAY_EN
                   + r"|[א-ו][׳']))*$", re.I)
_DAYS_WORDS = ('ימי חול', 'סוף שבוע', 'סופ"ש', 'סופש', 'ערב שבת', 'ערבי חג', 'חגים', 'ימי חג', 'weekdays', 'weekend')
_TIME = re.compile(r'(?<!\d)\d{1,2}:\d{2}(?!\d)')
_PHONE = re.compile(r'(?<![\d-])(?:\+972[-\s]?|0)\d{1,2}[-\s]?\d{3}[-\s]?\d{4}(?!\d)')
_SENTENCE = re.compile(r'(?<=[.!?…])\s+')
_SECTION_KEYS = ('hero', 'about', 'process', 'faq', 'contact', 'testimonials')     # the page's own sections, never a category


def _is_day(t: str) -> bool:
    t = ' '.join(t.split()).casefold().strip('.')
    return bool(_DAYS.match(t)) or t in _DAYS_WORDS


_HOURS_WORDS = {'ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת', 'יום', 'ימים', 'ימי', 'כל', 'עד', 'ו', 'חול', 'חגים',
                'חג', 'ערב', 'ערבי', 'סוף', 'שבוע', 'מוצ"ש', 'מוצש', 'סופש', 'סופ"ש', 'mon', 'tue', 'tues', 'wed', 'thu', 'thur',
                'thurs', 'fri', 'sat', 'sun', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday',
                'to', 'till', 'until', 'and', 'from', 'daily', 'every', 'day', 'days', 'all', 'weekdays', 'weekend', 'hours'}
_CLOSED = ('סגור', 'סגורה', 'סגורים', 'סגורות', 'פתוח', 'פתוחה', 'פתוחים', 'closed', 'open', '24/7')


def _hours_only(text: str) -> bool:
    """The text holds only times, ranges of numbers, days and "סגור"/"closed" (no price): the value of an hours line.
    A lone number is not hours (R1, 2026-11-29: "הפוך: 14" ended its block and dropped the items after it)."""
    if PRICE.search(text):
        return False
    signal, numbers = False, 0
    for tok in re.split(r'[\s,;/()]+', text.casefold()):
        tok = tok.strip('.:-–—"׳\'')
        if not tok:
            continue
        if re.fullmatch(r'\d{1,2}(?::\d{2})?(?:\s*[-–—]\s*\d{1,2}(?::\d{2})?)*|[-–—\d:]+', tok):
            numbers += any(c.isdigit() for c in tok)        # one bare number is a price or a quantity ("הפוך: 14"), never hours
            signal = signal or bool(re.search(r'\d:\d|\d\s*[-–—]\s*\d', tok))
        elif tok in _CLOSED or tok.lstrip('בלו') in _CLOSED:
            signal = True
        elif tok in _HOURS_WORDS or tok.lstrip('בלו') in _HOURS_WORDS or _DAYS.match(tok):
            continue
        elif re.fullmatch(r"[א-ו][׳']?(?:\s*[-–—]\s*[א-ו][׳']?)*", tok) or re.fullmatch(r"[א-ו][׳']?[-–—][א-ו][׳']?", tok):
            continue
        else:
            return False
    return signal or numbers >= 2          # a clock time, a range, two numbers ("8 עד 22") or a closed/day word; not one number


def _is_fact_line(ln: str) -> bool:
    """The customer's contact, business or hours line ("שם העסק: ...", "טלפון: ...", "ראשון: 09:00–18:00", "א-ה: 8-22",
    "יום ו: סגור"): never a category and never an item. A line whose value is only times, ranges or "closed" is hours
    whatever its label; a line with a price is never a fact line (a phone number is)."""
    body = _BULLET.sub('', ln)
    if _PHONE.search(body) or re.search(r'[\w.+-]+@[\w-]+\.\w', body):
        return True
    if PRICE.search(body):
        return False
    for sentence in _SENTENCE.split(body):
        m = _HEADER.match(sentence)
        if m:
            t = ' '.join(m['title'].split()).casefold()
            rest = m['rest'].strip()
            if t in _NOT_CATEGORY or _is_day(t) or (rest and _hours_only(rest)):
                return True
        elif _hours_only(sentence):
            return True
    return False


def _is_category_title(title: str, priced: bool = False) -> bool:
    """A title is a few words with no sentence end, no day and no clock time outside brackets. The customer's own labels
    ("שם", "טלפון", "עיצוב" ...) are not categories -- unless the line carries prices ("עיצוב: פן 50 ₪, החלקה 300 ₪")."""
    from . import OUTLINE_MAP
    t = ' '.join(title.split())
    bare = re.sub(r'\([^()]*\)', ' ', t)
    if re.search(r'[.!?…]\s+\S', t) or _is_day(t) or _TIME.search(bare):     # a sentence, a day, an hour: not a title
        return False
    if any(t in OUTLINE_MAP[k] for k in _SECTION_KEYS):
        return False
    if not t or (t.casefold() in _NOT_CATEGORY and not priced) or _FACT_LABEL.search(t) or PRICE.search(t) or len(t.split()) > 6:
        return False
    return not _BULLET.match(t)


def _single_item(rest: str) -> bool:
    """`ביצים ברוטב 48 ₪`, `עגבניה, מלפפון, זיתים, פטה 42 ₪`: no price, or one price and it is the last piece's -- one item
    with a description, never a row of items."""
    priced = [bool(PRICE.search(p)) for p in _split_top(rest)]
    return sum(priced) == 0 or (sum(priced) == 1 and priced[-1])


def _items_of_a_block(title: str, after: list[str]) -> bool:
    """`מנות:` followed by `שקשוקה: ביצים ברוטב 48 ₪` lines: the lines are items with a description when each holds ONE
    item and the title is not the catalog's own label ("תפריט:" followed by categories of one item each is a label)."""
    t = ' '.join(title.split()).casefold()
    if t in LABELS or t in _ENGLISH_LABEL or t in STRONG:
        return False
    group = []
    for x in after:
        if not x:
            break
        group.append(x)
    heads = [m for m in (_HEADER.match(x) for x in group) if m and m['rest'].strip()]
    first = _HEADER.match(group[0]) if group else None
    return bool(first and first['rest'].strip()) and all(_single_item(m['rest'].strip()) for m in heads)


_COVER_WORDS = {'אני', 'אנחנו', 'רוצה', 'רוצים', 'אשמח', 'נרצה', 'גם', 'בבקשה', 'שיהיה', 'יהיה', 'יהיו', 'שיהיו', 'לי', 'לנו',
                'עמוד', 'עמודים', 'דף', 'דפים', 'נפרד', 'נפרדים', 'נפרדת', 'נפרדות', 'משלו', 'משלה', 'משלהם', 'משלהן', 'חדש',
                'חדשים', 'כל', 'את', 'של', 'אתר', 'ו', 'i', 'we', 'want', 'would', 'like', 'please', 'a', 'an', 'the', 'separate',
                'page', 'pages', 'for', 'each', 'every', 'of', 'on', 'in', 'its', 'own', 'have', 'has', 'be', 'to', 'there',
                'should', 'all', 'and'}
_COVER_OBJECTS = {'קטגוריה', 'קטגוריות', 'תפריט', 'תפריטים', 'קטלוג', 'מחירון', 'category', 'categories', 'menu', 'catalog',
                  'catalogue'}


def _cover_ok(word: str, allowed) -> bool:
    if word in allowed:
        return True
    return any(k < len(word) and set(word[:k]) <= set('ובשלמהכ') and word[k:] in allowed for k in (1, 2, 3))


def separate_pages_covered(text: str) -> bool:
    """Every request of separate pages in the text is one the catalog's pages answer: "כל קטגוריה בעמוד נפרד", "עמוד
    נפרד לתפריט". A whitelist: the clause must name a category, a menu or a catalog and hold NO other word than the ones
    of asking for a page; any other object ("לצוות", "לכל פיצה", "for events") makes it not covered, and the build stays
    on the old path as on main."""
    from .one_page import _CLAUSE, _separate_pages
    asked = 0
    for clause in _CLAUSE.split(text or ''):
        clause = ' '.join(clause.split())
        if not clause or not _separate_pages(clause):
            continue
        asked += 1
        words = [w.strip("'׳״\"") for w in re.findall(r'[\w\'׳״"]+', clause.casefold())]
        words = [w for w in words if w]
        if not any(_cover_ok(w, _COVER_OBJECTS) for w in words):
            return False
        if not all(_cover_ok(w, _COVER_WORDS | _COVER_OBJECTS) for w in words):
            return False
    return asked > 0


def label_of(text: str) -> tuple[str, str]:
    """(label, directory): the first strong word the customer wrote (תפריט, קטלוג, מחירון), else the first of the others
    (מוצרים, שירותים ...), else the default."""
    low = text or ''
    hits = [(m.start(), m.group(0)) for w in STRONG for m in re.finditer(r'(?<![א-ת])' + w, low)]
    hits += [(m.start(), _ENGLISH_LABEL[m.group(0).lower()]) for m in re.finditer(r'\b(?:menu|catalogu?e)\b', low, re.I)]
    if not hits:
        hits = [(m.start(), m.group(0)) for w in LABELS for m in re.finditer(r'(?<![א-ת])' + w + r'(?![א-ת])', low)]
    label = min(hits)[1] if hits else DEFAULT_LABEL
    return label, LABELS[label]


def parse(text: str) -> Result:
    """The catalog the customer's text holds, or none; problems name what the pages cannot show."""
    lines = _lines(text)
    cats: dict[str, list[Item]] = {}
    titles: dict[str, str] = {}
    current: str | None = None
    block = False                          # the open category takes one item per line
    problems: list[str] = []
    lost: list[str] = []                   # priced pieces that no item holds

    weak: dict[str, str] = {}              # inline categories of one or two items with no price on any -> the line

    def take(title: str, items: list[Item], line: str | None = None) -> None:
        key = ' '.join(title.split()).casefold()
        titles.setdefault(key, ' '.join(title.split()))
        bucket = cats.setdefault(key, [])
        if line is not None and not any(i.prices() for i in items) and len(items) < 3:
            if key not in cats or not cats[key]:
                weak.setdefault(key, line)
        else:
            weak.pop(key, None)
        for it in items:
            if it not in bucket:                 # the same item twice is one; a same name with another description is two
                bucket.append(it)

    try:
        for n, ln in enumerate(lines):
            if not ln:
                block, current = False, None
                continue
            if _is_fact_line(ln):
                block, current = False, None
                continue
            numbered = bool(re.match(r'^\d{1,2}[.)]\s+', ln))
            bullet = bool(_BULLET.match(ln)) and not numbered
            m = None if bullet else _HEADER.match(_BULLET.sub('', ln) if numbered else ln)
            header = bool(m) and _is_category_title(m['title'], bool(PRICE.search(m['rest'])))
            if header and block and current is not None and PRICE.search(m['title'] or ''):
                header = False
            as_item = None
            if header and block and current is not None and m['rest'].strip() and _single_item(m['rest'].strip()):
                # inside a block, "שקשוקה: ביצים ברוטב 48 ₪" is ONE item of the open category (name: description), not a
                # category of one; only a line of two or more items opens a category
                rest = m['rest'].strip()
                as_item = f'{m["title"]} {rest}' if PRICE.match(rest) else f'{m["title"]} – {rest}'
                header = False
            if header:
                rest = m['rest'].strip()
                title = m['title']
                if rest:
                    items = _inline_items(rest, lost)
                    if len(title) > TITLE_MAX:
                        problems.append(f'category_title_longer_than_a_heading: {title[:30]}')
                    elif items:
                        take(title, items, ln)
                    current, block = None, False
                else:
                    nxt = next((x for x in lines[n + 1:] if x), '')
                    if nxt and (_BULLET.match(nxt) or not (_HEADER.match(nxt) and _is_category_title(_HEADER.match(nxt)['title']))
                                or _items_of_a_block(title, lines[n + 1:])):
                        if len(title) > TITLE_MAX:
                            problems.append(f'category_title_longer_than_a_heading: {title[:30]}')
                            current = None
                        else:
                            current, block = title, True
                    else:
                        current, block = None, False       # "תפריט:" -- the label of what follows
                continue
            if current is not None and (bullet or numbered or block):
                seg = as_item or ln
                item = read_item(seg)
                _account(seg, item, lost)
                if item:
                    take(current, [item])
    except CatalogProblem as exc:
        problems.append(str(exc))
    problems += [f'price_not_read: {piece}' for piece in lost]
    if any(i.prices() for k, v in cats.items() if k not in weak for i in v):
        # a catalog whose categories carry prices: "title: words" with no price on most of its pieces is the customer's
        # brief or business line, not a category -- not drawn, named (the build leaves the route by this name)
        for key, line in weak.items():
            cats.pop(key, None)
            problems.append(f'unread_line: {" ".join(line.split())[:60]}')
    categories = {k: v for k, v in cats.items() if v}                       # an empty category is never a page
    total = sum(len(v) for v in categories.values())
    if len(categories) < 2 or total < 3:
        return Result(None, problems)
    priced = sum(1 for v in categories.values() for i in v if i.price)
    label, directory = label_of(text)
    strong = any(w in (text or '') for w in STRONG) or re.search(r'\b(?:menu|catalogu?e)\b', text or '', re.I)
    if not (strong or priced * 2 >= total):
        return Result(None, problems)
    if len(categories) > MAX_CATEGORIES:
        problems.append(f'too_many_categories: {len(categories)}')
    if total > MAX_ITEMS:
        problems.append(f'too_many_items: {total}')
    taken = {'index'}                       # file stems in use, the paged ones too
    out = []
    for key, items in categories.items():
        base = slug_for(titles[key])
        pages = (len(items) + PAGE_SIZE - 1) // PAGE_SIZE
        slug, k = base, 2
        while any(stem in taken for stem in [slug] + [f'{slug}-{p}' for p in range(2, pages + 1)]):
            slug, k = f'{base}-c{k}', k + 1
        taken.update([slug] + [f'{slug}-{p}' for p in range(2, pages + 1)])
        out.append(Category(titles[key], slug, tuple(items)))
    return Result(Catalog(label, directory, tuple(out)), problems)
