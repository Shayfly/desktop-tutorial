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
    r'|(?:go\s+ahead|go\s+on|continue|carry\s+on|proceed|move\s+on)\s+without(?:\s+(?:it|that|them))?'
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


# The led model's reading of a release (interpreter rule 11) is checked against the customer's own words, per part and per clause (third
# review of #979). A guard over the whole message refused "לא אכפת לי, תוריד את המיילים" and "I want the site without the emails" and let
# "תשאיר את המיילים" through. The rule: the message is cut at commas, "אבל"/"but" and "חוץ מ"/"except"; a part goes when no clause keeps it;
# a clause keeps a part when it says keep, says "do not remove", or asks for it with no without/remove word before the part; a clause
# with a without/remove word releases what it names after that word, also inside "I want ..." or a polite question; a question that has
# no such word, and every why/what/when question, releases nothing; when the words name parts, only those go; "true" from the model is
# never more than the parts the words do not keep.
_HE = r'\u0590-\u05ff'
_PRE = r'(?<![\w' + _HE + r'])[ושהבלמכ]{0,3}'
_END = r'(?![\w' + _HE + r'])'
_LOOSE = {'integration.payment': r'תשלומים|תשלום|סליקה|payments?|checkout', 'outbound': r'מייל|דוא["״]ל|דואר\s+אלקטרוני|mails?|emails?',
          'integration.email': r'מיילים|מייל|דוא["״]ל|emails?|newsletter', 'integration.sms': r'הודעות\s+טקסט'}
_REMOVE_VERB = (r'(?:[תלנ]בטלו?|[תלנ]שחררו?|מוותר\w*|[תלנ]?סירו?|להסיר|[תלנ]?ורידו?|להוריד|[תלנ]?וותרו?|לוותר|[תלנ]מחקו?|למחוק|[תלנ]דלגו?|תעי(?:ף|פו)|תזרקו?|'
                r'remov(?:e|ing)|cancel(?:l?ing)?|drop(?:ping)?|releas(?:e|ing)|skip(?:ping)?|delet(?:e|ing)|unblock)')
_NEG_REMOVE = re.compile(r'(?<![\w' + _HE + r'])(?:אל|לא|אסור|don[\'’]?t|do\s+not|never|not)\s+(?:(?:רוצה|רוצים|מוכן|מוכנה|want\s+to|wanna)\s+)?'
                         + _REMOVE_VERB + _END, re.I)
_REL = re.compile(r'(?<![\w' + _HE + r'])(?:[ושה]{0,2}(?:בלי|ללא|בלעדי\w*)|without|w/o|' + _REMOVE_VERB + r'|עזוב|עזבו|תעזוב|שכח|תשכח|'
                  r'לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים|חייב\w*|אכפת|משנה|חשוב\w*|קריטי\w*)|אין\s+צורך|leave\s+(?:\S+\s+){0,3}?out|forget|never\s*mind|'
                  r'(?:do\s*n[\'’]?t|dont|do\s+not|no)\s+(?:need|want|care)|no\s+need|not\s+(?:important|needed|critical))' + _END, re.I)
_KEEPW = re.compile(r'(?<![\w' + _HE + r'])(?:[ו]?תשאירו?|להשאיר|שיי?שאר\w*|יי?שאר\w*|לשמור|תשמו?רו?|חוץ\s+מ|מלבד|פרט\s+ל|keep(?:ing)?|except(?:\s+for)?|'
                    r'apart\s+from|but\s+not|stays?|important|חשוב\w*|קריטי\w*|leave\s+(?:\S+\s+){1,3}?in\b)', re.I)
# "בלי מיילים אין לי מה לעשות עם האתר": a without-word in a sentence that says it cannot be done without
_CANT = re.compile(r'(?<![\w' + _HE + r'])(?:אין\s+(?:לי|לנו)\s+מה|אי[- ]?אפשר|לא\s+שווה|can[\'’]?t|cannot|useless|pointless|no\s+point)', re.I)
_WISH = re.compile(r'(?<![\w' + _HE + r'])(?:רוצה|רוצים|רוצות|צריך|צריכה|צריכים|חייב\w*|תוסי(?:ף|פו)|להוסיף|want|need|would\s+like|add|must)' + _END, re.I)
_WHY = re.compile(r'^\s*(?:(?:אז|ו|but|so|and)\s+)?(?:למה|מדוע|מתי|מי|כמה|מה(?!\s*ש)|why|what|when|who|which|how(?!\s+about))' + _END, re.I)
_ONLY = re.compile(r'(?<![\w' + _HE + r'])(?:בלבד|רק|only|just\s+the)' + _END, re.I)
_QUOTE = re.compile(r'(?<![\w' + _HE + r'])["“”„«»״\'‘’׳][^"“”„«»״\'‘’׳]{1,80}["“”„«»״\'‘’׳](?![\w' + _HE + r'])')
_CUT = re.compile(r'[,.;!\n]+|\s+(?:אבל|אך|but|though|however)\s+|\s+ו(?=(?:לא|בלי|ללא)\s)|\s+ו(?:זהו\s+)?(?=' + _REMOVE_VERB + r'|תשאיר|תמשיכ|תבנ|תתחיל)'
                  r'|\s+and\s+(?:then\s+)?(?=(?:no|not|without|don|drop|remove|skip|keep|cancel|release|leave|make|build|go|start)\b)'
                  r'|\s+(?=(?:חוץ\s+מ|מלבד\s|פרט\s+ל|except\s|apart\s+from\s))', re.I)
# between a without/remove word and the part it is about only such small words may stand ("תוותר על התשלום", "drop all of the emails");
# anything else is the object ("תוריד את התמונה מלמעלה", "remove the pink background"), and then the clause is not about the plan at all
_GAP = re.compile(r'(?:\s*(?:את|על|גם|לי|לנו|כל|כרגע|בינתיים|פשוט|the|all|of|my|our|your|this|that|those|these|any|both|on|about|just|me|us|it|for)(?![\w'
                  + _HE + r']))*\s*', re.I)
_ANY = re.compile(r'(?:זה|זאת|אותו|אותה|אותם|אותן|הכל|שני\s+הדברים|שניהם|מה\s*ש|ה?חסימה|ה?בעיה|it|that|this|them|those|everything|anything|both|'
                  r'all\s+of\s+(?:it|them)|what(?:ever)?|the\s+block\w*|the\s+problem)(?![\w' + _HE + r'])', re.I)
# said outright, with no model: everything, both, what blocks. A bare "it" ("תוריד את זה") needs the model's reading or the offer before it.
_ALL = re.compile(r'(?:הכל|שני\s+הדברים|שניהם|מה\s*ש(?:חוסם|תוקע|עוצר|מעכב|מפריע)|ה?חסימה|everything|both|all\s+of\s+(?:it|them)|'
                  r'what(?:ever)?\s+(?:is\s+)?(?:block|stuck|hold)\w*|the\s+block\w*)(?![\w' + _HE + r'])', re.I)
_STRONG_PLAIN = re.compile(r'שחרר|בטל|תוריד|תסיר|תעיף|מה\s*ש(?:אתה|את|אתם)?\s*(?:יכול|אפשר)|איך\s+ש|(?:בלי|ללא)\s+זה|release|unblock|cancel|remove|drop|'
                           r'what(?:ever)?\s+you\s+can|without\s+(?:it|that|them)|leave\s+it\s+out', re.I)
_YES_ALONE = re.compile(r'(?:כן|יאללה|קדימה|בסדר|סבבה|אוקיי?|מאשרת?|לך\s+על\s+זה|תעשה\s+את\s+זה|ok(?:ay)?|yes|yep|yeah|sure|go\s+ahead|do\s+it|نعم|تمام)'
                        r'(?:[,\s]+(?:בבקשה|please))?[.!\s]*', re.I)
OFFERED = re.compile(r'(?<![\w' + _HE + r'])(?:בלי|ללא|לשחרר|תשחרר|without|release)(?![\w' + _HE + r'])', re.I)     # the last message offered a release
CLAIMS = re.compile(r'(?<![\w' + _HE + r'])[ושה]{0,2}(?:בלי|ללא|הסרתי|הורדתי|שחררתי|ביטלתי|ויתרתי|without|removed|released|dropped|cancell?ed)(?![\w' + _HE + r'])',
                    re.I)


def _part(key: str) -> re.Pattern:
    return re.compile(_PRE + r'(?:' + _words(key) + (('|' + _LOOSE[key]) if key in _LOOSE else '') + r')', re.I)


def _whole(tail: str) -> bool:
    """What follows a keep word names nothing in particular ("תשאיר", "keep it", "תשאיר הכל"): the whole plan is kept."""
    rest = tail[_GAP.match(tail).end():].strip(' .!')
    return not rest or bool(_ANY.match(rest) or _ALL.match(rest)) or bool(_ANY.match(tail.strip()))


def led_candidate(message: str) -> bool:
    """A cheap look at the words alone, before any plan is computed in a led turn: can they be a release without the model's flag?"""
    text = (message or '').strip()
    return (bool(text) and len(text) <= 4 * MAX_CHARS
            and bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text) or any(_REL.search(c) for c in _CUT.split(text) if c)))


def led_parts(message: str, blocked: list[str], flag, lang: str = 'he', *, offered: bool = False) -> list[str]:
    """Of the parts that hold the build (`blocked`, each may be released), those the customer's words let go. `flag` is the led model's
    reading: True, the names it gave, or nothing. With the flag the words can only narrow it; without it the words decide alone, and only
    when they are a clear release (a sentence that is a release from end to end, or a without/remove word about a part or about "it",
    "everything", "what blocks"). `offered`: the previous assistant message offered the release, so a bare "yes" is its answer."""
    from ..build_readiness import display_name
    text = (message or '').strip()
    if not text or not blocked:
        return []
    flagged = flag is True or (isinstance(flag, list) and bool(flag))
    allowed = list(blocked)
    if isinstance(flag, list) and flag:      # the names the model was given, and only those: a name it made up releases nothing
        wanted = {str(n).strip().casefold() for n in flag}
        allowed = [k for k in blocked if display_name(k, lang).strip().casefold() in wanted]
        if not allowed:
            return []
    bare = _QUOTE.sub(' ', text)        # somebody else's words in quotes are not the customer's
    quoted = bare != text
    asks = '?' in bare or '؟' in bare
    if _WHY.search(bare):
        return []
    named, mentioned, kept, keep_all, generic, other, any_wish, pronoun = [], [], set(), False, False, False, False, False
    for clause in (c.strip() for c in _CUT.split(bare)):
        if not clause:
            continue
        spans = {k: m.span() for k in blocked for m in [_part(k).search(clause)] if m}
        neg = _NEG_REMOVE.search(clause)
        if neg or _CANT.search(clause):       # "אל תבטל את ההזמנה" keeps nothing of the plan; "אל תבטל", "do not cancel anything" keep it all
            kept |= set(spans)
            keep_all = keep_all or (not spans and (not neg or _whole(clause[neg.end():])))
            continue
        rel, keep, wish = _REL.search(clause), _KEEPW.search(clause), _WISH.search(clause)
        if rel and keep and not (keep.start() < rel.start() and not wish):
            keep = None                 # "drop the newsletter" inside a clause that also says keep after it: read as the release it starts with
        if rel and not keep:
            tail = clause[rel.end():]
            gap = _GAP.match(tail).end()
            asked_first = wish is not None and wish.start() < rel.start()
            here = []
            for k, (a, b) in spans.items():
                if a >= rel.end() and a - rel.end() <= gap:                         # its object: "בלי המיילים", "drop all of the emails"
                    here.append(k)
                elif b <= rel.start() and asked_first:                              # "אני רוצה תשלום בלי מיילים": asked for before the "without"
                    kept.add(k)
                elif b <= rel.start() and not clause[b:rel.start()].strip(' \t') or (b <= rel.start() and re.fullmatch(
                        r'\s*(?:האלה|האלו|הזה|הזאת|באמת|ממש|כבר|לי|are|is|really)?\s*', clause[b:rel.start()], re.I)):
                    here.append(k)                                                  # its subject: "המיילים לא חשובים לי"
            if here:
                named += here
            elif not tail[gap:].strip() or _ANY.match(tail[gap:]) or _ANY.match(tail.strip()):
                generic = True if (_ALL.match(tail[gap:]) or _ALL.match(tail.strip())) else (generic or 'weak')
                pronoun = pronoun or bool(_ANY.match(tail[gap:]) or _ANY.match(tail.strip()))
            else:
                other = True            # a remove word about something else: a change to the product, not a release
                kept |= set(spans)
            continue
        if keep:
            kept |= set(spans)
            keep_all = keep_all or (not spans and _whole(clause[keep.end():]))
        elif wish:
            any_wish = True
            kept |= set(spans)
        else:
            mentioned += list(spans)    # named with no word either way ("המיילים פחות דחופים"): the model's reading is about these
    plain = bool(RELEASE.fullmatch(text) or GO_ON.fullmatch(text))
    named = [k for k in dict.fromkeys(named) if k not in kept]
    if keep_all or (other and not named and not plain):
        return []
    # without the model: a part named with its without/remove word, everything said outright, or a whole release sentence that is not a
    # short answer to some other question ("לא צריך", "עזוב, תבנה" are read only with the model's reading or after the offer)
    clear = (bool(named) or generic is True or (plain and bool(offered or _STRONG_PLAIN.search(text)))
             or (pronoun and any(k not in kept for k in mentioned)))      # "המיילים האלה סתם, אז פשוט תוריד אותם"
    if not flagged:                     # the words alone: only a clear release, and only what it names
        if not clear or asks and not named:
            return []
        if named:
            return [k for k in allowed if k in named]
        about = [k for k in dict.fromkeys(mentioned) if k not in kept]
        return [k for k in allowed if (k in about if about else k not in kept)] if not _ONLY.search(bare) or plain else []
    if not clear and not generic and not plain:
        if asks or quoted or any_wish or kept:
            return []
        about = [k for k in dict.fromkeys(mentioned) if k not in kept]
        if about:                       # the model read a sentence about these parts
            return [k for k in allowed if k in about]
        return list(allowed) if offered and _YES_ALONE.fullmatch(text) else []      # a bare answer: only to the question that offered it
    if named:
        return [k for k in allowed if k in named]
    about = [k for k in dict.fromkeys(mentioned) if k not in kept]
    if about:
        return [k for k in allowed if k in about]
    if _ONLY.search(bare) and not plain:      # "only" with no part the words name: nothing is known to go
        return []
    return [k for k in allowed if k not in kept]


_NOT_RELEASED = {'he': 'לא הסרתי דבר מהתוכנית. מה שעוצר את הבנייה כרגע: {names}. לבנות בלי זה? כתבו "תשחרר", או כתבו בלי מה לבנות.',
                 'en': 'I removed nothing from the plan. What holds the build now: {names}. Build without it? Write "release it", or write what to build without.',
                 'ar': 'لم أُزل شيئًا من الخطة. ما يوقف البناء الآن: {names}. هل نبني بدونه؟ اضغطوا "لم أطلب هذا" بجانبه في شاشة الخطة.'}


_GO_ON_NOTE = {'he': 'נמשיך מכאן.', 'en': 'We go on from here.', 'ar': 'نكمل من هنا.'}


def go_on_note(lang: str) -> str:
    """In place of a model text about going on without something, after a release the code has already said in full."""
    return _GO_ON_NOTE.get(lang) or _GO_ON_NOTE['en']


def not_released(keys, lang: str) -> str:
    """Said in place of the model's reply when it read a release the customer's words do not make: what still holds the build, and the question."""
    from ..build_readiness import display_name
    return (_NOT_RELEASED.get(lang) or _NOT_RELEASED['en']).format(names=', '.join(dict.fromkeys(display_name(k, lang) for k in keys)))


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
    # "תבטל את הניוזלטר בלבד", "תשחרר את המיילים אבל תשאיר תשלום": the same removal, and what the tail keeps is not touched by it
    kept_tail = re.fullmatch(r'(?P<head>.+?)\s*,?\s+(?:אבל|but)\s+(?:ו?תשאירו?|keep)\s+(?:את\s+|the\s+)?(?P<kept>.+?)[.!\s]*', text, re.I)
    kept = []
    if kept_tail:      # what the tail keeps may be in the open question and not among `blocked`: the head is the removal either way
        kept = [k for k in blocked if _part(k).search(kept_tail.group('kept'))]
        text = kept_tail.group('head').strip()
    text = re.sub(r'\s+(?:בלבד|only)[.!\s]*$', '', text, flags=re.I)
    text = _plain_removal(text)
    # the way back
    back = _BACK.fullmatch(text)
    if back:
        what = back.group('what')
        wanted = [k for k in dismissed if re.search(_words(k) + ('|' + '|'.join(_CAUSE_FAMILIES) if k == 'scheduled_http' else ''), what, re.I)]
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
