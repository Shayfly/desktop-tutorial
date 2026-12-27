"""The customer asks to keep no personal details after the brief already says they are kept (2026-12-26).

The question is about the CHANGE ("change it so that ... are not kept?"), so "yes" stores not-kept and "no" leaves things as they are. The old check
asked "will details be kept?", and a customer who had just written "do not keep" and answered "yes, do it" kept them against their wish."""
from __future__ import annotations

import re
from dataclasses import replace

ASSET = 'personal_data_withdrawn'

_ASK = {'he': 'רק לוודא: לשנות כך שפרטים אישיים של אנשים (שם, טלפון, מייל) לא יישמרו באתר? (כן / לא)',
        'en': "Just to check: change it so that people's personal details (name, phone, email) are not kept on the site? (yes / no)",
        'ar': 'فقط للتأكد: هل نغيّر ذلك بحيث لا تُحفظ في الموقع بيانات الأشخاص الشخصية (الاسم والهاتف والبريد)؟ (نعم / لا)'}
_AGAIN = {'he': 'לא הבנתי אם לשנות, ובינתיים לא שיניתי.', 'en': 'I did not understand whether to change it, and nothing has changed yet.',
          'ar': 'لم أفهم هل نغيّر ذلك، ولم أغيّر شيئًا بعد.'}
_NOTED = {'he': 'רשמתי את השאר.', 'en': 'I noted the rest.', 'ar': 'سجّلت الباقي.'}
_SAID = {'yes': {'he': 'שיניתי: פרטים אישיים של אנשים לא יישמרו באתר.', 'en': "Changed: people's personal details will not be kept on the site.",
                 'ar': 'تم التغيير: لن تُحفظ بيانات الأشخاص الشخصية في الموقع.'},
         'no': {'he': 'השארתי כמו שהיה: הפרטים יישמרו.', 'en': 'Left as it was: the details will be kept.', 'ar': 'تركت الأمر كما كان: ستُحفظ البيانات.'},
         'left': {'he': 'לא שיניתי: הפרטים יישמרו. כדי לשנות, כתבו לי כאן: לא לשמור פרטים אישיים.',
                  'en': 'Nothing changed: the details will be kept. To change it, write to me here: do not keep personal details.',
                  'ar': 'لم يتغير شيء: ستُحفظ البيانات. للتغيير اكتبوا لي هنا: لا تحفظوا البيانات الشخصية.'}}

_YES_FIRST = r"(?:כבר אמרתי|אמרתי|i said|כן|נכון|בדיוק|yes|right|correct|نعم|صحيح)"
_NO_FIRST = r"(?:לא|no|لا)"
_CHANGE_IT = re.compile(rf"(?:{_YES_FIRST}\s*,?\s+)?(?:לשנות|תשנו|תשנה|תשני|שנו|change it|do it|غيروا|غيروه|غيّروا)(?:\s+(?:את זה|ذلك))?", re.I)
_HEAD = re.compile(r'(?:[\s,،;.!:()\u2013\u2014]|-\s)+')           # the punctuation a cut piece starts with (a minus before a number stays)
_EXCEPT = re.compile(r'\s*(?:חוץ|מלבד|למעט|אלא|אם|except|unless|if|إلا|باستثناء|إذا)(?!\w)', re.I)
_ONLY_SAID = re.compile(r'(?:כבר\s+)?(?:אמרתי|כתבתי|ביקשתי)(?:\s+(?:לכם|לך|כבר))?|i(?: already)? said', re.I)
_LEAVE_IT = re.compile(rf"(?:{_NO_FIRST}\s*,?\s+)?(?:אל תשנו|אל תשנה|לא לשנות|להשאיר|תשאירו|תשאיר|do not change it|don't change it|leave it|لا تغيروا|اتركوه|اتركوا)"
                       r"(?:\s+(?:את זה|כמו שזה|כמו שהיה|ככה|as it is|as is|كما هو))?", re.I)
# the request said again, short; its own negator is in it, so "לא, לשמור" ("no, keep") is never it
_NOT_KEEP = r"(?:לא לשמור|אל תשמרו|אל תשמור|do not keep(?: them| it)?|don't keep(?: them| it)?|لا تحفظوا(?:ها)?)"
_SAID_AGAIN = re.compile(rf"(?:{_YES_FIRST}\s*,?\s+|{_NO_FIRST}\s*[,.]\s*)?{_NOT_KEEP}", re.I)
_LEAD = re.compile(rf"(?:{_YES_FIRST}\s*,?\s+|{_NO_FIRST}\s*[,.]\s*)", re.I)
_ANSWER_MAX = 200
_POLITE_END = re.compile(r"[\s,.!]*(?:(?:בבקשה|תודה(?: רבה)?|please|thanks|thank you|شكرا|من فضلكم)[\s.!]*)?$", re.I)


def _lang(lang: str) -> str:
    return lang if lang in _ASK else 'en'


def question(state: str, lang: str) -> str:
    return (_AGAIN[_lang(lang)] + ' ' if state == 'again' else '') + _ASK[_lang(lang)]


def noted(lang: str) -> str:
    return _NOTED[_lang(lang)]


def said(state: str | None, lang: str) -> str:
    return _SAID[state][_lang(lang)] if state in _SAID else ''


def wants_none(text: str) -> bool:
    """The words ask to keep no personal details (interpreter.keep_none_span)."""
    from .interpreter import keep_none_span
    return keep_none_span(text) is not None


def asks(text: str) -> bool:
    """Enough to ask the question: the request itself, or the wider older reading of it. The question says exactly what will change."""
    from .interpreter import mentions_keep_none
    return wants_none(text) or mentions_keep_none(text)


def without_questions(reply: str, summary: bool) -> str:
    """What stands above the question: no second question, and not the summary that waits for its answer."""
    from . import free_conversation as FC
    return '' if summary else FC.drop_questions(reply or '').strip()


def read_answer(text: str, asked: int) -> str:
    """yes / no / again / left: the answer to the question about the change. Only a message that is wholly a yes, a no, or the request said again counts:
    a comma is kept ("לא, לשמור" is "no, keep"), and one word more ("yes, but only of staff") is asked again, never guessed."""
    from .conversation_agent import explicit_yesno
    from .interpreter import _plain_quotes, keep_none_span
    plain = ' '.join(_plain_quotes(text).replace('،', ',').split())
    if len(plain) > _ANSWER_MAX:
        return 'again' if asked < 2 else 'left'           # an answer is never that long
    verdict, plain = explicit_yesno(plain), _POLITE_END.sub('', plain)
    verdict = verdict or explicit_yesno(plain)
    if verdict is None and (_CHANGE_IT.fullmatch(plain) or _SAID_AGAIN.fullmatch(plain)):
        verdict = 'yes'
    elif verdict is None and _LEAVE_IT.fullmatch(plain):
        verdict = 'no'
    elif verdict is None:
        lead = _LEAD.match(plain)
        for words in (plain, plain[lead.end():] if lead else ''):
            if words and keep_none_span(words) == (0, len(words)):
                verdict = 'yes'
    return verdict or ('again' if asked < 2 else 'left')


def rest(text: str) -> list[str]:
    """What else the message says, piece by piece, without the request to keep no details: it is recorded like any other request."""
    from .interpreter import _KEEP_NONE, _plain_quotes, keep_none_span
    from .model_led import exclusion_quotes
    span = keep_none_span(text)
    if span is not None:
        pieces = [text[:span[0]], text[span[1]:]]
    else:                                      # read by the model or by an older rule: the sentence that says it is left out
        pieces = []
        for x in re.split(r'(?<=[.!?])\s|\n|,\s', text or ''):
            said_here = re.search(_KEEP_NONE, _plain_quotes(x), re.I)
            if said_here:                      # "add a team page without personal details of the staff": the page stays asked for
                pieces.append(x[:said_here.start()])
            elif 'personal' not in exclusion_quotes(x) and not _EXCEPT.match(x):
                pieces.append(x)
    trimmed = (p.strip()[(m.end() if (m := _HEAD.match(p.strip())) else 0):].rstrip(' \t\r\n,،;:()\u2013\u2014-') for p in pieces)
    return [x for x in trimmed if re.search(r'\w{2}', x) and not _ONLY_SAID.fullmatch(x)]


def without_asked(messages, message: str, now: bool) -> list[str]:
    """The customer's messages (`messages` already ends with the current one), without the words the question about the change was asked for: only its
    answer decides them."""
    rows = [m for m in messages if m.get('role') in ('customer', 'assistant')]
    if rows and rows[-1].get('role') == 'customer' and str(rows[-1].get('content') or '') == message:
        rows = rows[:-1]
    out = []
    for m, after in zip(rows, rows[1:] + [{}]):
        if m.get('role') != 'customer':
            continue
        text = str(m.get('content') or '')
        checked = ((after.get('interpretation') or {}).get('confirm') or {}).get('change') if after.get('role') == 'assistant' else None
        out.append('\n'.join(rest(text)) if checked else text)
    return out + ['\n'.join(rest(message)) if now else message]


def stated(brief) -> tuple:
    """What the customer has said so far, as the brief holds it."""
    return brief.prompt, {k: f.get('value') for k, f in brief.fields.items() if f.get('source') in ('answer', 'message')}


def was_asked(messages) -> bool:
    return any(((m.get('interpretation') or {}).get('confirm') or {}).get('change') for m in messages if m.get('role') == 'assistant')


def withdrawn_line(brief) -> str | None:
    """The line of the build prompt that takes back what the request says about keeping people's details, when the customer decided later that none are
    kept. The request stays as they wrote it; without this line the builder got both orders."""
    from .. import discovery as d
    from .model_led import collect_quote
    decided = [brief.fields.get('personal_data') or {}, brief.fields.get('access_scope') or {}]
    if not any(f.get('value') in ('no', 'no_personal') and f.get('source') in ('answer', 'message') for f in decided):
        return None
    text = '\n'.join([brief.prompt or '', *(str(brief.values().get(k) or '') for k in ('goal', 'screens', 'content'))])
    if not (brief.assets.get(ASSET) or collect_quote(text) or _KEEPS.search(text)) or d.is_game(brief):
        return None
    return WITHDRAWN


WITHDRAWN = ('Withdrawn by the customer: they decided that no details of people (customers, visitors) are kept. Wherever the request, or a line above that '
             'repeats it, has such details kept, the keeping is withdrawn: do not build it. A form or a button that keeps nothing, and the '
             "business's own contact details, stay.")
# the request asks to KEEP people's details (a business's own phone, or an order sent to WhatsApp, is not that)
_KEEPS = re.compile(r"(?<![\w\u0590-\u05ff])ו?(?:רשימת|מאגר|לשמור|שמירת)\s+(?:\S+\s+){0,3}?ה?(?:לקוחות|נרשמים|פונים|משתמשים|מבקרים)(?![\w\u0590-\u05ff])"
                    r"|(?<![\w\u0590-\u05ff])ה?(?:לקוחות|מבקרים)\s+(?:\S+\s+)?(?:נרשמים|להירשם|משאירים פרטים)(?![\w\u0590-\u05ff])"
                    r"|\b(?:customers?|clients?|visitors?)\s+(?:can\s+)?(?:sign up|register|leave their details)\b"
                    r"|\b(?:saved?|keeps?|list of)\b[^.\n]{0,40}\b(?:customers?|clients?|visitors?)\b"
                    r"|(?:قائمة|حفظ|تخزين)\s+(?:\S+\s+){0,3}?(?:ال)?(?:زبائن|عملاء|زوار)", re.I)


# ---- the build contract of a request whose keeping of people's details was withdrawn: it may not demand what the customer took back
PEOPLE_DATA = ('customers', 'leads')
_ABOUT_PEOPLE = frozenset(('הרשמה', 'נרשמים', 'להירשם', 'הירשמו', 'השארת פרטים', 'להשאיר פרטים', 'השאירו פרטים', 'ניהול לקוחות', 'CRM', 'sign up',
                           'signup', 'sign-up', 'register', 'registration',
                           'טופס פרטים'))      # persistence.strong_cues: a form that takes a phone or a mail (intent_terms.lead_form)
_JUST_KEPT = frozenset(('טופס שנשמר', 'נשמרת', 'נשמרים', 'נשמר', 'יישמר', 'saved form', 'stores submissions'))      # people's only beside a word for people
_PEOPLE = re.compile(r"(?<![\w\u0590-\u05ff])ו?ה?(?:לקוחות|לקוח|נרשמים|פונים|מבקרים|פרטים אישיים|טלפון|מייל|אימייל)(?![\w\u0590-\u05ff])"
                     r"|(?<![\w\u0590-\u05ff])ו?הפרטים(?![\w\u0590-\u05ff])(?!\s+של)|\b(?:customers?|clients?|visitors?|leads?|personal details)\b", re.I)
_MANAGE_PEOPLE = re.compile(r"(?:ניהול|לנהל|manage|management of)\s+(?:את\s+)?(?:ה|the\s+|a\s+)?(?:לקוחות|לידים|customers?|clients?|leads?)\b(?!\s+(?:ו[\u0590-\u05ff]|and\b))"
                            r"|\b(?:customers?|clients?|leads?)\s+management\b"
                            r"|(?:מחיקה|למחוק|מוחקים|עריכה|לערוך|delete|edit)\s+(?:של\s+|את\s+)?(?:ה|the\s+|an?\s+)?(?:לקוחות|לקוח|customers?|clients?)\b", re.I)


def withdrawn_in(prompt: str) -> bool:
    """The approved brief itself (its last generated block, never words the customer typed) says that the keeping was withdrawn."""
    from ..persistence import _MARKER
    flat = ' '.join((prompt or '').split())
    blocks = list(_MARKER.finditer(flat))
    return bool(blocks) and ' '.join(WITHDRAWN.split()) in flat[blocks[-1].end():]


def other_cues(customer_text: str) -> tuple[str, ...]:
    """The words that say the product stores something OTHER than people's details."""
    from ..persistence import strong_cues
    out = []
    for clause in re.split(r'[.,;\n]+', customer_text or ''):
        people = bool(_PEOPLE.search(clause))
        out += [c for c in strong_cues(_MANAGE_PEOPLE.sub(' ', clause)) if c not in _ABOUT_PEOPLE and not (people and c in _JUST_KEPT)]
    return tuple(dict.fromkeys(out))


def data_left(data, customer_text: str, stores: bool) -> tuple[tuple[str, ...], bool]:
    """(what is still demanded, is it known that anything else is stored). The request may store something we do not recognise ("a blog with comments"),
    so nothing here ever says that the product stores nothing: that is the customer's own decision (persistence). Not known: storing is only not demanded."""
    left = tuple(x for x in data if x not in (*PEOPLE_DATA, 'records'))
    known = bool(left) or stores or bool(other_cues(customer_text))
    return (left or (('records',) if known else ())), known


def floor_without_people(spec, known: bool):
    """The floor of the product without "support the customers business workflow"; the storage line no longer asks for records of people."""
    gone = {f'module-{x}' for x in PEOPLE_DATA}

    def say(id_, text):
        if id_ != 'platform-data':
            return text
        return text + ('; no details of people are stored' if known else '. This holds only for what the product stores apart from details of people, if '
                       'anything: no details of people are stored, and a product that stores nothing else needs no record')
    return replace(spec, requirements=tuple(replace(r, text=say(r.id, r.text)) for r in spec.requirements if r.id not in gone),
                   acceptance=tuple(replace(a, text=say(a.requirement_id, a.text)) for a in spec.acceptance if a.requirement_id not in gone))


NOT_KEPT_DEFAULT = 'no_details_of_people_kept'            # read by web_saas_acceptance.acceptance_scope: a step that saves a record is not demanded


def main_action_result(brief) -> str | None:
    """How the main action ends in the approved acceptance, when the keeping was withdrawn; None: as always."""
    return None if withdrawn_line(brief) is None else 'then it succeeds; what the product stores persists, and no details of people are kept'
