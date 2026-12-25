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
                        r'(?:טעות|לא\s+התכוונתי|סליחה)[,.\s]+(?:אז\s+)?(?:תשאירו?|תחזירו?|keep|bring\s+back)\s+(?:את\s+|the\s+)?(?P<what3>.+?))\s*[.!]*', re.I)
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


# One reading, three outcomes. Three review rounds (676417cb, 992b9a27, ac27c2b5) each found free Hebrew that a reader of PARTS of a
# sentence got wrong ("שיעור ניסיון בלי תשלום", "תשחרר הכל אבל לא תשלום"). So the default is turned round:
#   release  - only when the WHOLE message is a release order of a small closed grammar (`_order`): [opening word] + a release verb or
#              "בלי/ללא" + a list of parts that hold the build, or "זה/הכל" + [closing words]. Every word is consumed: one unknown word,
#              a "לא" that is not the release word itself, "חוץ מ/אבל/but/except", a question mark or a condition, and it is not an order.
#              Or a yes to the stored question. A wrong removal is impossible by construction; the model's flag releases nothing.
#   ask      - one question that names the parts and changes nothing: anything else that names a blocking part beside a release word,
#              or that the model flags. The question is stored with its part ids (`release_offer` on the assistant message, and only
#              when the final reply shows it); a yes to THAT question releases exactly those parts.
#   nothing  - no part is named beside a release word and the model flagged nothing; the part is only described ("פגישה ללא תשלום");
#              a keep, a "do not", a "cannot without", a remove word about something else.
# The reading of parts of sentences below (`weigh`) only chooses what the question asks about; it never removes.
_HE = r'\u0590-\u05ff'
_B = r'(?<![\w' + _HE + r'])'
_PRE = _B + r'(?P<pre>[ושהבלמכ]{0,3})'
_END = r'(?![\w' + _HE + r'])'
_LOOSE = {'integration.payment': r'תשלומים|תשלום|סליקה|אשראי|payments?|checkout|credit\s+cards?', 'outbound': r'מיילים|מייל|דוא["״]ל|דואר\s+אלקטרוני|mails?|emails?',
          'integration.email': r'מיילים|מייל|דוא["״]ל|emails?|newsletter', 'integration.sms': r'הודעות\s+טקסט'}
_REMOVE_VERB = (r'(?:[תלנ]בטלו?|[תלנ]שחררו?|מוותר\w*|[תלנ]?סירו?|להסיר|[תלנ]?ורידו?|להוריד|[תלנ]?וותרו?|לוותר|[תלנ]מחקו?|למחוק|[תלנ]דלגו?|תעי(?:ף|פו)|תזרקו?|'
                r'remov(?:e|ing)|cancel(?:l?ing)?|drop(?:ping)?|releas(?:e|ing)|skip(?:ping)?|delet(?:e|ing)|unblock)')
_NEG_REMOVE = re.compile(_B + r'(?:אל|לא|אסור|don[\'’]?t|do\s+not|never|not)\s+(?:(?:רוצה|רוצים|מוכן|מוכנה|want\s+to|wanna)\s+)?' + _REMOVE_VERB + _END, re.I)
# "בלי מיילים אין לי מה לעשות עם האתר", "זה לא יעבוד בלי מיילים": a without-word in a sentence that says it cannot be done without
_CANT = re.compile(_B + r'(?:אין\s+(?:לי|לנו)\s+מה|אי[- ]?אפשר|לא\s+(?:שווה|יעבוד|עובד|ילך|הולך)|can[\'’]?t|cannot|won[\'’]?t\s+work|does\s*n[\'’]?t\s+work|'
                   r'useless|pointless|no\s+point)', re.I)
_WHY = re.compile(r'^\s*(?:(?:אז|ו|but|so|and)\s+)?(?:למה|מדוע|מתי|מי|כמה|מה(?!\s*ש)|why|what|when|who|which|how(?!\s+about))' + _END, re.I)
_QUOTE = re.compile(_B + r'["“”„«»״\'‘’׳][^"“”„«»״\'‘’׳]{1,80}["“”„«»״\'‘’׳]' + _END)
_GOV = r'(?:תבנ[הו]|תתחילו?|תמשי(?:ך|כו)|תתקד(?:ם|מו)|נתקדם|נמשיך|build|go|start|continue|proceed|move\s+on|carry\s+on)'
_CUT = re.compile(r'[,.;!\n]+|\s+(?:אבל|אך|but|though|however)\s+|\s+ו(?=(?:לא|בלי|ללא)\s)|\s+ו(?:זהו\s+)?(?=' + _REMOVE_VERB + r'|תשאיר|' + _GOV + r')'
                  r'|\s+and\s+(?:then\s+)?(?=(?:no|not|without|don|drop|remove|skip|keep|cancel|release|leave|make|build|go|start)\b)'
                  r'|\s+(?=(?:חוץ\s+מ|מלבד\s|פרט\s+ל|except\s|apart\s+from\s))', re.I)
# the words of a clause, each of one kind. cmd: an order to remove; cmdo: the same, but alone it is only an interjection ("עזוב, ...");
# decl: without / not needed; no: "no emails"; soft: said about it, not ordered; keep, wish: the part stays.
_TOKEN = re.compile(_B + r'ו?(?:'
                    r'(?P<cmd>ת?שחררו?|ת?בטלו?|תורידו?|הורד|תסירו?|הסר|ת?וותרו?(?:\s+על)?|נוותר(?:\s+על)?|מוותר\w*(?:\s+על)?|תעי(?:ף|פו)|תזרקו?|תמחקו?|ת?דלגו?(?:\s+על)?|'
                    r'remove|cancel|drop|release|skip|delete|unblock)'
                    r'|(?P<cmdo>עזוב|עזבו|תעזבו?|שכח|תשכחו?|forget(?:\s+about)?|never\s*mind)'
                    r'|(?P<soft>לבטל|לשחרר|להוריד|להסיר|לוותר(?:\s+על)?|למחוק|לדלג(?:\s+על)?|removing|cancell?ing|dropping|releasing|skipping|'
                    r'לא\s+(?:חשוב\w*|קריטי\w*|אכפת(?:\s+(?:לי|לנו))?|משנה|דחו[ףפ]\w*)|not\s+(?:important|needed|critical)|(?:do\s*n[\'’]?t|dont)\s+care(?:\s+about)?)'
                    r'|(?P<decl>[ושה]{0,2}(?:בלי|ללא)|בלעדי(?P<its>\w+)|without|w/o|(?:אני\s+)?לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים)|אין\s+צורך(?:\s+ב(?=\s))?|'
                    r'(?:i\s+)?(?:do\s*n[\'’]?t|dont|do\s+not)\s+(?:need|want)|no\s+need(?:\s+for)?)'
                    r'|(?P<no>no)'
                    r'|(?P<keep>ו?תשאירו?|להשאיר|שיי?שאר\w*|יי?שאר\w*|לשמור|תשמו?רו?|חוץ(?=\s+מ)|מלבד|פרט(?=\s+ל)|keep(?:ing)?|except(?:\s+for)?|apart\s+from|but\s+not|stays?|'
                    r'important|חשוב\w*|קריטי\w*|leave(?=\s+(?:\S+\s+){1,3}?in\b))'
                    r'|(?P<wish>רוצה|רוצים|רוצות|צריך|צריכה|צריכים|חייב\w*|תוסי(?:ף|פו)|להוסיף|want|need|would\s+like|add|must)'
                    r')' + _END, re.I)
# between a release word and the part it is about only such small words may stand ("תוותר על התשלום", "תוריד לי כבר את המיילים")
_GAP = re.compile(r'(?:\s*(?:את|על|גם|לי|לנו|כל|כבר|כרגע|בינתיים|פשוט|the|all|of|my|our|your|this|that|those|these|any|both|on|about|just|me|us|for|online)' + _END + r')*\s*', re.I)
# after the part, to the end of its clause, only these: anything else narrows it ("מראש", "מעוצבים", "מהתפריט", "תוך 14 יום") and is asked
_TRAIL = re.compile(r'(?:\s*(?:האלה|האלו|הזה|הזאת|הזו|כבר|בבקשה|לי|לנו|בכלל|כרגע|בינתיים|עכשיו|לגמרי|פשוט|בלבד|תודה|באתר|part|please|only|online|on\s+the\s+site|'
                    r'for\s+now|at\s+all|altogether|completely|entirely|thanks|then|too|now)' + _END + r')*'
                    r'\s*(?:(?:ו|and\s+)?(?:(?:just|פשוט)\s+)?' + _GOV + _END + r'.*)?[.!?؟\s]*', re.I | re.S)
_CHAIN = re.compile(r'\s*(?:ו|and\s+|&\s*)?(?:גם\s+)?(?:(?:את|על|בלי|the|without)\s+)*', re.I)      # "את המיילים ואת התשלום"
_IT = re.compile(r'(?:זה|זאת|אותו|אותה|אותם|אותן|it|that|this|them|those)' + _END, re.I)
# said outright: everything, both, what blocks ("בלי בעיה" is "no problem", never this)
_ALL = re.compile(r'(?:הכל|שני\s+הדברים|שניהם|מה\s*ש(?:חוסם|תוקע|עוצר|מעכב|מפריע)\w*|החסימה|הבעיה(?:\s+הזאת)?|everything|both|all\s+of\s+(?:it|them)|'
                  r'what(?:ever)?\s+(?:is\s+)?(?:block|stuck|hold)\w*|the\s+block\w*|the\s+problem)' + _END, re.I)
_SUBJECT = re.compile(r'\s*(?:(?:האלה|האלו|הזה|הזאת|באמת|ממש|כבר|לי|אני|זה|are|is|really|i|it[\'’]?s)\s+)*', re.I)      # between a part and what is said of it
_STRONG_PLAIN = re.compile(r'שחרר|בטל|תוריד|תסיר|תעיף|מה\s*ש(?:אתה|את|אתם)?\s*(?:יכול|אפשר)|איך\s+ש|(?:בלי|ללא)\s+זה|release|unblock|cancel|remove|drop|'
                           r'what(?:ever)?\s+you\s+can|without\s+(?:it|that|them)|leave\s+it\s+out', re.I)
_GO_WORD = re.compile(_B + r'(?:תבנ[הו]|תמשי(?:ך|כו)|תתקד(?:ם|מו)|נתקדם|נמשיך|go\s+on|go\s+ahead|move\s+on|carry\s+on|continue|proceed|build\s+it)' + _END, re.I)
# a yes to the stored question, in any normal form: "כן", "כן תתחיל", "יאללה", "yes go"
YES_TO_OFFER = re.compile(r'(?:כן|יאללה|קדימה|בסדר|סבבה|בטח|ברור|נכון|אוקיי?|מאשרת?|לך\s+על\s+זה|תעשה\s+את\s+זה|ok(?:ay)?|yes|yep|yeah|sure|go\s+ahead|do\s+it|نعم|تمام)'
                          r'(?:[,.!\s]+(?:בבקשה|תודה|please|thanks|כן|yes|בטח|ברור|sure|of\s+course|לך\s+על\s+זה|do\s+it|go(?:\s+ahead)?|תורידו?(?:\s+(?:אותם|אותו|אותה|את\s+זה))?|'
                          r'(?:פשוט\s+|just\s+)?' + _GOV + r'(?:\s+(?:לבנות|building|it|בלעדי\w+|בלי\s+זה|without\s+(?:it|them)))?))*[.!\s]*', re.I)
# a no to the stored question: nothing leaves, whatever else the words look like ("לא עזוב את זה", "לא צריך")
NO_TO_OFFER = re.compile(_B + r'(?:לא|אל|ממש\s+לא|no|nope|don[\'’]?t|do\s+not|never)' + _END, re.I)
# the model says of ITSELF that it removed or goes on without ("ההזמנה נשלחת בלי מייל אישור" describes the product and is no claim)
_CLAIM = re.compile(_B + r'[ושה]{0,2}(?:הסרתי|הורדתי|הוצאתי|מחקתי|שחררתי|ביטלתי|ויתרתי|הוסר\w*|הורד\w*|ירד\w*|יצא\w*|כבר\s+לא\s+ב(?:תוכנית|תכנית)|(?:is|are)\s+gone|(?:has|have)\s+been\s+removed|(?:ממשיכים|נמשיך|אמשיך|בונים|נבנה|אבנה|מתקדמים|נתקדם)\s+(?:בלי|ללא)|'
                    r'(?:go(?:ing)?\s+(?:on|ahead)|continu\w+|build\w*|proceed\w*)\s+without|removed|released|dropped|cancell?ed)' + _END, re.I)
_KEPT_CLAIM = re.compile(_B + r'(?:השארתי|נשאר\w*|kept|stays?)' + _END, re.I)


@dataclass
class Weighed:
    release: list[str] = field(default_factory=list)     # leave the plan now
    ask: list[str] = field(default_factory=list)         # asked about in one question; nothing changes


def _part(key: str) -> re.Pattern:
    return re.compile(_PRE + r'(?:' + _words(key) + (('|' + _LOOSE[key]) if key in _LOOSE else '') + r')' + _END, re.I)


def led_candidate(message: str) -> bool:
    """A cheap look at the words alone, before any plan is computed in a led turn: can they be a release without the model's flag?"""
    text = (message or '').strip()
    if not text or len(text) > 4 * MAX_CHARS:
        return False
    return bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text) or _ORDER_WORD.search(text)
                or any(m.lastgroup in ('cmd', 'cmdo', 'soft', 'decl', 'no') for m in _TOKEN.finditer(text)))


_O_OPEN = (r'(?:(?:טוב|אוקיי?|סבבה|יאללה|אז|פשוט|בסדר|נו|בבקשה|כן|תקשיב|וואלה|כרגע|בינתיים|אמרתי(?:\s+לך)?|בו[אא]י?|ok(?:ay)?|fine|so|just|well|please|yes|look|'
           r'for\s+now|i\s+said)[,.! ]+'
           r'|(?:לא\s+(?:אכפת\s+לי|משנה)|i\s+do\s*n[\'’]?t\s+care|never\s*mind)[,.! ]+)*')
_O_PRE = (r'(?:(?:(?:תבנ[הו]|תעש[הו])(?:\s+לי)?|תתחילו?(?:\s+לבנות)?|תמשי(?:ך|כו)|build(?:\s+it)?|start(?:\s+building)?|go\s+ahead|continue|'
          r'(?:can|could)\s+you(?:\s+(?:just|please))?(?:\s+build\s+it)?|(?:אני\s+)?רוצה\s+את\s+(?:האתר|זה)|i\s+want\s+(?:the\s+site|it))\s+)?'
          r'(?:רק\s+|only\s+)?(?:אני\s+רוצה\s+ש(?=ת)|i\s+want\s+you\s+to\s+)?')
_O_VERB = (r'(?:ת?שחררו?|ת?בטלו?|תורידו?|הורד|נוריד|תסירו?|הסר|תוציאו?|(?:אני\s+)?מוותרת?\s+על|ת?וותרו?\s+על|נוותר\s+על|תעי(?:ף|פו)|תזרקו?|תמחקו?|ת?דלגו?\s+על|'
           r'remove|cancel|drop|release|skip|delete|עזוב|עזבו|תעזו?בו?|שכח|תשכחו?|forget(?:\s+about)?)')
_O_SURE = r'(?:ת?שחררו?|release|unblock)'      # alone they are the order whatever was said before: "תשחרר" is about the block and nothing else
_O_BARE = r'(?:ת?בטלו?|תורידו?|תסירו?)'       # alone they point: an order only where the chat just named the block
_O_DECL = (r'(?:בלי|ללא|without|no|(?:אני\s+)?לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים)|אין\s+צורך\s+ב|(?:i\s+)?(?:do\s*n[\'’]?t|dont|do\s+not)\s+(?:need|want))')
_O_NEG = r'(?:(?:אני\s+)?לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים))'
_O_GAP = r'(?:\s+(?:את|על|גם|לי|לנו|כל|כבר|רק|בבקשה|the|all|of|my|our|your|those|these|both|me|us|only|please))*\s*'
_O_IT = r'(?:זה|זאת|אותו|אותה|אותם|אותן|it|that|this|them|those)'
_O_ALL = (r'(?:הכל|את\s+שניהם|שניהם|מה\s+ש(?:חוסם|תוקע|עוצר|מעכב|מפריע)|החסימה|הבעיה(?:\s+הזאת)?|everything|both|all\s+of\s+(?:it|them)|'
          r'what(?:ever)?\s+(?:is\s+)?(?:blocks|blocking|stuck)|the\s+block(?:er)?)')
_O_SMALL = r'(?:\s+(?:האלה|האלו|הזה|הזאת|הזו|באתר|בכלל|part|online|at\s+all))*'
_O_SEP = r'(?:\s*,\s*|\s+)(?P<but>(?:אבל|but)\s+)?(?:ו(?=\S)|and\s+)?'
_O_CLOSE = (r'(?:(?:\s*,\s*|\s+)(?:בבקשה|תודה|כרגע|בינתיים|עכשיו|וזהו|בלבד|בכלל|please|thanks|for\s+now|now|only|at\s+all)'
            r'|(?:\s*,\s*|\s+)(?:ו|and\s+)?(?:then\s+)?(?:(?:just|פשוט)\s+)?(?:תבנ[הו]|תתחילו?|תמשי(?:ך|כו)|תתקד(?:ם|מו)|נתקדם|נמשיך|build|go(?:\s+(?:on|ahead))?|start|continue|proceed)'
            r'(?:\s+(?:לבנות|building|it|את\s+האתר|the\s+site|הלאה|on))*)*[.!\s]*')
# "לא צריך הכל", "אני לא צריך את הכל": "I do not need everything" keeps most of it; it is no order to remove all
_DECL_ALL = re.compile(_B + _O_OPEN + _O_DECL + _O_GAP + _O_ALL + _END + _O_CLOSE, re.I)
_ORDER_WORD = re.compile(_B + r'ש?(?:' + _O_VERB + r'|' + _O_SURE + r'|' + _O_BARE + r'|' + _O_DECL + r')', re.I)      # any word an order can be made of
# "תעשה מה שאתה יכול", "תבנה איך שאתה יכול", "תבנה מה שאפשר", "תשחרר": the owner's own sentences, about the block and nothing else
_CAN_DO = re.compile(r'מה\s*ש(?:אתה|את|אתם)?\s*(?:יכול|אפשר)|איך\s+ש|what(?:ever)?\s+you\s+can|שחרר|release|unblock', re.I)


def _about_the_build(text: str) -> bool:
    """The sentence speaks of the build or of the block itself ("תבנה בלי זה", "תעשה מה שאתה יכול", "תשחרר"): what it points at is what
    holds the build, whatever the chat said before. "בלי זה" and "תוריד" alone point at the previous message."""
    return bool(_CAN_DO.search(text) or _GO_WORD.search(text) or re.search(_B + _BUILD + _END, text, re.I))


def _order(text: str, blocked: list[str], scope: list[str], pointable: bool = True) -> list[str] | None:
    """The parts a WHOLE release order takes, or None when the message is anything else. A closed grammar, every word consumed:
    [opening] clause (sep clause)* [closing]. A release clause is a release verb, "בלי/ללא" or "לא צריך/לא רוצה" + a list of parts that
    hold the build (also object first: "את התשלום תוריד"), or "זה", or with a verb "הכל"; a keep clause is "תשאיר" + a list of parts.
    The parts that leave are the parts NAMED. A pointing word ("זה", a verb alone) counts only when no part is named, and only where the
    chat just named the block (`pointable`); "תשחרר" alone and "הכל" are about the block itself. One word the grammar does not know, and
    the answer is None: nothing here guesses."""
    if not text or not blocked or '?' in text or '؟' in text or len(text) > 2 * MAX_CHARS:
        return None

    def names_of(keys, small=_O_SMALL):
        return (r'(?:' + '|'.join(r'[ושהבלמכ]{0,3}(?:' + _words(k) + (('|' + _LOOSE[k]) if k in _LOOSE else '') + r')' for k in keys)
                + r')' + _END + small)
    part = names_of(blocked)
    plist = part + r'(?:(?:\s*,\s*|\s+)(?:ו(?=\S)|and\s+|&\s*)?(?:(?:את|גם|על|בלי|ללא|the|without)\s+)*' + part + r')*'
    nlist = part + r'(?:(?:\s*,\s*|\s+)ולא\s+(?:את\s+)?' + part + r')+'      # "לא רוצה מיילים ולא תשלום": the "לא" goes on inside its own clause
    kpart = names_of(dict.fromkeys([*blocked, *_LOOSE]))      # what is kept may be a part that does not hold the build
    klist = kpart + r'(?:(?:\s*,\s*|\s+)(?:ו(?=\S)|and\s+|&\s*)?(?:(?:את|גם|the)\s+)*' + kpart + r')*'
    it, everything = _O_IT + _END, _O_ALL + _END
    keepv = r'(?:תשאירו?|keep|leave)'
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
    out, kept, pointed, sure, everything_said, before = [], set(), False, False, False, None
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
        elif kind == 'sure':
            sure = True
        elif kind == 'verb' and re.search(_B + everything, seg, re.I):
            everything_said = True
        else:
            pointed = True                            # "זה", or a verb alone
        pos, before = m.end(), kind
    if before is None or not re.fullmatch(_O_CLOSE, text[pos:], re.I):
        return None
    if everything_said:
        took = list(blocked)
    elif out:
        took = list(dict.fromkeys(out))               # the parts named, and nothing a pointing word beside them could mean
    elif sure:
        took = list(scope)
    elif pointed and (pointable or _about_the_build(text)):
        took = list(scope)
    else:
        return None                                   # only "תשאיר ...", or a pointing word with nothing in the chat to point at
    return [k for k in blocked if k in took and k not in kept] or None


_YES_BUT = re.compile(r'(?:כן|yes|בסדר|ok(?:ay)?)[,.\s]+(?:אבל|but)\s+(?:(?P<keep>תשאירו?|keep)|(?:רק|only))\s+(?P<what>.+?)[.!\s]*', re.I)


def weigh(message: str, blocked: list[str], flag=None, lang: str = 'he', *, offer: list[str] | None = None, pointable: bool = True) -> Weighed:
    """What the customer's words do to the parts that hold the build (`blocked`, each may be released): release some now, ask about some
    in one question, or nothing. `flag` is the led model's reading: True, the names it gave, or nothing. `offer`: the part ids of the
    question the previous assistant message asked ("להוריד את ... ולבנות בלעדיהם?"); a yes to it releases exactly those. `pointable`: the
    previous assistant message stored that question or named the block, so "זה" has something to point at."""
    text = (message or '').strip()
    if not text or not blocked:
        return Weighed()
    offer = [k for k in (offer or []) if k in blocked]
    pointable = pointable or bool(offer)
    if offer and YES_TO_OFFER.fullmatch(text):
        return Weighed(release=offer)
    but = _YES_BUT.fullmatch(text) if offer else None
    if but:                                           # "כן אבל תשאיר את התשלום", "כן אבל רק את המיילים": exactly what it says
        said = [k for k in blocked if _part(k).search(but.group('what'))]
        took = [k for k in offer if k not in said] if but.group('keep') else said
        if said and took:
            return Weighed(release=took)
    ordered = _order(text, blocked, offer or list(blocked), pointable)
    if ordered is None and not _DECL_ALL.fullmatch(text) and (RELEASE.fullmatch(text) or GO_ON.fullmatch(text)) and (_CAN_DO.search(text) or (_STRONG_PLAIN.search(text) and (pointable or _about_the_build(text)))):
        named = [k for k in blocked if _part(k).search(text)]
        ordered = named or offer or list(blocked)     # the whole sentences of the owner's list: "תעשה מה שאתה יכול", "תבנה בלי זה"
    if ordered:
        return Weighed(release=ordered)
    about = _about(text, blocked, flag, lang, offer)      # everything else changes nothing: at most it is asked back
    return Weighed(ask=list(dict.fromkeys(about.release + about.ask)))


_PRODUCT = (r'(?:ה?אתר|ה?אפליקציה|ה?מוצר|זה|אותו|אותה|site|website|app|it|product|תבנ[הו]|תעש[הו]|לבנות|לעשות|build|make|רוצה|רוצים|want|'
            r'אפשר|ניתן|אולי|גם|רק|אז|אני|אנחנו|can|could|possible|maybe|i|we)')


def _described(lead: str, blocked: list[str]) -> bool:
    """What stands before "בלי/ללא/לא צריך" in its clause is a thing of its own (a lesson, a meeting, a form) and not the product, a build
    word or another part: the part after it is a description of that thing."""
    lead = re.sub(r'^' + _O_OPEN + _O_PRE, '', lead.strip(), flags=re.I).strip()
    if not lead or _TOKEN.search(lead):      # an opening, or a release or keep word before it: an order somebody tried, not a description
        return False
    if re.search(_B + _PRODUCT + r'\s*$', lead, re.I):
        return False
    return not any(m.end() == len(lead.rstrip()) for k in blocked for m in _part(k).finditer(lead))


def _about(message: str, blocked: list[str], flag, lang: str, offer: list[str]) -> Weighed:
    """What a message that is NOT a whole order is about, read from the parts of its sentences: `release` and `ask` together are the parts
    the one question names. Nothing here removes anything."""
    from ..build_readiness import display_name
    text = message.strip()
    flagged = flag is True or (isinstance(flag, list) and bool(flag))
    allowed = list(blocked)
    if isinstance(flag, list) and flag:      # the names the model was given, and only those: a name it made up is no reading at all
        wanted = {str(n).strip().casefold() for n in flag}
        allowed = [k for k in blocked if display_name(k, lang).strip().casefold() in wanted]
        flagged = bool(allowed)
    bare = _QUOTE.sub(' ', text)        # somebody else's words in quotes are not the customer's
    bare = re.sub(r'\bleave\s+(.{1,40}?)\s+out\b', r'drop \1', bare, flags=re.I)
    if _WHY.search(bare):
        return Weighed()
    scope = offer or list(blocked)      # what "it" is
    order, soft, narrowed, mentioned, kept = [], [], [], [], set()
    keep_all = point = weak = foreign = wished = False
    said_before = False                 # an earlier clause released something with a "לא": "ולא תשלום" goes on with it
    ordered_before = False              # an earlier clause released something with a verb: "ולא את התשלום" keeps
    cuts, at, sep = [], 0, ''
    for m in _CUT.finditer(bare):
        cuts.append((sep, bare[at:m.start()].strip()))
        at, sep = m.end(), m.group()
    cuts.append((sep, bare[at:].strip()))
    for sep, clause in cuts:
        if not clause:
            continue
        parts = sorted(((m.start(), m.end(), k, m.group('pre')) for k in blocked for m in [_part(k).search(clause)] if m), key=lambda p: p[0])
        neg = _NEG_REMOVE.search(clause)
        if neg or _CANT.search(clause):       # "אל תבטל את ההזמנה" keeps nothing of the plan; "אל תבטל", "do not cancel anything" keep it all
            kept |= {p[2] for p in parts}
            rest = clause[neg.end():] if neg else ''
            keep_all = keep_all or (not parts and (not neg or not rest[_GAP.match(rest).end():].strip(' .!') or bool(re.match(r'\s*(?:anything|כלום|שום\s+דבר)', rest, re.I))))
            continue
        tokens = [m for m in _TOKEN.finditer(clause)]
        if (said_before or ordered_before) and not tokens:
            m = re.match(r'ו?(?:לא|not)\s+', clause, re.I)
            if m and parts and parts[0][0] <= m.end() + _GAP.match(clause[m.end():]).end() and _TRAIL.fullmatch(clause[parts[0][1]:]):
                if said_before:               # "לא רוצה מיילים בכלל ולא תשלום": the second half of the same "לא"
                    order.append(parts[0][2])
                else:                         # "תוריד את המיילים ולא את התשלום": the release stops before this part
                    kept.add(parts[0][2])
                continue
        rels = [m for m in tokens if m.lastgroup in ('cmd', 'cmdo', 'soft', 'decl', 'no')]
        wished = wished or any(m.lastgroup in ('keep', 'wish') for m in tokens)
        has_subject = set()                   # release words something before them is the subject of: they take no object after them
        took = {}                             # release word -> where its last object ended (a chain: "את המיילים ואת התשלום")
        for a, b, k, pre in parts:
            before = [m for m in tokens if m.end() <= a]
            g = before[-1] if before else None
            after = next((m for m in tokens if m.start() >= b), None)
            near = after is not None and _SUBJECT.fullmatch(clause[b:after.start()]) is not None
            lead = clause[:a]
            if (re.search(_B + r'ו?(?:לא|not)\s+(?:את\s+|the\s+)?$', lead, re.I)                 # "תשחרר אבל לא את התשלום"
                    or (re.search(r'אבל|אך|but', sep, re.I) and re.fullmatch(r'(?:את\s+|the\s+)?', lead, re.I))):      # "drop everything but the payment"
                kept.add(k)
            elif g is not None and g.lastgroup in ('decl', 'no') and _described(clause[:g.start()], blocked):
                continue                      # "שיעור ניסיון בלי תשלום", "בטופס לא צריך מייל": it describes something, it asks for nothing
            elif g is not None and g.lastgroup in ('keep', 'wish'):
                kept.add(k)
            elif g is not None and g.start() not in has_subject:
                start = took.get(g.start(), g.end())
                gap = clause[start:a]
                clean = (_GAP if start == g.end() else _CHAIN).fullmatch(gap) is not None
                if not clean or 'ש' in pre:          # "תוריד את התמונה מעל המיילים", "לא רוצה שהמיילים יגיעו לספאם": about something else
                    foreign = True
                    continue
                tail = clause[b:]
                nxt = next((p for p in parts if p[0] >= b), None)
                if nxt is not None and _CHAIN.fullmatch(clause[b:nxt[0]]):
                    tail = ''                 # the next part goes on with the same word
                if re.match(r'\s+(?:כן|yes)' + _END, tail, re.I):
                    kept.add(k)
                elif not _TRAIL.fullmatch(tail):
                    narrowed.append(k)
                elif g.lastgroup == 'soft':
                    soft.append(k)
                else:
                    order.append(k)
                took[g.start()] = b
            elif near and after.lastgroup in ('keep', 'wish'):       # "את התשלום אני חייב", "המיילים חשובים לי"
                kept.add(k)
            elif near and (after.lastgroup == 'soft' or (after.lastgroup == 'decl' and re.match(r'(?:אני\s+)?לא|אין|i\s|do', after.group(), re.I))):
                has_subject.add(after.start())                       # "המיילים לא חשובים לי", "תשלום לא צריך"
                rest = clause[after.end():]
                later = any(p[0] >= after.end() for p in parts)
                (soft if after.lastgroup == 'soft' else order if (later or _TRAIL.fullmatch(rest)) else narrowed).append(k)
            elif re.match(r'\s+(?:כן|yes)' + _END, clause[b:], re.I):
                kept.add(k)
            else:
                mentioned.append(k)
        for m in rels:                        # a release word that took no part: about "it", about everything, or about something else
            if m.start() in took or m.start() in has_subject or m.lastgroup == 'no':
                continue
            rest0 = clause[m.end():]
            rest = rest0[_GAP.match(rest0).end():]
            everything, it, it0 = _ALL.match(rest), _IT.match(rest), _IT.match(rest0.strip())
            if m.lastgroup == 'decl' and m.group('its'):      # "בלעדיו", "בלעדיהם"
                obj, tail = 'it', rest0
            elif everything:
                obj, tail = 'all', rest[everything.end():]
            elif it:
                obj, tail = 'it', rest[it.end():]
            elif it0:
                obj, tail = 'it', rest0.strip()[it0.end():]
            elif not rest.strip(' .!') or _TRAIL.fullmatch(rest):
                obj, tail = None, ''
            else:
                foreign = True                # "תוריד את התמונה מלמעלה", "תשלום בלי עמלות", "בלי בעיה"
                continue
            if not _TRAIL.fullmatch(tail):
                foreign = True                # "תוריד את זה מהתפריט"
            elif obj == 'all':
                point = 'all'
            elif obj == 'it' and m.lastgroup != 'soft' or (obj is None and m.lastgroup == 'cmd'):
                point = point or True         # "תוריד את זה", "עזוב את זה", "בלי זה"; "תשחרר", "תוריד"
            else:
                weak = True                   # "לא צריך", "עזוב", "בלי", "לוותר על זה": an answer to anything; only with the model's reading
        said_before = said_before or (bool(order) and any(re.search(r'לא|no\b|n[\'’]?t\b', m.group(), re.I) for m in rels))
        ordered_before = ordered_before or bool(order)
        if not parts and not rels:
            keeps = [m for m in tokens if m.lastgroup == 'keep']
            if keeps:                         # "תשאיר", "keep it", "תשאיר הכל"
                rest = clause[keeps[0].end():]
                rest = rest[_GAP.match(rest).end():].strip(' .!')
                keep_all = keep_all or not rest or bool(_IT.match(rest) or _ALL.match(rest) or re.match(r'(?:both|הכל|כמו)', rest, re.I))
    plain = bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text))
    if plain and not (order or soft or narrowed or foreign or kept):
        if _STRONG_PLAIN.search(text):
            point = point or True             # "תעשה מה שאתה יכול", "תבנה בלי זה"
        else:
            weak = True

    def of(keys):
        return [k for k in blocked if k in keys and k not in kept]

    if keep_all:
        return Weighed()
    if '?' in bare or '؟' in bare:            # a question changes nothing; when it is about a part or about "it", it is asked back
        about = of(order + soft + narrowed) or (of(scope) if point else [])
        return Weighed(ask=about)
    if of(order):
        return Weighed(release=of(order + (soft if flagged else [])))
    if point == 'all':
        return Weighed(release=of(blocked))
    if point:
        return Weighed(release=of(mentioned) or of(scope))      # "המיילים האלה סתם, אז פשוט תוריד אותם"
    if not flagged:
        return Weighed(ask=of(soft + narrowed))
    if of(soft):
        return Weighed(release=[k for k in of(soft) if k in allowed] or of(soft))
    if of(narrowed):
        return Weighed(ask=of(narrowed))
    if foreign or wished or kept:
        return Weighed()
    go = weak or bool(_GO_WORD.search(bare))  # "לא צריך", "עזוב, תבנה", "בוא נתקדם": with the model's reading it is the release
    if of(mentioned):                         # the model read a sentence about these parts: "המיילים פחות דחופים, נתקדם" goes on without
        about = [k for k in of(mentioned) if k in allowed]      # them; "התשלום יהיה בביט" only names one, and is asked
        return Weighed(release=about) if go else Weighed(ask=about)
    return Weighed(release=[k for k in of(scope) if k in allowed]) if go else Weighed()


def _first_word(key: str) -> re.Pattern:
    """The first word of the name the chat shows ("משימות" of "משימות מתוזמנות"): how a model's text names the part in passing."""
    from ..build_readiness import display_name
    words = [re.escape(display_name(key, lg).split()[0]) for lg in ('he', 'en') if display_name(key, lg).split()]
    return re.compile(_B + r'[ושהבלמכ]{0,3}(?:' + '|'.join(dict.fromkeys(words)) + r')' + _END, re.I)


def claim_word(reply: str) -> bool:
    """A cheap look at the model's text before any plan is computed: does it hold a word that could claim a removal?"""
    return bool(_CLAIM.search(reply or ''))


def claims(reply: str, keys, *, kept=(), it: bool = True) -> bool:
    """The model's own text says that one of `keys` left the plan (or, with `it`, that "it" did), or that one of `kept` stayed. The supervisor
    replaces the text only then, and only when the state says otherwise: "ברקע לבן, בלי תמונות" is the model's answer and stays."""
    text = reply or ''
    for sentence in re.split(r'[.!?\n]+', text):       # the part may stand before the word ("התשלום הוסר מהתוכנית") or after it
        for m in _CLAIM.finditer(sentence):
            rest = sentence[m.end():][:80]
            first = rest[_GAP.match(rest).end():]
            if (it and (_IT.match(first) or _ALL.match(first))) or any(_part(k).search(sentence) or _first_word(k).search(sentence) for k in keys):
                return True
    for m in _KEPT_CLAIM.finditer(text):
        rest = text[m.end():]
        rest = rest[_GAP.match(rest).end():]
        if any(_part(k).match(rest) for k in kept):
            return True
    return False


_ASK = {'he': ('להוריד את {names} ולבנות בלי זה?', 'להוריד את {names} ולבנות בלעדיהם?', ' ואת '),
        'en': ('Remove {names} and build without it?', 'Remove {names} and build without them?', ' and '),
        'ar': ('هل نزيل {names} ونبني بدونه؟', 'هل نزيل {names} ونبني بدونها؟', ' و')}
_NOT_RELEASED = {'he': 'לא הסרתי דבר מהתוכנית. ', 'en': 'I removed nothing from the plan. ', 'ar': 'لم أُزل شيئًا من الخطة. '}


def ask_note(keys, lang: str) -> str:
    """The one question: it names the parts, and a yes to it releases exactly them."""
    from ..build_readiness import display_name
    one, many, glue = _ASK.get(lang) or _ASK['en']
    names = list(dict.fromkeys(display_name(k, lang) for k in keys))
    return (one if len(names) == 1 else many).format(names=glue.join(names))


_GO_ON_NOTE = {'he': 'נמשיך מכאן.', 'en': 'We go on from here.', 'ar': 'نكمل من هنا.'}


def go_on_note(lang: str) -> str:
    """In place of a model text that says a part left the plan while it still holds the build (the code's sentence above it is the true one)."""
    return _GO_ON_NOTE.get(lang) or _GO_ON_NOTE['en']


def not_released(keys, lang: str) -> str:
    """Said in place of a model reply that claims a removal nothing made: nothing was removed, and the question that would remove it."""
    return (_NOT_RELEASED.get(lang) or _NOT_RELEASED['en']) + ask_note(keys, lang)


def _plain_removal(text: str) -> str:
    """The same removal without what is said around it: "תוריד את המיילים ותתחיל לבנות", "go ahead without the payment part". Those words sent
    the message down the approval path, where nothing was removed (last review of #979, 4)."""
    text = re.sub(r'\s*,?\s+ו(?:זהו\s+)?(?:תתחילו?|תמשיכו?|תבנו|תבנה)(?:\s+לבנות)?[.!\s]*$', '', text)
    text = re.sub(r'\s*,?\s+and\s+(?:then\s+)?(?:start|go\s+ahead|build|continue)(?:\s+(?:building|it))?[.!\s]*$', '', text, flags=re.I)
    text = re.sub(r'^(?:go\s+ahead|go\s+on|continue|proceed)\s+(?=without\s+(?!it\b|that\b|them\b))', '', text, flags=re.I)
    return re.sub(r'(?<=\w)\s+part(?=[.!\s]*$)', '', text, flags=re.I)


def candidate(message: str) -> bool:
    """A cheap look at the words alone, before any plan is computed (review of #878, S8): can this message be a removal or a way back?"""
    text = _plain_removal((message or '').strip())
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return False
    return bool(_BACK.fullmatch(text) or _BACK_WANT.fullmatch(text) or _MEANT_ONLY.fullmatch(text) or RELEASE.fullmatch(text) or GO_ON.fullmatch(text) or re.match(_YES + r'(?:' + _BUILD + r'\s+)?' + _NAMED_CUE, text, re.I))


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
         pointable: bool = True, named_keys: list[str] | None = None) -> Reading | None:
    """What the customer's message means for the plan, or None when it is not this kind of sentence (it then goes on as it always did).
    `plan_keys`: every capability and infrastructure kind of the plan now; `blocked`: those that block it (no price, or not ready on our side);
    `dismissed`: what the customer already removed; `own`: the keys the request's own words asked for (the others are in the plan only because
    another capability needs them, and leave with it). None: nothing is known, every dependency is taken to leave with its capability.
    `causes`: for a key, the request's own words that ordered it (scheduled work only). `built`: a version of the product exists.
    `only`: with a sentence that names nothing, the keys it may take (the led model said which of the blocking parts the customer drops).
    `pointable`: the chat just named the block or asked about it; without that a sentence that only points ("עזוב את זה", "בלי זה") is
    about something else, and only the sentences about the block itself ("תשחרר", "תעשה מה שאתה יכול") are read.
    `named_keys`: the parts a whole order named (`weigh`): they leave as parts named here do, with what depends on them."""
    from ..capability_registry import CapabilityRegistry
    text = (message or '').strip()
    if not text or len(text) > MAX_CHARS or '?' in text or '؟' in text:
        return None
    registry = CapabilityRegistry()
    # "תבטל את הניוזלטר בלבד", "תשחרר את המיילים אבל תשאיר תשלום": the same removal, and what the tail keeps is not touched by it
    kept_tail = re.fullmatch(r'(?P<head>.+?)\s*,?\s+(?:אבל|but)\s+(?:ו?תשאירו?|keep)\s+(?:את\s+|the\s+)?(?P<kept>.+?)[.!\s]*', text, re.I)
    kept = []
    if kept_tail:      # what the tail keeps may be in the open question and not among `blocked`: the head is the removal either way
        names = r'(?:' + '|'.join(r'[ושהבלמכ]{0,3}(?:' + _words(k) + (('|' + _LOOSE[k]) if k in _LOOSE else '') + r')'
                                  for k in dict.fromkeys([*blocked, *plan_keys, *_LOOSE])) + r')' + _END + _O_SMALL
        if not re.fullmatch(names + r'(?:(?:\s*,\s*|\s+)(?:ו(?=\S)|and\s+)?(?:(?:את|גם|the)\s+)*' + names + r')*', kept_tail.group('kept').strip(), re.I):
            return None      # "אבל תשאיר לא תשלום", "but keep maybe the payment": a word no reader knows, so it is no order (review of ac27c2b5)
        kept = [k for k in blocked if _part(k).search(kept_tail.group('kept'))]
        text = kept_tail.group('head').strip()
    text = re.sub(r'\s+(?:בלבד|only)[.!\s]*$', '', text, flags=re.I)
    text = _plain_removal(text)
    # the way back
    meant = _MEANT_ONLY.fullmatch(text)
    if meant and not (meant.group('what') or meant.group('what2')):
        meant = None
    if meant:                           # "טעות התכוונתי רק למיילים": what was removed beside it comes back
        stays = [k for k in dismissed if re.search(_words(k) + (('|' + _LOOSE[k]) if k in _LOOSE else ''), meant.group('what') or meant.group('what2'), re.I)]
        wanted = [k for k in dismissed if k not in stays]
        return Reading('restore', wanted) if stays and wanted else None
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
        if _DECL_ALL.fullmatch(text):
            return None
        if blocked and not pointable and only is None and not _about_the_build(text) and _order(text, blocked, list(blocked), False) is None:
            return None                 # "לא רוצה את זה" after a sentence about something else: nothing in the chat to point at
        if not blocked:
            return Reading('nothing') if strong else None     # "skip", "remove": with nothing blocked it is not for this to answer
        roots = [k for k in can_go(blocked, present) if k not in kept]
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
