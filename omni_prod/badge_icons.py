"""A small badge or icon is a glyph with a label, never a generated picture (the owner, 2026-11-30).

Production, 2026-11-30 15:51 UTC (bld_0e1609ea, the owner's ice-cream site): the brief said "אייקון טבעוני ללימון-נענע
ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח." -- two small badges. media_pipeline took the word "אייקון" as a request
for the PRODUCT icon, so the capability plan asked the image generator for a required picture whose subject was the
badge's own words; the generator drew strawberries and leaves, the vision check said "lemon is missing", and the build
stopped at "מכינים תמונות ואייקון". A vegan badge is a leaf and a word; nothing about it needs a picture model.

The owner's words (2026-11-30, chat): "לוגו" / "logo" is the business logo. "אייקון" / "icon" on its own, or "אייקון ל<business>",
is an app-style icon derived from that logo -- the square icon of the logo kit, used for the favicon and the app icon; it is
NOT a separate generated picture and NOT a badge. "אייקון" beside a dietary or attribute label (טבעוני, ללא גלוטן, חריף, כשר)
is a text badge.

A known platform or brand beside an icon word ("אייקון וואטסאפ", "facebook icon", "instagram icon") is the platform's own
ready-made icon, as a button or a link ("a WhatsApp button" instead of the text "contact us on WhatsApp"): never a generated
picture, never the business's icon kit, never a text badge (platform_icons).

Here, in one place (law 9):
  * logo_asked(text): the customer asks for a LOGO (logo, emblem, mascot, branding words): the only request the image
    generator serves for the identity of the business.
  * icon_kit_asked(text) / icon_from_logo(text): the customer asks for the app-style icon (an icon word on its own, or in a
    sentence that names the app, the site, the shop or the brand; or a favicon). It is served from the logo kit: the uploaded
    logo, or the brand logo capability (claude/brand-logo, not merged yet). Nothing is generated for it; the build says
    where it comes from.
  * badges(text): the badge/icon clauses of the request, each with its label and a glyph hint from a fixed table.
  * prompt_block(text): the instructions that go to the code generator -- inline SVG beside a visible text label for a badge;
    the logo as the favicon and app icon for the icon, no <img> of a generated picture.
"""
from __future__ import annotations

import logging
import re

_HE = r'֐-׿'
_WORD_BEFORE = rf'(?<![\w{_HE}])'
_WORD_AFTER = rf'(?![\w{_HE}])'
_PREFIX = r'[הובלמכש]{0,2}'

_LOG = logging.getLogger(__name__)

# The words that name an icon, matched as whole words (a Hebrew one-letter prefix allowed), never inside another word.
_ICON_ONLY = re.compile(rf'{_WORD_BEFORE}{_PREFIX}(?:אייקון|אייקונ(?:ים|ות|ס)|icons?){_WORD_AFTER}', re.I)

# The product, said in the same sentence as the icon word: an app, a site, a shop, a brand, a company.
_PRODUCT_WORDS = re.compile(
    rf'{_WORD_BEFORE}(?:{_PREFIX}(?:אפליקציה|אפליקציית|אפליקציות|אתר|אתרים|חנות|חנויות|מותג|מותגים|עסק|עסקים|חברה|חברות)'
    rf'|apps?|applications?|sites?|websites?|shops?|stores?|brands?|compan(?:y|ies)|business(?:es)?){_WORD_AFTER}', re.I)
# the business LOGO, whatever else the text says (these were always generated); whole words
_BRAND_WORDS = re.compile(
    rf'{_WORD_BEFORE}(?:{_PREFIX}(?:לוגו(?:אים|ים|ס)?|סמליל(?:ים)?|מיתוג)|logos?|logotypes?|logomarks?|wordmarks?|mascots?'
    rf'|branding|brand identity){_WORD_AFTER}', re.I)
# the favicon is the logo kit's square icon too
_FAVICON = re.compile(rf'{_WORD_BEFORE}favicons?{_WORD_AFTER}', re.I)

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
# "new" and "חדש" also describe the site ("אייקון לאתר החדש"), so they never decide that an icon is a badge
_AMBIGUOUS = ('חדש', 'new', 'משלוח', 'delivery')
_LABEL_WINDOW = 3          # a badge label is one of the first three words after the icon word


def _normal(text: str) -> str:
    return ' '.join((text or '').split())


def customer_text(prompt: str) -> str:
    """The customer's own words: before the approved-brief block (which repeats them in English)."""
    return (prompt or '').split('--- Approved project brief', 1)[0]


_BREAK = re.compile(r'(?<=[.!?;])\s+|\n|\s+[-—]\s+')


def _spans(text: str):
    """(start, end) of every sentence of `text`: a full stop, a line break or a dash ends one."""
    start = 0
    for sep in _BREAK.finditer(text):
        if sep.start() > start:
            yield start, sep.start()
        start = sep.end()
    if start < len(text):
        yield start, len(text)


def _sentences(text: str):
    for start, end in _spans(text):
        part = _normal(text[start:end])
        if part:
            yield part


def _has_word(low: str, word: str) -> bool:
    if word.isascii():
        return re.search(rf'\b{re.escape(word)}', low) is not None
    return word in low


def _label_follows(sentence: str, match: re.Match) -> bool:
    """A badge label (vegan, gluten, kosher...) among the first words after the icon word, or just before it ("a vegan
    icon"), inside the icon's OWN clause: the window stops at the neighbouring icon word, and on the after side at the
    first product word -- a label inside a product noun ("אייקון לחנות סוכריות") is not the icon's label."""
    return _left_label(sentence, match) is not None or _right_has_label(sentence, match)


def _is_label_word_in(words: list[str]) -> bool:
    near = ' '.join(words).lower()
    return any(_has_word(near, w) for names, _ in GLYPHS for w in names if w not in _AMBIGUOUS)


def _right_has_label(sentence: str, match: re.Match) -> bool:
    right = _own_clause(sentence, match)
    product = _PRODUCT_WORDS.search(right)
    if product:
        right = right[:product.start()]
    return _is_label_word_in(right.split()[:_LABEL_WINDOW])


def _left_label(sentence: str, match: re.Match) -> str | None:
    """The label written BEFORE the icon word ("a vegan icon"): the words from the label word up to the icon, inside the
    icon's own clause (after the previous icon word and the last comma)."""
    previous = [m for m in _ICON_ONLY.finditer(sentence) if m.end() <= match.start()]
    left = sentence[(previous[-1].end() if previous else 0):match.start()]
    words = re.split(r'[,;]', left)[-1].split()[-_LABEL_WINDOW:]
    for i in range(len(words)):
        if _is_label_word_in(words[i:i + 1]):
            return ' '.join(words[i:])
    return None


# Known platforms: (Simple Icons slug, the platform's own name, the words the customer uses). The glyph is the platform's
# own, from Simple Icons (CC0 code); the trademarks stay the platforms' own and are used only to link to them.
PLATFORMS = (
    ('whatsapp', 'WhatsApp', ('וואטסאפ', 'ווטסאפ', 'וואצאפ', 'ווצאפ', 'whatsapp', 'whats app')),
    ('facebook', 'Facebook', ('פייסבוק', 'פיסבוק', 'facebook')),
    ('instagram', 'Instagram', ('אינסטגרם', 'אינסטה', 'instagram')),
    ('tiktok', 'TikTok', ('טיקטוק', 'טיק טוק', 'tiktok', 'tik tok')),
    ('youtube', 'YouTube', ('יוטיוב', 'youtube')),
    ('x', 'X', ('טוויטר', 'twitter')),
    ('linkedin', 'LinkedIn', ('לינקדאין', 'לינקדין', 'linkedin')),
    ('telegram', 'Telegram', ('טלגרם', 'telegram')),
    ('waze', 'Waze', ('ווייז', 'וויז', 'waze')),
    ('googlemaps', 'Google Maps', ('גוגל מפות', 'גוגל מפה', 'google maps')),
)
_X_ALONE = re.compile(rf'{_WORD_BEFORE}X{_WORD_AFTER}')           # "X icon": the capital letter only, as a word of its own


def _platform_in(words: list[str]):
    near = ' '.join(words)
    low = near.lower()
    for slug, name, aliases in PLATFORMS:
        if any((a in low) if not a.isascii() else re.search(rf'{_WORD_BEFORE}(?:[הובלמכש]-?)?{re.escape(a)}{_WORD_AFTER}', low)
               for a in aliases):
            return slug, name
    if _X_ALONE.search(near):
        return 'x', 'X'
    return None


def _platform_of(sentence: str, match: re.Match):
    """(slug, name) of the platform this icon word is about: named just before it ("facebook icon") or in the first words
    after it ("אייקון וואטסאפ ליד הטלפון"), inside its own clause (the window stops at the neighbouring icon word)."""
    previous = [m for m in _ICON_ONLY.finditer(sentence) if m.end() <= match.start()]
    left = sentence[(previous[-1].end() if previous else 0):match.start()]
    left_words = re.split(r'[,;]', left)[-1].split()[-_LABEL_WINDOW:]
    right_words = _own_clause(sentence, match).split()[:_LABEL_WINDOW]
    # before the icon word only an English name counts ("facebook icon"); a Hebrew name between two icon words belongs to
    # the icon before it ("אייקון וואטסאפ ואייקון טבעוני")
    return _platform_in([w for w in left_words if w.isascii()]) or _platform_in(right_words)


def platform_icons(text: str) -> list[dict]:
    """The platform icons the customer asked for, in the order of the request, one per platform:
    {'platform': slug, 'name', 'source': 'simple-icons'}. Rendered as an accessible link button, never generated."""
    out, seen = [], set()
    for sentence in _sentences(customer_text(text)):
        for match in _ICON_ONLY.finditer(sentence):
            found = _platform_of(sentence, match)
            if found and found[0] not in seen:
                seen.add(found[0])
                out.append({'platform': found[0], 'name': found[1], 'source': 'simple-icons'})
    return out


def _is_product_icon(sentence: str, match: re.Match) -> bool:
    """The app-style icon: an icon word on its own, or in a sentence that names the product; never one with a label, and
    never a platform's icon."""
    if _platform_of(sentence, match) or _label_follows(sentence, match):
        return False
    own = _own_clause(sentence, match).strip(' ,.;:!?-')
    return not own or _PRODUCT_WORDS.search(sentence) is not None


def _own_clause(sentence: str, match: re.Match) -> str:
    """What follows the icon word and belongs to it: up to the next icon word or a logo word ("אייקון ולוגו כחול")."""
    end = len(sentence)
    following = _ICON_ONLY.search(sentence, match.end())
    if following:
        end = following.start()
    logo = _BRAND_WORDS.search(sentence, match.end())
    if logo:
        end = min(end, logo.start())
    return sentence[match.end():end]


def logo_asked(text: str) -> bool:
    """True when the customer asks for the business LOGO (or its emblem, mascot, branding): the image generator's job."""
    return _BRAND_WORDS.search(customer_text(text)) is not None


def icon_kit_asked(text: str) -> bool:
    """True when the customer asks for the app-style icon (or a favicon): served from the logo kit, never generated."""
    said = customer_text(text)
    if _FAVICON.search(said):
        return True
    for sentence in _sentences(said):
        for match in _ICON_ONLY.finditer(sentence):
            if _is_product_icon(sentence, match):
                return True
    return False


UPLOADED_LOGO = 'Uploaded logo attachment:'


def icon_from_logo(text: str) -> dict | None:
    """What the build records for the app-style icon: where it comes from. None when none was asked. The brand logo
    capability (claude/brand-logo) is not merged: without an uploaded logo the icon is marked as awaiting it, and no
    standalone picture is generated."""
    if not icon_kit_asked(text):
        return None
    if UPLOADED_LOGO in (text or ''):
        return {'source': 'uploaded_logo', 'status': 'from_uploaded_logo', 'generated': False}
    return {'source': 'brand_logo', 'status': 'awaiting_brand_logo_capability', 'generated': False}


def _glyph_for(label: str) -> str:
    low = label.lower()
    for words, glyph in GLYPHS:
        if any(_has_word(low, w) for w in words):
            return glyph
    return DEFAULT_GLYPH


def badges(text: str) -> list[dict]:
    """Every small badge or UI icon the customer asked for: {'label': the customer's words, 'glyph': a hint}. In the
    order of the request, without repeats; two icon words in one sentence are two badges. The loop is bounded by the
    request's own sentences and the icon words in them."""
    out, seen = [], set()
    for sentence in _sentences(customer_text(text)):
        found = list(_ICON_ONLY.finditer(sentence))
        for i, match in enumerate(found):
            if _platform_of(sentence, match) or _is_product_icon(sentence, match):
                continue
            label = _own_clause(sentence, match).strip(' "\'-:,.!?;')
            left = _left_label(sentence, match)
            if left and not _right_has_label(sentence, match):      # "a vegan icon on the menu": the label is before it
                label = left
            label = re.sub(r'^של\s+', '', label)
            if not label or label in seen:
                continue
            seen.add(label)
            out.append({'label': label[:120], 'glyph': _glyph_for(label)})
    return out


def prompt_block(text: str) -> str:
    """The instructions for the code generator, '' when the request asks for no badge and no app-style icon."""
    lines = []
    found = badges(text)
    if found:
        lines += ['Badges and small icons the customer asked for (148AI, 2026-11-30). Each one is drawn as an INLINE <svg> '
                  '(or an icon-set glyph already on the page) placed next to a visible text label in the customer\'s own '
                  'words. Never an <img>, never a generated picture, never a placeholder box. The SVG is decorative '
                  '(aria-hidden="true") and the label is the accessible name. Keep the glyphs simple, one colour of the '
                  'page palette, about 24px.']
        lines += [f'- label "{badge["label"]}": glyph {badge["glyph"]}' for badge in found]
    platforms = platform_icons(text)
    if platforms:
        lines.append('Platform icons the customer asked for (148AI, 2026-11-30): each is the platform\'s OWN ready-made icon as '
                     'an accessible link button -- e.g. a WhatsApp button instead of the text "contact us on WhatsApp". Inline '
                     'the official glyph from Simple Icons (CC0) with the slug below; <a> with the address the customer gave '
                     '(phone, page, profile; never an invented one), aria-label="<platform name>" and a visible text label '
                     'where the customer\'s words need it. Never a generated picture, never the business\'s own icon, never '
                     'a text badge. The trademarks are the platforms\' own and are used only to link to them. The platform itself puts the '
                     'official glyph inside each such link after you write it (and replaces any picture or drawing you put '
                     'there) and checks that the link has its aria-label: write the link, do not draw the icon.')
        lines += [f'- platform "{p["name"]}": Simple Icons slug "{p["platform"]}"' for p in platforms]
    icon = icon_from_logo(text)
    if icon:
        lines.append('App icon and favicon the customer asked for (148AI, 2026-11-30): it is the square icon of the '
                     'business LOGO, not a separate picture. Use the logo of the page (the uploaded logo, when there is '
                     'one) for <link rel="icon"> and the app icon. Do NOT generate, draw or invent another picture for it.')
    return '\n'.join(lines)


def install(prompt: str, *, source: str | None = None) -> tuple[str, list[dict], dict | None, list[dict]]:
    """The build prompt with the badge, icon and platform-icon instructions added; the badges, the icon's origin and the
    platform icons (for the evidence). `source`: the text they are read from, when it is not the prompt itself. Unchanged
    when the request has none of them. When the customer bound badges to items, the binding table follows the
    instruction (table_block)."""
    text = source if source is not None else prompt
    block = prompt_block(text)
    if not block:
        return prompt, [], None, []
    found = badges(text)
    table = table_block(badge_table(prompt if source is None else source, brief_items(prompt))) if found else ''
    return f'{prompt}\n\n{block}' + (f'\n\n{table}' if table else ''), found, icon_from_logo(text), platform_icons(text)


# ---------------------------------------------------------------------------------------------------------------------
# The per-item badge table (the owner, 2026-11-30, bld_28fdcdc4): "אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל
# הטעמים חוץ מקרמל מלוח" binds each badge to ITEMS. A badge on the wrong item is a wrong dietary claim, so the table goes
# to the generator as a fact and the finished page is compared to it (BadgeTableExecutor); a mismatch fails the build.
# ---------------------------------------------------------------------------------------------------------------------
ACCEPTANCE_ID = 'badge-table'
_LABEL_HEAD = re.compile(r'^(?:(?:ללא|בלי|without|free of)\s+[^\s,]+|[^\s,]+)', re.I)
_BRACKETED_LABEL = re.compile(r'^\s*[(\[{]([^()\[\]{}]*)[)\]}](.*)$', re.S)     # "(טבעוני) ללימון..." -> label, the rest
_ICONS_LIST = re.compile(r'(?:אייקונים|איקונים|סמלים|icons)\s*:\s*', re.I)    # "עם אייקונים: A, B, C"


def _depicted_list(text: str, label_text: str) -> bool:
    """The label is the list after a plural icon word and a colon in the customer's words ("אייקונים: A, B, C")."""
    head = label_text[:30]
    return any(customer_text(text)[m.end():m.end() + len(head)] == head for m in _ICONS_LIST.finditer(customer_text(text)))
_EXCEPT = re.compile(r'\s+(?:חוץ\s+מ|מלבד\s*|פרט\s+ל|except(?:\s+for)?\s+|but\s+not\s+)(.+)$', re.I)
_FOR_ALL = re.compile(r'^(?:ל?כל(?:\s|$)|לכולם|לכולן|(?:for\s+)?(?:all|every)\b)', re.I)
_ITEM_PREFIX = '[הובלמכש]{0,3}'
_SPLIT_ITEMS = re.compile(r'\s*(?:,|\sו(?=\S)|\sand\s|\s&\s)\s*')
_BOUNDARY = ('html', 'body', 'main', 'section', 'ul', 'ol', 'table', 'tbody', 'nav', 'header', 'footer', 'form')


def _fold(text: str) -> str:
    """Case, hyphens and white space folded: a label is found whether the page writes "ללא גלוטן" or "ללא-גלוטן"."""
    return ' '.join(re.sub(r'[-־–—_]+', ' ', (text or '').lower()).split())


def _mentions(item: str, text: str) -> bool:
    """The item is named in `text`: whole word, with the Hebrew one-to-three letter prefix ("ללימון-נענע", "ולתות")."""
    return bool(re.search(r'(?<![\w֐-׿])' + _ITEM_PREFIX + re.escape(_fold(item)) + r'(?![\w֐-׿])', _fold(text)))


def _names(text: str) -> list[str]:
    return [p.strip(' "\'.') for p in _SPLIT_ITEMS.split(text.strip()) if p.strip(' "\'.')]


def _strip_prefix(name: str) -> str:
    m = re.match(r'^(?:ול|ל|ו)(?=\S{2})', name)
    return name[m.end():] if m else name


def brief_items(source: str) -> tuple[str, ...]:
    """The items the approved brief lists (capability_planner._brief_items, the same reader the per-item pictures use).
    () when the brief lists none."""
    from .capability_planner import _brief_items
    return tuple(_brief_items(source or '', menu=False))     # the labelled lists only: the badge table's universe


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
    source_text = text
    rules = []
    for badge in badges(text):
        label_text = badge['label']
        bracketed = _BRACKETED_LABEL.match(label_text)
        if bracketed:
            # "אייקון (טבעוני) ללימון-נענע ולתות": the brackets hold the badge's label and the items follow; the brackets
            # go, the rule stays (review of 81476d27, N1: skipping it lost the vegan binding). Brackets with nothing after
            # them -- "שלושה שלבים עם אייקונים (שיחת היכרות, תוכנית אישית, ליווי שבועי)", production 2026-12-02 bld_898aa3a7,
            # where "(שיחת" became a badge and "יווי שבועי)" an item for six repair rounds -- name no item: nothing binds.
            label, rest = bracketed.group(1).strip(), bracketed.group(2).strip()
        else:
            head = _LABEL_HEAD.match(label_text)
            if not head:
                continue
            label, rest = head.group(0), label_text[head.end():].strip()
        if not label:
            continue
        excepted: list[str] = []
        found = _EXCEPT.search(' ' + rest)
        if found:
            excepted = [_strip_prefix(n) for n in _names(found.group(1))]
            rest = (' ' + rest)[:found.start()].strip()
        if _FOR_ALL.match(rest):
            scope, named = 'all', []
        elif rest and _depicted_list(source_text, label_text):
            # "שלוש נקודות עם אייקונים: פולי קפה מגידול אחראי, אפייה יומית, אינטרנט ופינות עבודה" (production 2026-12-02,
            # bld_d3f15032): the plural icon word, a colon and a list -- what each icon depicts, like the bracketed list
            # above, not "a badge, and the items that carry it" (the first fix still read "פולי" as a badge on four items)
            continue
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


def binds(table: dict) -> bool:
    """The table binds a badge to an item: it has rows (the page's items) AND a rule. The generator is told about badges
    (table_block) only then; the item-presence check does not need a rule and is installed from the rows alone
    (install_acceptance)."""
    return bool(table.get('rows')) and bool(table.get('rules'))


def table_block(table: dict) -> str:
    """The table as a fact for the code generator ('' when the customer bound no badge to an item)."""
    if not binds(table):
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
    """Put the badge-table check on the engine's executor. False (nothing installed) only when the table has no rows, i.e.
    no items of the request. A table with items and NO badge rule still installs: "every item of the request is on the
    page" is checked with or without a badge (as on main; review 2 of #647, S-2, restored after the first fix dropped it)."""
    if not table.get('rows'):
        return False
    core = getattr(engine, 'core', engine)
    core.badge_checker = core.executor = BadgeTableExecutor(core.executor, table)
    core.badge_table = table
    return True
