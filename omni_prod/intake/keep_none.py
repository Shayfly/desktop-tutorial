"""The customer asks to keep no personal details after the brief already says they are kept (2026-12-26).

The question is about the CHANGE ("change it so that ... are not kept?"), so "yes" stores not-kept and "no" leaves things as they are. The old check
asked "will details be kept?", and a customer who had just written "do not keep" and answered "yes, do it" kept them against their wish."""
from __future__ import annotations

import re

ASSET = 'personal_data_withdrawn'

_ASK = {'he': 'רק לוודא: לשנות כך שפרטים אישיים של אנשים (שם, טלפון, מייל) לא יישמרו באתר? (כן / לא)',
        'en': "Just to check: change it so that people's personal details (name, phone, email) are not kept on the site? (yes / no)",
        'ar': 'فقط للتأكد: هل نغيّر ذلك بحيث لا تُحفظ في الموقع بيانات الأشخاص الشخصية (الاسم والهاتف والبريد)؟ (نعم / لا)'}
_AGAIN = {'he': 'לא הבנתי אם לשנות, ובינתיים לא שיניתי.', 'en': 'I did not understand whether to change it, and nothing has changed yet.',
          'ar': 'لم أفهم هل نغيّر ذلك، ولم أغيّر شيئًا بعد.'}
_SAID = {'yes': {'he': 'שיניתי: פרטים אישיים של אנשים לא יישמרו באתר.', 'en': "Changed: people's personal details will not be kept on the site.",
                 'ar': 'تم التغيير: لن تُحفظ بيانات الأشخاص الشخصية في الموقع.'},
         'no': {'he': 'השארתי כמו שהיה: הפרטים יישמרו.', 'en': 'Left as it was: the details will be kept.', 'ar': 'تركت الأمر كما كان: ستُحفظ البيانات.'},
         'left': {'he': 'לא שיניתי: הפרטים יישמרו. כדי לשנות, כתבו לי כאן: לא לשמור פרטים אישיים.',
                  'en': 'Nothing changed: the details will be kept. To change it, write to me here: do not keep personal details.',
                  'ar': 'لم يتغير شيء: ستُحفظ البيانات. للتغيير اكتبوا لي هنا: لا تحفظوا البيانات الشخصية.'}}

_CHANGE_IT = re.compile(r"(?:(?:כן|yes|نعم)\s+)?(?:לשנות|תשנו|תשנה|תשני|שנו|change it|do it|غيروا|غيروه|غيّروا)(?:\s+(?:את זה|please|ذلك))?", re.I)
_LEAVE_IT = re.compile(r"(?:(?:לא|no|لا)\s+)?(?:אל תשנו|אל תשנה|לא לשנות|להשאיר|תשאירו|תשאיר|do not change it|don'?t change it|leave it|لا تغيروا|اتركوه|اتركوا)"
                       r"(?:\s+(?:את זה|כמו שזה|כמו שהיה|ככה|as it is|as is|كما هو))?", re.I)
_KEEP_NONE_SHORT = re.compile(r"(?:(?:כן|נכון|לא|yes|right|no|نعم|لا)\s+)?(?:לא לשמור|אל תשמרו|אל תשמור|do not keep(?: them| it)?|don'?t keep(?: them| it)?|لا تحفظوا(?:ها)?)", re.I)


def _lang(lang: str) -> str:
    return lang if lang in _ASK else 'en'


def question(state: str, lang: str) -> str:
    return (_AGAIN[_lang(lang)] + ' ' if state == 'again' else '') + _ASK[_lang(lang)]


def said(state: str | None, lang: str) -> str:
    return _SAID[state][_lang(lang)] if state in _SAID else ''


def wants_none(text: str) -> bool:
    """The words ask to keep no personal details (the interpreter's own rules; a question, a condition or a remainder is not that request)."""
    from .interpreter import asks_to_keep_none
    return asks_to_keep_none(text)


def read_answer(text: str, asked: int) -> str:
    """yes / no / again / left: the answer to the question about the change. Only the whole message counts; the request said again is a yes."""
    from .conversation_agent import explicit_yesno
    plain = ' '.join(re.sub(r"[^\w\u0590-\u05ff'?؟\s]", ' ', text or '').split())
    verdict = explicit_yesno(text)
    if verdict is None and _CHANGE_IT.fullmatch(plain):
        verdict = 'yes'
    elif verdict is None and _LEAVE_IT.fullmatch(plain):
        verdict = 'no'
    elif verdict is None and (_KEEP_NONE_SHORT.fullmatch(plain) or wants_none(text)):
        verdict = 'yes'
    return verdict or ('again' if asked < 2 else 'left')


def without_asked(messages, message: str, now: bool) -> list[str]:
    """The customer's messages, without the words that the question about the change was asked for: only its answer decides them."""
    from .interpreter import drop_keep_none
    rows = [m for m in messages if m.get('role') in ('customer', 'assistant')]
    out = []
    for m, after in zip(rows, rows[1:] + [{}]):
        if m.get('role') != 'customer':
            continue
        text = str(m.get('content') or '')
        checked = ((after.get('interpretation') or {}).get('confirm') or {}).get('change') if after.get('role') == 'assistant' else None
        out.append(drop_keep_none(text) if checked else text)
    return out + [drop_keep_none(message) if now else message]


def withdrawn_line(brief) -> str | None:
    """The line of the build prompt that takes back what the request says about keeping people's details, when the customer decided later that none are
    kept. The request stays as they wrote it; without this line the builder got both orders."""
    from .. import discovery as d
    from ..vocabulary import PERSONAL_DATA_COLLECT
    from .model_led import collect_quote
    decided = [brief.fields.get('personal_data') or {}, brief.fields.get('access_scope') or {}]
    if not any(f.get('value') in ('no', 'no_personal') and f.get('source') in ('answer', 'message') for f in decided):
        return None
    text = '\n'.join([brief.prompt or '', *(str(brief.values().get(k) or '') for k in ('goal', 'screens', 'content'))])
    if not (brief.assets.get(ASSET) or collect_quote(text) or re.search(PERSONAL_DATA_COLLECT, text, re.I)) or d.is_game(brief):
        return None
    return WITHDRAWN


WITHDRAWN = ('Withdrawn by the customer: their later decision is that no details of people (customers, visitors) are kept. Every part of the request, and '
             'of the lines above that repeat it, which has such details kept is withdrawn: do not build that part. '
             "The business's own contact details stay on the site.")
