"""The conversation's lead (Conversational Intelligence V2, WIP-0: the meter and the flag; the owner, 2026-12-14).

V2 moves the decision "infer, default, ask, offer an alternative, summarise" into one pure function here (WIP-4,
`decide`), which the supervisor carries out. WIP-0 adds only the flag and the meter, and changes nothing a customer sees:

  OMNI_INTAKE_LEAD=0      (or unset) off: the turn, the stored messages, brief_json, the fingerprint and the price quote
                          are byte for byte those of main before V2.
  OMNI_INTAKE_LEAD=owner  on only for the owner's account (pricing.owner_account). For that account each stored reply
                          also carries `lead`: how many times each question and each blocker has been shown in this
                          conversation, this turn included (`shown`). Nothing reads it yet; WIP-4 decides from it.

WIP-1 (negation): with the flag on for the owner's account, what the customer excludes in the imperative or the plural
("אל תבנו תשלום", "לא נצטרך התחברות", "אין צורך בטופס") counts as an exclusion, like "בלי" always did (EXCLUDE below, read by
intake/contract.strip_negated, the interpreter's login rule and the semantic guard), and a negation stops at the end of its
line and at the next numbered item. The account is not an argument of those functions; `scope` (set once per turn by the
supervisor, next to the flag's own check) carries it, and everything outside a turn reads the flag as off.

Any other value (an empty one included) raises on every turn, for every account, before anything is written: never a
silent default.
"""
from __future__ import annotations

import contextlib
import contextvars
import re
import os

FLAG = 'OMNI_INTAKE_LEAD'
VALUES = ('0', 'owner')
# The plan's limit (PLAN_V2 WIP-4): no finding or question is shown more than twice without new information. WIP-0 only
# measures against it (conversation_rehearsal.repeated_block); nothing enforces it yet.
SHOW_LIMIT = 2


def mode() -> str:
    """The flag's value. Unset is '0'. Any value outside VALUES is an error, an empty one included: a variable set to
    nothing is a configuration mistake, not "off" (review of #756)."""
    raw = os.environ.get(FLAG)
    if raw is None:
        return '0'
    if raw.strip() not in VALUES:
        raise ValueError(f'{FLAG} must be one of {VALUES} (or unset), not {raw!r}')
    return raw.strip()


def active(account_id) -> bool:
    """On for this turn: the flag is `owner` and the account is the owner's. Reads (and so checks) the flag every time."""
    from ..pricing import owner_account
    return mode() == 'owner' and owner_account(account_id)


# WIP-1: the words of an exclusion that main does not read. The prefix ו ("ואל תבנו") is allowed before the first word;
# no other prefix is ("שלא נצטרך" is not read).
# `אל` + an imperative (singular and plural, masculine) and `לא נצטרך` / `לא צריכים` / `לא צריכות` / `אין צורך`.
EXCLUDE_VERBS = (r'אל\s+(?:תבנה|תבנו|תוסיף|תוסיפו|תשים|תשימו|תכלול|תכללו|תעשה|תעשו)'
                 r'|לא\s+(?:נצטרך|נזדקק|צריכים|צריכות)|אין\s+צורך')

_SCOPE: contextvars.ContextVar[bool] = contextvars.ContextVar('intake_lead_scope', default=False)


def enter(account_id) -> contextvars.Token:
    """Called once at the start of a turn, after the turn's own mode() has checked the flag (and raised on a bad value):
    this turn is in V2's scope or not. The flag is read here again without raising, so that the turn's first line stays
    the one place that refuses a bad value (the control that removes it must still fail)."""
    from ..pricing import owner_account
    return _SCOPE.set(os.environ.get(FLAG, '0').strip() == 'owner' and bool(owner_account(account_id)))


def leave(handle: contextvars.Token) -> None:
    _SCOPE.reset(handle)


def scoped() -> bool:
    """True only inside a turn of the owner's account with the flag on. False everywhere else (main's behaviour)."""
    return _SCOPE.get()


# WIP-5 (closes the limit of #762): the exclusion list of the owner's flagged turn is also the list of everything that reads the
# APPROVED request later -- the build route, the plan preview and the worker, none of which runs inside a turn. A brief whose
# request uses a form main does not read ("אל תבנו תשלום") is stamped (assets[KEY]['reading']) and its approved text carries
# READING_LINE; every reader of exclusions asks `reads(text)`, which is true inside the scope or for a text with the line.
READING_LINE = 'Exclusion reading: v2 (the owner flag was on when this request was approved)'
_NEW_FORMS = re.compile(r'(?<![\u0590-\u05FF])ו?(?:' + EXCLUDE_VERBS + r')')


def uses_new_forms(text: str) -> bool:
    return bool(_NEW_FORMS.search(text or ''))


def reads(text: str = '') -> bool:
    return scoped() or READING_LINE in (text or '')


def stamped(brief) -> bool:
    return ((getattr(brief, 'assets', None) or {}).get(KEY) or {}).get('reading') == 'v2'


@contextlib.contextmanager
def for_brief(brief):
    """Inside, `scoped()` is true when the brief was stamped by the owner's flagged turn (the worker, a route, `discovery._ctx`)."""
    token = _SCOPE.set(True) if stamped(brief) else None
    try:
        yield
    finally:
        if token is not None:
            _SCOPE.reset(token)


def shown_keys(meta: dict | None) -> list[str]:
    """What one stored reply showed the customer, as keys: the questions it asked (catalog ids and the ones asked in
    words), the detector's question, the field it asked to confirm, and each blocker it said."""
    meta = meta or {}
    keys = list(meta.get('asked') or ())
    if meta.get('gap_field'):
        keys.append(str(meta['gap_field']))
    confirm = meta.get('confirm')
    if isinstance(confirm, dict) and confirm.get('field'):
        keys.append(str(confirm['field']))
    keys += [f'blocked:{b}' for b in meta.get('blocked') or ()]
    return list(dict.fromkeys(str(k) for k in keys))


def record(previous: list[dict], current: dict, *, read_limit: int | None = None) -> dict:
    """The meter for one reply: per key, the number of replies of this conversation that showed it (the earlier stored
    replies in `previous`, then `current`), and the keys over SHOW_LIMIT. `read_limit`: the most messages the caller
    could read; when `previous` fills it, earlier messages may be missing, and the record says so (`partial`) and logs
    it -- the counts are then a lower bound, never presented as whole. Pure apart from that log line."""
    shown: dict[str, int] = {}
    for meta in [(m.get('interpretation') or {}) for m in previous if m.get('role') == 'assistant'] + [current]:
        for key in shown_keys(meta):
            shown[key] = shown.get(key, 0) + 1
    out = {'shown': shown, 'limit': SHOW_LIMIT, 'over': sorted(k for k, n in shown.items() if n > SHOW_LIMIT)}
    if read_limit is not None and len(previous) >= read_limit:
        import logging
        logging.getLogger(__name__).warning('LEAD_METER_PARTIAL messages=%s read_limit=%s', len(previous), read_limit)
        out['partial'] = {'read': len(previous), 'read_limit': read_limit}
    return out


# ---- V2 WIP-5: a full brief reaches the summary and the price with no questions (the owner, 2026-12-15, D1 = yes) --------
# Everything below is read only inside the owner's flagged turn (`scoped()`); with the flag off nothing here is called.
#
# D1: an explicit sentence in the brief answers a sensitive question. "הרשמה לשיעור היא טופס עם שם וטלפון בלבד" says the
# site keeps a name and a phone; "בלי כניסה ובלי חשבון משתמש" says there is no sign-in (the interpreter reads that one).
# The reading is a clause of the customer's own words, with its quote, and the summary the customer approves marks the line
# "מתוך הבקשה שלכם". A clause with a negator in front of it, or a text that also says the opposite, answers nothing: the
# question stays.
NO_QUESTIONS_RX = (r'(?<![֐-׿])(?:אל\s+תשא(?:ל|לו)|בלי\s+שאלות|ללא\s+שאלות'
                   r'|תחליט(?:ו)?\s+(?:בעצמך|בעצמכם|לבד)|do\s+not\s+ask|don\'t\s+ask|no\s+questions)(?![֐-׿])')
KEY = 'lead_explicit'          # brief.assets[KEY] = {'fields': {field: {value, quote}}, 'defaults': {key: text}}

_PERSON = r'(?:שם(?:\s+מלא)?|טלפון|נייד|מייל|אימייל|דוא"ל|email|e-mail|phone|name)'
_PERSON_PAIR = _PERSON + r'(?:\s*(?:,|ו-?|and|&)\s*' + _PERSON + r')*'
_CONTACT = r'טלפון|נייד|מייל|אימייל|דוא"ל|e-?mail|phone'
_FORM = r'(?:טופס|form)'
# a clause that says the site keeps what a visitor fills in: "טופס עם שם וטלפון", "שם מלא וטלפון בלבד", "ההרשמה נשמרת במסד נתונים"
_KEEPS = (
    _FORM + r'(?:\s+\S+){0,2}?\s+(?:עם|של|הכולל|שמכיל|with|of)\s+' + _PERSON_PAIR,
    r'(?<![֐-׿])' + _PERSON_PAIR + r'\s+(?:בלבד|only)',
    r'(?:ה)?(?:הרשמה|הרשמות|פניות|פנייה|הפניות|הטפסים|הנתונים|הפרטים|ההזמנות)\s+(?:נשמר(?:ת|ים|ות)|יישמר(?:ו|ת)?)\s+(?:ב|במסד|בבסיס)',
)
_CLAUSE = re.compile(r'[.\n;:!?]+')


def _clauses(text: str):
    at = 0
    for m in _CLAUSE.finditer(text or ''):
        yield at, m.start()
        at = m.end()
    yield at, len(text or '')


def explicit_personal_data(text: str):
    """('yes', quote) when the customer's own sentence says the site keeps what a visitor fills in; None otherwise (nothing is
    guessed): not when a negator stands in front of the phrase in its clause, and not when the same text also says the site
    keeps nothing."""
    from . import conversation_agent as A
    text = text or ''
    quote = None
    for a, b in _clauses(text):
        clause = text[a:b]
        for rx in _KEEPS:
            m = re.search(rx, clause, re.I)
            # a name alone is no personal detail (a score table's "טופס עם שם ומספר"): the phrase needs a way to reach the person
            if m and rx is not _KEEPS[2] and not re.search(_CONTACT, m.group(0), re.I):
                continue
            if m and not A.under_negator(text, a + m.start(), a + m.end()):
                quote = quote or ' '.join(clause.split())[:A.QUOTE_MAX]
    if quote is None:
        return None
    if A.mixed_signal('personal_data', text) or 'no' in A._clause_values('personal_data', text):
        return None
    return 'yes', quote


_GENERATE_ALL = re.compile(r'(?:את\s+)?כל\s+התמונות\s+(?:צור|תיצור|תייצר|תיצרו|צרו|ייצר)\w*\s*(?:בעצמך|בעצמכם|לבד)?'
                           r'|(?:generate|create|make)\s+all\s+(?:the\s+)?(?:images|pictures)', re.I)
_PER_X = re.compile(r'תמונה\s+לכל\s+((?:[^\s,.;:]+\s+){0,2}[^\s,.;:]+)')
_NUMBERED = re.compile(r'^\s*(\d+)[.)]\s+(\S.*)$')
_BULLETED = re.compile(r'^\s*[•·*\-–]\s+(\S.*)$')
_ITEM_CUT = re.compile(r'\s*(?::|\(|,|\.|\s[–—-]\s|\d|₪)')
_ITEM_WORDS = 4          # capability_planner.MAX_ANSWER_ITEM_WORDS: a longer name is a sentence, not an item
_RECORD_MAX = 300        # discovery.record_picture_answer keeps 300 characters, never a cut list


def _stem(word: str) -> str:
    word = re.sub(r'^ה(?=[\u0590-\u05FF]{3,})', '', word.strip('"״\'.,'))
    for suffix in ('ים', 'ות', 'ה', 'ת'):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[:-len(suffix)]
    return word


def picture_items(text: str) -> tuple[str, ...]:
    """The items the customer's own request lists for "תמונה לכל <kind>" when it says it makes ALL the pictures itself
    ("את כל התמונות צור בעצמך"): for each kind named, the bullets (or the names after a colon) of the section whose heading
    names that kind. () when the request does not say it, or no section can be read: nothing is invented (a kind with no
    named items, "שלוש מאמנות", is left out)."""
    text = text or ''
    if not _GENERATE_ALL.search(text):
        return ()
    kinds = []
    for m in _PER_X.finditer(text):
        stem = _stem(m.group(1).split()[-1])
        if len(stem) >= 3 and stem not in kinds:
            kinds.append(stem)
    lines = text.splitlines()
    heads = [i for i, line in enumerate(lines) if _NUMBERED.match(line)]
    items: list[str] = []
    for stem in kinds:
        found: list[str] = []
        for at in heads:
            title = _NUMBERED.match(lines[at]).group(2)
            words = re.split(r'\s*[(:—–]\s*', title, maxsplit=1)[0].split()
            if not words or not _stem(words[-1]).startswith(stem[:max(3, len(stem) - 1)]):
                continue                 # the heading NAMES the kind ("סוגי השיעורים"), it does not only mention it
            nxt = next((j for j in heads if j > at), len(lines))
            names = []
            for line in lines[at + 1:nxt]:
                b = _BULLETED.match(line)
                if not b:
                    continue
                name = ' '.join(_ITEM_CUT.split(b.group(1), 1)[0].split()[:_ITEM_WORDS]).strip(' "\'')
                if name and name not in names:
                    names.append(name)
            if len(names) < 2:           # the people of one line: "4 אנשים: נועה אברהם (...), דן שפירא (...)"
                head, colon, rest = title.partition(':')
                colon = colon if '(' in rest else ''       # names with a role in brackets, not prose
                depth, cur, parts = 0, '', []
                for ch in rest if colon else '':
                    depth += (ch == '(') - (ch == ')')
                    if ch == ',' and depth <= 0:
                        parts.append(cur)
                        cur = ''
                    else:
                        cur += ch
                parts.append(cur)
                people = [' '.join(p.split('(')[0].split()).strip(' .') for p in parts]
                people = [p for p in people if p and len(p.split()) <= 3 and not re.search(r'\d', p)]
                if len(people) >= 2:
                    names = people
            if len(names) >= 2:
                found = names
                break
        for name in found:
            if name not in items:
                items.append(name)
    return tuple(items)


def picture_answer(text: str) -> str | None:
    """`picture_items` as the one line `discovery.record_picture_answer` records ("a, b, c"), or None when there is none or the
    line would not fit (never a cut list). The planner's own reader must read it back as the same items."""
    items = picture_items(text)
    line = ', '.join(items)
    if len(items) < 2 or len(line) > _RECORD_MAX:
        return None
    from ..capability_planner import answer_items
    return line if tuple(answer_items(line)) == items else None


ACCESS_DEFAULT = 'declared_default'     # the value of fields['access_scope'] (not one of the catalog's three options)
ACCESS_DEFAULT_EN = ('declared default: what visitors fill in the form is kept in the database; the public site never shows the '
                     'list of who filled it in (where there are places, only the number of free places); the list becomes '
                     'viewable when the site has a sign-in')
ACCESS_DEFAULT_HE = ('ברירת מחדל שקבענו: מה שהמבקרים ממלאים בטופס נשמר במסד הנתונים, והאתר הציבורי לא מציג את רשימת '
                     'המלאים אותו (ואם יש מקומות, מוצג רק מספר המקומות הפנויים). הרשימה תהיה זמינה כשיהיה באתר כניסה')


_PLAIN_NAME = re.compile(r'(?:^|\n)[ \t]*שם[ \t]*:[ \t]*([^\n,.–—:]{2,40}?)[ \t]*(?=[–—,.\n]|$)')
_PLAIN_ADDRESS = re.compile(r'(?:^|\n)[ \t]*כתובת[ \t]*:[ \t]*([^\n]*?\d[^\n]*?)[ \t]*\.?[ \t]*(?=\n|$)')


def plain_name(text: str) -> str | None:
    """The one business name of a plain "שם: ..." line (no "שם העסק" label anywhere), or None: a brief that lists two such lines
    names two and is asked."""
    names = list(dict.fromkeys(' '.join(m.group(1).split()) for m in _PLAIN_NAME.finditer(text or '')))
    return names[0] if len(names) == 1 else None


def plain_address(text: str) -> str | None:
    """The labelled address of a brief ("כתובת: הרצל 41, קומה 2, רחובות"): the line has a house number, as the street reader
    needs one. None when there is no such line."""
    m = _PLAIN_ADDRESS.search(text or '')
    return ' '.join(m.group(1).split()) if m else None


_ADMIN_ONLY = (r'(?:כניסה|התחברות|כניסת)\s+(?:רק\s+)?(?:ל|של\s+)(?:מנהל|מנהלים|בעל\s+העסק|בעלים)(?:\s+בלבד)?',
               r'רק\s+(?:אני|המנהל|בעל\s+העסק|הבעלים)\s+(?:נכנס|נכנסת|נכנסים|מתחבר|מתחברת)',
               r'(?:ה)?(?:לקוחות|מבקרים|גולשים)\s+לא\s+(?:נכנסים|מתחברים)',
               # "רק אני רואה את הפניות ... עם סיסמת מנהל": the answer to "who can see what visitors leave"
               r'רק\s+(?:אני|המנהל|בעל\s+העסק|הבעלים)\s+(?:רואה|רואים|רואות)\s+את\s+(?:ה)?(?:פניות|נרשמים|נרשמות|פרטים|רשימה|הרשמות)',
               r'(?:עם\s+)?סיסמ(?:ת|ה\s+של)\s+(?:ה)?(?:מנהל|אדמין|בעל\s+העסק)')


def explicit_admin_login(text: str) -> str | None:
    """The quote of a sentence that says only the manager signs in ("כניסה למנהל בלבד", "רק אני נכנס", "הלקוחות לא נכנסים"),
    or None. A clause under a negator ("בלי כניסה למנהל") is not it."""
    from . import conversation_agent as A
    text = text or ''
    for a, b in _clauses(text):
        clause = text[a:b]
        for rx in _ADMIN_ONLY:
            m = re.search(r'(?<![\u0590-\u05FF])' + rx, clause)
            if m and not A.under_negator(text, a + m.start(), a + m.end()):
                return ' '.join(clause.split())[:A.QUOTE_MAX]
    return None


_SEES_LIST = re.compile(r'רק\s+(?:אני|המנהל|בעל\s+העסק|הבעלים)\s+(?:רואה|רואים|רואות)\s+את\s+(?:ה)?(?:פניות|נרשמים|נרשמות|פרטים|רשימה|הרשמות)')
_MADE_BY_US = re.compile(r'(?:צרו|צור|תיצרו|תיצור|תייצרו|תייצר|ייצרו)\w*\s*(?:בעצמכם|בעצמך|לבד)')
_PICTURE_FOR_EACH = re.compile(r'תמונה\s+לכל\s+אחד')
_KIND_LIST = re.compile(r'כל\s+(?:סוג|סוגי)\s+[^\s(,.]+\s*\(([^)]{3,200})\)')
_GALLERY = re.compile(r'\d+\s+תמונות\s+ה?גלריה')
_TEAM = re.compile(r'(?:חברי|חברות)\s+ה?צוות')


def sees_the_list(text: str) -> str | None:
    """The quote of "רק אני רואה את הפניות" (the owner alone sees what visitors leave: so the site keeps it), or None."""
    from . import conversation_agent as A
    text = text or ''
    for a, b in _clauses(text):
        m = _SEES_LIST.search(text[a:b])
        if m and not A.under_negator(text, a + m.start(), a + m.end()):
            return ' '.join(text[a:b].split())[:A.QUOTE_MAX]
    return None


def picture_answer_message(text: str) -> str | None:
    """The answer to "which items get a picture" in a customer's reply ("צרו בעצמכם תמונה לכל אחד: כל סוג שירות (a, b, c),
    8 תמונות הגלריה, ותמונה לכל אחד מחברי הצוות"): we make them all ("בעצמכם") and the reply names what they are. The one
    line `record_picture_answer` takes, or None when it names none the planner's own reader reads back (nothing is invented)."""
    text = text or ''
    if not (_MADE_BY_US.search(text) and _PICTURE_FOR_EACH.search(text)):
        return None
    items: list[str] = []
    for m in _KIND_LIST.finditer(text):
        for part in m.group(1).split(','):
            part = ' '.join(part.split()).strip(' "\'')
            if part and len(part.split()) <= _ITEM_WORDS and not re.search(r'\d', part):
                items.append(part)
    if _GALLERY.search(text):
        items.append('תמונות הגלריה')
    if _TEAM.search(text):
        items.append('חברי הצוות')
    items = list(dict.fromkeys(items))
    line = ', '.join(items)
    if len(items) < 2 or len(line) > _RECORD_MAX:
        return None
    from ..capability_planner import answer_items
    return line if tuple(answer_items(line)) == tuple(items) else None


_LOGO_FALLBACK = re.compile(r'לוגו[^\n]*?אם\s+(?:אי\s+אפשר|לא\s+(?:ניתן|אפשרי)|אין\s+אפשרות|לא\s+מצליח)[^\n]*?(?:את\s+)?השם[^\n]*?(?:בפונט|בגופן|בכתב)')


def all_pictures_ours(text: str) -> str | None:
    """The quote of "את כל התמונות צור בעצמך" (we make every picture): the customer's own answer to every photo card."""
    m = _GENERATE_ALL.search(text or '')
    return ' '.join(m.group(0).split()) if m else None


def logo_fallback(text: str) -> str | None:
    """The quote of a logo sentence that says what to do when a made logo is not possible: keep the name in a nice font and
    say so ("צור לוגו ... אם אי אפשר, השאר את השם בפונט יפה וכתוב לי שזה מה שקרה"), or None."""
    m = _LOGO_FALLBACK.search(text or '')
    return ' '.join(m.group(0).split())[:200] if m else None


MODEL_READ = ('personal_data', 'access_scope')      # the fields a model's reading may answer, and only with the customer's own quote
DONE_CLAIM = re.compile(r'אין\s+עוד\s+מה\s+לשאול|אני\s+עובר\s+לסכם|אין\s+לי\s+עוד\s+שאלות|nothing\s+more\s+to\s+ask', re.I)


def model_quote(proposal, said: str, brief=None) -> bool:
    """True when a model's proposal for a sensitive field quotes (verbatim, at least 8 characters) words the customer wrote,
    the value is one of the question's options, and the customer's words do not also say the opposite."""
    from . import conversation_agent as A
    from .. import discovery as d
    q = d.BY_ID.get(proposal.field)
    quote = ' '.join(str(getattr(proposal, 'evidence', '') or '').split())
    if q is None or len(quote) < 8 or quote.lower() not in ' '.join((said or '').split()).lower():
        return False
    if proposal.value not in [o.value for o in (q.options or ())]:
        return False
    return not A.mixed_signal(proposal.field, said)
