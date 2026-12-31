"""The reading of a website request, and the choice of the build mechanism (docs/design/site-engine.md section 3, stage 1).

One reading, by the model that already reads every message: the intake interpreter returns `semantic_decisions`, and seven
`site.*` keys join that list (semantic_capabilities.SITE_KEYS), each with the customer's quoted words. The owner reads them on
the approval screen, in plain words, with one line of what he gets; the build reads them from the approved block only and
plan() -- a pure function -- chooses the mechanism:

  free_page  content only, Hebrew, one page: the developer writes the page (full_page.py)
  library    several pages or a catalogue, content only: the library's pages, as today (until stage 2)
  code       shop, booking, owner editing, sign-in or stored data: the code builder, as today

The word lists (one_page.beyond, site_plan.asks_for_pages) choose nothing here. They are a GUARD: words they find that no
decision covers lead to one question, never to a silent choice. An `uncertain` decision that would change the mechanism leads to
the same question. It is asked at most ASK_AT_MOST times; then the simpler choice is written on the screen as a declared one.

Only for a website, only on the owner's account with OMNI_SITE_FULL_PAGE=owner. A brief that was read carries the asset ASSET,
and its approved block a `Site reading v1:` line; every other brief is byte for byte as before.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .. import semantic_capabilities as SC_
from .render import SiteRenderDefect

ASSET = 'site_reading'
ASK_AT_MOST = 2
FREE_PAGE, LIBRARY, CODE = 'free_page', 'library', 'code'
# the keys whose `uncertain` changes what is built; a doubt about pictures changes nothing and is not asked
MATERIAL = ('site.pages.several', 'site.catalogue', 'site.shop', 'site.booking', 'site.owner_edits')

MODEL_RULE = (
    ' SITE READING (websites only): semantic_decisions also takes these keys: site.pages.several (the site has more than one '
    'page a visitor moves between; not_required when one page or a landing page is enough and they said so), site.catalogue '
    '(many items browsed, without buying), site.shop (visitors order or buy on the site itself), site.booking (visitors reserve '
    'a table, a room or an appointment on the site itself; calling or writing on WhatsApp is not booking), site.owner_edits (the '
    'customer changes the content themselves after delivery), site.pictures.per_item (a picture for each item), '
    'site.pictures.none (no pictures at all; "no stock photos" or "בלי תמונות מלאי" asks for original pictures and is NOT this). '
    'Judge from the whole request and what the customer means, never from one word. Record a key only when the CURRENT message '
    'speaks to it, with their exact words as evidence; a stated number of pages belongs in the evidence. uncertain when you '
    'cannot tell what they want. A correction or an answer to your question is a new decision on the same key. ALWAYS also return '
    '"asks_shop" and "asks_booking" beside semantic_decisions: the customer\'s exact words that ask for a shop, or for booking, '
    'or "not_asked" when they ask for neither.')


def on(account_id) -> bool:
    """The account is the owner's and OMNI_SITE_FULL_PAGE is 'owner'. The account is checked first: no other account's request
    reads the flag here."""
    from .. import pricing
    if not pricing.owner_account(account_id):
        return False
    from . import full_page_mode
    return full_page_mode() == 'owner'


def on_turn(brief=None, message: str = '') -> bool:
    """Whether this conversation turn asks the model for the site reading: on() for the turn's account, and not a brief that is
    something else (a game, an app). A first message that already names a game is not asked either."""
    from ..intake import conversation_agent as agent
    if not on(agent.current_account()):
        return False
    from .. import discovery as d
    if brief is None:
        return not d.is_game(d.Brief(message or ''))
    return d.is_website(brief)


def has_reading(brief) -> bool:
    from .. import discovery as d
    return bool((brief.assets or {}).get(ASSET)) and d.is_website(brief)


class SiteEngineNotConfigured(SiteRenderDefect):
    """A request was read and approved for the engine and the engine cannot run: refused, never built some other way."""


class SiteRequestNotRead(SiteEngineNotConfigured):
    """The builder has the engine on and the approved request carries no site reading (the API host that approved it had the
    flag off): the customer sends the request again and a new card is prepared. Failure code site_request_not_read."""


# ---- the plan ---------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Plan:
    mechanism: str
    pages: str                         # 'one' | 'several'
    page_count: int | None             # only a number the customer wrote
    catalogue: bool
    features: tuple                    # of 'shop', 'booking', 'owner_edits', 'signin', 'stored', 'unconfirmed'
    pictures: str                      # 'wanted' | 'per_item' | 'none'
    unclear: tuple                     # site keys still to ask about, in MATERIAL order
    content_only: bool
    language: str = ''                 # '' Hebrew (the only language built as a free page); else 'en' | 'he_en' from the approved brief
    # OMNI_SITE_FREE_PAGES=owner (free_pages.py): the pages of a free design site, ((id, file, label), ...); or why a request of
    # several pages is not one. Both empty with the flag off.
    free_pages: tuple = ()
    pages_refused: str = ''
    pages_added: tuple = ()             # labels of the pages the platform chose (the customer named none of them)
    pages_dropped: tuple = ()           # page names he wrote that are no page of a free design site

    def to_dict(self) -> dict:
        return {'mechanism': self.mechanism, 'pages': self.pages, 'page_count': self.page_count, 'catalogue': self.catalogue,
                'features': list(self.features), 'pictures': self.pictures, 'unclear': list(self.unclear),
                'content_only': self.content_only,
                **({'free_pages': [list(p) for p in self.free_pages]} if self.free_pages else {}),
                **({'pages_refused': self.pages_refused} if self.pages_refused else {})}


_COUNT_WORDS = {'שני': 2, 'שתי': 2, 'שלושה': 3, 'שלוש': 3, 'ארבעה': 4, 'ארבע': 4, 'חמישה': 5, 'חמש': 5, 'שישה': 6, 'שש': 6,
                'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6}
_COUNT = re.compile(r'(?<!\d)(\d{1,2}|' + '|'.join(sorted(_COUNT_WORDS, key=len, reverse=True)) +
                    r')[\s-]+(?:עמודים|עמודי|דפים|pages?(?![a-z]))', re.I)


def _page_count(decisions: dict) -> int | None:
    said = (decisions.get('site.pages.several') or {}).get('evidence') or ''
    m = _COUNT.search(said)
    if not m:
        return None
    n = m.group(1).lower()
    count = int(n) if n.isdigit() else _COUNT_WORDS[n]
    return count if count > 1 else None


def guard(text: str, decisions: dict) -> tuple:
    """The keys the customer's words point at that no decision speaks to. It chooses nothing: it only makes plan() ask."""
    from ..section_library import site_plan as SP
    from .one_page import beyond
    words = {kind for kind, _ in beyond(text)}
    out = []
    pages = 'separate_pages' in words or SP.asks_for_pages(text) is not None
    if pages and not any(k in decisions for k in ('site.pages.several', 'site.catalogue', 'site.shop')):
        out.append('site.pages.several')
    if 'owner_edits_later' in words and 'site.owner_edits' not in decisions:
        out.append('site.owner_edits')
    return tuple(out)


def plan(decisions, *, text: str, content_only: bool, hebrew: bool, signin: bool = False, stored: bool = False) -> Plan:
    """Pure: the approved decisions and the brief's own facts give the mechanism. `text` is read by the guard only. An
    `uncertain` or guarded key counts as not wanted here; it is listed in `unclear` and said on the screen."""
    by_key = {x['key']: x for x in decisions or ()}
    wanted = {k for k, x in by_key.items() if x.get('decision') == 'required'}
    doubted = {k for k, x in by_key.items() if x.get('decision') == 'uncertain'} | set(guard(text, by_key))
    features = [f for f in ('shop', 'booking', 'owner_edits') if f'site.{f}' in wanted]
    if signin:
        features.append('signin')
    if stored:
        features.append('stored')
    if not content_only and not (signin or stored):
        features.append('unconfirmed')
    several, catalogue = 'site.pages.several' in wanted, 'site.catalogue' in wanted
    if features or not hebrew:
        mechanism = CODE
    elif several or catalogue:
        mechanism = LIBRARY
    else:
        mechanism = FREE_PAGE
    pictures = 'none' if 'site.pictures.none' in wanted else 'per_item' if 'site.pictures.per_item' in wanted else 'wanted'
    return Plan(mechanism, 'several' if several else 'one', _page_count(by_key) if several else None, catalogue,
                tuple(features), pictures, tuple(k for k in MATERIAL if k in doubted), content_only)


def plan_of_prompt(prompt: str) -> Plan | None:
    """The plan of an approved build prompt, or None when it carries no site reading. The approval screen and the build both
    call this on the same text, so what was shown is what is chosen."""
    decisions = SC_.read_site(prompt)
    if decisions is None:
        return None
    from .. import persistence as P
    from ..page_locale import rtl_language
    from ..product_architect import content_only_approved
    from . import facts as Fx
    block = SC_._approved_block(prompt) or ''
    said = re.search(r'(?m)^Language: ([^;\n]+)', block or prompt)       # the language the customer approved, not the one he typed in
    language = {'English': 'en', 'Hebrew (RTL) with an English switch': 'he_en'}.get(said[1].strip(), '') if said else ''
    found = replace(plan(decisions, text=Fx.customer_text(prompt), content_only=content_only_approved(prompt),
                hebrew=rtl_language(prompt) == 'he' and not language,
                signin=bool(re.search(r'(?m)^Sign-in: (?:simple sign-in|users with different roles)', block)),
                stored=P.read_decision(prompt).persistence == P.RECORDS), language=language)
    if found.mechanism == LIBRARY and found.pages == 'several':
        from . import free_pages
        if free_pages.mode() == 'owner':
            return free_pages.applied(found, prompt, next((d.get('evidence') or '' for d in decisions
                                                           if d.get('key') == 'site.pages.several'), ''))
    return found


def prompt_of_brief(brief) -> str:
    from .. import discovery as d
    return (brief.prompt or '') + '\n' + d.requirements_text(brief)


def plan_of_brief(brief) -> Plan | None:
    return plan_of_prompt(prompt_of_brief(brief)) if has_reading(brief) else None


def wants_no_pictures(prompt: str) -> bool | None:
    """For the picture plan (site_art): True when the approved reading says no pictures at all, False when it was read and does
    not say so, None when the request was not read (keep today's rule)."""
    found = plan_of_prompt(prompt)
    return None if found is None else found.pictures == 'none'


# ---- the words the customer reads -------------------------------------------------------------------------------------------
def _lang(lang: str) -> str:
    return lang if lang in ('he', 'ar') else 'en'


def _business(prompt: str) -> str | None:
    """The customer's own word for their business ("מסעדה"), when the request names its category."""
    from .. import vertical_palettes as VP
    from . import facts as Fx
    text = Fx.request_text(prompt)
    category = VP.identify(text)['category']
    if not category:
        return None
    low = text.lower()
    words = VP.load()['categories'][category]['words']
    return next((w for w in words if re.search('[א-ת]', w) and w.lower() in low), None)


_ONE = {'he': 'עמוד אחד', 'en': 'one page', 'ar': 'صفحة واحدة'}
_SEVERAL = {'he': 'כמה עמודים', 'en': 'several pages', 'ar': 'عدة صفحات'}
_WITH = {'catalogue': ('עם קטלוג', 'with a catalogue', 'مع كتالوج'),
         'shop': ('עם חנות והזמנה באתר', 'with a shop', 'مع متجر'),
         'booking': ('עם הזמנות אונליין', 'with online booking', 'مع حجز عبر الإنترنت'),
         'owner_edits': ('עם עדכון תוכן בעצמכם', 'where you update the content yourself', 'تحدّثون محتواه بأنفسكم'),
         'signin': ('עם התחברות', 'with sign-in', 'مع تسجيل دخول'),
         'stored': ('עם שמירת פרטים של מבקרים', "that keeps visitors' details", 'يحفظ تفاصيل الزوار'),
         'no_booking': ('בלי הזמנות', 'no bookings', 'بدون حجوزات'),
         'per_item': ('עם תמונה לכל פריט', 'a picture for every item', 'صورة لكل عنصر'),
         'none': ('בלי תמונות', 'no pictures', 'بدون صور'),
         'originals': ('עם תמונות מקוריות ולוגו', 'with original pictures and a logo', 'مع صور أصلية وشعار'),
         'logo_only': ('בלי תמונות, עם לוגו', 'no pictures, with a logo', 'بدون صور، مع شعار'),
         'en': ('באנגלית', 'in English', 'بالإنجليزية'),
         'he_en': ('בעברית עם מעבר לאנגלית', 'in Hebrew with an English switch', 'بالعبرية مع تبديل للإنجليزية')}
# what is not built as a free page, by name (never a route name)
_NAMED = {'several': ('כמה עמודים', 'Several pages', 'عدة صفحات'), 'catalogue': ('קטלוג', 'A catalogue', 'الكتالوج'),
          'shop': ('חנות', 'A shop', 'المتجر'), 'booking': ('הזמנות אונליין', 'Online booking', 'الحجز عبر الإنترنت'),
          'owner_edits': ('עדכון תוכן בעצמכם', 'Updating the content yourself', 'تحديث المحتوى بأنفسكم'),
          'signin': ('התחברות', 'Sign-in', 'تسجيل الدخول'),
          'stored': ('שמירת פרטים של מבקרים', "Keeping visitors' details", 'حفظ تفاصيل الزوار')}
_NOT_FREE = {'he': '{what}: את זה עדיין אי אפשר לבנות בעיצוב החופשי, ולכן האתר ייבנה בדרך הקיימת, עם פחות חופש עיצובי.',
             'en': '{what}: this cannot be built with free design yet, so the site is built the existing way, with less design '
                   'freedom.',
             'ar': '{what}: لا يمكن بناء ذلك بالتصميم الحر بعد، لذلك يُبنى الموقع بالطريقة الحالية وبحرية تصميم أقل.'}
_NOT_HEBREW = {'he': 'אתר שאינו בעברית עדיין לא נבנה בעיצוב החופשי, ולכן הוא ייבנה בדרך הקיימת.',
               'en': 'A site that is not in Hebrew is not built with free design yet, so it is built the existing way.',
               'ar': 'الموقع غير العبري لا يُبنى بالتصميم الحر بعد، لذلك يُبنى بالطريقة الحالية.'}
_PAGES_REFUSED = {
    'more_than_max_pages': ('אתר בעיצוב החופשי נבנה עד 5 עמודים. ביקשתם יותר.',
                            'A free design site has at most 5 pages. You asked for more.',
                            'الموقع بالتصميم الحر حتى 5 صفحات. طلبتم أكثر.'),
    'own_outline': ('כתבתם מבנה משלכם לעמוד, ולכן אתר של כמה עמודים לא נבנה בעיצוב החופשי.',
                    'You gave your own page outline, so a site of several pages is not built with free design.',
                    'كتبتم هيكلا خاصا للصفحة، لذلك لا يُبنى موقع متعدد الصفحات بالتصميم الحر.'),
}
_PAGES_ONLY = ('האתר ייבנה עם העמודים האלה בלבד: {names}. ביקשתם עמוד אחר? הוא לא ברשימה, כתבו לי לפני האישור.',
               'The site is built with these pages only: {names}. A page you asked for that is not listed will not be built: tell '
               'me before you approve.',
               'يُبنى الموقع بهذه الصفحات فقط: {names}. طلبتم صفحة أخرى؟ ليست في القائمة، اكتبوا لي قبل الموافقة.')
_PAGES_ADDED = ('את העמודים האלה בחרנו אנחנו: {names}.', 'We chose these pages: {names}.', 'هذه الصفحات اخترناها نحن: {names}.')
_PAGES_DROPPED = ('לא ייבנו כעמוד: {names}.', 'Not built as a page: {names}.', 'لن تُبنى كصفحة: {names}.')
_UNCONFIRMED = {'he': 'עדיין לא אושר שהאתר לא שומר פרטים של מבקרים, ולכן הוא ייבנה בדרך הקיימת ולא בעיצוב החופשי.',
                'en': "It is not confirmed that the site keeps no visitors' details, so it is built the existing way and not with "
                      'free design.',
                'ar': 'لم يتأكد أن الموقع لا يحفظ تفاصيل الزوار، لذلك يُبنى بالطريقة الحالية وليس بالتصميم الحر.'}
_STORES_NOTHING = {'he': 'שימו לב: לפי מה שכתוב כאן האתר לא שומר נתונים של מבקרים, ולכן {what} לא יישמרו באתר. אם צריך, כתבו לי.',
                   'en': "Note: as written here the site keeps no visitors' data, so {what} are not stored on the site. Write to me "
                         'if you need that.',
                   'ar': 'انتبهوا: حسب المكتوب هنا لا يحفظ الموقع بيانات الزوار، لذلك لا تُحفظ {what}. اكتبوا لي إن لزم.'}
_STORED_THINGS = {'shop': ('הזמנות', 'orders', 'الطلبات'), 'booking': ('הזמנות', 'bookings', 'الحجوزات')}
_ASSUMED = {
    'site.pages.several': ('לא היה לי ברור כמה עמודים אתם רוצים, אז כתבתי עמוד אחד. אם זה לא נכון, כתבו לי.',
                           'It was not clear how many pages you want, so I wrote one page. Write to me if that is wrong.',
                           'لم يتضح عدد الصفحات، فكتبت صفحة واحدة. اكتبوا لي إن كان ذلك خطأ.'),
    'site.catalogue': ('לא היה לי ברור אם צריך קטלוג, אז כתבתי בלי. אם זה לא נכון, כתבו לי.',
                       'It was not clear whether you need a catalogue, so I left it out. Write to me if that is wrong.',
                       'لم يتضح إن كنتم تحتاجون كتالوجًا، فلم أضفه. اكتبوا لي إن كان ذلك خطأ.'),
    'site.shop': ('לא היה לי ברור אם לקוחות מזמינים ומשלמים באתר, אז כתבתי בלי. אם זה לא נכון, כתבו לי.',
                  'It was not clear whether customers order on the site, so I left it out. Write to me if that is wrong.',
                  'لم يتضح إن كان الزبائن يطلبون من الموقع، فلم أضف ذلك. اكتبوا لي إن كان ذلك خطأ.'),
    'site.booking': ('לא היה לי ברור אם צריך הזמנות באתר, אז כתבתי בלי. אם זה לא נכון, כתבו לי.',
                     'It was not clear whether you need bookings on the site, so I left them out. Write to me if that is wrong.',
                     'لم يتضح إن كنتم تحتاجون حجوزات في الموقع، فلم أضفها. اكتبوا لي إن كان ذلك خطأ.'),
    'site.owner_edits': ('לא היה לי ברור אם תרצו לעדכן את התוכן בעצמכם, אז כתבתי בלי. אם זה לא נכון, כתבו לי.',
                         'It was not clear whether you want to update the content yourself, so I left it out. Write to me if that '
                         'is wrong.',
                         'لم يتضح إن كنتم تريدون تحديث المحتوى بأنفسكم، فلم أضف ذلك. اكتبوا لي إن كان ذلك خطأ.'),
}
_QUESTION = {
    'site.pages.several': ('לא היה לי ברור: אתם רוצים עמוד אחד, או כמה עמודים נפרדים? כתבו למשל "עמוד אחד" או "כמה עמודים".',
                           'One thing is not clear to me: do you want one page, or several separate pages? Write for example "one '
                           'page" or "several pages".',
                           'أمر واحد غير واضح: هل تريدون صفحة واحدة أم عدة صفحات منفصلة؟'),
    'site.catalogue': ('לא היה לי ברור: אתם רוצים קטלוג עם הרבה פריטים, או רק להציג כמה דברים באתר?',
                       'One thing is not clear to me: do you want a catalogue of many items, or only to show a few things?',
                       'أمر واحد غير واضح: هل تريدون كتالوجًا بعناصر كثيرة أم عرض بضعة أشياء فقط؟'),
    'site.shop': ('לא היה לי ברור: לקוחות צריכים להזמין ולשלם באתר עצמו, או רק ליצור איתכם קשר?',
                  'One thing is not clear to me: should customers order and pay on the site itself, or only contact you?',
                  'أمر واحد غير واضح: هل يطلب الزبائن ويدفعون في الموقع نفسه أم يتواصلون معكم فقط؟'),
    'site.booking': ('לא היה לי ברור: לקוחות צריכים להזמין מקום או תור באתר עצמו, או רק להתקשר או לשלוח הודעה?',
                     'One thing is not clear to me: should customers book on the site itself, or only call or send a message?',
                     'أمر واحد غير واضح: هل يحجز الزبائن في الموقع نفسه أم يتصلون أو يرسلون رسالة فقط؟'),
    'site.owner_edits': ('לא היה לי ברור: אתם רוצים לעדכן את התוכן בעצמכם אחרי שהאתר מוכן?',
                         'One thing is not clear to me: do you want to update the content yourself after the site is ready?',
                         'أمر واحد غير واضح: هل تريدون تحديث المحتوى بأنفسكم بعد جاهزية الموقع؟'),
}
_AT = {'he': 0, 'en': 1, 'ar': 2}


def question(key: str, lang: str) -> str:
    return _QUESTION[key][_AT[_lang(lang)]]


def line(found: Plan, prompt: str, lang: str) -> str:
    """One plain line of what the customer gets: "אתר למסעדה, 4 עמודים, בלי הזמנות"."""
    lg = _lang(lang)
    at = _AT[lg]
    business = _business(prompt) if lg == 'he' else None
    subject = ('אתר ל' + business) if business else {'he': 'אתר', 'en': 'A website', 'ar': 'موقع'}[lg]
    if found.free_pages:            # the very pages that are built, by name
        pages = f'{len(found.free_pages)} ' + {'he': 'עמודים', 'en': 'pages', 'ar': 'صفحات'}[lg] + \
            ' (' + ' · '.join(label for _, _, label in found.free_pages) + ')'
    elif found.pages == 'one':
        pages = _ONE[lg]
    elif found.page_count:
        pages = f'{found.page_count} ' + {'he': 'עמודים', 'en': 'pages', 'ar': 'صفحات'}[lg]
    else:
        pages = _SEVERAL[lg]
    parts = [subject, pages]
    if found.language:
        parts.append(_WITH[found.language][at])
    if found.catalogue:
        parts.append(_WITH['catalogue'][at])
    parts += [_WITH[f][at] for f in ('shop', 'booking', 'owner_edits', 'signin', 'stored') if f in found.features]
    if not {'shop', 'booking'} & set(found.features):
        parts.append(_WITH['no_booking'][at])
    if found.mechanism == FREE_PAGE:       # in place: the engine makes original pictures and a logo, or the build stops (never without)
        parts.append(_WITH['logo_only' if found.pictures == 'none' else 'originals'][at])
    elif found.pictures != 'wanted':
        parts.append(_WITH[found.pictures][at])
    return ', '.join(parts)


def notes(found: Plan, lang: str) -> list[str]:
    """The honest sentences under the line: what is not built as a free page, by name, and every choice made without the
    customer's words."""
    lg = _lang(lang)
    at = _AT[lg]
    out = []
    if found.pages_refused:
        out.append(_PAGES_REFUSED[found.pages_refused][at])
    if found.free_pages:            # never silently: a page he asked for by another name is not on the list
        out.append(_PAGES_ONLY[at].format(names=', '.join(label for _, _, label in found.free_pages)))
        if found.pages_added:
            out.append(_PAGES_ADDED[at].format(names=', '.join(found.pages_added)))
        if found.pages_dropped:
            out.append(_PAGES_DROPPED[at].format(names=', '.join(found.pages_dropped)))
    named = (['several'] if found.pages == 'several' else []) + (['catalogue'] if found.catalogue else []) \
        + [f for f in found.features if f in _NAMED]
    if found.mechanism != FREE_PAGE:
        if named:
            out.append(_NOT_FREE[lg].format(what=', '.join(_NAMED[n][at] for n in named)))
        elif 'unconfirmed' in found.features:
            out.append(_UNCONFIRMED[lg])
        else:
            out.append(_NOT_HEBREW[lg])
    if found.content_only:
        out += [_STORES_NOTHING[lg].format(what=_STORED_THINGS[f][at]) for f in ('shop', 'booking') if f in found.features][:1]
    out += [_ASSUMED[k][at] for k in found.unclear]
    return out


def rows(decisions, lang: str, labels: dict) -> list[tuple[str, str, bool]]:
    """The card rows of the decisions: (label, yes / no / unclear and the customer's quoted words, False)."""
    lg = _lang(lang)
    at = _AT[lg]
    said = {'required': ('כן', 'Yes', 'نعم'), 'not_required': ('לא', 'No', 'لا'),
            'uncertain': ('צריך הבהרה', 'Needs clarification', 'يحتاج توضيحًا')}
    def answer(d):
        # "how many pages" is answered by the number of pages, not by yes or no
        if d['key'] == 'site.pages.several' and d['decision'] != 'uncertain':
            return (_SEVERAL if d['decision'] == 'required' else _ONE)[lg]
        return said[d['decision']][at]

    return [(labels[d['key']][at], f'{answer(d)}, כתבתם: "{str(d["evidence"])[:160]}"' if lg == 'he'
             else f'{answer(d)}: "{str(d["evidence"])[:160]}"', False)
            for d in decisions or () if d.get('key') in labels]


LABELS = {
    'site.pages.several': ('כמה עמודים', 'Pages', 'عدد الصفحات'),
    'site.catalogue': ('קטלוג', 'Catalogue', 'كتالوج'),
    'site.shop': ('הזמנה ותשלום באתר', 'Ordering on the site', 'الطلب من الموقع'),
    'site.booking': ('הזמנת מקום או תור באתר', 'Booking on the site', 'الحجز من الموقع'),
    'site.owner_edits': ('עדכון תוכן בעצמכם', 'Updating content yourself', 'تحديث المحتوى بأنفسكم'),
    'site.pictures.per_item': ('תמונה לכל פריט', 'A picture for every item', 'صورة لكل عنصر'),
    'site.pictures.none': ('אתר בלי תמונות', 'A site with no pictures', 'موقع بلا صور'),
}
