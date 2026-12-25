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
# review of #946, S3: with a NAME after it the customer also writes "לא ביקשתי", "אני לא צריך", "לא רוצה", "תוריד", "תסיר את". Alone they are
# answers to other questions ("רוצים גלריה?" "לא רוצה"), so they count only in front of a name; "לא ביקשתי את זה" is the button's own label.
_NAMED_CUE = (r'(?:' + _CUE + r'|(?:אני\s+)?לא\s+(?:צריך|צריכה|רוצה|רוצים|ביקשתי|ביקשנו)(?:\s+את)?|תוריד(?:ו)?(?:\s+את)?|תסיר(?:ו)?(?:\s+את)?|'
              r'הסר(?:ו)?(?:\s+את)?|i did(?: not|n[\'’]t) ask for|i do not need|i don\'t need|i do not want|i don\'t want)')
NOT_ASKED = re.compile(_YES + r'(?:(?:אני\s+)?לא\s+ביקש(?:תי|נו)\s+(?:את\s+)?|i did(?: not|n[\'’]t) ask for\s+)(?:' + _OBJECT + r'|this)[,.!\s]*', re.I)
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
    # 2026-12-24: what may leave only while it blocks (capability_dismissal.WHEN_BLOCKING) is named in the chat by these words
    'outbound': r'ה?שליחה ה?החוצה(?: \(מייל / הודעות\))?|שליחת (?:ה?מיילים?|ה?הודעות)|ה?מיילים?|ה?ניוזלטר|sending out|outbound|e-?mails?|newsletter|الإرسال|البريد',
    'database': r'מסד ה?נתונים|בסיס ה?נתונים|שמירת ה?נתונים|(?:the )?database|قاعدة البيانات',
    'integration.database': r'מסד ה?נתונים|בסיס ה?נתונים|(?:the )?database|قاعدة البيانات',
    'integration.oauth': r'התחברות עם (?:גוגל|פייסבוק|אפל)|sign-?in with \w+|oauth',
    'object_storage': r'העלאת ה?קבצים|אחסון ה?קבצים|ה?קבצים|file (?:uploads?|storage)|uploads?|رفع الملفات',
    'integration.storage': r'אחסון ה?קבצים|file storage|تخزين الملفات',
    'integration.sms': r'ה?סמסים?|sms|text messages?|الرسائل النصية',
    'ecosystem.marketplace': r'ה?מרקטפלייס|ה?שוק|(?:the )?marketplace|السوق',
    'ecosystem.revenue_share': r'חלוקת ה?הכנסות|revenue shar(?:e|ing)|تقاسم الإيرادات',
    'publish.android': r'(?:חנות )?(?:ה?אנדרואיד|גוגל פליי)|google play|android(?: store)?|أندرويد',
    'publish.ios': r'(?:חנות )?(?:ה?אפל|ה?אפסטור|ה?אייפון)|app ?store|ios|آيفون',
    'scheduled_http': r'ה?משימות ה?מתוזמנות|ה?משימה ה?מתוזמנת|משימות ברקע|תזמון ה?משימות|scheduled (?:jobs?|tasks?|work)|scheduling|cron(?: jobs?)?',
}
# Scheduled work is in the plan because of words of the request, and the blocked answer quotes them. The customer may name it by those words
# ("בלי דוח שבועי", "בלי תזכורות"); it leaves only when no OTHER word of the request asks for it (review of #946, S2: "בלי תזכורות" took the
# weekly report with it without a word). Words of one family are one cause.
_CAUSE_FAMILIES = (r'ה?תזכורו?ת|להזכיר|יזכיר|reminders?', r'ה?תזמון|ה?תזמונים|ה?מתוזמ[א-ת]+')
MAX_CHARS = 120


@dataclass
class Reading:
    action: str                                   # 'remove' | 'restore' | 'nothing'
    keys: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)  # blocking capabilities the customer cannot remove (they stay, and are said)
    still: list[str] = field(default_factory=list)  # blocking capabilities the customer could remove but did not name (the plan stays blocked)
    also: list[str] = field(default_factory=list)   # scheduled work was named by one word of the request; these other words ask for it too, so it stays
    named_found: bool = True                        # the word they named is in the request ("also because of"); False: it is not ("because of")


# "בלי הרשמה" and "בלי התחברות" are the customer's answer about sign-in itself (the login question owns those words and changes the request).
# Read here they said "removed" while sign-in stayed as asked (review of #979, 3). The managed sign-in service is released by a sentence that
# names nothing, by the button, and brought back by its name.
NOT_BY_NAME = frozenset({'auth_session'})


def _words(key: str) -> str:
    from ..build_readiness import display_name
    from ..discovery import _DECLINED_WORDS
    # the name the chat itself shows is always read back: "תחזיר את שמירת מידע מנוהלת" is the sentence the chat prints (review of #979, 5)
    shown = [re.escape(display_name(key, lang)) for lang in ('he', 'en')]
    return '|'.join(dict.fromkeys([w for w in (WORDS.get(key) or _DECLINED_WORDS.get(key),) if w] + shown))


def _named(text: str, candidates) -> list[str]:
    out = []
    for key in candidates:
        if key in NOT_BY_NAME:
            continue
        # "אין צורך ב" is glued to its word ("אין צורך במשימות מתוזמנות"); every other cue is followed by a space
        rx = re.compile(_YES + r'(?:' + _BUILD + r'\s+)?' + _NAMED_CUE + r'(?:(?<=צורך ב)|\s+)(?:את\s+|על\s+|the\s+)?ה?(?:' + _words(key) + r')'
                        + _AND_UPDATE + r'[,.!\s]*', re.I)
        if rx.fullmatch(text):
            out.append(key)
    return out


_WHAT = re.compile(_YES + r'(?:' + _BUILD + r'\s+)?' + _NAMED_CUE + r'(?:(?<=צורך ב)|\s+)(?:את\s+|על\s+|the\s+)?(?P<what>.+?)' + _AND_UPDATE
                   + r'[,.!\s]*', re.I)


def _by_its_words(text: str, causes) -> tuple[list[str], bool] | None:
    """The customer names scheduled work by a word of their own request. None: the sentence is not about it. Else (others, found): `others`
    are the OTHER words of the request that ask for it too (none: it can go; some: it stays and they are said), `found` whether the word
    they named is in the request at all. `causes`: the request's words that ask for scheduled work
    (None when they are not known: a family word then removes it, as it did before the words were known)."""
    m = _WHAT.fullmatch(text)
    if not m:
        return None
    what = ' '.join(m.group('what').casefold().split())
    forms = {what, what[1:]} if what.startswith('ה') else {what}
    family = [f for f in _CAUSE_FAMILIES if any(re.fullmatch(f, w, re.I) for w in forms)]
    mine = [str(c).casefold() for c in causes or []]
    covered = [c for c in mine if c in forms or any(re.fullmatch(f, c, re.I) for f in family)]
    if not covered and not family:
        return None
    return [c for c in mine if c not in covered], bool(covered)


def _names_scheduled_work_that_is_not_there(text: str, present) -> bool:
    """Scheduled work only: a capability named when it is not in the plan ("תוריד את הלובי" on a built site) is a change to the product."""
    m = _WHAT.fullmatch(text)
    return bool(m and 'scheduled_http' not in present and re.fullmatch(r'ה?(?:' + WORDS['scheduled_http'] + r')', m.group('what'), re.I))


# The owner, 2026-12-24: "אם בצ'אט אני אומר לו לשחרר, אז הוא משחרר את הבעיה הזאת והוא בונה בלי זה". A release names nothing: it means
# whatever blocks now. Read only while something blocks (read() below); with nothing blocked these words go on as they always did.
_STUCK = r'(?:מה\s+ש(?:תוקע|חוסם|תקוע|מפריע|עוצר|מעכב)(?:\s+(?:אותנו|אותי|את\s+הבנייה))?|ה?חסימה|ה?בעיה(?:\s+הזאת)?|ה?תקיעה)'
# The owner, 2026-12-24, after the first list of phrases: "יש מלא אופציות, זה כאילו שיחה חופשית, אז הוא צריך להבין שגם תעשה מה שאתה יכול לעשות,
# ותבנה איך שאתה יכול, זה גם אותו דבר גם כמו לבטל את מה שצריך לבטל". These are the common ways of saying it, read without a model (the model, where
# one answers in the chat, reads the rest: interpreter rule 11). All of them count only while something blocks (read()).
_FILLER = r'(?:(?:טוב|אוקיי?|סבבה|יאללה|אז|פשוט|בסדר|נו|בבקשה|ok(?:ay)?|fine|so|just|well|please|طيب|خلاص)[,.! ]+)*'
_GO = r'(?:תעשה|תעשו|תבנה|תבנו|תמשיך|תמשיכו|תתקדם|תתקדמו|בנה|בנו|עשה|המשך)'
_CAN = r'(?:מה|איך|כמה|עם\s+מה)\s+ש(?:\s*(?:אתה|את|אתם))?\s*(?:יכול(?:ה|ים)?|אפשר|יש|עובד|מצליח(?:ים)?)(?:\s+(?:לעשות|לבנות))?'
_PLEASE = r'(?:[,\s]+(?:בבקשה|תודה|please|thanks|thank\s+you|من\s+فضلك|شكرا))*'
GO_ON = re.compile(
    _YES + _FILLER + r'(?:'
    + _GO + r'\s+' + _CAN +
    r'|(?:עזוב|עזבו|תעזוב|לא\s+משנה|לא\s+חשוב|שכח|תשכח)(?:\s+(?:את\s+זה|מזה))?[,.! ]+(?:פשוט\s+)?' + _GO + r'(?:\s+(?:בלי|ללא)(?:\s+זה)?)?'
    r'|' + _GO + r'\s+(?:בלי|ללא|בלעדי(?:ו|ה))(?:\s+זה)?'
    r'|(?:do|build|make)\s+(?:what(?:ever)?|as\s+much\s+as|the\s+best)\s+you\s+can'
    r'|(?:never\s*mind|forget\s+(?:it|that|about\s+it)|leave\s+it)[,.! ]+(?:just\s+)?(?:build|go\s+on|go\s+ahead|continue)(?:\s+(?:it\s+)?without(?:\s+it)?)?'
    r'|leave\s+(?:it|that)\s+out'
    r'|(?:go\s+ahead|go\s+on|continue|carry\s+on|proceed|move\s+on)\s+without(?:\s+(?:it|that))?'
    r'|(?:i\s+)?(?:do\s*n[\'’]?t|dont)\s+need\s+(?:it|that)'
    r'|(?:ابن[ِي]?|اعمل|كمّ?ل)\s+(?:ما|اللي)\s+(?:تستطيع|تقدر|يمكن)|كمّ?ل\s+(?:بدونه|بدونها|من\s+دونه)'
    r')' + _AND_UPDATE + r'[,.!\s]*', re.I)
RELEASE = re.compile(
    _YES + _FILLER + r'(?:'
    r'(?:[תל]?שחרר?ר?(?:ו|י)?|[תל]?בטל(?:ו|י)?|תעיף|תזרוק|דלג(?:ו)?|[תל]דלג(?:ו)?|[תל]?הוריד(?:ו)?|תוריד(?:ו)?|[תל]?הסיר(?:ו)?|תסיר(?:ו)?)(?:\s+על)?(?:\s+את)?(?:\s+(?:' + _OBJECT + r'|' + _STUCK + r'))?'
    r'(?:\s+ו' + _GO + r')?'
    r'|(?:' + _BUILD + r'\s+)?' + _CUE + r'(?:\s+' + _OBJECT + r')?'
    r'|(?:' + _BUILD + r'\s+)?(?:בלי|ללא)\s+(?:את\s+)?' + _STUCK +
    r'|(?:release|unblock|drop|skip|cancel|remove)(?:\s+(?:it|this|that|the\s+block(?:er)?|what(?:ever)?\s+(?:is\s+)?(?:blocks|blocking|stuck)(?:\s+(?:it|us))?))?'
    r'|(?:build|go(?:\s+on)?|continue)\s+without\s+(?:what(?:ever)?\s+(?:is\s+)?(?:blocks|blocking|stuck)|the\s+block(?:er)?)'
    r'|(?:حرّ?ر(?:ه|ها|وا)?|أ?لغ[ِي]?(?:ه|ها)?|تخطّ?[َى]?(?:ه|ها)?|ابن[ِي]?\s+(?:بدونه|بدونها|من\s+دونه)|بدونه|بدونها|لا\s+حاجة)(?:\s+ما\s+(?:يعيق|يمنع|يعطّ?ل)(?:\s+البناء)?)?'
    r')' + _AND_UPDATE + _PLEASE + r'[,.!\s]*', re.I)


# The led model's reading is taken only for a message that can be a release at all. A wrong flag released the mail on "למה זה חסום", on
# "אל תבטל את המיילים, אני רוצה אותם" and on a quoted "תבטל" (second review of #979, 5): a question with or without its mark, a refusal to
# remove, a wish for the part, and somebody else's words in quotes are never one, whatever the model says.
_ASKS = re.compile(r'^\s*(?:למה|מדוע|איך|מתי|האם|מי|כמה|מה(?!\s+ש)|why|what|how|when|who|which|is|are|can|could|does|do\s+(?:i|we|you)|should|'
                   r'لماذا|ليش|كيف|متى|هل|ما\s+(?:الذي|هو|هي))(?![\w\u0590-\u05ff\u0600-\u06ff])', re.I)
_QUOTED = re.compile(r'["“”„«»״]|(?<![\w\u0590-\u05ff])[\'‘’׳].+[\'‘’׳](?![\w\u0590-\u05ff])')
_KEEP = re.compile(r'(?<![\w\u0590-\u05ff])(?:אל|לא|בלי\s+ל|אסור|don[\'’]?t|do\s+not|never|not|لا)\s+(?:\S+\s+){0,2}?'
                   r'(?:[תל]?בטלו?|[תל]?שחררו?|[תל]?סירו?|להסיר|[תל]?ורידו?|להוריד|[תל]?וותרו?|לוותר|[תל]?מחקו?|למחוק|remove|cancel|drop|release|skip|delete|'
                   r'تلغ[ِي]?|تحذف|تحرّ?ر)'
                   r'|(?<![\w\u0590-\u05ff])(?<!לא )(?<!not )(?:אני\s+)?(?:כן\s+)?(?:רוצה|רוצים|חייב(?:ת|ים)?|צריך|צריכה|צריכים)\s+(?:את|אות[וםהן]|שיהי)'
                   r'|\b(?<!not )(?<!n[\'’]t )(?:i|we)\s+(?:do\s+)?(?:want|need|must\s+have)\b', re.I)


def can_be_release(message: str) -> bool:
    text = (message or '').strip()
    return bool(text) and '?' not in text and '؟' not in text and not (_ASKS.search(text) or _QUOTED.search(text) or _KEEP.search(text))


def candidate(message: str) -> bool:
    """A cheap look at the words alone, before any plan is computed (review of #878, S8): can this message be a removal or a way back?"""
    text = (message or '').strip()
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return False
    return bool(_BACK.fullmatch(text) or RELEASE.fullmatch(text) or GO_ON.fullmatch(text) or re.match(_YES + r'(?:' + _BUILD + r'\s+)?' + _NAMED_CUE, text, re.I))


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


def read(message: str, *, plan_keys: list[str], blocked: list[str], dismissed: list[str], own: list[str] | None = None,
         causes: dict[str, list[str]] | None = None, built: bool = False, only: list[str] | None = None) -> Reading | None:
    """What the customer's message means for the plan, or None when it is not this kind of sentence (it then goes on as it always did).
    `plan_keys`: every capability and infrastructure kind of the plan now; `blocked`: those that block it (no price, or not ready on our side);
    `dismissed`: what the customer already removed; `own`: the keys the request's own words asked for (the others are in the plan only because
    another capability needs them, and leave with it). None: nothing is known, every dependency is taken to leave with its capability.
    `causes`: for a key, the request's own words that ordered it (scheduled work only). `built`: a version of the product exists.
    `only`: with a sentence that names nothing, the keys it may take (the led model said which of the blocking parts the customer drops)."""
    from ..capability_registry import CapabilityRegistry
    text = (message or '').strip()
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return None
    registry = CapabilityRegistry()
    # the way back
    back = _BACK.fullmatch(text)
    if back:
        what = back.group('what')
        wanted = [k for k in dismissed if re.search(_words(k) + ('|' + '|'.join(_CAUSE_FAMILIES) if k == 'scheduled_http' else ''), what, re.I)]
        # the whole name of one part brings back that part alone: "sign-in" is inside "sign-in with another service", and both came back
        exact = [k for k in wanted if re.fullmatch(r'\s*(?:the\s+)?ה?(?:' + _words(k) + r')[\s.!]*', what, re.I)]
        wanted = exact or wanted
        # what came back needs its own removed dependencies back too: "תחזיר את שידוך שחקנים" left multiplayer removed in the record and
        # blocking in the plan, and no sentence could reach it (review of #946, S4)
        caps = tuple(k for k in wanted if registry.contains(k))
        needs = registry.dependency_closure(caps) if caps else ()
        wanted += [k for k in dismissed if k in needs and k not in wanted]
        return Reading('restore', wanted) if wanted else None
    present = list(dict.fromkeys(plan_keys + blocked))
    # an infrastructure need ("outbound", "scheduled_http") is blocked too, and is no capability of the registry: "no emails" crashed the turn (#753)
    present = [k for k in present if registry.contains(k) or k in CD.INFRASTRUCTURE]
    dismissed = [k for k in dismissed if k not in present]      # what is in the plan now can be removed, whatever the record says (S4)
    candidates = [k for k in present if CD.releasable(k, blocked) and k not in dismissed]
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
    if not named and 'scheduled_http' in candidates:
        its = _by_its_words(text, (causes or {}).get('scheduled_http') if causes is not None else None)
        if its and its[0]:
            return Reading('nothing', also=its[0], named_found=its[1])
        if its is not None:
            named = ['scheduled_http']
    if not named and not built and not blocked and _names_scheduled_work_that_is_not_there(text, present):
        # "I did not ask for scheduled jobs" with none in the plan: said, never answered with the plan summary. Not once a version is built
        # (the sentence is then a change to the product), and not while something blocks (the answer says nothing is blocked)
        return Reading('nothing')
    if named:
        left, still = unresolved(named)
        return Reading('remove', named, left, still)
    strong = STRONG.fullmatch(text)
    strong = bool(strong and (strong.group('b') or strong.group('o'))) or bool(NOT_ASKED.fullmatch(text))
    release = bool(blocked) and bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text))
    if strong or release or WHOLE.fullmatch(text):
        if not blocked:
            return Reading('nothing') if strong else None     # "skip", "remove": with nothing blocked it is not for this to answer
        roots = can_go(blocked, present)
        if only is not None:            # the customer named which to drop and which to keep: nothing else leaves (review of #979, 7)
            roots = [k for k in roots if k in only]
            left, still = unresolved(roots)
            return Reading('remove', roots, left, still) if roots else None
        left, _ = unresolved(roots)
        return Reading('remove', roots, left) if roots else Reading('nothing', [], left)
    return None


# ---- what the chat says (he, en, ar): plain words, no internal ids -----------------------------------------------------------------
# The approval sentence is said only when nothing blocks any more (review of #878, S5): a protected item that still blocks gets its name
# and no promise of a button. Arabic does not read Arabic phrases (no new detection): it points to the button on the plan screen.
_SAID = {
    'he': {'own': 'שחררתי את השירות המנוהל של {names}: מה שהמוצר צריך מזה נבנה בתוך המוצר עצמו. המחיר עודכן.',
           'held': ' הבנייה עדיין לא נפתחה: נשאר עוד דבר שעוצר אותה.',
           'removed': 'הסרתי מהתוכנית: {names}. המחיר עודכן.',
           'approve': ' כדי להתחיל לבנות צריך לאשר את התוכנית שוב: הכפתור למטה.',
           'back': ' לא ביקשתם את זה? אפשר להחזיר: כתבו "תחזיר את {first}", או לחצו "החזר" במסך התוכנית.',
           'left': ' את {names} לא הסרתי, כי זה חייב להישאר בתוכנית, ולכן התוכנית עדיין חסומה.',
           'still': ' התוכנית עדיין חסומה בגלל {names}. כתבו "בלי ..." עם השם, או לחצו "לא ביקשתי את זה" במסך התוכנית.',
           'nothing': 'אין כרגע מה להסיר: שום דבר בתוכנית לא חסום בגלל מחיר. אם יש משהו שלא ביקשתם, כתבו מה, למשל "בלי לובי".',
           'nothing_left': 'לא הסרתי כלום: את {names} אי אפשר להסיר, כי זה חייב להישאר בתוכנית.',
           'also': 'לא הסרתי כלום: {name} נמצאות בתוכנית {too}בגלל {words} בבקשה שלכם. כדי להסיר אותן לגמרי כתבו "בלי {name}".',
           'restored': 'החזרתי לתוכנית: {names}. המחיר עודכן.'},
    'en': {'own': 'I released the managed service for {names}: what the product needs of it is built inside the product itself. The price is updated.',
           'held': ' The build is not open yet: something else still holds it.',
           'removed': 'I removed from the plan: {names}. The price is updated.',
           'approve': ' To start building, approve the plan again: the button below.',
           'back': ' Did you not ask for this? You can bring it back: write "bring back {first}", or press "Bring back" on the plan screen.',
           'left': ' I did not remove {names}: it has to stay in the plan, so the plan is still blocked.',
           'still': ' The plan is still blocked because of {names}. Write "without ..." and its name, or press "I did not ask for this" on the plan screen.',
           'nothing': 'There is nothing to remove right now: nothing in the plan is blocked for a price. If something is not what you asked for, '
                      'tell me what, for example "without the lobby".',
           'nothing_left': 'I removed nothing: {names} cannot be removed, it has to stay in the plan.',
           'also': 'I removed nothing: {name} are in the plan {too}because your request says {words}. To remove them altogether write "without {name}".',
           'restored': 'I brought back to the plan: {names}. The price is updated.'},
    'ar': {'own': 'حرّرتُ الخدمة المُدارة لـ {names}: ما يحتاجه المنتج منها يُبنى داخل المنتج نفسه. تم تحديث السعر.',
           'held': ' لم يُفتح البناء بعد: ما زال شيء آخر يوقفه.',
           'removed': 'أزلتُ من الخطة: {names}. تم تحديث السعر.',
           'approve': ' لبدء البناء، وافقوا على الخطة مرة أخرى: الزر في الأسفل.',
           'back': ' لم تطلبوا هذا؟ يمكن إعادته بالضغط على "أعيدوه" في شاشة الخطة.',
           'left': ' لم أُزل {names} لأنه يجب أن يبقى في الخطة، لذلك ما زالت الخطة محجوبة.',
           'still': ' ما زالت الخطة محجوبة بسبب {names}. اضغطوا "لم أطلب هذا" في شاشة الخطة.',
           'nothing': 'لا يوجد ما يُزال الآن: لا شيء في الخطة محجوب بسبب السعر. إن كان هناك شيء لم تطلبوه، اضغطوا "لم أطلب هذا" بجانبه في شاشة الخطة.',
           'nothing_left': 'لم أُزل شيئًا: {names} لا يمكن إزالته لأنه يجب أن يبقى في الخطة.',
           'also': 'لم أُزل شيئًا: {name} موجودة في الخطة {too}بسبب {words} في طلبكم. لإزالتها اضغطوا "لم أطلب هذا" بجانبها في شاشة الخطة.',
           'restored': 'أعدتُ إلى الخطة: {names}. تم تحديث السعر.'},
}


_OWN_NAMES = {'database': {'he': 'מסד הנתונים', 'en': 'the database', 'ar': 'قاعدة البيانات'},
              'auth_session': {'he': 'ההתחברות', 'en': 'sign-in', 'ar': 'تسجيل الدخول'}}


_OWN_NOTE = {'he': 'השירות המנוהל של {name} שוחרר לבקשתכם: מה שהמוצר צריך מזה נבנה בתוך המוצר עצמו.',
             'en': 'The managed service for {name} was released at your request: what the product needs of it is built inside the product itself.',
             'ar': 'حُرّرت الخدمة المُدارة لـ {name} بطلبكم: ما يحتاجه المنتج منها يُبنى داخل المنتج نفسه.'}


# Every plan has the website (unified_engine adds the web target to every product), so a released app or desktop program always leaves the
# site: the customer who asked for a program for the computer is told what they get instead (second review of #979, 4).
_INSTEAD = {'he': 'במקום זה נבנה אתר שנפתח בדפדפן, גם בטלפון וגם במחשב.',
            'en': 'What is built instead is a site that opens in the browser, on the phone and on the computer.',
            'ar': 'يُبنى بدلًا من ذلك موقع يُفتح في المتصفح، على الهاتف والحاسوب.'}


def instead_note(lang: str) -> str:
    return _INSTEAD.get(lang) or _INSTEAD['en']


_WITHOUT = {'he': 'בסדר, בונים בלי זה: {names} לא ייבנה.', 'en': 'All right, building without it: {names} will not be built.',
            'ar': 'حسنًا، نبني بدونه: {names} لن يُبنى.'}


def without_note(keys, lang: str) -> str:
    """Said first when a release sentence answered "this is not available yet; build without it?": what will not be built, by name."""
    from ..build_readiness import display_name
    return (_WITHOUT.get(lang) or _WITHOUT['en']).format(names=', '.join(dict.fromkeys(display_name(k, lang) for k in keys)))


def own_note(key: str, lang: str) -> str:
    """The line of the spec the customer approves for a released kind that is built inside the product (never "removed, not built")."""
    return (_OWN_NOTE.get(lang) or _OWN_NOTE['en']).format(name=_OWN_NAMES[key].get(lang) or _OWN_NAMES[key]['en'])


def say(reading: Reading, lang: str, *, held: bool = False) -> str:
    """`held`: after the removal the plan is still not open for approval for a reason this reading does not name: no button is promised."""
    from ..build_readiness import display_name
    t = _SAID.get(lang) or _SAID['en']
    names = lambda keys: ', '.join(dict.fromkeys(display_name(k, lang) for k in keys))     # noqa: E731
    if reading.action == 'restore':
        return t['restored'].format(names=names(reading.keys))
    if reading.action == 'remove':
        gone = [k for k in reading.keys if k not in CD.BUILT_IN]
        own = [k for k in reading.keys if k in CD.BUILT_IN]     # not removed: built inside the product itself, and said so
        out = t['removed'].format(names=names(gone)) if gone else ''
        if any(k in CD.SECOND_TARGET for k in gone):
            out += ' ' + instead_note(lang)
        if own:
            out += (' ' if out else '') + t['own'].format(names=', '.join((_OWN_NAMES[k].get(lang) or _OWN_NAMES[k]['en']) for k in own))
        if reading.left:
            out += t['left'].format(names=names(reading.left))
        if reading.still:
            out += t['still'].format(names=names(reading.still))
        if not reading.left and not reading.still:
            out += t['held'] if held else t['approve']
        return out + t['back'].format(first=display_name(reading.keys[0], lang))
    if reading.also:
        too = {'he': 'גם ', 'ar': 'أيضًا '}.get(lang, 'also ') if reading.named_found else ''
        return t['also'].format(name=display_name('scheduled_http', lang), words=', '.join(f'"{w}"' for w in reading.also), too=too)
    return (t['nothing_left'].format(names=names(reading.left)) if reading.left else t['nothing'])
