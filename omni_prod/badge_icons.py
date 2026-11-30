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

import re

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
    badges are read from, when it is not the prompt itself. Unchanged when the request has no badge."""
    found = badges(source if source is not None else prompt)
    if not found:
        return prompt, []
    return f'{prompt}\n\n{prompt_block(source if source is not None else prompt)}', found
