"""A business site as pages (the owner, 2026-12-01: "חלונות, דפים, סדר").

One long page is not a professional site. A site plan (site_plans.json, data) says which pages a kind of business has --
restaurant or cafe, shop or catalogue, professional office -- and `resolve` turns it, with the customer's content, into the
pages of THIS site: a page is planned only when the content has the section that opens it, a section whose page is not
planned stays on the home page in full, and a business with too little content for two inner pages keeps the one page the
library has always rendered (None). 'landing' is that one page by choice: the customer asked for one page, or gave their
own outline.

`site_pages` renders every planned page with section_library.page: the same content document, the same design contract,
one header, one menu (the current page marked) and one footer on every page; the home page shows a teaser of each section
that has a page of its own, with a link to it. No model is called and no text is written here: a page's heading is its
opening section's own title, and its menu label is that section's own menu label.

`check_site` is the structure gate: what the rendered files hold against the plan -- every planned page is there and no
other, every page has one h1, its planned sections, the whole menu with exactly its own page marked, every internal link
and anchor resolves, and every planned picture is on its page. It returns findings as sentences; the caller fails loudly.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA: dict = json.loads((HERE / 'site_plans.json').read_text(encoding='utf-8'))
KINDS = tuple(DATA['kinds'])
LANDING = 'landing'
HOME_FILE = 'index.html'
PUBLIC = 'public/'
_FILE = re.compile(r'[a-z][a-z0-9-]{0,30}\.html')
# sections a page may repeat: the call-to-action band closes more than one page
REPEATABLE = ('cta',)
# what each section's teaser on the home page cuts: the list it holds (about also drops its facts table)
_TEASER_LIST = {'services': 'items', 'faq': 'items', 'testimonials': 'items', 'process': 'steps', 'team': 'members',
                'gallery': 'images', 'about': 'paragraphs'}


class SitePlanError(ValueError):
    """The site plans are not consistent with the section library, or a plan was asked for that does not exist."""


def _order_keys() -> list[str]:
    from . import ORDER
    return [k for k, _ in ORDER]


def check(data: dict, order_keys, palettes) -> None:
    """Raise SitePlanError unless every plan names only library sections, every inner page has a file, a label, a "more"
    text and an opening section that is on it, no section but REPEATABLE is on two inner pages, the home page is first
    and opens with the hero, every teaser is of a section the home page shows, and every palette has a kind."""
    known = set(order_keys)
    for kind, spec in data['kinds'].items():
        pages = spec['pages']
        if kind == LANDING:
            if pages:
                raise SitePlanError('the landing kind is one page: it lists no pages')
            continue
        if not pages or pages[0].get('id') != 'home' or pages[0].get('file') != HOME_FILE:
            raise SitePlanError(f'{kind}: the first page is the home page ({HOME_FILE})')
        home = pages[0]
        if home['sections'][:1] != ['hero'] or set(home['sections']) - known:
            raise SitePlanError(f'{kind}: the home page opens with the hero and holds library sections only')
        bad = [k for k in home.get('teasers', {}) if k not in home['sections'] or k not in _TEASER_LIST and k != 'pricelist']
        if bad or any(not isinstance(n, int) or n < 1 for n in home.get('teasers', {}).values()):
            raise SitePlanError(f'{kind}: teasers {bad or home.get("teasers")} must be sections of the home page with a list to cut')
        seen: dict[str, str] = {}
        ids, files = ['home'], [HOME_FILE]
        for p in pages[1:]:
            missing = [f for f in ('id', 'file', 'label', 'more', 'lead', 'sections') if not p.get(f)]
            if missing:
                raise SitePlanError(f'{kind}: page {p.get("id")!r} lacks {missing}')
            if not _FILE.fullmatch(p['file']) or p['file'] in files or p['id'] in ids:
                raise SitePlanError(f'{kind}: page {p["id"]!r} needs its own id and a file like "menu.html"')
            ids.append(p['id'])
            files.append(p['file'])
            unknown = sorted((set(p['sections']) | set(p['lead'])) - known)
            if unknown or 'hero' in p['sections'] or 'stats' in p['sections']:
                raise SitePlanError(f'{kind}: page {p["id"]!r} names {unknown or "the hero or the numbers strip"}: an inner '
                                    'page holds library sections, never the hero or the numbers strip')
            if any(k not in p['sections'] for k in p['lead']):
                raise SitePlanError(f'{kind}: page {p["id"]!r} can open only with a section it holds')
            for k in p['sections']:
                if k in REPEATABLE:
                    continue
                if k in seen:
                    raise SitePlanError(f'{kind}: section {k!r} is on two pages ({seen[k]}, {p["id"]})')
                seen[k] = p['id']
    missing = sorted(set(palettes) - set(data['palettes']))
    stray = sorted(set(data['palettes']) - set(palettes))
    unknown = sorted({v for v in data['palettes'].values() if v not in data['kinds']})
    if missing or stray or unknown:
        raise SitePlanError(f'palettes without a site kind: {missing}; not in the library: {stray}; unknown kinds: {unknown}')
    words = data.get('multi_page_words')
    if not isinstance(words, list) or not words or any(not isinstance(w, str) or not w.strip() for w in words):
        raise SitePlanError('site_plans.json needs multi_page_words: the words that ask for a catalogue or several pages')
    if not isinstance(data.get('min_inner_pages'), int) or data['min_inner_pages'] < 1 or not data.get('home_label'):
        raise SitePlanError('site_plans.json needs min_inner_pages (1 or more) and home_label')


def check_data() -> None:
    from . import DIRECTIONS
    check(DATA, _order_keys(), DIRECTIONS['palettes'])


def _only_per_use(t: str, word: str) -> bool:
    """Every place `word` stands in `t` is "one page PER ..." (a page for each thing): that asks for several pages, not for
    one (review of #645, S3)."""
    return all(_PAGE_PER_TAIL.match(t, i + len(word)) for i in _positions(t, word))


def _positions(t: str, word: str):
    i = t.find(word)
    while i != -1:
        yield i
        i = t.find(word, i + 1)


_PAGE_PER_TAIL = re.compile(r'\s+(?:per|each|for\s+each|for\s+every|לכל|لكل)\b')


def kind_for(palette: str, text: str | None = None, *, outline: bool = False) -> tuple[str, str]:
    """(kind, why) of a business's site: one page when the customer gave their own outline (the outline IS the page) or
    asked for one page in their own words; else the kind of the business palette. An unknown palette raises."""
    if palette not in DATA['palettes']:
        raise SitePlanError(f'no site kind for palette {palette!r}')
    if outline:
        return LANDING, "the customer's own outline is the page"
    t = (text or '').lower()
    hit = next((w for w in DATA['one_page_words'] if w.lower() in t and not _only_per_use(t, w.lower())), None)
    if hit:
        return LANDING, f'the customer asked for one page ("{hit}")'
    return DATA['palettes'][palette], f'the site kind of palette {palette}'


def asks_for_pages(text: str | None) -> str | None:
    """The customer's own words that ask for a catalogue or several pages (site_plans.json `multi_page_words`), or None."""
    t = (text or '').lower()
    return _word_that_asks_for_pages(t) or _explicit_pages(t)


def _word_that_asks_for_pages(t: str) -> str | None:
    return next((w for w in DATA['multi_page_words'] if w.lower() in t), None)


# Review of #645 (S1/S2): a count or a page name counts only where it is about THIS site. A count must attach to a site word
# ("a 3-page site", "a website with 5 pages", "אתר עם 5 עמודים", "אתר תלת עמודי"), so "the menu is 3 pages" or "the brochure
# has 12 pages" is not a site of several pages. A name must be a page a website has (the vocabulary below), so "a Facebook
# page and an Instagram page" or "the front page and back page of the flyer" name no page of the site. Not a stoplist: a word
# outside the vocabulary is never a page name, whatever it is.
_NUMBER_WORDS = {'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
                 'שני': 2, 'שתי': 2, 'שלושה': 3, 'שלוש': 3, 'ארבעה': 4, 'ארבע': 4, 'חמישה': 5, 'חמש': 5, 'שישה': 6, 'שש': 6,
                 'שבעה': 7, 'שבע': 7, 'שמונה': 8, 'תשעה': 9, 'תשע': 9, 'עשרה': 10, 'עשר': 10}
_HE_PREFIX_COUNT = {'דו': 2, 'תלת': 3, 'ארבע': 4, 'חמש': 5, 'שש': 6, 'שבע': 7}   # "אתר תלת עמודי", "אתר דו-עמודי"
_N = r'(\d{1,2}|' + '|'.join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r')'
_SITE_EN = r'(?:web[\s-]?site|site)'
_SITE_HE = r'ה?אתר'
_COUNTED_SITE = (
    re.compile(_N + r'[\s-]+pages?[\s-]+' + _SITE_EN + r'(?!\w)'),                                  # a 3-page site
    re.compile(r'(?<!\w)' + _SITE_EN + r'\s+(?:with|of|that has|having|containing|including|consisting of)\s+'
               r'(?:about\s+|around\s+|roughly\s+|up to\s+)?' + _N + r'\s+(?:pages|עמודים|דפים)(?!\w)'),
    re.compile(r'(?<!\w)' + _SITE_HE + r'\s+(?:עם|בן|של|הכולל|שכולל|ובו|בעל|שיש בו)\s+(?:כ-?|בערך\s+)?' + _N
               + r'\s+(?:עמודים|דפים|pages)(?!\w)'),
    re.compile(r'(?<!\w)' + _SITE_HE + r'\s+(' + '|'.join(_HE_PREFIX_COUNT) + r')[\s-]?(?:עמודי|דפי)(?:ם|ת)?(?!\w)'),
)
# the pages a website has, each spelling to one id (so "home page" and "עמוד הבית" are one page, not two)
_PAGE_NAMES_EN = {'home': 'home', 'homepage': 'home', 'main': 'home', 'about': 'about', 'about us': 'about',
                  'services': 'services', 'service': 'services', 'contact': 'contact', 'contact us': 'contact',
                  'gallery': 'gallery', 'menu': 'menu', 'blog': 'blog', 'shop': 'shop', 'store': 'shop',
                  'products': 'products', 'product': 'products', 'pricing': 'pricing', 'prices': 'pricing', 'faq': 'faq',
                  'team': 'team', 'portfolio': 'portfolio', 'testimonials': 'testimonials', 'reviews': 'testimonials',
                  'careers': 'careers', 'jobs': 'careers', 'booking': 'booking', 'bookings': 'booking',
                  'reservations': 'booking', 'events': 'events', 'news': 'news', 'catalog': 'catalog',
                  'catalogue': 'catalog', 'projects': 'projects', 'clients': 'clients', 'thank you': 'thanks',
                  'thank-you': 'thanks', 'thanks': 'thanks', 'sign up': 'signup', 'sign-up': 'signup', 'signup': 'signup',
                  'registration': 'signup', 'login': 'login', 'log in': 'login', 'sign in': 'login', 'account': 'account',
                  'checkout': 'checkout', 'cart': 'cart', 'courses': 'courses', 'lessons': 'courses', 'pricelist': 'pricing',
                  'terms': 'terms', 'privacy': 'privacy', 'accessibility': 'accessibility'}
_PAGE_NAMES_HE = {'בית': 'home', 'הבית': 'home', 'ראשי': 'home', 'הראשי': 'home', 'אודות': 'about', 'אודותינו': 'about',
                  'עלינו': 'about', 'שירותים': 'services', 'השירותים': 'services', 'צור קשר': 'contact',
                  'צרו קשר': 'contact', 'יצירת קשר': 'contact', 'גלריה': 'gallery', 'הגלריה': 'gallery', 'תפריט': 'menu',
                  'התפריט': 'menu', 'בלוג': 'blog', 'הבלוג': 'blog', 'חנות': 'shop', 'החנות': 'shop', 'מוצרים': 'products',
                  'המוצרים': 'products', 'מחירון': 'pricing', 'מחירים': 'pricing', 'המחירים': 'pricing',
                  'שאלות נפוצות': 'faq', 'צוות': 'team', 'הצוות': 'team', 'תיק עבודות': 'portfolio',
                  'המלצות': 'testimonials', 'ההמלצות': 'testimonials', 'ביקורות': 'testimonials', 'קריירה': 'careers',
                  'דרושים': 'careers', 'הזמנות': 'booking', 'הזמנה': 'booking', 'הזמנת תור': 'booking',
                  'אירועים': 'events', 'חדשות': 'news', 'קטלוג': 'catalog', 'הקטלוג': 'catalog', 'פרויקטים': 'projects',
                  'הפרויקטים': 'projects', 'לקוחות': 'clients', 'תודה': 'thanks', 'התודה': 'thanks', 'הרשמה': 'signup',
                  'ההרשמה': 'signup', 'התחברות': 'login', 'כניסה': 'login', 'קופה': 'checkout', 'תשלום': 'checkout',
                  'סל קניות': 'cart', 'קורסים': 'courses', 'תקנון': 'terms', 'פרטיות': 'privacy', 'נגישות': 'accessibility'}


# Arabic (review of #645, S3): the page names a website has, so that "بدون صفحة من نحن" (without an about page) is read as what
# it says. Each spelling to the same ids as the English and Hebrew ones.
_PAGE_NAMES_AR = {'الرئيسية': 'home', 'الصفحة الرئيسية': 'home', 'من نحن': 'about', 'عنا': 'about', 'الخدمات': 'services',
                  'خدماتنا': 'services', 'اتصل بنا': 'contact', 'تواصل معنا': 'contact', 'اتصال': 'contact',
                  'المعرض': 'gallery', 'معرض الصور': 'gallery', 'القائمة': 'menu', 'قائمة الطعام': 'menu',
                  'المدونة': 'blog', 'المتجر': 'shop', 'المنتجات': 'products', 'الأسعار': 'pricing',
                  'الاسعار': 'pricing', 'الفريق': 'team', 'الأسئلة الشائعة': 'faq', 'الحجز': 'booking',
                  'الحجوزات': 'booking', 'آراء العملاء': 'testimonials'}


def _alternation(words) -> str:
    return '(?:' + '|'.join(re.escape(w).replace(r'\ ', r'\s+') for w in sorted(words, key=len, reverse=True)) + ')'


_EN_NAME = _alternation(_PAGE_NAMES_EN)
_HE_NAME = _alternation(_PAGE_NAMES_HE)
_AR_NAME = _alternation(_PAGE_NAMES_AR)
_AR_SEP = r'(?:\s*[,،]\s*و?|\s+و)'
_EN_SEP = r'(?:\s*,\s*(?:and\s+|&\s+)?|\s+and\s+|\s*&\s*|\s*/\s*)'
_HE_SEP = r'(?:\s*,\s*ו?|\s+ו|\s*/\s*)'
_NAMED = (
    re.compile(r'(?<![\w-])' + _EN_NAME + r'[\s-]+pages?(?!\w)'),                                  # an about page
    re.compile(r'(?<![\w-])' + _EN_NAME + r'(?:' + _EN_SEP + _EN_NAME + r')+\s+pages(?!\w)'),       # home, about and contact pages
    re.compile(r'(?<!\w)pages?\s*(?::|-|–|like|such as|including|for)\s*' + _EN_NAME + r'(?:' + _EN_SEP + _EN_NAME + r')*'),
    re.compile(r'(?<!\w)[בלוה]{0,2}(?:עמוד|דף|עמודי|דפי|עמודים|דפים)\s*:?\s*' + _HE_NAME + r'(?:' + _HE_SEP + _HE_NAME
               + r')*(?![\w֐-׿])'),
    re.compile(r'(?<!\w)و?صفح(?:ة|ات)\s*:?\s*' + _AR_NAME + r'(?:' + _AR_SEP + _AR_NAME + r')*(?!\w)'),    # صفحة من نحن
)
_NAME_IN_SPAN = re.compile(r'(?<![\w֐-׿])(?:ו|و)?(' + _HE_NAME + r'|' + _EN_NAME + r'|' + _AR_NAME + r')(?![\w֐-׿])')


def _page_id(name: str) -> str | None:
    key = ' '.join(name.split())
    return _PAGE_NAMES_EN.get(key) or _PAGE_NAMES_HE.get(key) or _PAGE_NAMES_AR.get(key)


def _counted_site(t: str) -> str | None:
    for pattern in _COUNTED_SITE:
        for m in pattern.finditer(t):
            word = m.group(1)
            n = (int(word) if word.isdigit() else _NUMBER_WORDS.get(word) or _HE_PREFIX_COUNT[word])
            if n >= 2:
                return m.group(0)
    return None


# Review of #645 (S3): a page named in the request counts only when the customer WANTS it on this site. Not when it is refused
# ("no about page", "בלי עמוד אודות", "بدون صفحة من نحن") nor when it is said to exist elsewhere ("we already have a gallery
# page and a menu page on instagram"): both read from the sentence around the name.
_NEGATOR = re.compile(
    r"(?:^|[\s,;(])(?:ו|و)?(?:no|without|not|skip|excluding|exclude|except|don'?t\s+(?:need|want)|do\s+not\s+(?:need|want)|"
    r"doesn'?t\s+need|no\s+need\s+for|בלי|ללא|אין\s+צורך\s+ב|לא\s+צריך|לא\s+צריכים|לא\s+רוצה|לא\s+רוצים|בלי\s+צורך\s+ב|"
    r"بدون|بلا|لا\s+(?:أريد|اريد|نريد|أحتاج|احتاج|نحتاج)|لا)\s*(?:(?:an?|the|any|our|my|separate|extra|כל|ال)\s+)*$")
_PLATFORM = (r'instagram|facebook|etsy|tiktok|linkedin|twitter|youtube|pinterest|shopify|wix|wordpress|amazon|ebay|whatsapp|telegram|'
             r'yelp|tripadvisor|google|אינסטגרם|פייסבוק|אטסי|טיקטוק|לינקדאין|יוטיוב|ווטסאפ|גוגל|אינסטא|انستغرام|فيسبوك|يوتيوب|واتساب')
_ANY_NAME = '(?:' + '|'.join((_EN_NAME, _HE_NAME, _AR_NAME)) + ')'
# "... on instagram": the PAGE itself lives on the platform. It must stand right after the page (or after more pages of the
# same list: "a gallery page and a menu page on instagram"), with at most "is / are / already ..." between; "a google map on the
# contact page", "a whatsapp button", "a link to our instagram", "a yelp-rated restaurant" are not that (review of #645, S3).
_ELSEWHERE_AFTER = re.compile(
    r'^(?:\s*(?:,|and|&|ו)\s*(?:(?:an?|the|our|my)\s+)*(?:עמוד\s+|דף\s+|صفحة\s+)?' + _ANY_NAME + r'(?:\s+pages?)?)*'
    r"\s*(?:(?:is|are|lives?|exists?|already\s+\w+|כבר\s+\w+)\s+)?"
    r'(?:(?:on|at|in|via|from)\s+(?:(?:our|my|the)\s+)?(?:' + _PLATFORM + r')|(?:ב|מ)(?:' + _PLATFORM + r')|'
    r'(?:على|في|عبر)\s+(?:' + _PLATFORM + r'))(?![\w-])')
# "we already have a gallery page": "already" governs only the page that stands right after it.
_ELSEWHERE_BEFORE = re.compile(
    r"(?:already\s+(?:have|has|got|exist\w*)|existing|כבר\s+יש(?:\s+(?:לנו|לי))?|כבר\s+קיים\w*|لدينا\s+بالفعل|عندنا\s+بالفعل)"
    r"\s*(?:(?:an?|the|our|my)\s+)*$")
_SENTENCE_END = '.!?;\n؟'


def _wanted(t: str, m) -> bool:
    start = max((t.rfind(c, 0, m.start()) for c in _SENTENCE_END), default=-1) + 1
    ends = [i for i in (t.find(c, m.end()) for c in _SENTENCE_END) if i != -1]
    end = min(ends) if ends else len(t)
    before, after = t[start:m.start()], t[m.end():end]
    if _NEGATOR.search(before) or _ELSEWHERE_BEFORE.search(before) or _ELSEWHERE_AFTER.search(after):
        return False
    return True


def _named_pages(t: str) -> set[str]:
    ids = set()
    for pattern in _NAMED:
        for m in pattern.finditer(t):
            if not _wanted(t, m):
                continue
            ids.update(i for i in (_page_id(n) for n in _NAME_IN_SPAN.findall(m.group(0))) if i)
    return ids


# Review of #645, S-2: a request that states one page ("a single landing page including about, services and contact
# sections", "עמוד אחד עם עמוד בית, אודות וצור קשר") names sections of that page, not pages of a site. "One page per
# service" / "עמוד אחד לכל שירות" is a count of pages, not one page.
_SINGLE_PAGE = (
    re.compile(r'(?<![\w-])(?:single|one|1)[\s-]+(?:landing[\s-]+)?page(?![\w-])(?!\s+(?:per|each|for\s+each|for\s+every)\b)'),
    re.compile(r'(?<![\w\u0590-\u05ff])[בלוה]{0,2}(?:עמוד|דף)(?:\s+נחיתה)?\s+(?:אחד|יחיד)(?![\w\u0590-\u05ff])(?!\s+לכל)'),
)


# "one page per service", "עמוד אחד לכל שירות": a page for each of several things, which is several pages.
_PAGE_PER = (
    re.compile(r'(?<![\w-])(?:single|one|1)[\s-]+page\s+(?:per|each|for\s+each|for\s+every)\s+\w+'),
    re.compile(r'(?<![\w\u0590-\u05ff])[בלוה]{0,2}(?:עמוד|דף)\s+(?:אחד|יחיד)\s+לכל\s+[\w\u0590-\u05ff]+'),
    re.compile(r'صفحة\s+واحدة\s+لكل\s+\w+'),
)


def _page_per(t: str) -> str | None:
    return next((m.group(0) for p in _PAGE_PER for m in [p.search(t)] if m), None)


def _states_one_page(t: str) -> str | None:
    return next((m.group(0) for p in _SINGLE_PAGE for m in [p.search(t)] if m), None)


def _explicit_pages(t: str) -> str | None:
    """The customer's own count of a site's pages, two or more ("a 3-page site", "אתר עם 5 עמודים"), or two or more
    different pages a website has, named as pages ("about, services and contact pages", "עמוד בית, אודות וצור קשר"): a
    request for several pages in words that no fixed word list holds. One page, a lone named page ("a home page for my
    shop"), a count of something else ("the menu is 3 pages") or pages that are not the site's ("a Facebook page") is not
    several, nor is a request that states one page (`_states_one_page`). `t` is lower-cased."""
    if _states_one_page(t):
        return None
    counted = _counted_site(t)
    if counted:
        return counted
    names = _named_pages(t)
    if len(names) >= 2:
        return 'pages named: ' + ', '.join(sorted(names))
    return _page_per(t)


def kind_for_request(palette: str, text: str | None = None, *, outline: bool = False) -> tuple[str, str]:
    """kind_for for the route (the owner, 2026-12-01: pages "only when the request warrants it"): the same answer, except
    that a request which asks for neither a catalogue nor several pages gets the one page, as a simple site always did."""
    kind, why = kind_for(palette, text, outline=outline)
    if kind != LANDING and asks_for_pages(text) is None:
        return LANDING, 'the request asks for neither a catalogue nor several pages: a simple site is one page'
    return kind, why


def resolve(kind: str, content: dict) -> dict | None:
    """The pages of this site: {'kind', 'pages': [home, inner...]}, each page {'id', 'file', 'label', 'head', 'sections',
    'teasers', 'more'}; None when the site is one page (the landing kind, or fewer inner pages than min_inner_pages have
    content -- `why_one_page` says which). A page's label is its opening section's own menu label (content['nav']), else
    the plan's."""
    if kind not in DATA['kinds']:
        raise SitePlanError(f'unknown site kind {kind!r}; one of {KINDS}')
    spec = DATA['kinds'][kind]
    if not spec['pages']:
        return None
    order = _order_keys()
    have = {k for k in order if content.get(k)}
    nav = dict(content.get('nav') or ())
    inner, placed = [], {}
    for p in spec['pages'][1:]:
        lead = next((k for k in p['lead'] if k in have), None)
        if lead is None:
            continue
        sections = [lead] + [k for k in p['sections'] if k in have and k != lead]
        inner.append({'id': p['id'], 'file': p['file'], 'label': nav.get(lead) or p['label'], 'more_text': p['more'],
                      'head': lead, 'sections': sections, 'teasers': {}, 'more': {}})
        for k in sections:
            if k not in REPEATABLE:
                placed[k] = inner[-1]
    if len(inner) < DATA['min_inner_pages']:
        return None
    home_spec = spec['pages'][0]
    sections = [k for k in home_spec['sections'] if k in have]
    # a section with content that no planned page holds stays on the home page, in full, before the closing band
    orphans = [k for k in order if k in have and k not in placed and k not in sections and k != 'hero']
    at = sections.index('cta') if 'cta' in sections else len(sections)
    sections[at:at] = orphans
    teasers = {k: n for k, n in home_spec.get('teasers', {}).items() if k in sections and k in placed}
    more = {k: {'href': placed[k]['file'] + ('' if placed[k]['head'] == k else f'#{k}'), 'label': placed[k]['more_text']}
            for k in teasers}
    home = {'id': 'home', 'file': HOME_FILE, 'label': DATA['home_label'], 'more_text': None, 'head': None,
            'sections': sections, 'teasers': teasers, 'more': more}
    return {'kind': kind, 'pages': [home] + inner}


def why_one_page(kind: str, content: dict) -> str:
    """Why resolve() gave no pages, for the evidence."""
    if kind == LANDING:
        return 'the landing kind is one page'
    spec = DATA['kinds'][kind]
    have = {k for k in _order_keys() if content.get(k)}
    planned = [p['id'] for p in spec['pages'][1:] if any(k in have for k in p['lead'])]
    return (f'content for {len(planned)} inner page(s) {planned}; a site needs at least {DATA["min_inner_pages"]}')


def teaser(key: str, value, n: int):
    """The first `n` items of a section, for the home page (the full section is on its own page). A price list keeps its
    groups in order until `n` prices are shown; the about teaser keeps its first paragraphs and drops the facts table."""
    if key == 'pricelist':
        groups, left = [], n
        for g in value['groups']:
            if left <= 0:
                break
            groups.append({**g, 'items': g['items'][:left]})
            left -= len(groups[-1]['items'])
        return {**value, 'groups': groups}
    if key not in _TEASER_LIST:
        raise SitePlanError(f'section {key!r} has no teaser')
    cut = {**value, _TEASER_LIST[key]: list(value[_TEASER_LIST[key]])[:n]}
    if value.get('item_images'):                 # the pictures of the items travel with them (services, process)
        cut['item_images'] = list(value['item_images'])[:n]
    if key == 'about':
        cut.pop('facts', None)
    return cut


def _where(plan: dict) -> dict:
    """{section: (page, is its opening section)}: where each section is shown in full."""
    out = {}
    for p in plan['pages'][1:]:
        for k in p['sections']:
            if k not in REPEATABLE:
                out[k] = (p, p['head'] == k)
    for k in plan['pages'][0]['sections']:
        out.setdefault(k, (plan['pages'][0], False))
    return out


def page_content(content: dict, plan: dict, page: dict) -> tuple[dict, dict]:
    """(the content of one page, its `site` context for section_library.page)."""
    c = dict(content)
    c.pop('nav', None)                               # the menu of a multi-page site is its pages
    for k, n in page['teasers'].items():
        c[k] = teaser(k, c[k], n)
    home = plan['pages'][0]
    if page['head']:
        opening = c[page['head']]
        if not isinstance(opening, dict):
            raise SitePlanError(f"page {page['id']!r} cannot open with {page['head']!r}: it has no heading")
        c[page['head']] = {**opening, '_page': {'home': home['file'], 'home_label': home['label'], 'label': page['label']}}
        c['title'] = f"{page['label']} – {content['name']}"
        c['description'] = opening.get('lead') or content['description']
    href = {}
    for k, (p, opens) in _where(plan).items():
        if k not in page['sections']:                # a section this page does not show: its own page
            href[k] = p['file'] + ('' if opens else f'#{k}')
    site = {'kind': plan['kind'], 'current': page['id'],
            'pages': [{'id': p['id'], 'file': p['file'], 'label': p['label']} for p in plan['pages']],
            'head': page['head'], 'href': href, 'more': dict(page['more'])}
    return c, site


def site_pages(content: dict, contract: dict, plan: dict, windows=(),
               design_css: str | None = None) -> tuple[dict[str, str], dict[str, list[str]]]:
    """({file: html}, {file: what the library left out of that page and why}) of every page of the plan. `design_css`: the
    website crew's design layer (page()), the same on every page of the site."""
    from . import page as render_page
    pages, skipped = {}, {}
    for p in plan['pages']:
        c, site = page_content(content, plan, p)
        html, left = render_page(c, contract, order=list(p['sections']), windows=windows, site=site, design_css=design_css)
        pages[p['file']] = html
        # a section that is simply on another page is not "left out": only this page's own sections and the library's notes
        skipped[p['file']] = [s for s in left if ':' in s or s in p['sections']]
    return pages, skipped


# ---- the structure gate --------------------------------------------------------------------------------------------------
_TAG = re.compile(r'<(?P<tag>[a-zA-Z][\w-]*)\b(?P<attrs>[^<>]*)>')
_ATTR = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')
_STRIP = re.compile(r'(?s)<(script|style)\b.*?</\1>')
# an address with a scheme (https:, tel:, mailto:, data:, and the platform's own 148ai-asset: marker) or a host: not a file of the site
_EXTERNAL = re.compile(r'^(?:[a-zA-Z0-9][a-zA-Z0-9+.-]*:|//)')
_MAIN = re.compile(r'(?s)<main\b.*?</main>')
_NAV = re.compile(r'(?s)<nav\b(?P<attrs>[^>]*)>(?P<body>.*?)</nav>')
_HEADER = re.compile(r'(?s)<header\b.*?</header>')
_FOOTER = re.compile(r'(?s)<footer\b.*?</footer>')
_DETAILS = re.compile(r'(?s)<details\b[^>]*\bclass="menu[^"]*"[^>]*>.*?</details>')
_TITLE = re.compile(r'(?s)<title>(.*?)</title>')
_SECTION_OF = {'hero': re.compile(r'<section\b[^>]*\bid="top"'), 'stats': re.compile(r'<section\b[^>]*\bclass="stats"')}


def _tags(html: str) -> list[tuple[str, dict]]:
    return [(m['tag'].lower(), dict(_ATTR.findall(m['attrs']))) for m in _TAG.finditer(_STRIP.sub(' ', html))]


def _has_section(main: str, key: str) -> bool:
    probe = _SECTION_OF.get(key) or re.compile(r'<section\b[^>]*\bid="' + re.escape(key) + '"')
    return bool(probe.search(main))


def _menu(block: str, where: str, page: dict, plan: dict, out: list[str]) -> None:
    """One menu (the header's, the sheet's, the footer's) against the plan: every page, in order, this one marked."""
    want = [p['file'] for p in plan['pages']]
    navs = [m for m in _NAV.finditer(block) if 'class="crumbs"' not in m['attrs']]
    if not navs:
        out.append(f'{page["file"]}: {where} has no menu')
        return
    for m in navs:
        links = [a for tag, a in _tags(m['body']) if tag == 'a']
        got = [a.get('href', '') for a in links]
        if got != want:
            out.append(f'{page["file"]}: {where} links {got}, the plan\'s pages are {want}')
        current = [a.get('href') for a in links if a.get('aria-current') == 'page']
        if current != [page['file']]:
            out.append(f'{page["file"]}: {where} marks {current or "no page"} as the current page, not {page["file"]}')


def check_site(files: dict, plan: dict, *, images: list[dict] | None = None, absent: dict | None = None,
               extra_pages: tuple[str, ...] = ()) -> dict:
    """The structure gate. `files` is the built repository ({path: text}); `plan` the resolved plan; `images` the
    pictures the plan placed ([{'src', 'file', 'place'}], None when the files were transformed and a src is no longer
    what the renderer wrote); `absent` the sections the library said it left out of a page, with its reason
    ({file: [section, ...]}); `extra_pages` other pages the site may hold (the legal page). Returns {'pages', 'links',
    'images', 'findings': [sentence, ...]}: an empty list is a pass."""
    out: list[str] = []
    planned = {p['file']: p for p in plan['pages']}
    held = {path[len(PUBLIC):]: text for path, text in files.items()
            if path.startswith(PUBLIC) and path.lower().endswith(('.html', '.htm')) and isinstance(text, str)}
    for f in planned:
        if f not in held:
            out.append(f'{f}: the plan has this page and the site does not')
    for f in sorted(set(held) - set(planned) - set(extra_pages)):
        out.append(f'{f}: the site has this page and the plan does not')
    served = {path[len(PUBLIC):] for path in files if path.startswith(PUBLIC)}
    ids = {f: {a['id'] for _, a in _tags(text) if a.get('id')} for f, text in held.items()}
    links = shown = 0
    titles: dict[str, str] = {}
    for f, page in planned.items():
        html = held.get(f)
        if html is None:
            continue
        tags = _tags(html)
        h1 = sum(1 for tag, _ in tags if tag == 'h1')
        if h1 != 1:
            out.append(f'{f}: {h1} h1 headings; a page has exactly one')
        title = ' '.join((_TITLE.search(html) or [None, ''])[1].split())
        if not title:
            out.append(f'{f}: no title')
        elif title in titles:
            out.append(f'{f}: its title is the title of {titles[title]} ("{title[:60]}")')
        titles.setdefault(title, f)
        main = (_MAIN.search(html) or [''])[0]
        left = set((absent or {}).get(f) or ())
        for k in page['sections']:
            if k not in left and not _has_section(main, k):
                out.append(f'{f}: the planned section {k!r} is not on the page')
        header, footer, sheet = _HEADER.search(html), _FOOTER.search(html), _DETAILS.search(html)
        _menu(_DETAILS.sub('', header[0]) if header else '', 'the header', page, plan, out)
        _menu(sheet[0] if sheet else '', "the phone's sheet menu", page, plan, out)
        _menu(footer[0] if footer else '', 'the footer', page, plan, out)
        for tag, a in tags:
            href = a.get('href')
            if tag not in ('a', 'link', 'area') or href is None or _EXTERNAL.match(href):
                continue
            links += 1
            if not href:
                out.append(f'{f}: a link with an empty address')
                continue
            target, _, frag = href.partition('#')
            target = target.split('?', 1)[0]
            if target in ('', './'):
                target = f
            elif target.endswith('/'):
                target += HOME_FILE
            if target not in served:
                out.append(f'{f}: the link "{href}" leads to no file of the site')
            elif frag and target in ids and frag not in ids[target]:
                out.append(f'{f}: the link "{href}" names an anchor that {target} does not have')
        for tag, a in tags:
            if tag == 'img':
                shown += 1
                if not a.get('src'):
                    out.append(f'{f}: an image with no source')
                elif not _EXTERNAL.match(a['src']) and a['src'].split('?', 1)[0] not in served and images is not None:
                    out.append(f'{f}: the image "{a["src"][:80]}" is no file of the site')
    for i in images or ():
        html = held.get(i['file'])
        if html is not None and not any(tag == 'img' and a.get('src') == i['src'] for tag, a in _tags(html)):
            out.append(f"{i['file']}: the planned {i['place']} picture is not on the page ({i['src'][:80]})")
    return {'kind': plan['kind'], 'pages': sorted(planned), 'links': links, 'images': shown, 'findings': out}


def planned_images(content: dict, plan: dict) -> list[dict]:
    """Every picture the content holds, with the page(s) the plan shows it on: the brand picture on every page, the hero
    picture on the home page, the about picture wherever the about section is, a gallery picture on the gallery's page
    (and on the home page while the teaser reaches it), a team member's photo with the team."""
    out = []

    def add(image, place, files):
        if isinstance(image, dict) and image.get('src'):
            out.extend({'src': image['src'], 'place': place, 'file': f} for f in files)
    pages = plan['pages']
    add(content.get('brand_image'), 'brand', [p['file'] for p in pages])
    add((content.get('hero') or {}).get('image'), 'hero', [pages[0]['file']])
    for p in pages:
        if 'about' in p['sections']:
            add((content.get('about') or {}).get('image'), 'about', [p['file']])
        for key, field, place in (('services', 'items', 'service'), ('process', 'steps', 'step')):
            if key in p['sections']:
                shown = list((content.get(key) or {}).get('item_images') or ())
                for image in shown[:p['teasers'][key]] if key in p['teasers'] else shown:
                    add(image, place, [p['file']])
        if 'pricelist' in p['sections'] and content.get('pricelist'):       # the dishes' pictures travel with their rows (the home page's teaser cuts the rows)
            part = teaser('pricelist', content['pricelist'], p['teasers']['pricelist']) if 'pricelist' in p['teasers'] else content['pricelist']
            for g in part.get('groups') or ():
                for item in g.get('items') or ():
                    add(item.get('image'), 'dish', [p['file']])
        if 'gallery' in p['sections']:
            shown = list((content.get('gallery') or {}).get('images') or ())
            for image in shown[:p['teasers']['gallery']] if 'gallery' in p['teasers'] else shown:
                add(image, 'gallery', [p['file']])
        if 'team' in p['sections']:
            members = list((content.get('team') or {}).get('members') or ())
            for m in members[:p['teasers']['team']] if 'team' in p['teasers'] else members:
                add(m.get('photo'), 'team', [p['file']])
    return out


check_data()
