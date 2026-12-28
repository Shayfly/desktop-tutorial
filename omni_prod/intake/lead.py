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


def also_scoped() -> None:
    """The free-conversation agent (OMNI_INTAKE_CONVERSATION=owner) reads a request the way V2 does: the caller entered its own scope
    first and calls this inside it. The token of `enter` still restores the previous value (a ContextVar reset sets the value the
    variable had before that `set`)."""
    _SCOPE.set(True)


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


_MARKER_RX = re.compile(r'--- Approved project brief \(binding; fingerprint ([a-f0-9]{16})\) ---')


def reading_line(fingerprint: str) -> str:
    """The line the server writes into an approved text it stamped: the reading line followed by the 16 characters the text's own
    marker line carries (the brief's fingerprint). It is a SERVER-WRITTEN MARK, not a proof: the fingerprint covers the brief's
    dict, which cannot be recomputed from the approved text, and nothing here is secret, so a customer who types a whole marker
    block with a matching line is trusted when the flag is on (see `trusted`)."""
    return READING_LINE + ' ' + fingerprint[:16]


def _flag_on() -> bool:
    """Is the flag `owner` in THIS process? Read without raising (a bad value is refused by the turn, never by a reader of text)."""
    return os.environ.get(FLAG, '0').strip() == 'owner'


def trusted(text) -> bool:
    """Did the SERVER write this approved text's reading line? (the review of #767, S2/SF-1 and round 3, S-1.) Never when the flag
    is not `owner` in this process: with the flag off or unset every reader of text is main's reader, whatever the text says
    (a typed reading line, a forged marker block). With the flag on: true only when the text holds exactly ONE brief marker (a
    typed second marker makes the text untrusted) and, after it, the reading line carrying that marker's fingerprint. A line
    typed anywhere else (the request, a free-text answer) is plain text: nothing is switched on and the text is never rewritten.
    KNOWN EXCEPTION, flag on only, FOR ANY ACCOUNT WHILE THE FLAG IS ON IN THE PROCESS (round 4, S-1': `ProductArchitect.compile`
    runs outside a turn and does not know the account; the repository sets the flag nowhere, no infra, workflow or vercel.json
    entry, so it is on only where the owner enters it in the deployment's environment): a raw prompt that is ENTIRELY a forged
    marker block with a forged line (a customer-supplied prompt to a build route) is trusted, because the fingerprint cannot be recomputed from the text and no server secret is
    involved; main trusts a forged "Customer exclusions v1" line in such a block the same way
    (`product_architect.read_customer_exclusions`). What it switches on is only the reading of the exclusions the same
    customer wrote. Pinned by tests/test_intake_explicit_brief.py (RoundThree)."""
    if not _flag_on() or not isinstance(text, str) or READING_LINE not in text:
        return False
    markers = _MARKER_RX.findall(text)
    if len(markers) != 1 or text.count('--- Approved project brief') != 1:
        return False
    at = _MARKER_RX.search(text).end()
    return re.search(r'(?<!\S)' + re.escape(READING_LINE + ' ' + markers[0]) + r'(?!\S)', text[at:]) is not None


_EXCL = contextvars.ContextVar('lead_exclusion_reading', default=False)   # ONLY the exclusion list (the worker, compile, strong_cues)


def reads(text: str = '') -> bool:
    """Is the owner's exclusion list the one to read? In the owner's flagged turn, inside a compile or a stamped brief's reading
    (`_EXCL`: the exclusion list and nothing else of the scope), or for an approved text the server marked."""
    return scoped() or _EXCL.get() or trusted(text)


def stamped(brief) -> bool:
    return ((getattr(brief, 'assets', None) or {}).get(KEY) or {}).get('reading') == 'v2'


@contextlib.contextmanager
def for_brief(brief):
    """Inside, ONLY the exclusion list is switched on (`reads()` is true; `scoped()` stays false) when the brief was stamped by the
    owner's flagged turn (the worker, a route, `discovery._ctx`)."""
    token = _EXCL.set(True) if stamped(brief) else None
    try:
        yield
    finally:
        if token is not None:
            _EXCL.reset(token)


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
_ABOUT_THE_SITE = re.compile(r'טופס|טפס|הרשמה|הרשמת|הזמנה|מבקר|לקוח|גולש|נרשמ|אורח|form|sign-?up|registration|visitor|customer|client|guest|booking', re.I)


def no_questions(message: str) -> bool:
    """Does the customer tell US not to ask ("אל תשאל", "תחליט בעצמך")? Not when the sentence is about the site's own form or its
    visitors ("בלי שאלות מיותרות בטופס ההרשמה", "Do not ask visitors for their email in the form"): that is an instruction for the
    site, not a delegation of our questions (round 3, N-2)."""
    for sentence in re.split(r'[.!?\n;]+', message or ''):
        if re.search(NO_QUESTIONS_RX, sentence, re.I) and not _ABOUT_THE_SITE.search(sentence):
            return True
    return False


KEY = 'lead_explicit'          # brief.assets[KEY] = {'fields': {field: {value, quote}}, 'defaults': {key: text}}

_HEB = '֐-׿'
_PERSON = r'(?:שם(?:\s+מלא)?|טלפון|נייד|מייל|אימייל|דוא"ל|email|e-mail|phone|name)'
_SEP = r'(?:\s*(?:,|ו-?|and|&)\s*)'
_PERSON_PAIR = _PERSON + r'(?:' + _SEP + _PERSON + r'){0,5}'
_CONTACT = r'טלפון|נייד|מייל|אימייל|דוא"ל|e-?mail|phone'
# ---- V2 WIP-5, review of #767 round 3 (B-1): the four SENSITIVE stamps (personal data, who signs in, the pictures, the logo) are read
# by CLOSED TEMPLATES. A sentence stamps only when the WHOLE sentence (`re.fullmatch`, after the bullet mark is cut) is one of the
# templates below: an allowed opener from a small closed set, the content phrase, an optional tail ("בלבד" / "only" / "ותו לא").
# Any other word before or after the content phrase: no stamp, and the question is asked as on main. Not a list of words that
# CANCEL a sentence (that list can never be finished): a list of the sentences that COUNT. `positive` stays as a second layer.
_OPEN_HE = (r'(?:(?:יהיה|יהיו|ייכלל|ייכללו|יכלול)\s+(?:באתר\s+)?|(?:האתר\s+(?:יכלול|יציע)|באתר\s+(?:יהיה|יהיו)|להוסיף)\s+'
            r'|(?:נדרש|נדרשת|צריך|צריכה|צריכים|רוצים|רוצה)\s+|(?:אנחנו|אנו)\s+רוצים\s+|אני\s+רוצה\s+)?')
_OPEN_EN = (r'(?:(?:we|i)\s+want\s+|the\s+site\s+(?:will\s+have|will\s+include)\s+|there\s+will\s+be\s+'
            r'|include\s+|add\s+)?(?:an?\s+)?')
_TAIL = r'(?:\s+(?:בלבד|ותו\s+לא|only))?'
_FORM_CORE = (r'(?:טופס|form)(?:\s+(?:הרשמה|יצירת\s+קשר|פנייה|פניה|contact|sign-?up|registration))?\s+(?:עם|הכולל|with)\s+(?P<pair>'
              + _PERSON_PAIR + r')')
_SUBJECT = (r'(?:the\s+)?ה?(?:הרשמה|פנייה|פניה|הזמנה|יצירת\s+קשר|השארת\s+פרטים|רישום|registration|sign-?up|signing\s+up|booking|inquiry|enquiry|contact)')
_COMPL = r'(?:\s+(?:ל\S{2,15}(?:\s+(?:ראשוני|ראשונה|ניסיון|חינם|הראשון|חדש|חדשים))?|for\s+(?:an?\s+|the\s+)?\w+(?:\s+(?:class|session|lesson|consultation))?))?'
_COPULA = r'\s+(?:היא|הוא|הינה|הינו|תהיה|יהיה|is|will\s+be)\s+(?:an?\s+)?'
_KEEPS_FORM = re.compile(_OPEN_HE + _OPEN_EN + _FORM_CORE + _TAIL, re.I)                         # "טופס עם שם וטלפון בלבד"
_KEEPS_SUBJECT = re.compile(_SUBJECT + _COMPL + _COPULA + _FORM_CORE + _TAIL, re.I)               # "הרשמה לשיעור היא טופס עם שם וטלפון בלבד"
_KEEPS_SAVED = re.compile(
    r'(?:ה)?(?:הרשמה|הרשמות|פניות|פנייה|פניה|טפסים|נתונים|פרטים|הזמנות)\s+(?:נשמר(?:ת|ים|ות)?|יישמר(?:ו|ת)?)\s+'
    r'(?:במסד|בבסיס)\s+(?:ה)?נתונים(?:\s+אמיתי)?' + _TAIL
    + r'|(?:the\s+)?(?:sign-?ups?|registrations?|bookings?|inquiries|submissions|orders|reservations)\s+(?:is|are)\s+(?:saved|stored|kept)\s+in\s+'
      r'(?:a|the)\s+(?:real\s+)?database' + _TAIL, re.I)
_BULLET_LEAD = re.compile(r'^\s*(?:[•·*\-–]|\d+[.)])\s+')


_INVISIBLE = re.compile('[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\u00ad]')


def _plain(text: str) -> str:
    """`text` without the invisible direction and joiner marks ("לא<RLM> צריך" is "לא צריך")."""
    return _INVISIBLE.sub('', text or '')


def _core(sentence: str) -> str:
    """One sentence as the templates see it: spaces collapsed, a leading bullet or number cut. An invisible mark inside it is NOT
    cut: a sentence with one is not a template match (the neighbours and `positive` do read through such marks)."""
    return _BULLET_LEAD.sub('', ' '.join((sentence or '').split())).strip()


_SENTENCE = re.compile(r'[.\n;!?]+')
_SENTENCE_MAX = 600       # a "sentence" longer than this is a pasted block, not one statement: it is never read

# ---- V2 WIP-5, review of #767 (B1/B3): the readers are POSITIVE-ONLY. A sentence may answer a sensitive question only when it is
# a plain declarative statement of the customer's own site. A question, a condition, a wish for later, another site's feature, a
# negation ANYWHERE in the sentence, or a "but / except" that adds an exception: no stamp, and the question is asked as on main.
_W0, _W1 = r'(?<![' + _HEB + r'\w])', r'(?![' + _HEB + r'\w])'
_REJECT = re.compile(
    _W0 + r'(?:ו|ש|כש|ל|ה)?(?:' + '|'.join((
        r'בלי|לא|אין|אל|ללא|אינו|אינה|אינם|אסור|לעולם|בלעדי|שום|אף|אפס|מבלי|בלא',                                       # negation
        r'אם|במידה|אולי|נחשוב|נשקול|בעתיד|בהמשך|כרגע|בינתיים|פעם|בשלב\s+הבא|אפשר\s+ש',             # condition, wish, later
        r'אצל|אצלם|מתחר\w*|אתרים\s+אחרים|אתר\s+אחר|באתר\s+של|כמו\s+ב\w+|כמו\s+אצל',               # another site
        r'ישן|ישנה|הישן|הישנה|הקודם|הקודמת|בעבר|היה|היו|הייתה',                                   # a site that is gone
        r'אבל|אלא|חוץ\s+מ\w*|למעט|פרט\s+ל\w*|מלבד|בכל\s+זאת',                                      # an exception
        r'במקום|תסיר\w*|הסר\w*|להסיר|בטל\w*|תבטל\w*|מחק\w*|תמחק\w*|הימנע\w*|להימנע|תימנע\w*|דלג\w*|לדלג'
        r'|הוצא\w*|להוציא|נוותר|תחליפ\w*|החליפ\w*',                                               # remove, replace, avoid
        r'האם|למה|איך|כמה|מתי|איפה|מדוע',                                                           # a question word
        r'מה\s+עם|מה\s+דעתך|מה\s+אם',
        r'האחרון|האחרונה|הכי\s+פחות|פחות\s+מכל',
    )) + r')' + _W1
    + r'|' + _W0 + r'(?:no|not|never|none|nothing|nobody|neither|nor|zero|without|last\s+thing|least|cannot|can\'t|don\'t|doesn\'t|isn\'t|aren\'t|won\'t|if|unless|maybe|perhaps|'
      r'later|future|compet\w*|other\s+sites?|but|except|however|although|though|whether|should|could|would|why|how|where|when|what|who|do\s+you|can\s+you|'
      r'instead|remov\w*|avoid\w*|skip\w*|drop\w*|delet\w*|cancel\w*|hide|hidden|exclud\w*|out\s+of\s+scope|old|previous\w*|former\w*|was|were|used\s+to)' + _W1
    + r'|(?:❌|🚫|✗|✘|~~)',                                                                           # a struck-out or crossed-out item
    re.I)

_HEADING_MAX = 120
# the headings under which a list counts as what the site HAS. Any other heading, and a list with no heading line at all, has a
# polarity that is not known, and what stands under it is never stamped ("דברים שלא צריך באתר" with no colon, a long heading,
# "שלב ב׳:", "V2:").
_AFFIRM_HEADING = re.compile(
    r'(?:מה\s+)?(?:כן|כולל|שכן)(?:\s+(?:באתר|בו))?|האתר\s+(?:כולל|יכלול|צריך\s+לכלול)|באתר\s+(?:יהיה|יהיו|יש)|(?:דרישות|תכונות)(?:\s+(?:עיקריות|נדרשות|הנדרשות|חובה|מבוקשות|הכרחיות|האתר|לאתר|מהאתר))?'
    r'|פונקציות|פיצ\'רים|יכולות|מה\s+(?:צריך|אנחנו\s+רוצים|אני\s+רוצה|רוצים)(?:\s+באתר)?|(?:(?:required|main|key|must-have)\s+)?(?:requirements|features)|(?:the\s+)?site\s+(?:includes|has|should\s+have)'
    r'|what\s+we\s+want|must[- ]haves?|include|included|in\s+scope', re.I)


def _heading(line: str) -> bool:
    """A line that introduces the lines under it: it ends with a colon (or is a markdown heading)."""
    s = line.strip()
    return bool(s) and len(s) <= _HEADING_MAX and (s.endswith(':') or s.startswith('#'))


def _affirmative_heading(line: str) -> bool:
    words = ' '.join(re.sub(r'[#:*_\d.)(\-–]+', ' ', line).split())
    return bool(_AFFIRM_HEADING.fullmatch(words)) and _REJECT.search(words) is None


# the NEXT sentence takes it back ("זה מיותר", "לא צריך את זה", "not needed", "scratch that")
_RETRACT = re.compile(_W0 + '(?:' + '|'.join((
    r'(?:את\s+)?זה\s+(?:לא|מיותר|בוטל)|זאת\s+(?:לא|מיותר)|מיותר(?:ים|ת|ה)?|לא\s+(?:צריך|צריכים|צריכה|נחוץ|נחוצה|רלוונטי|רלוונטית|משנה)'
    r'|אין\s+(?:צורך|טעם)|ביטול|בטלו|תבטלו|תבטל|התעלמו|התעלם|תתעלמו|תתעלם|תשכחו|תשכח|שכחו|שכח|סליחה|טעיתי'
    r'|לא\s+(?:רוצים|רוצה)|ממש\s+לא|(?:ל?הורי?ד|תורידו|תוריד)\w*(?:\s+אות\w+)?|(?:ל|ת)?(?:הסר|הוצ)\w*\s+אות\w+',
    r'not\s+(?:needed|necessary|required|wanted|for\s+us)|unnecessary|overkill|nope|scratch\s+that|forget\s+(?:it|that|this)|ignore\s+(?:that|this|it)'
    r'|never\s*mind|no\s+need|disregard|cancel(?:led)?|my\s+mistake|sorry|(?:do\s*n.?t|do\s+not)\s+want|drop\s+(?:it|that|this)|remove\s+(?:it|that|this)'
    r'|get\s+rid\s+of|take\s+(?:it|that)\s+(?:out|off)')) + ')' + _W1, re.I)
# a bare "לא" / "No." that opens a sentence is a retraction too
_RETRACT_BARE = re.compile(r'^\W*(?:לא|no|nope)\W*(?:$|(?=\s))', re.I)
# ---- round 4, B-1: the sentences AROUND a match are read too. A cue in the sentence before it or the one after it (a negator, a removal,
# a competitor, an old site, an example, a hypothesis, a take-back) and the match is not the customer's own wish: no stamp.
_CONTEXT_CUE = re.compile(_W0 + r'(?:נניח|לדוגמה|לדוגמא|דוגמה|למשל|ציטוט|הלקוח\s+כתב|נמחק\w*|נמחקים|are\s+deleted|for\s+example|e\.g\.|suppose|imagine|quote|quoted|the\s+client\s+wrote)' + _W1, re.I)
# the paragraph (up to a blank line) after a sentence about the site the customer already HAS is about that site
_OLD_SITE = re.compile(
    _W0 + r'(?:ה?אתר\s+(?:ה)?(?:נוכחי|קיים|ישן|הנוכחי|הקיים|הישן)(?:\s+שלנו)?|האתר\s+שלנו\s+(?:היום|כיום|כרגע)|האתר\s+הנוכחי|אתר\s+קיים'
    r'|(?:our|the|my)\s+(?:current|existing|old|present)\s+(?:web\s*)?site|current\s+(?:web\s*)?site|existing\s+(?:web\s*)?site)' + _W1, re.I)


# the CLOSED set of neighbours that are plain facts of the owner's own briefs and never take anything back. Each is an EXACT sentence
# (full match after the spaces are collapsed and the end mark is cut), not a family of sentences:
#   "בלי כניסה ובלי חשבון משתמש"            tests/fixtures/ofek_studio_brief_owner_2026-12-15.txt (the line before its form sentence)
#   "אין תמונות מהלקוח"                      both owner briefs (next to the picture sentence)
#   the logo's own condition                 both owner briefs (the sentence after the logo request)
#   "המבקרים רק ממלאים טופס, בלי חשבון"      the owner's pasted answer of 2026-12-15 (ANSWER_ADMIN of tests/test_intake_explicit_brief.py)
#   "כניסה למנהל בלבד, הלקוחות לא מתחברים"   the owner's admin-only wording (the ADMIN variant of the studio brief in that test file)
# Nothing else is exempt; a take-back is evaluated BEFORE this set (`_cue`), so "לא, בלי הרשמה ובלי חשבון" is a cue.
_NEUTRAL_SENTENCES = frozenset((
    'בלי כניסה ובלי חשבון משתמש', 'אין תמונות מהלקוח', 'המבקרים רק ממלאים טופס, בלי חשבון', 'כניסה למנהל בלבד, הלקוחות לא מתחברים'))
_NEUTRAL_LOGO_CONDITION = re.compile(r'אם אי אפשר, השאר את השם בפונט יפה(?: וכתוב לי(?: שזה מה שקרה)?)?')   # the owner's sentence and its two shorter forms


def _is_owner_fact(core: str) -> bool:
    return core in _NEUTRAL_SENTENCES


def _is_logo_condition(core: str) -> bool:
    return _NEUTRAL_LOGO_CONDITION.fullmatch(core) is not None


def _neutral(sentence: str) -> bool:
    core = _core(sentence).strip(' .,;:!')
    return bool(core) and (_is_owner_fact(core) or _is_logo_condition(core))


# round 5, S-1: ANY earlier sentence of the paragraph that is about another site (the customer's existing or old one, the previous agency's,
# a competitor's) means the rest of that paragraph is about it
_OTHER_SITE = re.compile(
    _W0 + r'(?:הקודמת|הקודם|הקודמים|שבנתה|שבנה|המתחר\w*|מתחר\w*|הישן|הישנה|הנוכחי|הנוכחית|הקיים|הקיימת|previous|former|competitors?|rivals?|our\s+current|old\s+site|existing\s+site|current\s+site)' + _W1, re.I)


def _cue(sentence: str, *, wide: bool = True, lenient: bool = False) -> bool:
    """Does this NEIGHBOURING sentence or line say anything that takes a template match back or puts it in another site / a
    hypothesis? `wide`: the whole cue set (the sentence right before or right after); not wide: only the take-backs. `lenient`
    (2026-12-16, only the readers of a LABELLED line: `explicit_form_fields`): the plain negation words of `_REJECT` are not a cue,
    because a brief that says what it does not have puts such a sentence next to every fact ("בלי אנימציות כבדות", "ולא של
    לקוחות"); a take-back, an example, a quote and another site still are."""
    sentence = _plain(sentence)
    if not sentence.strip():
        return False
    if _RETRACT.search(sentence) is not None or _RETRACT_BARE.match(sentence.strip()) is not None:
        return True       # a take-back first: nothing launders it
    if _neutral(sentence):
        return False
    return wide and ((not lenient and _REJECT.search(sentence) is not None) or _CONTEXT_CUE.search(sentence) is not None
                     or _OLD_SITE.search(sentence) is not None or (lenient and (_OTHER_SITE.search(sentence) is not None or _NO_FORM.search(sentence) is not None)))

_CUT_IN_LINE = re.compile(r'[.;!?]+')
_ITEM_LINE = re.compile(r'^\s*(?:[•·*\-–]|\d+[.)])\s+')


def sentences(text: str, *, lenient: bool = False):
    """(start, end, blocked) of each sentence of `text`, cut at . ; ! ? and a new line. `blocked` is true for a sentence that
    must not be read as a statement of the customer's own site: it ends with a question mark; it is a heading; it stands under
    a heading that is not AFFIRMATIVE (a colon heading or "#" heading: only the closed `_AFFIRM_HEADING` set is, "דברים שלא צריך
    באתר:" never) up to the next blank line or heading; it is a list item (a bullet or a numbered line) whose nearest line above
    that is not itself a list item is not an affirmative heading (a negative heading with no colon, a long one and a numbered
    title are not); or the NEXT sentence takes it back (`_RETRACT`). Round 3, B-1. Linear. `lenient`: see `_cue`."""
    text = text or ''
    spans = []                       # (start, end, blocked, paragraph)
    prose_blocked = False            # inside a non-affirmative colon heading's section (until a blank line or another heading)
    items_ok = False                 # the nearest non-item line above is an affirmative heading
    base, para = 0, 0
    for line in text.split('\n'):
        if not line.strip():
            prose_blocked = False
            para += 1
        elif _heading(line):
            aff = _affirmative_heading(line)
            prose_blocked, items_ok = not aff, aff
            para += 1                # a heading starts a new paragraph
            spans.append((base, base + len(line), True, para))
        else:
            item = _ITEM_LINE.match(line) is not None
            blocked = prose_blocked or (item and not items_ok)
            if not item:
                items_ok = False
            at = 0
            for m in _CUT_IN_LINE.finditer(line):
                spans.append((base + at, base + m.start(), blocked or '?' in m.group(0), para))
                at = m.end()
            spans.append((base + at, base + len(line), blocked, para))
        base += len(line) + 1
    # round 4, B-1 / round 5, S-1: the sentences AROUND each one are read. `real`: the non-empty spans in order. One linear pass computes each
    # sentence's cues once; `later[k]` is true when a take-back stands anywhere after sentence k in its own paragraph.
    real = [i for i, (a, b, _x, _p) in enumerate(spans) if text[a:b].strip()]
    pos = {i: k for k, i in enumerate(real)}
    segs = [text[spans[i][0]:spans[i][1]] for i in real]
    paras = [spans[i][3] for i in real]
    wide = [_cue(x, lenient=lenient) for x in segs]
    narrow = [_cue(x, wide=False) for x in segs]
    later = [False] * len(real)
    for k in range(len(real) - 2, -1, -1):
        later[k] = paras[k + 1] == paras[k] and (narrow[k + 1] or later[k + 1])
    old_para: set[int] = set()
    out = []
    for i, (a, b, blocked, p) in enumerate(spans):
        if i in pos:
            k = pos[i]
            here = text[a:b]
            if p in old_para or _OLD_SITE.search(here) is not None or _OTHER_SITE.search(here) is not None:   # the paragraph is about another site
                blocked = True
                old_para.add(p)
            if not blocked and ((k > 0 and wide[k - 1]) or (k + 1 < len(real) and wide[k + 1]) or later[k]):   # the IMMEDIATE neighbours cross a blank line or a heading (round 6); the wide rules stay inside the paragraph
                blocked = True
        out.append((a, b, blocked))
    yield from out


def positive(sentence: str, ended_by_question: bool = False, *, allow=()) -> bool:
    """True when the sentence is a plain declarative statement: no question mark, no negation, condition, wish for later,
    other-site subject or exception anywhere in it. `allow`: spans (regexes) the caller's own phrase contains (the "לא" of
    "הלקוחות לא נכנסים"), cut out before the check."""
    sentence = _plain(sentence)
    if ended_by_question or '?' in sentence or len(sentence) > _SENTENCE_MAX:
        return False
    for rx in allow:
        sentence = re.sub(rx, ' ', sentence)
    return _REJECT.search(sentence) is None


def positive_text(text: str) -> str:
    """The plain declarative sentences of `text`, one per line; every other sentence (a question, a negation, a condition...)
    is left out. What a reader of "we make all the pictures" looks at: "אל תצרו בעצמכם תמונה לכל אחד" says the opposite."""
    text = text or ''
    return '\n'.join(text[a:b] for a, b, q in sentences(text) if text[a:b].strip() and positive(text[a:b], q))


def _trim(text: str, limit: int) -> str:
    """`text` cut at a word boundary with an ellipsis when it is longer than `limit` (a quote never ends in half a word)."""
    text = _core(text)
    if len(text) <= limit:
        return text
    cut_at = text.rfind(' ', 0, limit)
    return text[:cut_at if cut_at > limit // 2 else limit].rstrip(' ,;:-') + '…'


def _quote(sentence: str) -> str:
    from . import conversation_agent as A
    return _trim(sentence, A.QUOTE_MAX)


def _keeps(sentence: str) -> bool:
    """Does one sentence say the site keeps what a visitor fills in? Only when the WHOLE sentence is one of the templates: a form
    with name/phone (a contact word is required), "<the sign-up> is a form with name and phone", or the sign-ups saved in a
    database. Anything else around the phrase: no."""
    core = _core(sentence)
    for rx in (_KEEPS_FORM, _KEEPS_SUBJECT):
        m = rx.fullmatch(core)
        if m and re.search(_CONTACT, m.group('pair'), re.I):
            return True
    return _KEEPS_SAVED.fullmatch(core) is not None


_LOGIN_HEAD_WORDS = frozenset((
    'בלי', 'ללא', 'אין', 'לא', 'כניסה', 'כניסות', 'התחברות', 'חשבון', 'חשבונות', 'משתמש', 'משתמשים', 'סיסמה', 'סיסמאות', 'הרשמה',
    'למערכת', 'לאתר', 'ללקוחות', 'login', 'logins', 'sign', 'in', 'signin', 'account', 'accounts', 'password', 'passwords', 'user',
    'users', 'no', 'without', 'and', 'or', 'a', 'any', 'את', 'של'))


def _purely_login(head: str) -> bool:
    """Is `head` ONLY sign-in words and negators ("בלי כניסה ובלי חשבון משתמש")? One more word ("ובלי מסד", "ולא נאחסן") and it is not."""
    words = re.findall(r'[\w"\'-]+', head.lower())
    if not words or len(words) > 12 or not any(w.lstrip('ו') in ('בלי', 'ללא', 'אין', 'לא', 'no', 'without') for w in words):
        return False
    return all(w in _LOGIN_HEAD_WORDS or w.lstrip('ו') in _LOGIN_HEAD_WORDS for w in words)


def _after_login_head(sentence: str) -> str:
    """"בלי כניסה ובלי חשבון משתמש: הרשמה לשיעור היא טופס עם שם וטלפון בלבד": the negation before the colon is about signing in
    (the owner's own brief says it this way); what follows it is a statement of its own. Cut at the colon ONLY when the head
    is purely negated sign-in words (review of #767 round 2, BL-1): "בלי כניסה ובלי מסד: טופס..." and "the last thing we want:
    a form..." keep the whole sentence, which `positive` then refuses."""
    head, colon, tail = sentence.partition(':')
    if colon and _purely_login(head):
        return tail
    return sentence


def _personal_quotes(text: str) -> list[str]:
    """The quote of EVERY plain declarative sentence of `text` that says the site keeps what a visitor fills in; [] when there is
    none or the text also says the site keeps nothing (conversation_agent.mixed_signal / a "no" clause)."""
    from . import conversation_agent as A
    text = text or ''
    quotes = []
    for a, b, blocked in sentences(text):
        sent = _after_login_head(text[a:b])
        if sent.strip() and not blocked and positive(sent) and _keeps(sent):
            quotes.append(_quote(sent))
    if not quotes or A.mixed_signal('personal_data', text) or 'no' in A._clause_values('personal_data', text):
        return []
    return quotes


def explicit_personal_data(text: str):
    """('yes', quote) when a plain declarative sentence of the customer's own request says the site keeps what a visitor fills
    in; None otherwise (nothing is guessed, the question is asked). Positive-only: see `positive` and `sentences` (a sentence
    under a negative heading is never read)."""
    quotes = _personal_quotes(text)
    return ('yes', quotes[0]) if quotes else None


# the pictures: ONE sentence that STARTS with the request ("את כל התמונות צור בעצמך"), then nothing or a comma/colon and the customer's own
# description of them (positive, not taken back). Round 3, B-1: the head is anchored at the start of the sentence, so a negator, a
# verb of removing, a third party or "for example" before it leaves it unread. The description after the comma is free text (the
# owner's briefs describe the style and the list there), and it must itself pass `positive` and `_RETRACT`.
_GEN_HE = r'(?:את\s+)?כל\s+התמונות\s+(?:צור|צרו|תיצור|תיצרו|תייצר|תייצרו|ייצר|ייצרו)(?:\s+(?:בעצמך|בעצמכם|לבד))?'
_GEN_EN = r'(?:please\s+)?(?:generate|create|make)\s+all\s+(?:the\s+)?(?:images|pictures)(?:\s+(?:yourself|yourselves))?'
_BY_US_EACH = (r'(?:צרו|צור|תיצרו|תיצור|תייצרו|תייצר|ייצרו|ייצר)\s+(?:בעצמכם|בעצמך|לבד)\s+תמונה\s+לכל\s+אחד')
_FREE_TAIL = r'(?:\s*[,:]\s*(?P<tail>\S.*))?'
_ALL_OURS = re.compile(r'(?P<head>' + _GEN_HE + '|' + _GEN_EN + r')' + _FREE_TAIL, re.I)
_ANY_OURS = re.compile(r'(?P<head>' + _GEN_HE + '|' + _GEN_EN + '|' + _BY_US_EACH + r')' + _FREE_TAIL, re.I)
_BY_US_REPLY = re.compile(r'(?P<head>' + _BY_US_EACH + r')' + _FREE_TAIL)


def _tail_ok(m) -> bool:
    tail = m.group('tail')
    return tail is None or (positive(tail) and _RETRACT.search(tail) is None)


def _ours_sentences(text: str, rx) -> list[tuple[str, 're.Match']]:
    """The sentences of `text` that FULLY match `rx` (after the bullet mark), not blocked by their context, with the match."""
    text = text or ''
    found, before = [], ''
    for a, b, blocked in sentences(text):
        core = _core(text[a:b])
        m = None if blocked or not core or len(core) > _SENTENCE_MAX else rx.fullmatch(core)
        short_no = bool(before) and len(before.split()) <= 4 and _REJECT.search(before) is not None   # "שום תמונה." / "No pictures."
        if m and _tail_ok(m) and not short_no:
            found.append((core, m))
        if core:
            before = core
    return found


_PER_X = re.compile(r'תמונה\s+לכל\s+((?:[^\s,.;:]+\s+){0,2}[^\s,.;:]+)')
_NUMBERED = re.compile(r'^\s*(\d+)[.)]\s+(\S.*)$')
_BULLETED = re.compile(r'^\s*[•·*\-–]\s+(\S.*)$')
_ITEM_CUT = re.compile(r'(?::|\(|,|\.|\s[–—-]\s|\d|₪)')       # no leading \s*: it made the split quadratic on a run of spaces
_ITEM_WORDS = 4          # capability_planner.MAX_ANSWER_ITEM_WORDS: a longer name is a sentence, not an item
_KINDS_MAX, _HEADS_MAX = 8, 80      # the loops below are kinds x headings x lines: bounded, a request names a handful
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
    if not _ours_sentences(text, _ALL_OURS):
        return ()
    kinds = []
    for m in _PER_X.finditer(text):
        stem = _stem(m.group(1).split()[-1])
        if len(stem) >= 3 and stem not in kinds:
            kinds.append(stem)
        if len(kinds) >= _KINDS_MAX:
            break
    lines = text.splitlines()
    heads = [i for i, line in enumerate(lines) if len(line) <= 400 and _NUMBERED.match(line)][:_HEADS_MAX]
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

ADMIN_LOGIN_DEFAULT_EN = ('declared default: you said customers do not sign in and said nothing about your own sign-in, so no sign-in is built. A sign-in '
                          'cannot be built on this platform yet, and without one what visitors fill in the form is kept in the database but cannot be '
                          'read on the site. If you want to sign in yourself, write it: it will be shown here as a request we cannot build yet')
ADMIN_LOGIN_DEFAULT_HE = ('ברירת מחדל שקבענו: כתבתם שלקוחות לא מתחברים ולא כתבתם דבר על כניסה שלכם, ולכן לא נבנית כניסה. כרגע אי אפשר לבנות כניסה '
                          'באתר, ובלי כניסה מה שהמבקרים ממלאים בטופס נשמר במסד הנתונים אבל אי אפשר לקרוא אותו באתר. אם תרצו להיכנס בעצמכם, כתבו: '
                          'זה יוצג כאן כבקשה שעדיין אי אפשר לבנות')


ADMIN_REQUEST_EN = ('you asked for a sign-in for the business owner. That cannot be built on this platform yet, so the site is built with no sign-in, '
                    'and what visitors fill in the form is kept in the database and cannot be read on the site until there is a sign-in')
ADMIN_REQUEST_HE = ('ביקשתם כניסה לבעל העסק. את זה אי אפשר לבנות כרגע על הפלטפורמה, לכן האתר ייבנה בלי כניסה, והפניות מהטופס יישמרו '
                    'ולא ייקראו באתר עד שתהיה כניסה')


# the owner's own sign-in asked for in any plain wording of a reply ("אני רוצה כניסה לבעל העסק", "רק אני אתחבר כדי לראות את הפניות"): not a
# stamp of anything (the platform cannot build it), only the reason to SAY that it cannot. The same words `_SIGN_CUE` reads as a contradiction.
_OWNER_SIGNIN = re.compile(_W0 + r'[ובלכש]{0,2}ה?(?:כניסה\s+(?:ל|של\s+)?(?:מנהל|בעל|בעלים|אדמין)|(?:מנהל|אדמין|בעלים)\s+(?:נכנס|מתחבר|ייכנס)'
                           r'|אתחבר|נתחבר|אכנס|(?:פאנל|אזור|איזור)\s+ניהול|מסך\s+ניהול|ממשק\s+ניהול)|\badmin\s+(?:panel|area|login)|\bi\s+(?:will\s+)?(?:log|sign)\s*in\b', re.I)


def owner_signin_request(text: str) -> str | None:
    """The quote of the first plain declarative sentence of `text` that asks for a sign-in for the owner, or None."""
    text = text or ''
    for a, b, _blocked in sentences(text, lenient=True):
        sent = text[a:b]
        if sent.strip() and positive(sent) and _OWNER_SIGNIN.search(_plain(sent)):
            return _quote(sent.strip())
    return None


_PLAIN_NAME = re.compile(r'(?:^|\n)[ \t]*שם[ \t]*:[ \t]*([^\n,.–—:]{2,40}?)[ \t]*(?=[–—,.\n]|$)')
_ADDRESS_LINE_MAX = 300     # a labelled address is one short line; a longer one is not read


def plain_name(text: str) -> str | None:
    """The one business name of a plain "שם: ..." line (no "שם העסק" label anywhere), or None: a brief that lists two such lines
    names two and is asked."""
    names = list(dict.fromkeys(' '.join(m.group(1).split()) for m in _PLAIN_NAME.finditer(text or '')))
    return names[0] if len(names) == 1 else None


def plain_address(text: str) -> str | None:
    """The labelled address of a brief ("כתובת: הרצל 41, קומה 2, רחובות"): the line has a house number, as the street reader
    needs one. None when there is no such line. One pass over the lines (the old single regex was cubic on trailing spaces)."""
    for line in (text or '').split('\n'):
        line = line.strip(' \t')
        if not line.startswith('כתובת') or len(line) > _ADDRESS_LINE_MAX:
            continue
        rest = line[len('כתובת'):].lstrip(' \t')
        if not rest.startswith(':'):
            continue
        value = rest[1:].strip(' \t')
        if value.endswith('.'):
            value = value[:-1].rstrip(' \t')
        if value and any(ch.isdigit() for ch in value):
            return ' '.join(value.split())
    return None


# ---- who signs in (round 3, B-2): ONE sentence of CLAUSES (cut at a comma, a colon...), and EVERY clause is one of the templates; the
# sentence stamps when it holds an admin-only clause ("only" kind) or the owner-sees clause together with the admin-password clause.
# The subject is the admin (מנהל, אדמין, בעל האתר, "אני"), the verb or noun is a sign-in, and the OBJECT is a management or site
# noun: "רק המנהל מתחבר למערכת הסאונד", "רק אני מתחבר לוויפיי" and "הלקוחות לא מתחברים לחשמל" are not these.
_ADMIN_NOUN_FOR = r'(?:מנהל|מנהלים|בעל\s+העסק|בעל\s+האתר|בעלים|אדמין)'          # "כניסה למנהל" / "כניסה של בעל האתר"
_ADMIN_WHO = r'(?:מנהל|המנהל|בעל\s+העסק|בעל\s+האתר|הבעלים|בעלים|אדמין|האדמין)'      # the subject of "רק <who> מתחבר"
_ADMIN_OBJECT = (r'(?:אזור\s+ה?ניהול|ממשק\s+ה?ניהול|לוח\s+ה?בקרה|דשבורד|מערכת\s+ה?ניהול|ניהול\s+האתר|הניהול)')
_CLAUSE_KINDS = (
    ('only', re.compile(r'(?:כניסה|התחברות)\s+(?:רק\s+)?(?:ל|של\s+)' + _ADMIN_NOUN_FOR + r'(?:\s+בלבד)?')),
    ('only', re.compile(r'רק\s+(?:אני|' + _ADMIN_WHO + r')\s+(?:מתחבר|נכנס|יכול\s+להתחבר|יכול\s+להיכנס)\s+(?:ל|אל\s+)' + _ADMIN_OBJECT
                        + r'(?:\s+עם\s+סיסמה)?')),
    ('only', re.compile(r'(?:(?:the\s+)?(?:admin|manager|owner)[- ]only\s+(?:login|sign-?in|access)|(?:login|sign-?in|access)\s+(?:for|by)\s+'
                        r'(?:the\s+)?(?:admin|manager|owner)s?(?:\s+only)?|only\s+(?:the\s+)?(?:admin|manager|owner|i)\s+(?:can\s+)?'
                        r'(?:log|sign)s?\s*in(?:to)?\s+(?:to\s+)?(?:the\s+)?(?:site|website|admin(?:\s+(?:panel|area|dashboard))?|dashboard'
                        r'|management\s+(?:area|panel)))', re.I)),
    ('sees', re.compile(r'רק\s+(?:אני|המנהל|בעל\s+העסק|הבעלים)\s+(?:רואה|רואים|רואות)\s+את\s+(?:ה)?(?:פניות|נרשמים|נרשמות|פרטים|רשימה|הרשמות)'
                        r'(?:\s+(?:באתר|שהשאירו\s+באתר))?')),
    ('pw', re.compile(r'עם\s+סיסמת\s+(?:ה)?(?:מנהל|אדמין|בעל\s+העסק)')),
    ('others', re.compile(r'(?:ה)?(?:לקוחות|מבקרים|גולשים|משתמשים)\s+לא\s+(?:מתחברים|נכנסים)(?:\s+(?:ל|אל\s+)(?:אתר|האתר|אזור\s+ה?ניהול|מערכת\s+ה?ניהול))?'
                          r'|(?:customers|visitors|users|clients)\s+(?:do\s+not|don\'t|cannot|can\'t)\s+(?:log|sign)\s*in', re.I)),
)
# somebody ELSE signs in, in any wording; a real login noun or a verb of signing in, never a bare "נכנסים" (the kitchen)
_LOGIN_WORDS = re.compile(
    r'מתחבר\w*|התחבר\w*|סיסמ\w*|קוד\s+אישי|אזור\s+אישי|חשבון\s+(?:אישי|משתמש)|חשבונות|מנוי\w*|חברים\s+רשומים|לקוחות\s+רשומים'
    r'|נכנס(?:ים|ות|ת)?\s+(?:ל(?:מערכת|חשבון|אזור|ממשק|ניהול)|עם|באמצעות)'
    r'|כניסה\s+(?:ל(?:מערכת|אתר|מנויים|חברים|משתמשים|אזור)|עם|של\s+(?:מנויים|לקוחות|חברים|משתמשים))'
    r'|login|log[ -]?in|sign[ -]?in|password|account|member\w*|subscriber\w*', re.I)
_CLAUSES_MAX = 4


def _admin_kinds(sentence: str) -> set[str] | None:
    """The kinds of the clauses of `sentence` when EVERY clause is one of `_CLAUSE_KINDS` (fullmatch), else None."""
    core = _core(sentence)
    parts = clauses(core)
    if not parts or len(parts) > _CLAUSES_MAX or len(core) > _SENTENCE_MAX:
        return None
    kinds = set()
    for part in parts:
        part = part.strip(' ,،;:—–')
        kind = next((k for k, rx in _CLAUSE_KINDS if rx.fullmatch(part)), None)
        if kind is None:
            return None
        kinds.add(kind)
    return kinds


def _admin_only_kinds(kinds) -> bool:
    return bool(kinds) and ('only' in kinds or {'sees', 'pw'} <= kinds)


def _admin_quotes(text: str) -> list[str]:
    """The quote of EVERY sentence that says only the admin signs in ("כניסה למנהל בלבד", "רק אני מתחבר לאזור הניהול"), or the owner
    alone sees what visitors leave and does so with an admin password, as a whole-sentence template (`_CLAUSE_KINDS`: an admin
    subject, a sign-in, a management or site object; clauses may add that the customers do not sign in). [] when ANOTHER party is
    said to sign in in any other plain declarative sentence of the text ("מנויי VIP מתחברים עם סיסמה"). Positive-only and
    context-aware (`sentences`)."""
    text = text or ''
    found = []
    for a, b, blocked in sentences(text):
        sent = text[a:b]
        if not sent.strip() or blocked:
            continue
        if _admin_only_kinds(_admin_kinds(sent)):
            found.append(_quote(sent))
        elif positive(sent, False) and _LOGIN_WORDS.search(sent):
            return []
    return found


def explicit_admin_login(text: str) -> str | None:
    """The quote of the first sentence of `_admin_quotes`, or None."""
    quotes = _admin_quotes(text)
    return quotes[0] if quotes else None


# ---- 2026-12-16 (the owner's real test of the interior-design brief): three more readers, each a CLOSED template, none of them
# touches the readers above.
#
# (1) "מה אין באתר, ובכוונה:" and the bullets under it. A bullet that is ONE of the templates of `_NONE_ATOMS` ("אין תשלומים ואין
#     חנות", "אין הרשמה ואין התחברות ללקוחות", "אין איזור אישי ואין ניהול משתמשים") says what the site does NOT have. The
#     polarity comes from the CLOSED heading `_NEG_HEAD`; any other heading, a list with none, a bullet with one more word: no read.
#     Context is read as #767 reads it: a take-back (`_RETRACT`) inside the list or right after it, an example or a quote
#     (`_CONTEXT_CUE`), another site (`_OLD_SITE`, `_OTHER_SITE`) in the heading, a bullet, the line before the heading or the line
#     after the list, and the whole list is not read. A sentence ELSEWHERE that says somebody signs in or up, or pays (`_SIGN_CUE`,
#     `_PAY_CUE`), is a contradiction: that kind is not read ("אפשר להירשם" and "login form" still ask).
# (2) A customer-only negation ("אין התחברות ללקוחות") says nothing about the owner's own sign-in. DECISION (the safest): the site is
#     built with no sign-in at all (login = none: nothing is built that is not asked for, and no admin area appears behind a
#     password nobody chose), and the summary says so as a DECLARED DEFAULT next to the quote ("לא אמרתם דבר על כניסה למנהל"), with
#     how to change it. A sentence of the request that names an admin sign-in is read by `explicit_admin_login` as before, and then
#     there is no such default. The same sentence never settles who SEES the form's list: that stays D11's declared default.
# (3) A labelled line "יצירת קשר: טופס עם שם, טלפון והודעה בלבד, וכפתור וואטסאפ" and the bullet "הטופס לא אוסף שום מידע מעבר לשם,
#     לטלפון ולהודעה": the form keeps exactly those fields. Each alone settles personal_data = yes with its fields; two that name
#     different fields settle nothing.
_NEG_HEAD = re.compile(r'מה\s+(?:אין|לא)\s+(?:יהיה\s+)?ב(?:אתר|משחק|אפליקציה|מערכת|חנות|דף)(?:\s*,?\s*ו?בכוונה)?')      # any product noun (2026-12-16: the owner's game said "מה אין במשחק")
_VIS = r'(?:ל(?:לקוחות|מבקרים|גולשים|משתמשים)|של\s+ה?(?:לקוחות|מבקרים|גולשים|משתמשים))'
_NONE_ATOMS = (
    ('payments', re.compile(r'(?:תשלומים|רכישות(?:\s+בתוך\s+ה(?:משחק|אפליקציה))?|תשלום(?:\s+באתר)?|חנות(?:\s+מקוונת)?|סליקה|עגלת\s+קניות)')),
    ('signin', re.compile(r'(?:הרשמה|התחברות)(?:\s+' + _VIS + r')?')),
    ('accounts', re.compile(r'(?:אזור|איזור)\s+אישי|חשבון(?:ות)?\s+(?:אישי(?:ים)?|משתמש(?:ים)?)|ניהול\s+משתמשים')),
)
_SIGN_CUE = re.compile(r'(?<![֐-׿\w])[ובלכש]{0,2}ה?(?:להירשם|הירשמו|נרשמ\w*|הרשמה|הרשמת|להתחבר|מתחבר\w*|התחבר\w*|סיסמ\w*|חשבון|חשבונות|(?:אזור|איזור)\s+(?:אישי|לקוחות|שלהם|פרטי)(?![֐-׿\w])|ניהול\s+משתמשים|משתמשים\s+רשומים|מנוי\w*|פורטל|קוד\s+(?:גישה|כניסה)|פאנל\s+ניהול|כניסה\s+(?:ל|של\s+)?(?:מנהל|בעל|בעלים|אדמין)|(?:מנהל|אדמין|בעלים)\s+(?:נכנס|מתחבר|ייכנס)|אתחבר|נתחבר|ייכנס\w*|(?:אנהל|ננהל)\s+(?:את\s+)?(?:ה)?אתר\s+(?:בעצמ\w*\s+)?(?:מ|ב)?(?:מסך|ממשק|לוח)\s+(?:ה)?(?:ניהול|בקרה)|(?:מסך|ממשק)\s+ניהול|לוח\s+בקרה)|\b(?:portal|private\s+area|(?:customer|client)s?\s+(?:area|portal)|admin\s+(?:panel|area)|dashboard|login|log[ -]?in|sign[ -]?(?:in|up)|register\w*|account\w*|password\w*)\b', re.I)
_PAY_CUE = re.compile(r'(?<![֐-׿\w])[ובלכש]{0,2}ה?(?:(?:נמכור|למכור|אמכור|מוכרים)\s+(?:\S+\s+){0,2}(?:מוצרים|מוצר|קורסים|קורס|כרטיסים|שירותים|סחורה|תכשיטים|בגדים|ריהוט|רהיטים|שוברים|שובר|מנויים)|ישלמו|מקדמה|פייבוקס|(?:ב|דרך\s+|באמצעות\s+)ביט|לקנות|יקנו|תשלום|תשלומים|חנות|חנויות|קניות|עגלה|עגלת|סליקה|אשראי|לשלם|לרכוש|קנייה|קניה)(?![֐-׿\w])|\b(?:paybox|gift\s+cards?|buy|sell\w*|purchase\w*|checkout|payments?|credit\s+card|pay)\b', re.I)
_FIELD = r'(?:שם(?:\s+מלא)?|טלפון|נייד|מייל|אימייל|דוא"ל|הודעה)'
_FIELD_NAMES = {'שם': 'שם', 'שם מלא': 'שם', 'טלפון': 'טלפון', 'נייד': 'טלפון', 'מייל': 'מייל', 'אימייל': 'מייל', 'דוא"ל': 'מייל', 'הודעה': 'הודעה'}
_FIELDS = _FIELD + r'(?:(?:\s*,\s*|\s*ו-?\s*)' + _FIELD + r'){0,5}'
_WHATSAPP = r'(?:\s*,?\s*ו(?:כפתור|קישור)\s+(?:וואטסאפ|ווטסאפ|וואטס\s?אפ))?'
_CONTACT_LINE = re.compile(r'(?:יצירת\s+קשר|טופס\s+יצירת\s+קשר)\s*:\s*טופס\s+עם\s+(?P<list>' + _FIELDS + r')(?:\s+בלבד)?' + _WHATSAPP)
_FORM_LIMIT = re.compile(r'ה?טופס\s+לא\s+אוסף\s+שום\s+(?:מידע|פרטים|דבר)\s+מעבר\s+(?P<list>ל?' + _FIELD + r'(?:(?:\s*,\s*|\s+)ו?ל?' + _FIELD + r'){0,5})')
_FIELD_WORD = re.compile(_FIELD)
_NO_FORM = re.compile(_W0 + r'(?:בלי|ללא|אין)\s+(?:את\s+ה)?טופס|no\s+(?:contact\s+)?form|without\s+(?:a\s+)?form', re.I)
_NO_STORE = re.compile(_W0 + r'(?:(?:בלי|ללא)\s+(?:מסד|בסיס)\s+נתונים|(?:ה)?טופס\s+(?:רק\s+)?שולח\s+(?:רק\s+)?(?:ב)?מייל|(?:ה)?(?:פניות|פרטים|הודעות)\s+(?:נשלח\w*|יישלח\w*)\s+(?:אליי\s+)?(?:ב)?מייל|nothing\s+(?:is\s+)?stored|not\s+stored|submissions?\s+(?:are\s+)?e-?mailed|e-?mailed\s+to\s+me)', re.I)
_AROUND = _CONTEXT_CUE   # the example / quote words of #767


def _field_names(listed: str) -> list[str]:
    out = []
    for m in _FIELD_WORD.finditer(listed):
        name = _FIELD_NAMES.get(' '.join(m.group(0).split()))
        if name and name not in out:
            out.append(name)
    return out


def _around(sentence: str) -> bool:
    """A take-back, an example or a quote, or another site: the lines next to a list that make the list not the customer's own plan."""
    sentence = _plain(sentence)
    return bool(sentence.strip()) and (_RETRACT.search(sentence) is not None or _RETRACT_BARE.match(sentence.strip()) is not None
                                       or _AROUND.search(sentence) is not None or _OLD_SITE.search(sentence) is not None
                                       or _OTHER_SITE.search(sentence) is not None)


def _none_bullet(core: str) -> list[tuple[str, str, str]] | None:
    """[(kind, scope, the atom's own words)] of a bullet that is a template of `_NONE_ATOMS` ("אין X ואין Y"); None when any word is not one."""
    core = core.strip(' .,;:!')
    if not core.startswith('אין '):
        return None
    out = []
    for part in re.split(r'\s+ו?אין\s+', core[len('אין '):]):
        part = part.strip()
        hit = next(((kind, rx.fullmatch(part)) for kind, rx in _NONE_ATOMS if rx.fullmatch(part)), None)
        if hit is None:
            return None
        kind, m = hit
        # a sign-up is the visitors' by nature; a bare "אין התחברות" ("no sign-in") names nobody: it is NOT scoped to customers
        out.append((kind, 'all' if m.group(0) == 'התחברות' else 'customers', ' '.join(m.group(0).split())))
    return out


def _negative_sections(text: str) -> list[list[tuple[str, int]]]:
    """[(bullet core, line number)] of each list: every list that stands under the closed heading `_NEG_HEAD` and is not taken back."""
    lines = (text or '').split('\n')
    found, i = [], 0
    while i < len(lines):
        line = lines[i]
        words = ' '.join(re.sub(r'[#:*_\d.)(\-–]+', ' ', line).split())
        if not (_heading(line) and _NEG_HEAD.fullmatch(words) and not _around(line)):
            i += 1
            continue
        j = i + 1
        while j < len(lines) and _ITEM_LINE.match(lines[j]):
            j += 1
        bullets = lines[i + 1:j]
        before = next((x for x in reversed(lines[:i]) if x.strip()), '')
        after = next((x for x in lines[j:] if x.strip()), '')
        taken_back = any(_around(x) or _REJECT_MARKS.search(x) for x in bullets + [before, after])
        if bullets and not taken_back:
            found.append([(_core(b), i + 1 + n) for n, b in enumerate(bullets)])
        i = max(j, i + 1)
    return found


_REJECT_MARKS = re.compile(r'(?:❌|🚫|✗|✘|~~)')


def _outside(text: str, skip: set[int]) -> list[str]:
    """The sentences of `text` that are not inside the lists `skip` (line numbers), as the readers' contradiction guard sees them."""
    lines = (text or '').split('\n')
    rest = '\n'.join('' if n in skip else line for n, line in enumerate(lines))
    return [rest[a:b] for a, b, _blocked in sentences(rest) if rest[a:b].strip()]


def explicit_exclusions(text: str) -> dict[str, dict]:
    """{kind: {'quote', 'scope'}} for what the customer's own list says the site does NOT have ("מה אין באתר, ובכוונה:"): kinds
    payments, signin (a sign-up or a sign-in), accounts. A kind another sentence of the text contradicts is left out. {} when nothing is read."""
    text = text or ''
    found: dict[str, dict] = {}
    skip: set[int] = set()
    for bullets in _negative_sections(text):
        for core, line_no in bullets:
            atoms = _none_bullet(core)
            if not atoms:
                continue                # a line that is not a template is read as any other sentence below
            skip.add(line_no)
            for kind, scope, words in atoms:
                rec = found.setdefault(kind, {'quote': _quote(core.strip(' .,;:!')), 'scope': scope, 'words': []})
                if words not in rec['words']:
                    rec['words'].append(words)
                if scope == 'all':
                    rec['scope'] = 'all'
    if not found:
        return {}
    outside = _outside(text, skip)
    for kind in list(found):
        cue = _PAY_CUE if kind == 'payments' else _SIGN_CUE
        if any(positive(s) and cue.search(_plain(s)) for s in outside):
            del found[kind]
    return found


def explicit_form_fields(text: str) -> tuple[list[str], list[str]] | None:
    """(fields, quotes) when the customer's own text says the form keeps exactly these fields: the labelled line "יצירת קשר: טופס עם
    שם, טלפון והודעה בלבד", and/or the bullet "הטופס לא אוסף שום מידע מעבר לשם, לטלפון ולהודעה" under `_NEG_HEAD`. A contact word
    (a phone, a mobile, an email) must be among the fields; two statements that name different fields, or a text that says the site
    keeps no personal data anywhere else, read nothing (None: the question is asked)."""
    from . import conversation_agent as A
    text = text or ''
    said: list[tuple[list[str], str]] = []
    for a, b, blocked in sentences(text, lenient=True):
        core = _core(text[a:b])
        m = None if blocked or not core or len(core) > _SENTENCE_MAX else _CONTACT_LINE.fullmatch(core)
        if m and positive(core):
            said.append((_field_names(m.group('list')), _quote(core.strip(' .,;:!'))))
    skip: set[int] = set()
    for bullets in _negative_sections(text):
        for core, line_no in bullets:
            m = _FORM_LIMIT.fullmatch(core.strip(' .,;:!'))
            if m:
                skip.add(line_no)
                said.append((_field_names(m.group('list')), _quote(core.strip(' .,;:!'))))
    if not said or any(set(f) != set(said[0][0]) for f, _q in said) or not any(re.search(_CONTACT, f) for f in said[0][0]):
        return None
    lines = text.split('\n')
    rest = '\n'.join('' if n in skip else line for n, line in enumerate(lines))
    if A.mixed_signal('personal_data', rest) or 'no' in A._clause_values('personal_data', rest) or _NO_STORE.search(_plain(rest)):
        return None          # "the form only sends an email, no database": the site keeps nothing, so no sentence of ours says it does
    return said[0][0], list(dict.fromkeys(q for _f, q in said))


# the pictures that are examples: "תמונות הפרויקטים יהיו דוגמאות שתיצרו, ואני אחליף אותן בתמונות אמיתיות בהמשך" and a count of that
# kind in the same request ("שישה פרויקטים"): the items are that many of the kind, numbered ("פרויקט 1" ... "פרויקט 6"), every one a
# picture WE make; nothing else is invented. Fewer than two, more than twelve, or no count: not read (the question is asked).
_NUMBER_WORDS = {'שניים': 2, 'שני': 2, 'שלושה': 3, 'ארבעה': 4, 'חמישה': 5, 'שישה': 6, 'שבעה': 7, 'שמונה': 8, 'תשעה': 9, 'עשרה': 10}
_EXAMPLES = re.compile(r'תמונות\s+ה(?P<kind>[֐-׿]{3,20})\s+יהיו\s+דוגמאות\s+(?:ש(?:תיצרו|תצרו|תייצרו)|שאתם\s+תיצרו)'
                       r'(?:\s*,\s*ו(?:אני|אנחנו)\s+(?:אחליף|נחליף)\s+אותן\s+בתמונות\s+(?:אמיתיות|שלנו)(?:\s+בהמשך)?)?')
_COUNT = r'(?<![\d֐-׿\-])(?P<n>\d{1,2}|' + '|'.join(_NUMBER_WORDS) + r')\s+'


def example_pictures(text: str) -> tuple[tuple[str, ...], str] | None:
    """((items), quote) of the customer's own sentence that the pictures of a kind are examples we make, with that many items of the
    kind named in the same request; None otherwise."""
    text = text or ''
    for a, b, blocked in sentences(text, lenient=True):
        core = _core(text[a:b])
        m = None if blocked or not core or len(core) > _SENTENCE_MAX else _EXAMPLES.fullmatch(core)
        if not m:
            continue
        kind = m.group('kind')
        counts = set()
        for ca, cb, _cblocked in sentences(text, lenient=True):
            sent = text[ca:cb]
            hit = re.search(_COUNT + re.escape(kind) + r'(?![֐-׿])', sent)
            if hit and positive(sent) and _OTHER_SITE.search(sent) is None and _OLD_SITE.search(sent) is None:
                counts.add(_NUMBER_WORDS.get(hit.group('n')) or int(hit.group('n')))
        if len(counts) != 1:
            return None                  # no count, or two different counts: asked, never guessed
        n = counts.pop()
        one = _stem(kind)
        if not 2 <= n <= 12 or len(one) < 3:
            return None
        items = tuple(f'{one} {i}' for i in range(1, n + 1))
        from ..capability_planner import answer_items
        return (items, _quote(core)) if tuple(answer_items(', '.join(items))) == items else None
    return None


_KIND_LIST = re.compile(r'כל\s+(?:סוג|סוגי)\s+[^\s(,.]+\s*\(([^)]{3,200})\)')
_GALLERY = re.compile(r'(?<!\d)\d{1,4}(?!\d)\s{1,5}תמונות\s{1,5}ה?גלריה')
_TEAM = re.compile(r'(?:חברי|חברות)\s+ה?צוות')


def sees_the_list(text: str) -> str | None:
    """The quote of "רק אני רואה את הפניות" (the owner alone sees what visitors leave: so the site keeps it), or None. Only a
    whole sentence whose clauses are the owner-sees clause and an admin-password clause (`_CLAUSE_KINDS`)."""
    text = text or ''
    for a, b, blocked in sentences(text):
        kinds = _admin_kinds(text[a:b]) if not blocked else None
        if kinds and 'sees' in kinds and kinds <= {'sees', 'pw'}:
            return _quote(text[a:b])
    return None


def picture_answer_message(text: str) -> str | None:
    """The answer to "which items get a picture" in a customer's reply ("צרו בעצמכם תמונה לכל אחד: כל סוג שירות (a, b, c),
    8 תמונות הגלריה, ותמונה לכל אחד מחברי הצוות"): we make them all ("בעצמכם") and the reply names what they are. Only the
    sentence that STARTS with that request is read (`_BY_US_REPLY`). The one line `record_picture_answer` takes, or None when it
    names none the planner's own reader reads back (nothing is invented)."""
    text = '\n'.join(core for core, _m in _ours_sentences(text, _BY_US_REPLY))
    if not text:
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


# the logo: "לוגו: צור לוגו ..." / "צור לוגו ..." at the START of the sentence, then (in it or opening the next sentence) what to do when that
# is not possible. The condition and the description around it must be positive.
_LOGO_HEAD = re.compile(r'(?:לוגו\s*:\s*)?(?:צור|צרו|תיצור|תיצרו|תייצר|תייצרו|ייצרו|הכן|הכינו)\s+לוגו(?![' + _HEB + r'\w])')
_LOGO_COND = re.compile(_W0 + r'אם\s+(?:אי\s+אפשר|לא\s+(?:ניתן|אפשרי)|אין\s+אפשרות|לא\s+מצליח)' + _W1)
_LOGO_NAME = re.compile(_W0 + r'(?:את\s+)?השם' + _W1)
_LOGO_FONT = re.compile(_W0 + r'(?:בפונט|בגופן|בכתב)')


def picture_quote(text: str) -> str | None:
    """The sentence of the customer's own words that says we make the pictures ("צרו בעצמכם תמונה לכל אחד: ..."), or None. The
    sentence is cut at a word boundary with an ellipsis when it is long."""
    for core, _m in _ours_sentences(text, _ANY_OURS):
        return _quote(core)
    return None


def all_pictures_ours(text: str) -> str | None:
    """The quote of "את כל התמונות צור בעצמך" (we make every picture): the customer's own answer to every photo card. The sentence
    must START with it (`_ALL_OURS`)."""
    for _core_, m in _ours_sentences(text, _ALL_OURS):
        return ' '.join(m.group('head').split())
    return None


def logo_fallback(text: str) -> str | None:
    """The quote of a plain request for a made logo that says what to do when that is not possible: keep the name in a nice font and
    say so ("צור לוגו ... אם אי אפשר, השאר את השם בפונט יפה וכתוב לי שזה מה שקרה"), or None. The sentence must START with the
    request (`_LOGO_HEAD`); the condition is in the same sentence or opens the very next one (a full stop between two unrelated
    sentences is not crossed: the sentence that asks for the logo must itself be positive, so "לא צריך לוגו. אם אי אפשר, ..." is
    refused). Linear: forward searches over bounded sentences."""
    text = text or ''
    parts = [(_core(text[a:b]), q) for a, b, q in sentences(text)]
    for i, (sent, q) in enumerate(parts):
        if q or len(sent) > _SENTENCE_MAX or _LOGO_HEAD.match(sent) is None:
            continue
        scope = sent
        cond = _LOGO_COND.search(sent, sent.find('לוגו'))
        if cond is None and i + 1 < len(parts):
            nxt, nq = parts[i + 1]
            if _LOGO_COND.match(nxt) and not nq:
                scope = sent + '. ' + nxt
                cond = _LOGO_COND.search(scope, len(sent))
        if cond is None:
            continue
        name = _LOGO_NAME.search(scope, cond.end())
        font = _LOGO_FONT.search(scope, name.end()) if name else None
        if font and positive(scope[:cond.start()], False) and positive(scope[cond.end():], False) and _RETRACT.search(scope) is None:
            return _trim(scope, 240)
    return None


_CLAUSE_CUT = re.compile(r'[,،—–;:?]')
_CLAUSE_WORD = re.compile(r'(?<=\s)(?:אבל|אך|but)\b')


_EXCEPTION = re.compile(r'(?<![' + _HEB + r'\w])(?:חוץ\s+מ|למעט|מלבד|פרט\s+ל|עדיין\s+(?:חסר|צריך|נשאר)|except|apart\s+from|other\s+than|besides|aside\s+from|still\s+(?:need|missing))', re.I)


def only_a_claim(clause: str) -> bool:
    """Is `clause` a "nothing more to ask" claim that can be dropped whole? Not when it names what is still missing ("הכל ברור חוץ
    ממספר הטלפון שלכם", "everything is clear except your phone number"): that clause carries information, so it is kept
    (round 3, N-4)."""
    return DONE_CLAIM.search(clause) is not None and _EXCEPTION.search(clause) is None


def clauses(sentence: str) -> list[str]:
    """`sentence` cut into clauses at , ، — – ; : ? (the mark stays with the clause before it) and before "אבל / אך / but". Linear
    (the "but" cut is a scan for the word, not a regex that backtracks over runs of spaces)."""
    cuts = sorted({m.end() for m in _CLAUSE_CUT.finditer(sentence)} | {m.start() for m in _CLAUSE_WORD.finditer(sentence)})
    out, at = [], 0
    for c in cuts:
        if c > at:
            out.append(sentence[at:c])
            at = c
    out.append(sentence[at:])
    return [c.strip() for c in out if c.strip()]


MODEL_READ = ('personal_data', 'access_scope', 'public_records')      # the fields a model's reading may answer, and only with the customer's own quote
DONE_CLAIM = re.compile(
    r'אין\s+(?:לי\s+)?עוד\s+(?:מה\s+)?(?:לשאול|שאלות)|אין\s+(?:לי\s+)?שאלות\s+(?:נוספות|נוספת)|אין\s+מה\s+לשאול|לא\s+נשארו\s+שאלות'
    r'|סיימתי\s+לשאול|(?:אני\s+)?(?:עובר|עוברת|אעבור|אעבור)\s+(?:עכשיו\s+)?לסכם|הכול\s+ברור|הכל\s+ברור|מוכן\s+לסיכום|מוכנה\s+לסיכום'
    r'|nothing\s+more\s+to\s+ask|no\s+(?:more|further|other|additional)\s+questions|i\s+have\s+no\s+(?:more\s+)?questions'
    r'|(?:ready|moving)\s+(?:on\s+)?to\s+(?:the\s+)?summar|ready\s+to\s+summari[sz]e|everything\s+is\s+clear', re.I)


def model_quote(proposal, said: str, brief=None) -> bool:
    """A model's proposal for a sensitive field is accepted ONLY when its quote is exactly ONE WHOLE SENTENCE of the customer's words
    that the full reader of this field accepted in the FULL text (review of #767 round 2, BL-3): personal_data=yes needs that
    sentence among `_personal_quotes(said)`, access_scope=add_login among `_admin_quotes(said)`. A fragment, a quote cut out of a
    question or a negation, a sentence the full reader refused, another value, another field: ignored. The model alone never sets
    a sensitive field; it can only point at a sentence the readers already accept."""
    from . import conversation_agent as A
    quote = ' '.join(str(getattr(proposal, 'evidence', '') or '').split())
    if len(quote) < 8 or quote.lower() not in ' '.join((said or '').split()).lower():
        return False
    if proposal.field == 'personal_data' and proposal.value == 'yes':
        accepted = _personal_quotes(said)
    elif proposal.field == 'access_scope' and proposal.value == 'add_login':
        accepted = _admin_quotes(said)
    elif proposal.field == 'public_records' and proposal.value == 'yes':
        accepted = [quote]            # verbatim (checked above); what it asks for, the customer judges on the summary
    else:
        return False
    return any(quote.lower() == q.lower() for q in accepted) and not A.mixed_signal(proposal.field, said)
