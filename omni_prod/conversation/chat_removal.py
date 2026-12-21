"""The customer's one short sentence in the chat: "תבנה בלי", "בלי לובי", "build without it" -- the chat's way to the plan screen's
"I did not ask for this" button (owner, 2026-12-21: "עדיף פשוט שבשיחה רגילה אני אומר לו תבנה בלי וזהו"). The SAME removal:
omni_prod/capability_dismissal (the same table of what may be removed, the same record in the brief, the same planner filter, the same
way back). No second path, no model and no paid call: a narrow deterministic reading that acts only when it is sure.

  * a name ("בלי לובי", "without matchmaking", "בלי מרובה משתתפים")  -> only that capability, only when it is in the plan now
  * an unnamed "build without it" while the plan is blocked for a capability with no price -> exactly the capabilities that block
    (the ones the customer can remove; what must stay is named and left)
  * an unnamed "build without it" while nothing is blocked -> nothing is removed, and the answer says so
  * "תחזיר את X" / "bring back X" -> the way back
Why it was swallowed before: supervisor._chat_declines counts a decline only after the "unavailable" question was asked, and only for a
capability build_readiness.excludable() lists; for the others the sentence fell through as one more line of the request, which the
planner read again.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import capability_dismissal as CD

_CUE = (r'(?:בלי|ללא|בלעדי(?:ו|ה)|תוותרו על|תוותר על|וותרו על|ויתרו על|תורידו את|תוריד את|לא צריך(?: את)?|אין צורך ב|'
        r'לא חייבים|without|skip|drop|remove|no need for)')
_TAIL = r'(?:\s*(?:[,.!;]|$)|\s+(?:אבל|רק|ו(?:נ|ת)?וסי[פף]|ואחר|אחר כך|בנפרד|עכשיו|בבקשה|תודה|but\b|and\b|now\b|thanks\b))'
_FOLLOW = (r'(?:ו?(?:נ|ת)?וסי[פף]|ואחר|אחר כך|בנפרד|עכשיו|בבקשה|תודה|תבנו|תבנה|בנו|תתחילו|נמשיך|תמשיכו|'
           r'and\b|now\b|thanks\b|later\b|please\b|go on\b|continue\b|build\b)')
WHOLE = re.compile(r'(?:(?:כן|ok|okay|yes)[,.! ]+)?(?:(?:תבנו|תבנה|בנו|תתחילו|תמשיכו|go|build)\s+)?' + _CUE +
                   r'(?:\s+(?:זה|זאת|אותו|אותה|הכל|it|that))?\s*(?:[,.!]\s*)?(?:' + _FOLLOW + r'.*)?[.!]*\s*', re.I)
_NEGATED = re.compile(r'(?:אל|לא|don\'t|do not|never)\s+(?:\S+\s+){0,2}$', re.I)
_BACK = re.compile(r'(?:תחזיר(?:ו)?|החזר(?:ו)?|תחזירו|bring back|put back|restore|add back)\s+(?:את\s+|the\s+)?(?P<what>.+?)\s*[.!]*', re.I)

# the words the customer uses for a capability the planner finds by keyword; what has none here is found by its customer-language name
WORDS: dict[str, str] = {
    'game.matchmaking': r'לובי|שידוך(?: שחקנים)?|מאצ\'?מייקינג|matchmaking|match making|lobby',
    'game.multiplayer': r'מרובה משתתפים|רב[- ]משתתפים|רב[- ]שחקנים|מרובה שחקנים|אונליין|multi-?player|online play',
}
MAX_CHARS = 120


@dataclass
class Reading:
    action: str                                   # 'remove' | 'restore' | 'nothing'
    keys: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)  # blocking capabilities the customer cannot remove (they stay, and are said)


def _words(key: str) -> str:
    from ..build_readiness import display_name
    from ..discovery import _DECLINED_WORDS
    return WORDS.get(key) or _DECLINED_WORDS.get(key) or '|'.join(re.escape(display_name(key, lang)) for lang in ('he', 'en'))


def _named(text: str, candidates) -> list[str]:
    out = []
    for key in candidates:
        rx = re.compile(r'(?<![א-ת\w])' + _CUE + r'\s+(?:את\s+|על\s+|ה|the\s+)?(?:' + _words(key) + r')(?=' + _TAIL + r')', re.I)
        for m in rx.finditer(text):
            if not _NEGATED.search(text[:m.start()]):
                out.append(key)
                break
    return out


def read(message: str, *, plan_keys: list[str], blocked: list[str], dismissed: list[str]) -> Reading | None:
    """What the customer's message means for the plan, or None when it is not this kind of sentence (it then goes on as it always did).
    `plan_keys`: every capability of the plan now; `blocked`: those with no price; `dismissed`: what the customer already removed."""
    from ..capability_registry import CapabilityRegistry
    text = (message or '').strip()
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return None
    registry = CapabilityRegistry()
    # the way back
    back = _BACK.fullmatch(text)
    if back:
        wanted = [k for k in dismissed if re.search(_words(k), back.group('what'), re.I)]
        return Reading('restore', wanted) if wanted else None
    present = list(dict.fromkeys(plan_keys + blocked))
    removable = [k for k in present if k in CD.DECISIONS and CD.DECISIONS[k][0] and k not in dismissed
                 and not CD.dependents_in(registry, present, k)]
    named = _named(text, [k for k in removable])
    if named:
        return Reading('remove', named)
    if WHOLE.fullmatch(text):
        if not blocked:
            return Reading('nothing')
        roots = [k for k in blocked if k in removable]
        pulled_in = set(registry.dependency_closure(tuple(roots))) if roots else set()
        left = [k for k in blocked if k not in roots and k not in pulled_in]
        return Reading('remove', roots, left) if roots else Reading('nothing', [], left)
    return None


# ---- what the chat says (he, en, ar): plain words, no internal ids -----------------------------------------------------------------
_SAID = {
    'he': {'removed': 'הסרתי מהתוכנית: {names}. המחיר עודכן. כדי להתחיל לבנות צריך לאשר את התוכנית שוב: הכפתור למטה. '
                      'לא ביקשתם את זה? אפשר להחזיר: כתבו "תחזיר את {first}", או לחצו "החזר" במסך התוכנית.',
           'left': ' את {names} לא הסרתי, כי זה חייב להישאר בתוכנית.',
           'nothing': 'אין כרגע מה להסיר: שום דבר בתוכנית לא חסום בגלל מחיר. אם יש משהו שלא ביקשתם, כתבו מה, למשל "בלי לובי".',
           'nothing_left': 'לא הסרתי כלום: את {names} אי אפשר להסיר, כי זה חייב להישאר בתוכנית.',
           'restored': 'החזרתי לתוכנית: {names}. המחיר עודכן. כדי להתחיל לבנות צריך לאשר את התוכנית שוב: הכפתור למטה.'},
    'en': {'removed': 'I removed from the plan: {names}. The price is updated. To start building, approve the plan again: the button below. '
                      'Did you not ask for this? You can bring it back: write "bring back {first}", or press "Bring back" on the plan screen.',
           'left': ' I did not remove {names}: it has to stay in the plan.',
           'nothing': 'There is nothing to remove right now: nothing in the plan is blocked for a price. If something is not what you asked for, '
                      'tell me what, for example "without the lobby".',
           'nothing_left': 'I removed nothing: {names} cannot be removed, it has to stay in the plan.',
           'restored': 'I brought back to the plan: {names}. The price is updated. To start building, approve the plan again: the button below.'},
    'ar': {'removed': 'أزلتُ من الخطة: {names}. تم تحديث السعر. لبدء البناء، وافقوا على الخطة مرة أخرى: الزر في الأسفل. '
                      'لم تطلبوا هذا؟ يمكن إعادته: اكتبوا "أعد {first}"، أو اضغطوا "أعيدوه" في شاشة الخطة.',
           'left': ' لم أُزل {names} لأنه يجب أن يبقى في الخطة.',
           'nothing': 'لا يوجد ما يُزال الآن: لا شيء في الخطة محجوب بسبب السعر. إن كان هناك شيء لم تطلبوه، اكتبوا ما هو، مثلًا "بدون اللوبي".',
           'nothing_left': 'لم أُزل شيئًا: {names} لا يمكن إزالته لأنه يجب أن يبقى في الخطة.',
           'restored': 'أعدتُ إلى الخطة: {names}. تم تحديث السعر. لبدء البناء، وافقوا على الخطة مرة أخرى: الزر في الأسفل.'},
}


def say(reading: Reading, lang: str) -> str:
    from ..build_readiness import display_name
    t = _SAID.get(lang) or _SAID['en']
    names = lambda keys: ', '.join(dict.fromkeys(display_name(k, lang) for k in keys))     # noqa: E731
    left = t['left'].format(names=names(reading.left)) if reading.left else ''
    if reading.action == 'restore':
        return t['restored'].format(names=names(reading.keys))
    if reading.action == 'remove':
        return t['removed'].format(names=names(reading.keys), first=display_name(reading.keys[0], lang)) + left
    return (t['nothing_left'].format(names=names(reading.left)) if reading.left else t['nothing'])
