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


def _is_product_icon(sentence: str, match: re.Match) -> bool:
    """The app-style icon: an icon word on its own, or in a sentence that names the product; never one with a label."""
    if _label_follows(sentence, match):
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
            if _is_product_icon(sentence, match):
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
    icon = icon_from_logo(text)
    if icon:
        lines.append('App icon and favicon the customer asked for (148AI, 2026-11-30): it is the square icon of the '
                     'business LOGO, not a separate picture. Use the logo of the page (the uploaded logo, when there is '
                     'one) for <link rel="icon"> and the app icon. Do NOT generate, draw or invent another picture for it.')
    return '\n'.join(lines)


def install(prompt: str, *, source: str | None = None) -> tuple[str, list[dict], dict | None]:
    """The build prompt with the badge and icon instructions added, the badges and the icon's origin (for the evidence).
    `source`: the text they are read from, when it is not the prompt itself. Unchanged when the request has neither."""
    text = source if source is not None else prompt
    block = prompt_block(text)
    if not block:
        return prompt, [], None
    return f'{prompt}\n\n{block}', badges(text), icon_from_logo(text)
