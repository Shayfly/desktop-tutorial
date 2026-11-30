"""A small badge or icon is a glyph with a label, never a generated picture (the owner, 2026-11-30).

Production, 2026-11-30 15:51 UTC (bld_0e1609ea, the owner's ice-cream site): the brief said "אייקון טבעוני ללימון-נענע
ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח." -- two small badges. media_pipeline took the word "אייקון" as a request
for the PRODUCT icon, so the capability plan asked the image generator for a required picture whose subject was the
badge's own words; the generator drew strawberries and leaves, the vision check said "lemon is missing", and the build
stopped at "מכינים תמונות ואייקון". A vegan badge is a leaf and a word; nothing about it needs a picture model.

Here, in one place (law 9):
  * product_icon_asked(text): does the customer's own text ask for the PRODUCT's icon or logo (the only icon the image
    generator makes)? Logo, favicon, emblem, mascot and branding words always do. The word "אייקון" / "icon" does when
    its SENTENCE also names the product: an app, a site, a shop, a brand, a company ("אייקון עגול לאתר", "אייקון בצורת
    כוכב לאפליקציה", "אייקון לחנות", "site icon in warm colours") -- any words between them. It does not when a badge
    label follows it directly ("אייקון טבעוני", "אייקון ללא גלוטן"): that is a badge, even in a sentence about the site.
  * badges(text): the badge/icon clauses of the request, each with its label and a glyph hint from a fixed table.
  * prompt_block(text): the instruction that goes to the code generator -- inline SVG (or an icon-set glyph) beside a
    visible text label, no <img> and no generated file.
"""
from __future__ import annotations

import re

_HE = r'֐-׿'
_WORD_BEFORE = rf'(?<![\w{_HE}])'
_WORD_AFTER = rf'(?![\w{_HE}])'
_PREFIX = r'[הובלמכש]{0,2}'

# The words that name an icon, matched as whole words (a Hebrew one-letter prefix allowed), never inside another word.
_ICON_ONLY = re.compile(rf'{_WORD_BEFORE}{_PREFIX}(?:אייקון|אייקונ(?:ים|ות|ס)|icons?){_WORD_AFTER}', re.I)

# The product, said in the same sentence as the icon word: an app, a site, a shop, a brand, a company.
_PRODUCT_WORDS = re.compile(
    rf'{_WORD_BEFORE}(?:{_PREFIX}(?:אפליקציה|אפליקציית|אפליקציות|אתר|אתרים|חנות|חנויות|מותג|מותגים|עסק|עסקים|חברה|חברות)'
    rf'|apps?|applications?|sites?|websites?|shops?|stores?|brands?|compan(?:y|ies)|business(?:es)?){_WORD_AFTER}', re.I)
# brand words that are the product's identity whatever else the text says (these were always generated); whole words
_BRAND_WORDS = re.compile(
    rf'{_WORD_BEFORE}(?:{_PREFIX}(?:לוגו|סמליל|מיתוג)|logos?|favicons?|mascots?|branding|brand identity){_WORD_AFTER}', re.I)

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
    previous = [m for m in _ICON_ONLY.finditer(sentence) if m.end() <= match.start()]
    following = _ICON_ONLY.search(sentence, match.end())
    left = sentence[(previous[-1].end() if previous else 0):match.start()]
    right = sentence[match.end():(following.start() if following else len(sentence))]
    product = _PRODUCT_WORDS.search(right)
    if product:
        right = right[:product.start()]
    near = ' '.join(left.lower().split()[-_LABEL_WINDOW:] + right.lower().split()[:_LABEL_WINDOW])
    return any(_has_word(near, w) for names, _ in GLYPHS for w in names if w not in _AMBIGUOUS)


def _is_product_icon(sentence: str, match: re.Match) -> bool:
    if _label_follows(sentence, match):
        return False
    return _PRODUCT_WORDS.search(sentence) is not None


def product_icon_asked(text: str) -> bool:
    """True when the customer asks for the PRODUCT's icon or logo, the one icon the image generator makes."""
    said = customer_text(text)
    if _BRAND_WORDS.search(said):
        return True
    for sentence in _sentences(said):
        for match in _ICON_ONLY.finditer(sentence):
            if _is_product_icon(sentence, match):
                return True
    return False


def is_badge_at(line: str, start: int, length: int = 1) -> bool:
    """True when the icon word found at `start` of `line` (a term of `length` characters, as generated_images.describe
    found it) belongs to a badge or UI icon: judged at the term's OWN position, never at a later icon word of the
    sentence ("Add a favicon and a vegan icon" judges "favicon" as no icon word at all)."""
    for s, e in _spans(line):
        if s <= start < e:
            sentence = line[s:e]
            for match in _ICON_ONLY.finditer(sentence):
                if match.end() > start - s and match.start() < start - s + length:
                    return not _is_product_icon(sentence, match)
            return False
    return False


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
            if _is_product_icon(sentence, match):
                continue
            stop = found[i + 1].start() if i + 1 < len(found) else len(sentence)
            label = sentence[match.end():stop].strip(' "\'-:,.!?;')
            label = re.sub(r'^של\s+', '', label)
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
    badges are read from, when it is not the prompt itself. Unchanged when the request has no badge."""
    found = badges(source if source is not None else prompt)
    if not found:
        return prompt, []
    return f'{prompt}\n\n{prompt_block(source if source is not None else prompt)}', found
