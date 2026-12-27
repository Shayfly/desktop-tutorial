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
# "תשחרר את המיילים", "תבטל את הניוזלטר", "release the emails": the release verbs in front of a name (third review of #979, 4).
_NAMED_CUE = (r'(?:' + _CUE + r'|(?:אני\s+)?לא\s+(?:צריך|צריכה|רוצה|רוצים|ביקשתי|ביקשנו)(?:\s+את)?|תוריד(?:ו)?(?:\s+את)?|תסיר(?:ו)?(?:\s+את)?|'
              r'הסר(?:ו)?(?:\s+את)?|[תל]שחררו?(?:\s+את)?|[תל]בטלו?(?:\s+את)?|release|cancel|i did(?: not|n[\'’]t) ask for|i do not need|i don\'t need|i do not want|i don\'t want)')
NOT_ASKED = re.compile(_YES + r'(?:(?:אני\s+)?לא\s+ביקש(?:תי|נו)\s+(?:את\s+)?|i did(?: not|n[\'’]t) ask for\s+)(?:' + _OBJECT + r'|this)[,.!\s]*', re.I)
# the customer's WHOLE message must be the removal (review of #878, S1): a message with more in it ("תבנה בלי ותוסיף גלריה") is not
# swallowed, it goes the normal way. A weak cue ("skip", "remove", "תוריד את זה") counts only when something is blocked.
WHOLE = re.compile(_YES + r'(?:' + _BUILD + r'\s+)?' + _CUE + r'(?:\s+' + _OBJECT + r')?' + _AND_UPDATE + r'[,.!\s]*', re.I)
STRONG = re.compile(_YES + r'(?:(?P<b>' + _BUILD + r')\s+)?(?:בלי|ללא|without)(?:\s+(?P<o>' + _OBJECT + r'))?' + _AND_UPDATE + r'[,.!\s]*', re.I)
_BACK = re.compile(r'(?:תחזיר(?:ו)?|החזר(?:ו)?|תחזירו|bring back|put back|restore|add back)\s+(?:את\s+|the\s+)?(?P<what>.+?)\s*[.!]*', re.I)

# "אני רוצה את התשלום בחזרה", "לא התכוונתי תשאיר את התשלום", "טעות, תחזיר את התשלום"
_BACK_WANT = re.compile(r'(?:(?:אני\s+)?רוצה\s+(?:את\s+)?(?P<what>.+?)\s+(?:בחזרה|חזרה)|i\s+want\s+(?:the\s+)?(?P<what2>.+?)\s+back|'
                        r'(?:טעות|לא\s+התכוונתי|סליחה|התחרטתי|בעצם)[,.\s]+(?:אז\s+)?(?:תשאירו?|תחזירו?|keep|bring\s+back)\s+(?:את\s+|the\s+)?(?P<what3>.+?))\s*[.!]*', re.I)
# "בעצם תחזיר", "תחזיר את זה": no part is named, so what comes back is what this conversation released last
_BACK_LAST = re.compile(r'(?:(?:בעצם|התחרטתי|טעות|סליחה|לא\s+התכוונתי)[,.\s]+)?(?:תחזיר[וי]?|bring\s+(?:it|them)\s+back|put\s+(?:it|them)\s+back|undo(?:\s+(?:it|that))?)'
                        r'(?:\s+(?:את\s+זה|אותו|אותה|אותם|אותן))?[.!\s]*', re.I)
_MEANT_ONLY = re.compile(r'(?:טעות|סליחה|לא\s+התכוונתי)[,.\s]+(?:אני\s+)?התכוונתי\s+רק\s+(?:ל|את\s+)?(?P<what>.+?)\s*[.!]*|'
                         r'(?:my\s+mistake|sorry)[,.\s]+i\s+meant\s+only\s+(?:the\s+)?(?P<what2>.+?)\s*[.!]*', re.I)

# the words the customer uses for a capability the planner finds by keyword; what has none here is found by its customer-language name
WORDS: dict[str, str] = {
    'game.matchmaking': r'לובי|שידוך(?: שחקנים)?|מאצ\'?מייקינג|matchmaking|match making|lobby',
    'game.multiplayer': r'מרובה משתתפים|רב[- ]משתתפים|רב[- ]שחקנים|מרובה שחקנים|אונליין|multi-?player|online play',
    # the product's own name for it first (build_readiness.NAMES): the plan screen says "משימות מתוזמנות", and that is what the customer types back
    # 2026-12-24: what may leave only while it blocks (capability_dismissal.WHEN_BLOCKING) is named in the chat by these words
    'outbound': r'ה?שליחה ה?החוצה(?: \(מייל / הודעות\))?|שליחת (?:ה?מיילים?|ה?הודעות)|ה?מיילים?|ה?דוא["״]ל|ה?ניוזלטר|sending out|outbound|e-?mails?|newsletter|الإرسال|البريد',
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
        rx = re.compile(_YES + r'(?:' + _BUILD + r'\s+)?' + _NAMED_CUE + r'(?:(?<=צורך ב)|\s+)(?:את\s+|על\s+|the\s+)?ה?(?:' + _words(key) + (('|' + _LOOSE[key]) if key in _LOOSE else '') + r')'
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
_STUCK = r'(?:מה\s+ש(?:תוקע|חוסם|תקוע|מפריע|עוצר|מעכב)(?:\s+(?:אותנו|אותי|את\s+הבנייה))?|ה?חסימה|הבעיה(?:\s+הזאת)?|ה?תקיעה)'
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
    r'|(?:go\s+ahead|go\s+on|continue|carry\s+on|proceed|move\s+on)\s+without(?:\s+(?:it|that|them))?'
    r'|(?:i\s+)?(?:do\s*n[\'’]?t|dont)\s+need\s+(?:it|that)'
    r'|(?:ابن[ِي]?|اعمل|كمّ?ل)\s+(?:ما|اللي)\s+(?:تستطيع|تقدر|يمكن)|كمّ?ل\s+(?:بدونه|بدونها|من\s+دونه)'
    r')' + _AND_UPDATE + r'[,.!\s]*', re.I)
RELEASE = re.compile(
    _YES + _FILLER + r'(?:'
    r'(?:[תל]?שחרר?ר?(?:ו|י)?|[תל]?בטל(?:ו|י)?|תעיף|תזרוק|דלג(?:ו)?|[תל]דלג(?:ו)?|[תל]?הוריד(?:ו)?|תוריד(?:ו)?|[תל]?הסיר(?:ו)?|תסיר(?:ו)?)(?:\s+על)?(?:\s+את)?(?:\s+(?:' + _OBJECT + r'|' + _STUCK + r'))?'
    r'(?:\s+ו' + _GO + r')?'
    r'|(?:' + _BUILD + r'\s+)?' + _CUE + r'(?:\s+' + _OBJECT + r')?'
    r'|(?:עזוב|עזבו|תעזוב|שכח|תשכח)\s+(?:את\s+זה|מזה|אותו|אותה|אותם)'
    r'|(?:' + _BUILD + r'\s+)?(?:בלי|ללא)\s+(?:את\s+)?' + _STUCK +
    r'|(?:release|unblock|drop|skip|cancel|remove)(?:\s+(?:it|this|that|the\s+block(?:er)?|what(?:ever)?\s+(?:is\s+)?(?:blocks|blocking|stuck)(?:\s+(?:it|us))?))?'
    r'|(?:build|go(?:\s+on)?|continue)\s+without\s+(?:what(?:ever)?\s+(?:is\s+)?(?:blocks|blocking|stuck)|the\s+block(?:er)?)'
    r'|(?:حرّ?ر(?:ه|ها|وا)?|أ?لغ[ِي]?(?:ه|ها)?|تخطّ?[َى]?(?:ه|ها)?|ابن[ِي]?\s+(?:بدونه|بدونها|من\s+دونه)|بدونه|بدونها|لا\s+حاجة)(?:\s+ما\s+(?:يعيق|يمنع|يعطّ?ل)(?:\s+البناء)?)?'
    r')' + _AND_UPDATE + _PLEASE + r'[,.!\s]*', re.I)


# One reading (`weigh`), three outcomes: release (a part the order NAMES, the closed words for everything that blocks, or an answer to
# the list the previous assistant message stored), ask (one question that names the parts and changes nothing), or nothing.
_HE = r'\u0590-\u05ff'
_B = r'(?<![\w' + _HE + r'])'
_PRE = _B + r'(?P<pre>[ושהבלמכ]{0,3})'
_END = r'(?![\w' + _HE + r'])'
_LOOSE = {'integration.payment': r'תשלומים|תשלום|סליקה|אשראי|payments?|checkout|credit\s+cards?', 'outbound': r'מיילים|מייל|דוא["״]ל|דואר\s+אלקטרוני|mails?|emails?',
          'integration.email': r'מיילים|מייל|דוא["״]ל|emails?|newsletter', 'integration.sms': r'הודעות\s+טקסט'}
_REMOVE_VERB = (r'(?:[תלנ]בטלו?|[תלנ]שחררו?|מוותר\w*|[תלנ]?סירו?|להסיר|[תלנ]?ורידו?|להוריד|[תלנ]?וותרו?|לוותר|[תלנ]מחקו?|למחוק|[תלנ]דלגו?|תעי(?:ף|פו)|תזרקו?|'
                r'remov(?:e|ing)|cancel(?:l?ing)?|drop(?:ping)?|releas(?:e|ing)|skip(?:ping)?|delet(?:e|ing)|unblock)')
_NEG_REMOVE = re.compile(_B + r'(?:אל|לא|אסור|don[\'’]?t|do\s+not|never|not)\s+(?:(?:רוצה|רוצים|מוכן|מוכנה|want\s+to|wanna)\s+)?' + _REMOVE_VERB + _END, re.I)
_WHY = re.compile(r'^\s*(?:(?:אז|ו|but|so|and)\s+)?(?:למה|מדוע|מתי|מי|כמה|מה(?!\s*ש)|why|what|when|who|which|how(?!\s+about))' + _END, re.I)
_GOV = r'(?:תבנ[הו]|תתחילו?|תמשי(?:ך|כו)|תתקד(?:ם|מו)|נתקדם|נמשיך|build|go|start|continue|proceed|move\s+on|carry\s+on)'
# a yes to the stored question, in any normal form: "כן", "כן תתחיל", "יאללה", "yes go"
YES_TO_OFFER = re.compile(r'(?:כן|יאללה|קדימה|בסדר|סבבה|בטח|ברור|נכון|אוקיי?|מאשרת?|לך\s+על\s+זה|תעשה\s+את\s+זה|ok(?:ay)?|yes|yep|yeah|sure|go\s+ahead|do\s+it|نعم|تمام)'
                          r'(?:[,.!\s]+(?:בבקשה|תודה|please|thanks|כן|yes|בטח|ברור|sure|of\s+course|לך\s+על\s+זה|do\s+it|go(?:\s+ahead)?|תורידו?(?:\s+(?:אותם|אותו|אותה|את\s+זה))?|'
                          r'(?:פשוט\s+|just\s+)?' + _GOV + r'(?:\s+(?:לבנות|building|it|בלעדי\w+|בלי\s+זה|without\s+(?:it|them)))?))*[.!\s]*', re.I)
# a no to the stored question: nothing leaves, whatever else the words look like ("לא עזוב את זה", "לא צריך")
NO_TO_OFFER = re.compile(_B + r'(?:לא|אל|ממש\s+לא|no|nope|don[\'’]?t|do\s+not|never)' + _END, re.I)
# the model says of ITSELF that a part was removed, or that it goes on without it
_CLAIM = re.compile(_B + r'[ושה]{0,2}(?:(?:הסר|הורד|הוצא|מחק|שחרר|ביטל|העפ)(?:תי|נו)|ויתר(?:תי|נו)(?:\s+על)?|הוסר\w*|הורד\w*|בוטל\w*|נמחק\w*|ירד\w*|אין\s+יותר|'
                    r'כבר\s+לא\s+ב(?:תוכנית|תכנית)|(?:ממשיכים|נמשיך|אמשיך|בונים|נבנה|אבנה|מתקדמים|נתקדם)\s+(?:בלי|ללא)|(?:is|are)\s+gone|'
                    r'(?:(?:has|have|was|were)\s+(?:been\s+)?)?(?:removed|released|dropped|cancell?ed|deleted)|'
                    r'(?:go(?:ing)?\s+(?:on|ahead)|continu\w+|build\w*|proceed\w*)\s+without)' + _END, re.I)


# the bare ways to wave a thing off: they point at the stored list and name nothing
_BARE = re.compile(r'(?:עזוב|עזבי|לא\s+משנה|forget\s+(?:it|that)|never\s*mind)(?:\s+את\s+זה)?(?:[,\s]+ו?' + _GOV + r'(?:\s+(?:לבנות|הלאה|building|on))?)?[.!\s]*', re.I)


@dataclass
class Weighed:
    release: list[str] = field(default_factory=list)     # leave the plan now
    ask: list[str] = field(default_factory=list)         # asked about in one question; nothing changes
    named: bool = False                                  # the order named these parts: what depends on them leaves with them
    needs: tuple | None = None                           # (kept part, the part it cannot be built without): said in the question
    more: bool = False                                   # the message says more than the removal: the question says it did not go in

def _part(key: str) -> re.Pattern:
    return re.compile(_PRE + r'(?:' + _words(key) + (('|' + _LOOSE[key]) if key in _LOOSE else '') + r')' + _END, re.I)


def led_candidate(message: str) -> bool:
    """A cheap look at the words alone, before any plan is computed in a led turn: can they be a release without the model's flag?"""
    text = (message or '').strip()
    if not text or len(text) > 4 * MAX_CHARS:
        return False
    return bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text) or _BARE.fullmatch(text) or _ORDER_WORD.search(text) or re.search(_B + r'ו?' + _SLIP_WORD, text, re.I))


_O_OPEN = (r'(?:(?:טוב|אוקיי?|סבבה|יאללה|אז|פשוט|בסדר|נו|בבקשה|כן|תקשיב|וואלה|כרגע|בינתיים|עכשיו|(?:כבר\s+)?אמרתי(?:\s+לך)?|בו[אא]י?|ok(?:ay)?|fine|so|just|well|please|yes|look|'
           r'for\s+now|i\s+said)[,.! ]+'
           r'|(?:לא\s+(?:אכפת\s+לי|משנה)|i\s+do\s*n[\'’]?t\s+care|never\s*mind)[,.! ]+)*')
_O_PRE = (r'(?:(?:(?:תבנ[הו]|תעש[הו])(?:\s+לי)?|תתחילו?(?:\s+לבנות)?|תמשי(?:ך|כו)|build(?:\s+it)?|start(?:\s+building)?|go\s+ahead|continue|'
          r'(?:can|could)\s+you(?:\s+(?:just|please))?(?:\s+build\s+it)?|(?:אני\s+)?רוצה\s+את\s+(?:האתר|זה)|i\s+want\s+(?:the\s+site|it))\s+)?'
          r'(?:רק\s+|only\s+)?(?:אני\s+רוצה\s+ש(?=ת)|i\s+want\s+you\s+to\s+)?')
_O_VERB = (r'(?:ת?שחרר[וי]?|ת?בטל[וי]?|תוריד[וי]?|הורד|נוריד|תסיר[וי]?|הסר|(?:אני\s+)?מוותרת?\s+על|ת?וותרו?\s+על|נוותר\s+על|תעי(?:ף|פו)|תזרקו?|תמחקו?|ת?דלגו?\s+על|'
           r'remove|cancel|drop|release|skip|delete|take\s+out|get\s+rid\s+of|עזוב|עזבו|תעזו?בו?|שכח|תשכחו?|forget(?:\s+about)?)')
_O_SURE = r'(?:ת?שחררו?|release|unblock)'      # alone they are the order whatever was said before: "תשחרר" is about the block and nothing else
_O_BARE = r'(?:ת?בטלו?|תורידו?|תסירו?)'       # alone they point: an order only where the chat just named the block
_O_DECL = (r'(?:בלי|ללא|without|no|(?:אני\s+)?לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים)|אין\s+(?:לי\s+|לנו\s+)?צורך\s+ב|(?:i\s+)?(?:do\s*n[\'’]?t|dont|do\s+not)\s+(?:need|want))')
_O_NEG = r'(?:(?:אני\s+)?לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים))'
_O_GAP = r'(?:\s+(?:את|על|גם|לי|לנו|כל|כבר|רק|בבקשה|the|all|of|my|our|your|those|these|both|me|us|only|please))*\s*'
_O_BOTH = r'(?:(?:את\s+)?שניהם|שתיהן|both(?:\s+of\s+them)?)'      # points at a stored list of exactly two
_O_EVERY = r'(?:הכל|everything|all\s+of\s+(?:it|them))'            # everything only after "תשחרר"; after another verb it points
_O_IT = r'(?:זה|זאת|אותו|אותה|אותם|אותן|it|that|this|them|those|' + _O_BOTH + r'|' + _O_EVERY + r')'
_O_ALL = (r'(?:מה\s+ש(?:חוסם|תוקע|עוצר|מעכב|מפריע)|החסימה|הבעיה(?:\s+הזאת)?|'
          r'what(?:ever)?\s+(?:is\s+)?(?:blocks|blocking|stuck)|the\s+block(?:er)?)')
_O_SMALL = r'(?:\s+(?:האלה|האלו|הזה|הזאת|הזו|באתר|בכלל|part|online|at\s+all))*'
_O_SEP = r'(?:\s*,\s*|\s+)(?P<but>(?:אבל|but)\s+)?(?:ו(?=\S)|and\s+)?'
_O_CLOSE = (r'(?:(?:\s*,\s*|\s+)(?:בבקשה|תודה|כרגע|בינתיים|עכשיו|וזהו|בלבד|בכלל|please|thanks|for\s+now|now|only|at\s+all)'
            r'|(?:\s*,\s*|\s+)(?:ו|and\s+)?(?:then\s+)?(?:(?:just|פשוט)\s+)?(?:תבנ[הו]|תתחילו?|תמשי(?:ך|כו)|תתקד(?:ם|מו)|נתקדם|נמשיך|build|go(?:\s+(?:on|ahead))?|start|continue|proceed)'
            r'(?:\s+(?:לבנות|building|it|את\s+האתר|the\s+site|הלאה|on))*)*[.!\s]*')
# "לא צריך הכל", "אני לא צריך את הכל": "I do not need everything" keeps most of it; it is no order to remove all
_DECL_ALL = re.compile(_B + _O_OPEN + _O_DECL + _O_GAP + _O_EVERY + _END + _O_CLOSE, re.I)
_ORDER_WORD = re.compile(_B + r'[וש]?(?:' + _O_VERB + r'|' + _O_SURE + r'|' + _O_BARE + r'|' + _O_DECL + r')', re.I)      # any word an order can be made of
# "תעשה מה שאתה יכול", "תבנה איך שאתה יכול", "תבנה מה שאפשר", "תשחרר": the owner's own sentences, about the block and nothing else
_CAN_DO = re.compile(r'מה\s*ש(?:אתה|את|אתם)?\s*(?:יכול|אפשר)|איך\s+ש|what(?:ever)?\s+you\s+can', re.I)


_SLIP_WORD = (r'(?:' + _REMOVE_VERB + r'|תוציא[וי]?|להוציא|ת?שכחו?|forget(?:\s+about)?|get\s+rid\s+of|take\s+out|לא\s+אכפת(?:\s+לי)?|(?:אני\s+)?לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים)|אין\s+(?:לי\s+|לנו\s+)?צורך|'
              r'(?:i\s+)?(?:do\s*n[\'’]?t|dont|do\s+not)\s+(?:need|want|care\s+about))')


def _names(keys, small=_O_SMALL) -> str:
    """One of these parts, by any of its names: "התשלום", "ומיילים". Only "ו" and "ה" may be glued to it: "באשראי" is a way to pay."""
    return r'(?:' + '|'.join(r'ו?ה?(?:' + _words(k) + (('|' + _LOOSE[k]) if k in _LOOSE else '') + r')' for k in keys) + r')' + _END + small


def _list(keys, joiner=r'את|גם|על|בלי|ללא|the|without') -> str:
    return _names(keys) + r'(?:(?:\s*,\s*|\s+)(?:ו(?=\S)|and\s+|&\s*)?(?:(?:' + joiner + r')\s+)*' + _names(keys) + r')*'


def _order(text: str, blocked: list[str]):
    """A WHOLE release order: (kind, the parts it takes, the parts it keeps), or None when the message is anything else. A closed grammar,
    every word consumed: [opening] clause (sep clause)* [closing]. A release clause is a release verb, "בלי/ללא" or "לא צריך/לא רוצה" + a
    list of parts that hold the build (also object first: "את התשלום תוריד"), or "זה", or with a verb "הכל"; a keep clause is "תשאיר" + a
    list of parts. kind 'named': the parts NAMED, and nothing a pointing word beside them could mean. 'all': "תשחרר הכל" or "מה שחוסם" was said ("הכל" after another verb, and "שניהם", only point). 'sure':
    "תשחרר", which is about the block and nothing else. 'point': only "זה" or a verb alone; what it points at is not decided here. One word
    the grammar does not know, and the answer is None: nothing here guesses."""
    if not text or not blocked or '?' in text or '؟' in text or len(text) > 2 * MAX_CHARS:
        return None
    plist = _list(blocked)
    nlist = _names(blocked) + r'(?:(?:\s*,\s*|\s+)ולא\s+(?:את\s+)?' + _names(blocked) + r')+'      # "לא רוצה מיילים ולא תשלום"
    klist = _list(dict.fromkeys([*blocked, *_LOOSE]), r'את|גם|the')      # what is kept may be a part that does not hold the build
    it, everything = _O_IT + _END, _O_ALL + _END
    keepv = r'(?:תשאיר[וי]?|keep|leave)'
    forms = (      # (kind, pattern): every form of one clause; the longest that matches is the clause
        ('verb', _O_PRE + _O_VERB + _O_GAP + r'(?:' + plist + r'|' + it + r'|' + everything + r')'),
        ('verb', _O_PRE + r'(?:את\s+)?' + plist + r'\s+(?:' + _O_VERB + r'|' + _O_BARE + r')' + _END),        # "את התשלום תוריד"
        ('decl', _O_PRE + _O_NEG + _O_GAP + nlist),
        ('decl', _O_PRE + _O_DECL + r'(?:(?<=ב)|' + _O_GAP + r')(?:' + plist + r'|' + it + r')'),
        ('sure', _O_PRE + _O_SURE + _END),
        ('bare', _O_PRE + _O_BARE + _END),
        ('keep', keepv + _O_GAP + klist + r'(?:\s+in)?'),
        ('keep', r'(?:את\s+)?' + klist + r'\s+' + keepv + _END),                                              # "את המיילים תשאיר"
    )
    forms = [(kind, re.compile(pattern, re.I)) for kind, pattern in forms]
    sep = re.compile(_O_SEP, re.I)
    pos = re.match(_B + _O_OPEN, text, re.I).end()
    out, kept, found, before = [], set(), set(), None
    while True:
        at, but = pos, False
        if before is not None:
            m = sep.match(text, pos)
            if not m:
                break
            at, but = m.end(), bool(m.group('but'))
        best = max(((kind, m) for kind, rx in forms for m in [rx.match(text, at)] if m), key=lambda km: km[1].end(), default=None)
        if best is None:
            break
        kind, m = best
        seg = m.group()
        if but and not (kind == 'keep' or (kind == 'decl' and before == 'keep')):      # "אבל תשאיר X"; "תשאיר X אבל בלי Y"
            break
        named = [k for k in blocked if _part(k).search(seg)]
        if kind == 'keep':
            kept |= set(named)
        elif named:
            out += named
        elif kind == 'verb' and (re.search(_B + everything, seg, re.I) or re.match(_O_PRE + _O_SURE + _O_GAP + _O_EVERY + _END, seg, re.I)):
            found.add('all')
        else:                                         # "תשחרר (את זה)" is about the block; "זה" and a verb alone only point
            found.add('sure' if re.match(_O_PRE + _O_SURE + _END, seg, re.I) else 'point')
        pos, before = m.end(), kind
    if before is None or not re.fullmatch(_O_CLOSE, text[pos:], re.I):
        return None
    kind = 'all' if 'all' in found else 'named' if out else next((k for k in ('sure', 'point') if k in found), None)
    took = [k for k in blocked if (k in out or kind != 'named') and k not in kept]
    return (kind, took, [k for k in blocked if k in kept]) if kind and took else None


_O_CLOSE_RX = re.compile(r'^' + _O_CLOSE, re.I)
_YES_BUT = re.compile(r'(?:כן|yes|בסדר|ok(?:ay)?)[,.\s]+(?:אבל|but)\s+(?P<what>.+)', re.I | re.S)
_FINALS = str.maketrans('מנכפצ', 'םןךףץ')


def _slip(text: str, blocked: list[str]) -> tuple[list[str], bool]:
    """(the parts a message that is NO order says a removal word about, whether it says more than that): a slip of the hand ("תוריד את
    התשלומ"), a spoken form ("תוציא מייל", "תשלום לא צריך"), a thought, a question ("אפשר בלי תשלום?"). They are asked about; nothing here
    removes. "לא צריך" and "בלי" count only where they open the clause or stand beside the product ("שיעור ניסיון בלי תשלום" describes a
    lesson). What the message keeps ("אל תבטל", "תשאיר", "חוץ מ") is not asked. Scheduled work is also known by the request's own words."""
    if _WHY.search(text):
        return [], False
    fixed = re.sub(r'[מנכפצ](?![\w' + _HE + r'])', lambda m: m.group().translate(_FINALS), text)      # "התשלומ" is "התשלום"
    words = {k: r'(?:' + _words(k) + (('|' + _LOOSE[k]) if k in _LOOSE else '') + ('|' + '|'.join(_CAUSE_FAMILIES) if k == 'scheduled_http' else '') + r')'
             for k in blocked}
    name = _B + r'[והבלמכ]{0,3}(?:' + '|'.join(words.values()) + r')' + _END + _O_SMALL
    chain = r'(?P<n>' + name + r'(?:(?:\s*,\s*|\s+)(?:ו(?=\S)|and\s+)?(?:(?:את|גם|the)\s+)*' + name + r')*)'
    near, opens = r'(?:\s+\S+){0,2}?\s+', r'^\s*' + _O_OPEN + _O_PRE
    takes = (_B + r'ו?(?!' + _O_NEG + r')' + _SLIP_WORD + near + chain, opens + _O_DECL + near + chain, chain + r'\s+' + _O_NEG + _END,
             chain + r'(?:\s*,?\s*\S+){0,4}?\s+' + _SLIP_WORD + r'\s+(?:אות[םוהן]|it|them)' + _END,
             _B + r'(?:' + _GOV + r'|(?:ה?אתר|site|app)' + _END + r')(?:\s+\S+){0,3}?\s+(?:בלי|ללא|without)' + near + chain,      # "תבנה לי את האתר בלי תשלום"
             *([_B + r'(?:בלי|ללא|without)' + near + chain] if re.search(r'[?؟]', fixed) else []))
    keeps = (_NEG_REMOVE.pattern + near + chain,
             r'(?:אל|לא|do\s*n[\'’]?t|never)\s+' + _GOV + r'(?:\s+\S+){0,3}?\s+(?:בלי|ללא|without)' + near + chain,      # "אל תבנו בלי הלובי"
             _B + r'(?:ו?תשאיר[וי]?|להשאיר|keep|חוץ|מלבד|except)' + near + chain,
             r'(?:(?:אבל|אך|but)\s+(?:לא\s+|not\s+)?|(?:^|,)\s*ו?(?:לא|not)\s+)(?:את\s+|the\s+)?' + chain,
             r'(?P<n>' + name + r')\s+(?:(?:זה|אני|is|are)\s+)?(?:קריטי\w*|חשוב\w*|חייב\w*|important|critical|כן|yes)' + _END)
    # "תשחרר הכל חוץ מהמיילים", "תוריד את זה, את התשלום אני חייב": all of it but what is kept
    but = _B + _SLIP_WORD + _O_GAP + r'(?:(?:' + _O_ALL + r'|' + _O_IT + r')' + _END + r')?(?:\s*,|\s+(?:אבל|אך|but|חוץ|מלבד|except))'
    which = lambda found: [k for k in blocked if re.search(_B + r'[והבלמכ]{0,3}' + words[k] + _END, found or '', re.I)]      # noqa: E731
    out, kept, rest, more = [], set(), False, False
    for clause in re.split(r'[.;!?؟\n]+', fixed):
        if re.search(r'אין\s+(?:לי|לנו)\s+מה|אי[- ]?אפשר|לא\s+(?:יעבוד|עובד|שווה)|can[\'’]?t|cannot|won[\'’]?t\s+work|useless', clause, re.I):
            continue                                  # "בלי מיילים אין לי מה לעשות עם האתר": it cannot be done without
        kept |= {k for rx in keeps for m in re.finditer(rx, clause, re.I) for k in which(m.group('n'))}
        rest = rest or bool(re.search(but, clause, re.I))
        found = [m for rx in takes for m in re.finditer(rx, clause, re.I)]
        out += [k for m in found for k in which(m.group('n'))]
        more = more or bool(found and re.search(r'(?:^|,|\s)\s*(?:ו(?!לא' + _END + r')(?=\S)|and\s+|also\s+)', _O_CLOSE_RX.sub('', clause[max(m.end() for m in found):], 1)))      # "... ותוסיף גלריה"
    out = [k for k in dict.fromkeys(out) if k not in kept]
    return (out or ([k for k in blocked if k not in kept] if rest and kept else [])), more


def weigh(message: str, blocked: list[str], lang: str = 'he', *, offer: list[str] | None = None, asked: bool = True) -> Weighed:
    """What the customer's words do to the parts that hold the build (`blocked`): release some now, ask about some, or nothing.
      - an order that NAMES parts releases them, per clause (a kept part that needs a released one: nothing leaves, the question says
        so); "תשחרר", "תעשה מה שאתה יכול", "מה שחוסם" release what blocks.
      - a pointing or bare form ("תבנה בלי זה", "לא צריך", "עזוב", "תוריד הכל", "שניהם" for a list of two) releases ONLY `offer`: the part
        ids the previous assistant turn stored with its release question (`asked`) or its block message. Nothing stored: asked beside
        a build word, "הכל" or "שניהם", else nothing. The stored question's answers: yes, no, "כן אבל רק" + names of its list.
      - a removal word beside a part's name in anything else (`_slip`) is asked, and never releases.
    The led model's own reading (`interp.release`) releases nothing and asks nothing; this function is the one place to let it."""
    text = (message or '').strip()
    offer = [k for k in (offer or []) if k in blocked]
    if not text or not blocked:
        return Weighed()
    if offer and asked:
        if YES_TO_OFFER.fullmatch(text):
            return Weighed(release=offer)
        but = _YES_BUT.fullmatch(text)
        if but:
            only = re.fullmatch(r'(?:רק|only)\s+(?:את\s+|the\s+)?' + _list(offer) + r'[.!\s]*', but.group('what').strip(), re.I)
            return Weighed(release=[k for k in offer if _part(k).search(but.group('what'))]) if only else Weighed(ask=offer)
    if _DECL_ALL.fullmatch(text):      # "לא צריך הכל" keeps most of it
        return Weighed()
    kind, took, kept = _order(text, blocked) or (None, [], [])
    if kind == 'named':
        from ..capability_registry import CapabilityRegistry
        held = next(((x, k) for k in took for x in CD.dependents_in(CapabilityRegistry(), blocked, k) if x in kept), None)
        return Weighed(ask=[held[1], held[0]], needs=held) if held else Weighed(release=took, named=True)
    whole = bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text) or WHOLE.fullmatch(text)
                                                    or STRONG.fullmatch(text) or NOT_ASKED.fullmatch(text) or _BARE.fullmatch(text))
    if kind == 'all' or (kind is None and whole and _CAN_DO.search(text)):
        return Weighed(release=took or list(blocked))
    if kind == 'sure':
        return Weighed(release=[k for k in took if not offer or k in offer])
    if kind == 'point' or whole:
        both, every = (re.search(_B + x + _END, text, re.I) for x in (_O_BOTH, _O_EVERY))
        if offer and not (both and len(offer) != 2):      # "שניהם" points at a stored list of exactly two
            no = asked and NO_TO_OFFER.match(text)
            return Weighed() if no else Weighed(release=[k for k in offer if k not in kept])
        return Weighed(ask=offer or list(blocked)) if both or every or re.search(_B + r'ו?' + _GOV + _END, text, re.I) else Weighed()
    if asked and offer:      # the stored question answered by a part's name alone: the name the question showed, or its first word
        from ..build_readiness import display_name
        said = [k for k in offer if re.fullmatch(r'(?:רק\s+|only\s+)?(?:את\s+|the\s+)?ה?(?:' + '|'.join(
            x for lg in ('he', 'en') for x in (re.escape(display_name(k, lg)), re.escape(display_name(k, lg).split()[0]))) + r')[.!\s]*', text, re.I)]
        if said:
            return Weighed(release=said, named=True)
    slip, more = _slip(text, blocked)
    return Weighed(ask=slip, more=more)


def releases_all(message: str) -> bool:
    """The closed words for everything that blocks ("תשחרר", "תעשה מה שאתה יכול"), whatever was asked before."""
    return len(weigh(message, ['integration.payment', 'outbound']).release) == 2


def _first_word(key: str) -> re.Pattern:
    """The first word of the name the chat shows ("משימות" of "משימות מתוזמנות"): how a model's text names the part in passing."""
    from ..build_readiness import display_name
    words = [re.escape(display_name(key, lg).split()[0]) for lg in ('he', 'en') if display_name(key, lg).split()]
    return re.compile(_B + r'[ושהבלמכ]{0,3}(?:' + '|'.join(dict.fromkeys(words)) + r')' + _END, re.I)


def claim_word(reply: str) -> bool:
    """A cheap look at the model's text before any plan is computed: does it hold a word that could claim a removal?"""
    return bool(_CLAIM.search(reply or ''))


def claims(reply: str, keys) -> bool:
    """The model's own text says that one of `keys` left the plan: a removal word with the part's name right after it or right before it
    in one sentence ("הסרתי את התשלום", "התשלום בוטל", "אין יותר תשלום באתר"), or a sentence that is only such a word ("הסרתי."). The
    supervisor then ADDS the code's true sentence; the model's text is never replaced ("הסרתי את התמונה מעל אזור התשלום" stays whole)."""
    for sentence in (s.strip() for s in re.split(r'[.!?\n]+', reply or '')):
        for m in _CLAIM.finditer(sentence):
            after = re.match(r'(?:\s+(?:את|על|גם|the))*\s*', sentence[m.end():]).end() + m.end()
            for rx in [x for k in keys for x in (_part(k), _first_word(k))]:
                if m.group() == sentence or rx.match(sentence, after) or re.match(r'(?:זה|אות[והם]|it|them)' + _END, sentence[after:], re.I) or any(
                        re.fullmatch(_O_SMALL + r'\s*(?:כבר\s+|(?:is|are|was|were|has|have)\s+(?:been\s+)?)?', sentence[b.end():m.start()], re.I)
                        for b in rx.finditer(sentence[:m.start()])):
                    return True
    return False


_ASK = {'he': ('להוריד את {names} ולבנות בלי זה?', 'להוריד את {names} ולבנות בלעדיהם?', ' ואת ', 'את {a} אי אפשר לבנות בלי {b}. '),
        'en': ('Remove {names} and build without it?', 'Remove {names} and build without them?', ' and ', '{a} cannot be built without {b}. '),
        'ar': ('هل نزيل {names} ونبني بدونه؟', 'هل نزيل {names} ونبني بدونها؟', ' و', 'لا يمكن بناء {a} بدون {b}. ')}

_MORE = {'he': ' שאר ההודעה עדיין לא נכנס לבקשה: כתבו אותו שוב אחרי התשובה.', 'en': ' The rest of your message is not in the request yet: write it again after you answer.',
         'ar': ' باقي الرسالة لم يدخل الطلب بعد: اكتبوه مرة أخرى بعد الإجابة.'}


def ask_note(keys, lang: str, needs=None, more=False) -> str:
    """The one question: it names the parts, and a yes to it releases exactly them. `needs`: a part the customer asked to keep and the
    part it cannot be built without, said before the question."""
    from ..build_readiness import display_name
    one, many, glue, why = _ASK.get(lang) or _ASK['en']
    names = list(dict.fromkeys(display_name(k, lang) for k in keys))
    said = why.format(a=display_name(needs[0], lang), b=display_name(needs[1], lang)) if needs else ''
    return said + (one if len(names) == 1 else many).format(names=glue.join(names)) + (_MORE.get(lang, _MORE['en']) if more else '')


def still_note(keys, lang: str) -> str:
    """The code's true sentence after a model text that says a part left: what is still in the plan, and how to release it."""
    from ..build_readiness import display_name
    return (_SAID.get(lang) or _SAID['en'])['still'].format(names=', '.join(dict.fromkeys(display_name(k, lang) for k in keys))).strip()


def _plain_removal(text: str) -> str:
    """The same removal without what is said around it: "תוריד את המיילים ותתחיל לבנות", "go ahead without the payment part". Those words sent
    the message down the approval path, where nothing was removed (last review of #979, 4)."""
    text = re.sub(r'\s*,?\s+ו(?:זהו\s+)?(?:תתחילו?|תמשיכו?|תבנו|תבנה)(?:\s+לבנות)?[.!\s]*$', '', text)
    text = re.sub(r'\s*,?\s+and\s+(?:then\s+)?(?:start|go\s+ahead|build|continue)(?:\s+(?:building|it))?[.!\s]*$', '', text, flags=re.I)
    text = re.sub(r'^(?:go\s+ahead|go\s+on|continue|proceed)\s+(?=without\s+(?!it\b|that\b|them\b))', '', text, flags=re.I)
    return re.sub(r'(?<=\w)\s+part(?=[.!\s]*$)', '', text, flags=re.I)


def candidate(message: str) -> bool:
    """A cheap look at the words alone, before any plan is computed (review of #878, S8): can this message be a removal or a way back?"""
    text = (message or '').strip()
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return False
    return bool(_BACK.fullmatch(text) or _BACK_LAST.fullmatch(text) or _BACK_WANT.fullmatch(text) or _MEANT_ONLY.fullmatch(text) or RELEASE.fullmatch(text) or re.match(_YES + r'(?:' + _BUILD + r'\s+)?' + _NAMED_CUE, text, re.I))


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
         causes: dict[str, list[str]] | None = None, built: bool = False, only: list[str] | None = None,
         pointable: bool = True, named_keys: list[str] | None = None, last: list[str] | None = None) -> Reading | None:
    """What the customer's message means for the plan, or None when it is not this kind of sentence (it then goes on as it always did).
    `plan_keys`: every capability and infrastructure kind of the plan now; `blocked`: those that block it (no price, or not ready on our side);
    `dismissed`: what the customer already removed; `own`: the keys the request's own words asked for (the others are in the plan only because
    another capability needs them, and leave with it). None: nothing is known, every dependency is taken to leave with its capability.
    `causes`: for a key, the request's own words that ordered it (scheduled work only). `built`: a version of the product exists.
    `only`: with a sentence that names nothing, the keys it may take (the led model said which of the blocking parts the customer drops).
    `pointable`: the previous assistant turn stored its release question or the block message; without that a sentence that names no
    part ("עזוב את זה", "בלי זה", "תבנה בלי") is no release of what blocks (`weigh` decides those).
    `named_keys`: the parts a whole order named (`weigh`): they leave as parts named here do, with what depends on them.
    `last`: the parts the last release of this conversation took (stored with its reply): "בעצם תחזיר" brings back those."""
    from ..capability_registry import CapabilityRegistry
    text = (message or '').strip()
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return None
    registry = CapabilityRegistry()
    # "תבטל את הניוזלטר בלבד", "תשחרר את המיילים אבל תשאיר תשלום": the same removal, and what the tail keeps is not touched by it
    kept_tail = re.fullmatch(r'(?P<head>.+?)\s*,?\s+(?:אבל|but)\s+(?:ו?תשאירו?|keep)\s+(?:את\s+|the\s+)?(?P<kept>.+?)[.!\s]*', text, re.I)
    kept = []
    if kept_tail:      # what the tail keeps may be in the open question and not among `blocked`: the head is the removal either way
        if not re.fullmatch(_list(dict.fromkeys([*blocked, *plan_keys, *_LOOSE]), r'את|גם|the'), kept_tail.group('kept').strip(), re.I):
            return None      # "אבל תשאיר לא תשלום", "but keep maybe the payment": a word no reader knows, so it is no order (review of ac27c2b5)
        kept = [k for k in blocked if _part(k).search(kept_tail.group('kept'))]
        text = kept_tail.group('head').strip()
    text = re.sub(r'\s+(?:בלבד|only)[.!\s]*$', '', text, flags=re.I)
    said, text = text, _plain_removal(text)
    # the way back
    meant = _MEANT_ONLY.fullmatch(text)
    if meant and not (meant.group('what') or meant.group('what2')):
        meant = None
    if meant:                           # "טעות התכוונתי רק למיילים": what was removed beside it comes back
        stays = [k for k in dismissed if re.search(_words(k) + (('|' + _LOOSE[k]) if k in _LOOSE else ''), meant.group('what') or meant.group('what2'), re.I)]
        wanted = [k for k in dismissed if k not in stays]
        return Reading('restore', wanted) if stays and wanted else None
    if _BACK_LAST.fullmatch(text):
        wanted = [k for k in (last or []) if k in dismissed]
        return Reading('restore', wanted) if wanted else None
    back = _BACK.fullmatch(text) or _BACK_WANT.fullmatch(text)
    if back:
        what = next(g for g in back.groupdict().values() if g)
        if re.fullmatch(r'(?:את\s+)?(?:הכל|ה?כול|everything|it\s+all|all\s+of\s+it)', what.strip(), re.I):
            return Reading('restore', list(dismissed)) if dismissed else None
        wanted = [k for k in dismissed if re.search(_words(k) + (('|' + _LOOSE[k]) if k in _LOOSE else '')      # "תחזיר את התשלום": the short name too
                                                    + ('|' + '|'.join(_CAUSE_FAMILIES) if k == 'scheduled_http' else ''), what, re.I)]
        # the name the chat shows for one part brings back that part alone: "sign-in" is inside "sign-in with another service", and both came back
        from ..build_readiness import display_name
        its_name = [k for k in wanted if what.strip().casefold() in {display_name(k, lg).casefold() for lg in ('he', 'en')}]   # the name the chat shows
        wanted = its_name or wanted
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
    if named_keys is not None:
        named = list(dict.fromkeys(x for k in named_keys if k in candidates for x in _with_dependents(registry, present, k, candidates)))

    if any(k in kept for k in named):   # "תוריד את המרובה משתתפים אבל תשאיר את הלובי": the kept part would leave with it; `weigh` asks
        return None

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
    # nothing stored for the words to point at: main's own reading, by main's own patterns and of the whole message, of what main lets go.
    # Not more and not less
    old = not pointable and only is None
    text = said if old else text
    strong = STRONG.fullmatch(text)
    strong = bool(strong and (strong.group('b') or strong.group('o'))) or bool(NOT_ASKED.fullmatch(text))
    release = not old and bool(blocked) and bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text))
    if strong or release or WHOLE.fullmatch(text):
        if _DECL_ALL.fullmatch(text) and not old:
            return None
        if not blocked:
            return Reading('nothing') if strong else None     # "skip", "remove": with nothing blocked it is not for this to answer
        roots = [k for k in can_go(blocked, present) if k not in kept]
        if old:
            only = [k for k in roots if CD.dismissible(k)]
        if kept and only is None:
            only = roots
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


_NO_BUTTON = {'he': ' לפני האישור נשארה עוד שאלה, והיא כאן למטה.', 'en': ' One more question comes before the approval; it is below.',
              'ar': ' بقي سؤال واحد قبل الموافقة، وهو في الأسفل.'}


def without_button(sentence: str, lang: str) -> str:
    """The same sentence for a reply that carries no approval button (the turn asks a question first): the button is not promised."""
    t = _SAID.get(lang) or _SAID['en']
    return sentence.replace(t['approve'], _NO_BUTTON.get(lang) or _NO_BUTTON['en'])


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
