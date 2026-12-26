"""What one page cannot hold: a request the content route would accept and then silently not build (route-honesty).

The content route renders ONE page (render.APP_PY serves GET / and nothing else, every other path is 404), with a
picture only in the hero and story places, and nothing on it can be changed by its owner after the build. The owner's
build bld_3938e570 (2026-11-25) asked for all three -- "ליד כל נושא ... תשים תמונה של הנושא", "לפתוח כל נושא ...
לעמוד חדש", "אני יוכל אחר כך להעלות עוד מוצרים" -- and the route said "all preconditions hold": a4.pictures counted ONE
picture (it counts only a number written next to the picture word), and nothing looked for pages or later editing.

`beyond(text)` reads the customer's words (facts.customer_text: the request and the brief lines that quote it) and
returns every kind it finds, each with the words that show it:

  picture_per_item   a picture for EACH item: a picture word and "כל <one item>" in one sentence ("תמונה של כל נושא",
                     "לכל מוצר תמונה", "a photo for each product"), or pictures of a set of items ("תמונות של
                     המוצרים", "תמונות לכל הקטגוריות", "photos of the dishes", "product photos")
  separate_pages     a page per item, or separate pages ("עמוד נפרד לכל קטגוריה", "דף לכל מוצר", "כל נושא ... לעמוד
                     חדש", "עמודים נפרדים", "כמה עמודים", "a separate page", "a page for each category")
  owner_edits_later  the owner adds or changes content after the build ("אני אוכל אחר כך להעלות עוד מוצרים",
                     "לעדכן בעצמי", "ממשק ניהול", "I will add new products myself", "an admin panel")

Each kind needs its own words in one sentence, never one word alone. These stay on the route: a hero picture that fits
"כל מסך"; "רשימה של כל המוצרים" (all of them, on the page); a link that opens "בעמוד חדש"; "לכל שירות פסקה בעמוד";
"דף נחיתה"; "בלי תמונות"; "אני אעלה לכם תמונות" / "I can send you photos" (the customer sending pictures now); "אוכל
טרי" (food). A negation ("בלי", "ללא", "לא", "אין", "without", "no", "not") in the three words before a match cancels
it. Deterministic, no model.
"""
from __future__ import annotations

import re

_HE = 'א-ת'
_START = r'(?<![\w' + _HE + r'])'
_P = _START + r'[ובשלמהכ]{0,3}'                     # a Hebrew word start, with up to three prefix letters
_E = r'(?![\w' + _HE + r'])'                         # a Hebrew word end
_CLAUSE = re.compile(r'[.!?;\n]+')


def _alt(words) -> str:
    return '(?:' + '|'.join(sorted(map(re.escape, words), key=len, reverse=True)) + ')'


# Things a site lists one by one. "כל" + ONE of these is "each item"; "כל" + anything else ("כל מסך", "כל הקישורים",
# "כל המידע") is not, and "כל ה<items>" is "all of them" -- a set only with a plural picture word.
ONE_ITEM_HE = ('נושא', 'מוצר', 'קטגוריה', 'מנה', 'שירות', 'פריט', 'סוג', 'דגם', 'טיפול', 'חדר', 'צימר', 'חבילה',
               'פרויקט', 'תחום', 'מחלקה', 'אוסף', 'קורס', 'שיעור', 'סדנה', 'אירוע', 'מותג', 'נכס', 'דירה', 'רכב',
               'ספר', 'יין', 'עוגה', 'זר', 'תכשיט', 'בגד', 'מתכון', 'מאמר')
ITEMS_HE = ('נושאים', 'מוצרים', 'קטגוריות', 'מנות', 'שירותים', 'פריטים', 'סוגים', 'דגמים', 'טיפולים', 'חדרים',
            'צימרים', 'חבילות', 'פרויקטים', 'תחומים', 'מחלקות', 'אוספים', 'קורסים', 'שיעורים', 'סדנאות', 'אירועים',
            'מותגים', 'נכסים', 'דירות', 'רכבים', 'ספרים', 'יינות', 'עוגות', 'זרים', 'תכשיטים', 'בגדים', 'מתכונים',
            'מאמרים')
ITEMS_EN = ('item', 'product', 'category', 'dish', 'service', 'room', 'package', 'project', 'collection', 'course',
            'class', 'topic', 'brand', 'model', 'treatment', 'property', 'car', 'book', 'wine', 'cake', 'recipe', 'one')
# "כל אחד" alone is "everyone" ("תמונה שכל אחד יאהב"); "כל אחד מהמוצרים" is each of them
_ONE_HE = '(?:' + _alt(ONE_ITEM_HE) + r'|(?:אחד|אחת)\s+מה\S+)'
_ITEMS_EN = r'(?:' + '|'.join(sorted(ITEMS_EN, key=len, reverse=True)) + r')(?:s|es|ies)?'
_ITEMS_EN_PLURAL = (r'(?:items|products|categories|dishes|services|rooms|packages|projects|collections|courses|classes'
                    r'|topics|brands|models|treatments|properties|cars|books|wines|cakes|recipes)')

_EACH_HE = re.compile(_START + r'[ובשלמהכ]{0,2}(?:ליד\s+|עבור\s+|בשביל\s+)?כל\s+' + _ONE_HE + _E)
_EACH_EN = re.compile(r'\b(?:each|every)\s+(?:\w+\s+)?' + _ITEMS_EN + r'\b', re.I)
_PICTURE_HE = re.compile(_P + r'(?:תמונה|תמונות|תמונת|איור|איורים|צילום|צילומים)' + _E)
_PICTURE_EN = re.compile(r'\b(?:picture|image|photo|photograph|illustration)s?\b', re.I)
_PICTURES_OF_SET_HE = re.compile(_P + r'(?:תמונות|צילומים|איורים)\s+(?:של\s+|מ|ל)?(?:כל\s+)?ה' + _alt(ITEMS_HE) + _E)
_PICTURES_OF_SET_EN = re.compile(r'\b(?:pictures|images|photos|photographs)\s+(?:of|for)\s+'
                                 r'(?:the\s+|our\s+|my\s+|all\s+(?:the\s+|our\s+)?)?' + _ITEMS_EN_PLURAL
                                 + r'\b|\b' + _ITEMS_EN + r'\s+(?:pictures|images|photos)\b', re.I)

_PAGE_HE = r'(?:עמוד|עמודים|דף|דפים)'
_OWN = 'נפרד|נפרדים|נפרדת|נפרדות|משלו|משלה|משלהם|משלהן|ייעודי|ייעודיים'
_OWN_HE = '(?:' + _OWN + ')'                       # a page of its own
_OWN_OR_NEW_HE = '(?:' + _OWN + '|חדש|חדשים)'         # ... or a new one
_PAGE_FOR_EACH_HE = re.compile(_P + _PAGE_HE + r'(?:\s+' + _OWN_OR_NEW_HE + r')?\s+(?:עבור\s+|בשביל\s+|ל)כל\s+'
                               + _ONE_HE + _E)
_EACH_HAS_PAGE_HE = re.compile(_P + r'כל\s+' + _ONE_HE + r'(?:\s+\S+){0,8}?\s+[ולב]{0,2}' + _PAGE_HE
                               + r'\s+' + _OWN_OR_NEW_HE + _E)
_EACH_GETS_PAGE_HE = re.compile(_START + r'ו?לכל\s+' + _ONE_HE + r'(?:\s+\S+){0,3}?\s+' + _PAGE_HE + _E)
_SEPARATE_HE = re.compile(_P + _PAGE_HE + r'\s+' + _OWN_HE + _E + '|' + _START
                          + r'(?:כמה|מספר|\d+|שני|שלושה|ארבעה|חמישה|שישה)\s+(?:עמודים|דפים)' + _E)
_SEPARATE_EN = re.compile(
    r'\b(?:separate|individual|dedicated)\s+pages?\b|\b(?:its|their)\s+own\s+pages?\b|\bpages?\s+(?:for|per)\s+'
    r'(?:each|every)\b|\b(?:multi-?page|multiple\s+pages|several\s+pages|many\s+pages|sub-?pages?)\b'
    r'|\b(?:each|every)\s+' + _ITEMS_EN + r'\s+(?:gets|has|with|on|in|opens(?:\s+in)?|goes\s+to)\s+(?:its\s+own|a\s+'
    r'separate|a\s+new|a\s+dedicated|a)\s+page\b', re.I)

# The owner, first person ("אני יוכל" is how the owner wrote it; a bare "אוכל" is food unless a verb follows at once)
_EDIT_HE = r'(?:להעלות|להוסיף|לעדכן|לערוך|לשנות|למחוק|לנהל|להחליף)'
_ABLE_EDIT_HE = re.compile(
    _P + r'(?:(?:אני|אנחנו)\s+(?:אוכל|יוכל|יכול|יכולה|נוכל|יכולים)|ש(?:אוכל|נוכל)|(?:תהיה|יהיה)\s+לי\s+(?:אפשרות|אפשר))'
    r'(?:\s+\S+){0,4}?\s+' + _EDIT_HE + _E
    + '|' + _START + r'(?:אוכל|נוכל)(?:\s+(?:אחר\s+כך|אח["״]כ|בהמשך|גם|בעצמי|לבד))?\s+' + _EDIT_HE + _E)
_TO_YOU_HE = re.compile(r'^\s*(?:\S+\s+)?(?:לך|לכם|לכן|אליך|אליכם|אלייך)' + _E)
_LATER_HE = re.compile(_P + r'(?:אחר\s+כך|אח["״]כ|אחר-כך|בהמשך|בעתיד|בעצמי|בעצמנו|לבד|עצמאי|עצמאית|כל\s+פעם|מדי\s+פעם'
                       r'|כל\s+הזמן|עוד|נוספים|נוספות|חדשים|חדשות|באתר)' + _E)
_SELF_EDIT_HE = re.compile(_P + _EDIT_HE + r'(?:\s+\S+){0,4}?\s+(?:בעצמי|בעצמנו|לבד|באופן\s+עצמאי)' + _E)
_ADMIN_HE = re.compile(_P + r'(?:ממשק|פאנל|לוח|אזור|עמוד|דף|מערכת)\s+ניהול' + _E
                       + '|' + _P + r'ניהול\s+(?:ה)?תוכן' + _E)
_ABLE_EDIT_EN = re.compile(r"\b(?:i|we)(?:'ll|\s+will|\s+can|\s+could|\s+should|\s+want\s+to|\s+would\s+like\s+to|"
                           r"\s+need\s+to)(?:\s+be\s+able\s+to)?(?:\s+\w+)?\s+(?:add|upload|update|edit|change|manage|"
                           r"post|remove|replace)\b", re.I)
_LATER_EN = re.compile(r'\b(?:later|myself|ourselves|on\s+my\s+own|on\s+our\s+own|whenever|over\s+time|more|new|from\s+'
                       r'time\s+to\s+time|in\s+the\s+future)\b', re.I)
_TO_YOU_EN = re.compile(r'^\s*(?:\w+\s+){0,3}?(?:to|for|with)\s+you\b', re.I)
_ADMIN_EN = re.compile(r'\badmin(?:istration)?\s+(?:panel|area|page|dashboard|section|interface)\b|\bcms\b|'
                       r'\bcontent\s+management\b|\bback-?office\b', re.I)

_NEGATION = re.compile(r'(?:^|\s)ו?(?:בלי|ללא|לא|אין)(?:\s|$)|\b(?:without|no|not|don\'t)\b', re.I)


def _negated(clause: str, start: int) -> bool:
    """A negation in the three words before `start`, inside the clause."""
    return bool(_NEGATION.search(' '.join(clause[:start].split()[-3:])))


def _first(pattern: re.Pattern, clause: str):
    return next((m for m in pattern.finditer(clause) if not _negated(clause, m.start())), None)


# "תמונה של הכריכה אם יש": the customer's (or the user's) own picture, when there is one -- not one to make per item
_IF_THERE_IS = re.compile(r'(?:תמונה|תמונות|תמונת|צילום|איור)[^,;:]{0,30}?(?<![א-ת])אם\s+(?:יש|קיימת|קיים)'
                          r'(?:\s+(?:אחת|כזו|כזאת|לי|לנו|לכם))?\s*(?:$|[.!?)])'
                          r'|\b(?:picture|image|photo)s?\b[^,;:]{0,30}?\bif\s+(?:there\s+is\s+one|any|available)\b', re.I)


def _picture_per_item(clause: str) -> str | None:
    if _IF_THERE_IS.search(clause):
        return None
    m = _first(_PICTURES_OF_SET_HE, clause) or _first(_PICTURES_OF_SET_EN, clause)
    if m:
        return m.group(0)
    for picture, each in ((_PICTURE_HE, _EACH_HE), (_PICTURE_EN, _EACH_EN)):
        p, e = _first(picture, clause), _first(each, clause)
        if p and e:
            a, b = sorted((p, e), key=lambda x: x.start())
            return clause[a.start():b.end()] if b.end() - a.start() <= 80 else f'{a.group(0)} ... {b.group(0)}'
    return None


# A picture for each item is drawn on the library route (site_art.ItemArt) only for what the library lists with its own picture: a dish, a product
# or a service. This is an ALLOW list (review of #910): any other thing a picture may be asked for (a room, a project, an area, a kind, a course, a
# collection, a property, an article...) and any gallery, album or portfolio of the brief keeps the old route, where the planner draws it.
_ALLOWED_HE = ('מנה', 'מנות', 'מוצר', 'מוצרים', 'שירות', 'שירותים')
_ALLOWED_EN = ('dish', 'dishes', 'product', 'products', 'service', 'services')
_OTHER_ITEM_HE = re.compile(_P + _alt(tuple(w for w in ONE_ITEM_HE + ITEMS_HE if w not in _ALLOWED_HE)) + _E)
_OTHER_ITEM_EN = re.compile(r'\b(?:' + '|'.join(w for w in ITEMS_EN if w not in ('dish', 'product', 'service')) + r')(?:s|es|ies)?\b', re.I)
_ALLOWED_ITEM = re.compile(_P + _alt(_ALLOWED_HE) + _E + '|' + r'\b(?:' + '|'.join(_ALLOWED_EN) + r')\b', re.I)
_GALLERY_OR_CATEGORY = re.compile(r'גלרי|גאלרי|קטגור|אלבום|תיק\s+עבודות|תיק-עבודות|galler|categor|album|portfolio', re.I)


_ALLOWED_HE = _ALLOWED_HE + ('פריט', 'פריטים')
_ALLOWED_EN = _ALLOWED_EN + ('item', 'items')
_ALLOWED_ITEM = re.compile(_P + _alt(_ALLOWED_HE) + _E + '|' + r'\b(?:' + '|'.join(_ALLOWED_EN) + r')\b', re.I)
_ALLOWED_NOUN = re.compile('^(?:' + '|'.join(_ALLOWED_HE) + '|' + '|'.join(_ALLOWED_EN) + r')$', re.I)
_OTHER_ITEM_HE = re.compile(_P + _alt(tuple(w for w in ONE_ITEM_HE + ITEMS_HE if w not in _ALLOWED_HE)) + _E)
_OTHER_ITEM_EN = re.compile(r'\b(?:' + '|'.join(w for w in ITEMS_EN if w not in ('dish', 'product', 'service', 'item')) + r')(?:s|es|ies)?\b', re.I)
_EACH_AFTER = re.compile(r'(?:^|\s)[ובשלמהכ]{0,2}(?:ליד\s+|עבור\s+|בשביל\s+)?כל\s+(?:ה)?(?:(?:אחד|אחת)\s+מ(?:ה)?)?([א-ת"\'-]+)'
                         r'|\b(?:each|every)\s+(?:one\s+of\s+(?:the\s+)?)?([a-z]+)(?:\s+([a-z]+))?'
                         r'|(?:^|\s)[ובשלמהכ]{0,2}של\s+(?!כל(?![א-ת]))(?:ה)?([א-ת]+)', re.I)
_GALLERY_NEGATED = re.compile(r'(?:בלי|ללא|לא|אין|אל\s+תוסיפ\w*|no|without|not)\s+(?:\S+\s+)?(?:גלרי|גאלרי|קטגור|אלבום|תיק\s+עבודות|galler|categor|album|portfolio)\S*', re.I)


_COORDINATED = re.compile(r'\s*(?:,\s*ו?|ו-?)\s*(?:ל?(כל)\s+)?(?:ה)?([א-ת"\'-]+)')


def _noun_of(m) -> str:
    he, en1, en2, of = m.groups()
    if he or of:
        return (he or of).strip('"\'-')
    known = lambda w: bool(w) and (_ALLOWED_NOUN.match(w) or _OTHER_ITEM_EN.fullmatch(w))
    return en1 if known(en1) or not en2 else (en2 if known(en2) else en1)


def _item_nouns(clause: str) -> list:
    """The thing each picture word of the clause is asked for: the FIRST "כל X" / each X / "של X" after the picture word and before the next one
    ("תמונה יפה לכל מנה בכל המסכים" -> מנה; "תמונה לכל מנה, אנחנו פתוחים כל יום" -> מנה; "תמונה לכל אחת מהמנות" -> מנות)."""
    marks = [m.start() for m in list(_PICTURE_HE.finditer(clause)) + list(_PICTURE_EN.finditer(clause))]
    marks.sort()
    nouns = []
    for n, at in enumerate(marks):
        seg = clause[at:marks[n + 1] if n + 1 < len(marks) else len(clause)]
        m = _EACH_AFTER.search(seg[1:])
        if m:
            nouns.append(_noun_of(m))
            rest = seg[1:][m.end():]
            for _ in range(4):                     # "מנה ולכל חדר", "מנה וחדר": a second thing joined by "ו" belongs to the same ask
                c = _COORDINATED.match(rest)
                if not c or not (c.group(1) or _OTHER_ITEM_HE.fullmatch(c.group(2)) or _ALLOWED_NOUN.match(c.group(2))):
                    break
                nouns.append(c.group(2).strip('"\'-'))
                rest = rest[c.end():]
    return nouns


def _asks_a_picture_for_each(clause: str) -> bool:
    return bool(_picture_per_item(clause) or _item_nouns(clause))


def picture_per_item_in_a_gallery(text: str) -> bool:
    """True when the text may NOT take the owner's per-item exemption (an ALLOW list, review of #910): a sentence asks a picture for each of something
    and the thing it names ("כל חדר", "כל כתבה", "each project") is not a dish, a product, a service or an item, or the brief speaks of a gallery,
    an album, categories or a portfolio anywhere (the library has no gallery with content yet; "בלי גלריה" is not a request for one). False when there
    is no picture for each item at all."""
    clauses = [' '.join(c.split()) for c in _CLAUSE.split(text or '')]
    asking = [c for c in clauses if c and _asks_a_picture_for_each(c)]
    if not asking:
        return False
    if _GALLERY_OR_CATEGORY.search(_GALLERY_NEGATED.sub(' ', ' '.join(clauses))):
        return True
    for c in asking:
        nouns = _item_nouns(c)
        if nouns:
            if not all(_ALLOWED_NOUN.match(n) for n in nouns):
                return True
            if _OTHER_ITEM_HE.search(c) or _OTHER_ITEM_EN.search(c):          # any other known thing in the asking sentence keeps the old route ("כל מנה וחדרים גם", "each dish and each room")
                return True
        elif not _ALLOWED_ITEM.search(c) or _OTHER_ITEM_HE.search(c) or _OTHER_ITEM_EN.search(c):
            return True
    return False


def _separate_pages(clause: str) -> str | None:
    for pattern in (_PAGE_FOR_EACH_HE, _EACH_HAS_PAGE_HE, _EACH_GETS_PAGE_HE, _SEPARATE_HE, _SEPARATE_EN):
        m = _first(pattern, clause)
        if m:
            return m.group(0)
    return None


def _owner_edits_later(clause: str) -> str | None:
    for able, to_you, later in ((_ABLE_EDIT_HE, _TO_YOU_HE, _LATER_HE), (_ABLE_EDIT_EN, _TO_YOU_EN, _LATER_EN)):
        for m in able.finditer(clause):
            if _negated(clause, m.start()) or to_you.match(clause[m.end():]):
                continue
            if later.search(clause[m.start():]):
                return m.group(0)
    m = _first(_SELF_EDIT_HE, clause) or _first(_ADMIN_HE, clause) or _first(_ADMIN_EN, clause)
    return m.group(0) if m else None


_PER_ITEM_EN = re.compile(r'\b(?:each|every|per)\b|\b(?:its|their)\s+own\b', re.I)


def page_per_item(text: str) -> str | None:
    """The customer's words that ask for a page of its own for EACH item ("עמוד נפרד לכל קטגוריה", "דף לכל מוצר", "כל
    נושא ... לעמוד חדש", "a page for each product"), from any sentence; None when every request for separate pages is
    for pages of the site as such ("עמודים נפרדים", "כמה עמודים", "multiple pages") -- which a multi-page site answers
    (site_content.decide, OMNI_SITE_PAGES). A negated match does not count, as in beyond()."""
    for clause in (' '.join(c.split()) for c in _CLAUSE.split(text or '')):
        if not clause:
            continue
        for pattern in (_PAGE_FOR_EACH_HE, _EACH_HAS_PAGE_HE, _EACH_GETS_PAGE_HE):
            m = _first(pattern, clause)
            if m:
                return m.group(0).strip()[:80]
        m = _first(_SEPARATE_EN, clause)
        if m and _PER_ITEM_EN.search(m.group(0)):
            return m.group(0).strip()[:80]
    return None


KINDS = (('picture_per_item', _picture_per_item), ('separate_pages', _separate_pages),
         ('owner_edits_later', _owner_edits_later))


def beyond(text: str) -> list[tuple[str, str]]:
    """[(kind, the customer's words that show it)] for every kind of KINDS the text asks for, in KINDS order (the
    first sentence that shows each). [] when one page holds everything the text asks."""
    clauses = [' '.join(c.split()) for c in _CLAUSE.split(text or '')]
    out = []
    for kind, find in KINDS:
        for clause in clauses:
            words = find(clause) if clause else None
            if words:
                out.append((kind, words.strip()[:80]))
                break
    return out
