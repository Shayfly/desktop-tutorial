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
_YES = r'(?:(?:כן|ok|okay|yes)[,.! ]+)?'
_BUILD = r'(?:תבנו|תבנה|בנו|תתחילו|תמשיכו|תעדכ(?:ן|נו)\s+את\s+הבקשה|go|build)'
# 2026-12-24, the owner's own sentences: "תבנה בלי ותעדכן", "תעדכן את הבקשה בלי". "and update (the request)" adds nothing to the removal.
_AND_UPDATE = r'(?:\s*,?\s*ו?תעדכ(?:ן|נו)(?:\s+את\s+הבקשה)?|\s+and\s+update(?:\s+(?:it|the\s+request))?)?'
_OBJECT = r'(?:זה|זאת|אותו|אותה|הכל|it|that)'
# the customer's WHOLE message must be the removal (review of #878, S1): a message with more in it ("תבנה בלי ותוסיף גלריה") is not
# swallowed, it goes the normal way. A weak cue ("skip", "remove", "תוריד את זה") counts only when something is blocked.
WHOLE = re.compile(_YES + r'(?:' + _BUILD + r'\s+)?' + _CUE + r'(?:\s+' + _OBJECT + r')?' + _AND_UPDATE + r'[,.!\s]*', re.I)
STRONG = re.compile(_YES + r'(?:(?P<b>' + _BUILD + r')\s+)?(?:בלי|ללא|without)(?:\s+(?P<o>' + _OBJECT + r'))?' + _AND_UPDATE + r'[,.!\s]*', re.I)
_BACK = re.compile(r'(?:תחזיר(?:ו)?|החזר(?:ו)?|תחזירו|bring back|put back|restore|add back)\s+(?:את\s+|the\s+)?(?P<what>.+?)\s*[.!]*', re.I)

# the words the customer uses for a capability the planner finds by keyword; what has none here is found by its customer-language name
WORDS: dict[str, str] = {
    'game.matchmaking': r'לובי|שידוך(?: שחקנים)?|מאצ\'?מייקינג|matchmaking|match making|lobby',
    'game.multiplayer': r'מרובה משתתפים|רב[- ]משתתפים|רב[- ]שחקנים|מרובה שחקנים|אונליין|multi-?player|online play',
    # the product's own name for it first (build_readiness.NAMES): the plan screen says "משימות מתוזמנות", and that is what the customer types back
    'scheduled_http': r'משימות מתוזמנות|משימה מתוזמנת|משימות ברקע|תזמון משימות|תזמון|תזכורות|תזכורת|scheduled (?:jobs?|tasks?|work)|scheduling|reminders?|cron(?: jobs?)?',
}
MAX_CHARS = 120


@dataclass
class Reading:
    action: str                                   # 'remove' | 'restore' | 'nothing'
    keys: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)  # blocking capabilities the customer cannot remove (they stay, and are said)
    still: list[str] = field(default_factory=list)  # blocking capabilities the customer could remove but did not name (the plan stays blocked)


def _words(key: str) -> str:
    from ..build_readiness import display_name
    from ..discovery import _DECLINED_WORDS
    return WORDS.get(key) or _DECLINED_WORDS.get(key) or '|'.join(re.escape(display_name(key, lang)) for lang in ('he', 'en'))


def _named(text: str, candidates) -> list[str]:
    out = []
    for key in candidates:
        # "אין צורך ב" is glued to its word ("אין צורך במשימות מתוזמנות"); every other cue is followed by a space
        rx = re.compile(_YES + r'(?:' + _BUILD + r'\s+)?' + _CUE + r'(?:(?<=צורך ב)|\s+)(?:את\s+|על\s+|ה|the\s+)?(?:' + _words(key) + r')'
                        + _AND_UPDATE + r'[,.!\s]*', re.I)
        if rx.fullmatch(text):
            out.append(key)
    return out


def candidate(message: str) -> bool:
    """A cheap look at the words alone, before any plan is computed (review of #878, S8): can this message be a removal or a way back?"""
    text = (message or '').strip()
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return False
    return bool(_BACK.fullmatch(text) or re.match(_YES + r'(?:' + _BUILD + r'\s+)?' + _CUE, text, re.I))


def _together(registry, present, keys) -> list[str]:
    """Of `keys`, those that can go when they all go together: one that another part of the plan needs stays, unless that part goes with it.
    (2026-12-24: multiplayer and its lobby both blocked; "תבנה בלי" removed the lobby alone, promised the approval, and the same paragraph came back.)"""
    keep = list(keys)
    for _ in range(len(keep) + 1):
        out = [k for k in keep if all(x in keep for x in CD.dependents_in(registry, present, k))]
        if out == keep:
            break
        keep = out
    return keep


def _with_dependents(registry, present, key, candidates) -> list[str]:
    """`key` and what exists in the plan only on top of it ("בלי מרובה משתתפים" takes the lobby of that multiplayer with it); [] when one of
    those cannot be removed, and then `key` stays too."""
    out = [key]
    for k in out:                       # grows only by keys of `present`, each once
        for x in CD.dependents_in(registry, present, k):
            if x not in candidates:
                return []
            if x not in out:
                out.append(x)
    return out


def read(message: str, *, plan_keys: list[str], blocked: list[str], dismissed: list[str], own: list[str] | None = None) -> Reading | None:
    """What the customer's message means for the plan, or None when it is not this kind of sentence (it then goes on as it always did).
    `plan_keys`: every capability and infrastructure kind of the plan now; `blocked`: those that block it (no price, or not ready on our side);
    `dismissed`: what the customer already removed; `own`: the keys the request's own words asked for (the others are in the plan only because
    another capability needs them, and leave with it). None: nothing is known, every dependency is taken to leave with its capability."""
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
    # an infrastructure need ("outbound", "scheduled_http") is blocked too, and is no capability of the registry: "no emails" crashed the turn (#753)
    present = [k for k in present if registry.contains(k) or k in CD.INFRASTRUCTURE]
    candidates = [k for k in present if CD.dismissible(k) and k not in dismissed]
    removable = [k for k in candidates if not CD.dependents_in(registry, present, k)]
    named = list(dict.fromkeys(x for k in _named(text, candidates) for x in _with_dependents(registry, present, k, candidates)))

    def closure(keys):                  # what leaves the plan with these: their dependencies, unless the request's own words asked for them too
        caps = tuple(k for k in keys if registry.contains(k))
        return {k for k in (registry.dependency_closure(caps) if caps else ()) if own is None or k not in own}

    def can_go(keys, among):            # of these blocking keys, the ones the request itself asked for that can leave the plan together
        if own is None:                 # what is a dependency is not known: only what nothing else needs
            return [k for k in keys if k in removable]
        return _together(registry, among, [k for k in keys if k in candidates and k in own])

    def unresolved(removed):            # what still blocks after these go: (cannot be removed, could be removed)
        gone = set(removed) | closure(removed)
        rest = [k for k in blocked if k not in gone]
        could = can_go(rest, [k for k in present if k not in gone])
        held = closure(could)           # goes with them: not "must stay" (N1 of the review of #878)
        return [k for k in rest if k not in could and k not in held], could
    if named:
        left, still = unresolved(named)
        return Reading('remove', named, left, still)
    strong = STRONG.fullmatch(text)
    strong = bool(strong and (strong.group('b') or strong.group('o')))
    if strong or WHOLE.fullmatch(text):
        if not blocked:
            return Reading('nothing') if strong else None     # "skip", "remove": with nothing blocked it is not for this to answer
        roots = can_go(blocked, present)
        left, _ = unresolved(roots)
        return Reading('remove', roots, left) if roots else Reading('nothing', [], left)
    return None


# ---- what the chat says (he, en, ar): plain words, no internal ids -----------------------------------------------------------------
# The approval sentence is said only when nothing blocks any more (review of #878, S5): a protected item that still blocks gets its name
# and no promise of a button. Arabic does not read Arabic phrases (no new detection): it points to the button on the plan screen.
_SAID = {
    'he': {'removed': 'הסרתי מהתוכנית: {names}. המחיר עודכן.',
           'approve': ' כדי להתחיל לבנות צריך לאשר את התוכנית שוב: הכפתור למטה.',
           'back': ' לא ביקשתם את זה? אפשר להחזיר: כתבו "תחזיר את {first}", או לחצו "החזר" במסך התוכנית.',
           'left': ' את {names} לא הסרתי, כי זה חייב להישאר בתוכנית, ולכן התוכנית עדיין חסומה.',
           'still': ' התוכנית עדיין חסומה בגלל {names}. כתבו "בלי ..." עם השם, או לחצו "לא ביקשתי את זה" במסך התוכנית.',
           'nothing': 'אין כרגע מה להסיר: שום דבר בתוכנית לא חסום בגלל מחיר. אם יש משהו שלא ביקשתם, כתבו מה, למשל "בלי לובי".',
           'nothing_left': 'לא הסרתי כלום: את {names} אי אפשר להסיר, כי זה חייב להישאר בתוכנית.',
           'restored': 'החזרתי לתוכנית: {names}. המחיר עודכן.'},
    'en': {'removed': 'I removed from the plan: {names}. The price is updated.',
           'approve': ' To start building, approve the plan again: the button below.',
           'back': ' Did you not ask for this? You can bring it back: write "bring back {first}", or press "Bring back" on the plan screen.',
           'left': ' I did not remove {names}: it has to stay in the plan, so the plan is still blocked.',
           'still': ' The plan is still blocked because of {names}. Write "without ..." and its name, or press "I did not ask for this" on the plan screen.',
           'nothing': 'There is nothing to remove right now: nothing in the plan is blocked for a price. If something is not what you asked for, '
                      'tell me what, for example "without the lobby".',
           'nothing_left': 'I removed nothing: {names} cannot be removed, it has to stay in the plan.',
           'restored': 'I brought back to the plan: {names}. The price is updated.'},
    'ar': {'removed': 'أزلتُ من الخطة: {names}. تم تحديث السعر.',
           'approve': ' لبدء البناء، وافقوا على الخطة مرة أخرى: الزر في الأسفل.',
           'back': ' لم تطلبوا هذا؟ يمكن إعادته بالضغط على "أعيدوه" في شاشة الخطة.',
           'left': ' لم أُزل {names} لأنه يجب أن يبقى في الخطة، لذلك ما زالت الخطة محجوبة.',
           'still': ' ما زالت الخطة محجوبة بسبب {names}. اضغطوا "لم أطلب هذا" في شاشة الخطة.',
           'nothing': 'لا يوجد ما يُزال الآن: لا شيء في الخطة محجوب بسبب السعر. إن كان هناك شيء لم تطلبوه، اضغطوا "لم أطلب هذا" بجانبه في شاشة الخطة.',
           'nothing_left': 'لم أُزل شيئًا: {names} لا يمكن إزالته لأنه يجب أن يبقى في الخطة.',
           'restored': 'أعدتُ إلى الخطة: {names}. تم تحديث السعر.'},
}


def say(reading: Reading, lang: str) -> str:
    from ..build_readiness import display_name
    t = _SAID.get(lang) or _SAID['en']
    names = lambda keys: ', '.join(dict.fromkeys(display_name(k, lang) for k in keys))     # noqa: E731
    if reading.action == 'restore':
        return t['restored'].format(names=names(reading.keys))
    if reading.action == 'remove':
        out = t['removed'].format(names=names(reading.keys))
        if reading.left:
            out += t['left'].format(names=names(reading.left))
        if reading.still:
            out += t['still'].format(names=names(reading.still))
        if not reading.left and not reading.still:
            out += t['approve']
        return out + t['back'].format(first=display_name(reading.keys[0], lang))
    return (t['nothing_left'].format(names=names(reading.left)) if reading.left else t['nothing'])
