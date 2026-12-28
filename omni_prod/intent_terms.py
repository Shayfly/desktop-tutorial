"""Token-aware intent term matching for product planning.

Naive substring checks produced false targets ("appointments" -> app ->
Android, "community" -> unity -> 3D game, "delivery" -> live -> realtime).
Latin-script terms here match whole words only (with an optional plural
"s"/"es"); multi-word terms tolerate any whitespace between words.
Hebrew and other non-Latin terms keep substring matching because Hebrew
attaches prefixes (ה, ב, ל, ו, ש) directly to the word.
"""
from __future__ import annotations

from functools import lru_cache
import re

__all__ = ["has_term", "mobile_intent", "ai_agent_intent", "MOBILE_APP_PHRASE"]


def _is_latin(term: str) -> bool:
    return all(ord(ch) < 128 for ch in term)


@lru_cache(maxsize=512)
def _pattern(term: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in term.lower().split()]
    body = r"[\s\-]+".join(words)
    return re.compile(rf"(?<![a-z0-9]){body}(?:s|es)?(?![a-z0-9])")


_CACHED_TEXT_MAX = 20_000      # characters: a longer text goes straight to the computation and is never kept
_CACHE_SIZE = 2048             # (text, terms) pairs: a measured conversation asks 958 different ones


def _has_term(text: str, terms: tuple[str, ...]) -> bool:
    low = " ".join(text.lower().split())
    for term in terms:
        if not term:
            continue
        if _is_latin(term):
            if _pattern(term).search(low):
                return True
        elif term.lower() in low:
            return True
    return False


_has_term_kept = lru_cache(maxsize=_CACHE_SIZE)(_has_term)


def has_term(text: str, *terms: str) -> bool:
    """True when any term is in the text. The answer is a pure function of the text and the terms, so the pairs of one
    conversation (the same few thousand questions asked of the same text again and again) are kept in a bounded cache;
    a text over _CACHED_TEXT_MAX characters is computed and not kept, so the memory of the process stays bounded."""
    text = str(text)
    if len(text) > _CACHED_TEXT_MAX:
        return _has_term(text, terms)
    return _has_term_kept(text, terms)


# 2026-12-24: a Hebrew term is matched above as a SUBSTRING, so "לובי" was found inside "שילובי מכות" (combos) and a fighting game was
# given player matchmaking, which needs multiplayer, and neither has a price: the build was blocked. has_hebrew_word matches a term as a
# whole word with up to four of the letters that attach in front (מ ש ה ו כ ל ב); "שילובי" has a י there and is no match. One term uses it today (capability_planner,
# "לובי"); the others can move to it one at a time, each with its own test.
_HE_PREFIX = r"[משהוכלב]{0,4}"      # any run of the attached letters ("ומהלובי", "ושבלובי"): the pairs are not listed one by one
# What ends a word: a letter, a digit or a vowel point on the other side. Quotation marks do not: the owner writes ״לובי״ (gershayim,
# U+05F4), and "לובי־המתנה" joins two words with a maqaf (U+05BE); both are in the Hebrew block and neither is part of a word.
_HE_INSIDE = r"(?:[^\W_]|[\u0591-\u05bd\u05bf-\u05c7])"      # the underscore is not a letter: "_לובי_" (emphasis) is a lobby, as on main


@lru_cache(maxsize=256)
def _hebrew_word(term: str) -> re.Pattern[str]:
    body = r"[\s\-]+".join(re.escape(w) for w in term.lower().split())
    return re.compile(rf"(?<!{_HE_INSIDE}){_HE_PREFIX}{body}(?!{_HE_INSIDE})")


def has_hebrew_word(text: str, *terms: str) -> bool:
    """True when any Hebrew term stands in the text as a whole word (attached prefix letters allowed), never inside another word."""
    low = " ".join(str(text).lower().split())
    return any(term and _hebrew_word(term).search(low) for term in terms)


# The explicit "<kind> app" phrases the planner treats as mobile. Intake (intake/families.py) keeps its own,
# narrower rule on purpose: a web request that mentions a phone app must stay a web request there.
MOBILE_APP_PHRASE = (
    r"(?<![a-z0-9])(?:mobile|native|smartphone|phone|iphone|ipad|ios|android|flutter|react[\s\-]+native)"
    r"[\s\-]+app(?:lication)?s?(?![a-z0-9])"
    r"|אפליקציה (?:לנייד|לטלפון|לסמארטפון|לאייפון|לאנדרואיד|סלולרית)|אפליקצי(?:ה|י?ת|ות) ל?מובייל(?![א-ת])"
    # "mobile booking app": one word between. A site or a game played on a phone is no app order ("mobile web app"), and neither
    # is "works on mobile and app ...".
    r"|(?<![a-z0-9])mobile (?!(?:web|website|site|browser|pwa|html5?|responsive|friendly|first|gam(?:e|es|ing)|and|or|in|to|the|a|an|this|our|my|your)[\s\-])"
    r"[a-z]+ app(?:lication)?s?(?![a-z0-9])"
)
_MOBILE_APP_PHRASE = re.compile(MOBILE_APP_PHRASE)


def mobile_intent(text: str) -> bool:
    """True only for an explicit native-mobile request.

    Owner decision 2026-12-07: the bare word "app" / Hebrew "אפליקציה" no longer adds an
    Android target. It used to, and a Hebrew-letters web app for first graders was blocked
    on "Android source target" the customer never asked for. Explicit words only:
    android / ios / iphone / ipad, Hebrew "אנדרואיד", an app store, or an
    explicit "<kind> app" phrase (MOBILE_APP_PHRASE: "אפליקציה לנייד", "smartphone app",
    "native app", "Flutter app" ...). Intake classification does not use these.
    """
    low = " ".join(str(text).lower().split())
    if _MOBILE_APP_PHRASE.search(low):
        return True
    # 2026-12-24, the owner: "mobile" / "מובייל" alone is how people say "played on a phone" ("a mobile fighting game"). It
    # ordered an Android target and locked his build. Only the explicit app phrases above make those words mean an app.
    return has_term(low, "android", "ios", "iphone", "ipad", "app store", "play store",
                    "אנדרואיד", "חנות אפליקציות")


# Human roles that use the word "agent" ("travel-agent users", "real estate agents").
_HUMAN_AGENT = re.compile(
    r"(?<![a-z0-9])(travel|real[\s\-]+estate|estate|insurance|sales|support|service|booking|ticket(?:ing)?|"
    r"leasing|rental|shipping|customs|border|field|call[\s\-]+center|helpdesk|help[\s\-]+desk)[\s\-]+agents?(?![a-z0-9])")


def ai_agent_intent(text: str) -> bool:
    """AI-agent product intent, not a human job title that contains 'agent'."""
    low = " ".join(str(text).lower().split())
    if has_term(low, "ai agent", "ai assistant", "voice assistant", "virtual assistant", "assistant bot", "agentic", "autonomous agent", "chatbot",
                "סוכן ai", "עוזר ai"):
        return True
    return has_term(_HUMAN_AGENT.sub(" ", low), "agent")


# 2026-12-23, the owner's English game brief: the plan was locked on things nobody asked for. Phrase lists that try to
# understand a request keep dropping real ones, so this cuts ONLY a few exact forms, one line at a time, from the text the
# detectors read (the contract keeps every word). Anything else, however doubtful, is read as it was.
_END = r"(?=\s*(?:$|[.!;]))"
_ASSETS = r"(?:assets|artwork|art|graphics|animations)"
_MADE = (rf"to\s+(?:produce|create|generate)\s+(?:the\s+)?(?:(?:high[\s\-]quality|quality|game)\s+){{0,2}}{_ASSETS}"
         rf"(?:\s+and\s+(?:the\s+)?{_ASSETS})?(?:\s+for\s+the\s+game)?{_END}")
_HE_MADE = rf"כדי\s+ל(?:ייצר|יצור|הפיק)\s+(?:נכסים|גרפיקה|אנימציות|איורים)(?:\s+(?:ו(?:אנימציות|איורים)|איכותיות|איכותית|איכותיים|למשחק))*{_END}"
_USE = re.compile(r"^[\s\-*•]*(?:(?:please|you\s+may|you\s+can)\s+)?(?:use|leverage|utili[sz]e)(?![a-z])"
                  r"|^[\s\-*•]*(?:השתמשו|תשתמשו|אפשר\s+להשתמש)", re.I)
_ASSETS_BEING_MADE = re.compile(rf"(?<![a-z]){_MADE}|{_HE_MADE}", re.I)
_CODING_AGENTS = re.compile(r"(?<![a-z])(?:development|coding)\s+agents(?![a-z])|סוכני\s+(?:פיתוח|קוד)", re.I)
_TOOL_AGENTS = re.compile(r"(?<![a-z])(?:(?:ai|development|coding)\s+)?agents?(?![a-z])|סוכ(?:ן|ני)\s+(?:ai|פיתוח|קוד)", re.I)
# our tools are cut only when nothing but a list of them stands between "use" and "to produce ... assets"
_TOOL = (r"(?:(?:all|any|the|a|an|available|your|our|modern|advanced)\s+)*(?:[a-z\-]+\s+)?(?:models?|tools?|systems?|agents?|generators?|software)"
         r"|[בו]?ה?(?:כלים|מודלים|מערכות|סוכן|סוכני)(?:\s+(?:ai|פיתוח|קוד|אנימציה|יצירתיים))?")
_LIST_BREAK = re.compile(r"\s*(?:,|(?<![a-z])(?:and|or)(?![a-z]))\s*", re.I)
_GAME = re.compile(r"(?<![a-z])(?:video[\s\-]?)?(?:game|platformer)(?![a-z])|משחק", re.I)
_APP = re.compile(r"(?<![a-z])(?:app|apps|application)(?![a-z])|אפליקצי", re.I)
_HAS_AGENT = re.compile(r"(?<![a-z])(?:agents?|assistants?)(?![a-z])|סוכן|עוזר", re.I)
_CLEAR_FORMS = (
    # the machine's memory: named as efficient or low, ending there, and no agent or assistant in the sentence
    re.compile(r"(?<![a-z])(?:efficient|optimi[sz]ed|low)\s+memory\s+(?:management|usage|footprint|consumption)"
               r"(?=\s*(?:$|[.,!;]|and\s+(?:low\s+)?(?:memory|performance|loading)))"
               r"|ניהול\s+זיכרון\s+יעיל(?=\s*(?:$|[.,!;]))", re.I),
    # the screen a world or a level is picked on
    re.compile(r"(?<![a-z])(?:world|level|stage)[\s\-]+(?:selection|select)[\s\-]+maps?(?![a-z])(?!\s+(?:of|for)(?![a-z]))"
               r"|מפת\s+בחירת\s+(?:ה)?(?:עולם|עולמות|שלב|שלבים)", re.I),
    # the browser it runs in, and on-screen controls
    re.compile(r"(?<![a-z])(?:in|on)\s+(?:a\s+|the\s+|any\s+|all\s+)?(?:mobile|smartphone|desktop)(?:\s+and\s+(?:mobile|desktop))?"
               r"\s+(?:web\s+)?browsers?(?![a-z])(?!\s+app)"
               r"|^[\s\-*•]*(?:platform\s*:\s*)?(?:mobile|smartphone|desktop)\s+(?:web\s+)?browsers?" + _END +
               r"|(?<![a-z])mobile[\s\-]+(?:friendly|controls)(?![a-z])"
               r"|בדפדפן\s+(?:ה)?(?:מובייל|נייד)", re.I),
)
# "Map: no" / "סוכן AI: לא" is a refusal, whatever the label's words would ask for
_REFUSED = re.compile(r"^[\s\-*•]*(?:maps?|android(?:\s+app)?|ios(?:\s+app)?|ai\s+agents?|multiplayer|מפה|מפות|"
                      r"אפליקציה\s+לאנדרואיד|אנדרואיד|סוכן\s+ai|רב\s+משתתפים)\s*:\s*(?:no|none|לא|אין)\s*[.,;]?\s*$", re.I)


def _only_tools(before: str) -> bool:
    """True when what stands between "use" and "to produce ... assets" is a list of tools and nothing else."""
    lead = _USE.search(before)
    if not lead:
        return False
    items = [i for i in _LIST_BREAK.split(before[lead.end():].strip()) if i]
    return bool(items) and all(re.fullmatch(_TOOL, i, re.I) for i in items)


def _cut_line(line: str, game: bool) -> str:
    if _REFUSED.match(line):
        return ""
    memory, maps, browser = _CLEAR_FORMS
    parts = re.split(r"(?<=[.!?;])(\s+)", line)
    for n in range(0, len(parts), 2):
        sentence = parts[n]
        if game and _USE.search(sentence):
            sentence = _CODING_AGENTS.sub(" ", sentence)
            made = _ASSETS_BEING_MADE.search(sentence)
            # the list is judged on the words as written: a coding agent is one of its items
            written = _ASSETS_BEING_MADE.search(parts[n])
            if made and written and _only_tools(parts[n][:written.start()]):
                sentence = _TOOL_AGENTS.sub(" ", sentence[:made.start()]) + sentence[made.start():]
        if not _HAS_AGENT.search(sentence):
            sentence = memory.sub(" ", sentence)
        sentence = maps.sub(" ", sentence)
        if not _APP.search(sentence):
            sentence = browser.sub(" ", sentence)
        parts[n] = sentence
    return "".join(parts)


# 2026-12-25: two more refusals the detectors read as requests. Each is cut only in its closed form; anything else stays.
# "לא לשלוח הודעות" -- the negators of intake.contract do not read a bare "לא". The clause must END after what is refused:
# "לא לשלוח הודעות בלי אישור מנהל" sends messages.
_SENT_THINGS = r"(?:הודעות|הודעה|מיילים|אימיילים|מייל|אימייל|sms|סמסים|תזכורות|התראות)"
_NOT_SENDING = re.compile(
    rf"(?<![א-ת])ו?(?:לא\s+(?:לשלוח|שולחים|תשלחו|ישלחו|נשלח)|אל\s+(?:תשלחו|תשלח))\s+(?:שום\s+|כל\s+)?{_SENT_THINGS}"
    rf"(?:\s+(?:ללקוחות|למשתמשים|לאף\s+אחד|בכלל|אוטומטיות|אוטומטית|אוטומטיים))*{_END}"
    rf"|(?<![a-z])(?:do\s+not|don['’]t|never)\s+send(?:\s+(?:any|out))?\s+(?:messages?|e-?mails?|sms|notifications?|reminders?)"
    rf"(?:\s+(?:to\s+(?:anyone|customers|users)|at\s+all))?{_END}", re.I)
# "התשלום בביט או במזומן, לא דרך האתר": payment is taken somewhere else. Only this form: "לא באתר" and "not online" are also
# said about a class or a return ("השיעורים בזום ולא באתר"), and a payment the request asks for is never dropped for them.
_NOT_THROUGH_THE_SITE = re.compile(
    r"(?<![א-ת])ו?לא\s+דרך\s+(?:ה)?(?:אתר|אפליקציה|מערכת)(?![א-ת])(?!\s+(?:של|נפרד|אחר|חיצוני))"
    r"|(?<![a-z])not\s+(?:through|on|via)\s+the\s+(?:site|website|app)(?![a-z])", re.I)
_STILL_PAYS_THERE = re.compile(r"אשראי|סליקה|אונליין|באתר|באפליקציה|פייפאל|מאובטח|דרך\s+(?:ה)?(?:אתר|אפליקציה)|online|paypal|credit|checkout|\bcard", re.I)
_PAY_WORDS = re.compile(r"(?<![א-ת])[ובהלמש]{0,3}(?:תשלום|תשלומים|לשלם|משלם|משלמת|משלמים|ישלם|ישלמו)(?![א-ת])"
                        r"|(?<![a-z])(?:payments?|pay|pays|paying|paid)(?![a-z])", re.I)
_PAID_OFF_SITE = re.compile(r"מזומן|בביט|העברה\s+בנקאית|בהעברה|פייבוקס|צ['׳]ק|בקופה|במקום|בטלפון|טלפונית|במספרה|"
                            r"(?<![a-z])(?:cash|bank\s+transfer|in\s+person|by\s+phone)(?![a-z])", re.I)


_PAYING = re.compile(r"(?<![א-ת])[ובהלמשכ]{0,3}(?:תשלום|תשלומים|שלם|שלמו|משלם|משלמת|משלמים|לשלם|ישלם|ישלמו|תשלם|תשלמו|כרטיס|כרטיסי|אשראי|סליקה|מנוי|מנויים)"
                     r"(?![א-ת])|אפל\s+פיי|(?<![a-z])(?:pay|pays|paid|paying|payments?|card|stripe|checkout|subscriptions?)(?![a-z])", re.I)
# today's way, the old site, or a button or link that takes the money: the refusal is not about what is being built
_NOT_ABOUT_THE_BUILD = re.compile(r"(?<![א-ת])ו?(?:היום|כיום|כרגע|עד\s+עכשיו|כפתור|קישור|לינק|הישן|הקיים|הנוכחי)(?![א-ת])"
                                  r"|(?<![a-z])(?:currently|today|button|link|old|existing)(?![a-z])", re.I)


# another sentence that buys, donates or names the site keeps the payment, whatever word it uses for paying
_BUYING = re.compile(r"(?<![א-ת])[ובהלמשכ]{0,3}(?:קונה|קונים|קונות|לקנות|קנייה|קניה|רוכשים|רוכשות|לרכוש|רכישה|רכישות|תרומה|תרומות|לתרום|תורמים|"
                     r"מקדמה|גובים|גובה|מוכרים|מוכרת|מכירה|נמכר|נמכרים|נמכרת|נמכרות|מהאתר|רוכש|רוכשת|רכישת|עגלה|עגלת|קופה|קניות|סליקה|אונליין|באתר|באפליקציה|פייפאל|paypal)(?![א-ת])"
                     r"|דרך\s+(?:ה)?(?:אתר|אפליקציה)(?![א-ת])|(?<![a-z])(?:buy|buys|bought|purchase\w*|donat\w*|online|paypal)(?![a-z])", re.I)


def _payment_refused(text: str) -> bool:
    """True when the request takes its money elsewhere and says nothing else about paying."""
    if not _NOT_THROUGH_THE_SITE.search(text) or _NOT_ABOUT_THE_BUILD.search(text):
        return False
    return not any(_PAYING.search(s) or _BUYING.search(s) for s in re.split(r"(?<=[.!?;])\s+|\n", text) if not _NOT_THROUGH_THE_SITE.search(s))


_ORDERS_TAKEN = re.compile(r"(?<![א-ת])[ובהל]{0,3}(?:הזמנה|הזמנות|הזמנת|מזמינים|להזמין|משלוח|משלוחים)(?![א-ת])"
                           r"|(?<![a-z])(?:orders?|delivery)(?![a-z])", re.I)


def orders_taken(text: str) -> bool:
    return bool(_ORDERS_TAKEN.search(str(text)))


# one lead: "להוסיף ליד", "ליד שמגיע". "ליד הכניסה" is "next to" and stays out
_ONE_LEAD = re.compile(r"(?<![א-ת])(?:להוסיף|הוספת|נכנס|מנהלת|ניהול|לנהל)\s+ליד(?![א-ת])|(?<![א-ת])ו?ליד(?=\s+(?:ש(?:מגיע|נכנס|נשמר)|נשמר|נכנס|מתקבל)(?![א-ת])|\s*,)")


# in a sales system "ליד" is a lead, except before "ה..." ("ליד הכניסה")
_SALES = re.compile(r"(?<![a-z])crm(?![a-z])|מכירות|(?<![א-ת])ו?[הל]?(?:סוכן|סוכנים|נציג|נציגים)(?![א-ת])", re.I)
_LEAD_WORD = re.compile(r"(?<![א-ת])(?:(?:ו|כש|וכש)?ה)ליד(?![א-ת])|(?<![א-ת])ו?ליד(?![א-ת])(?!\s+ה(?!וא|יא))")


def has_lead(text: str) -> bool:
    low = str(text)
    return bool(_ONE_LEAD.search(low) or (_SALES.search(low) and _LEAD_WORD.search(low)))


def paid_elsewhere(text: str) -> bool:
    """Bookings, orders and registrations are still kept when only their payment is taken elsewhere."""
    low = _own_words(text)
    return bool(_PAY_WORDS.search(low)) and _payment_refused(low)


def _without_refused_payment(sentence: str) -> str:
    """The payment words go only from the clause that the refusal speaks about."""
    parts = re.split(r"([,:;…])", sentence)
    for n in range(0, len(parts), 2):
        if not _NOT_THROUGH_THE_SITE.search(parts[n]):
            continue
        rest = _NOT_THROUGH_THE_SITE.sub(" ", parts[n])
        target = n
        if not _PAY_WORDS.search(parts[n]):
            if rest.strip(" .!?ו") or n < 2:
                continue                        # the refusal is about something else in its clause
            target = n - 2
        said = _NOT_THROUGH_THE_SITE.sub(" ", parts[target])
        only_paying = not _PAY_WORDS.sub(" ", said).strip(" .!?ו")
        if not _PAY_WORDS.search(said) or not (_PAID_OFF_SITE.search(said) or only_paying):
            continue
        if _STILL_PAYS_THERE.search(_NOT_THROUGH_THE_SITE.sub(" ", sentence)):
            continue
        parts[target] = _PAY_WORDS.sub(" ", parts[target])
        parts[n] = _NOT_THROUGH_THE_SITE.sub(" ", parts[n])
    return "".join(parts)


_NEGATED_BEFORE = re.compile(r"(?<![א-ת])ו?(?:בלי|ללא|אין|לא|אל)(?:\s+(?!אבל|אלא|רק)[^\s.,;!?]+){0,2}\s*$")


# A sign-in the customer ASKS for. What they refuse is removed first, list and all ("בלי הרשמה או התחברות"), so a sentence
# about readers who need none does not hide the writers who do.
_SIGN_WORD = (r"(?:[ובהל]{0,3}(?:כניסה\s+עם\s+(?:ה)?(?:סיסמ[א-ת]*|שם\s+משתמש)|אזור\s+אישי|מערכת\s+(?:התחברות|משתמשים)|"
              r"הרשמה|התחברות|התחבר|להתחבר|להירשם|להיכנס|סיסמ[א-ת]*|שם\s+משתמש|חשבון|חשבונות|משתמשים)"
              r"|log[\s\-]?in|sign[\s\-]?(?:in|up)|registration|passwords?|(?:user\s+)?accounts?)")
_SIGN_WAIVED = re.compile(
    r"(?<![א-תa-z])ו?ש?(?:בלי|ללא|אין|לא|without|no|not)\s+"
    r"(?:(?:צורך|שצריך|צריך|צריכה|צריכים|חובה|חייב|חייבים|נדרש|נדרשת|רוצה|רוצים|שום|אף|להם|נכנסים|נכנס|עם|באמצעות|"
    r"need|to|a|an|any|required|the|user)\s+)*"
    rf"{_SIGN_WORD}(?:\s*(?:,\s*)?(?:ו-?|או\s+|or\s+|and\s+)?{_SIGN_WORD})*", re.I)
# "אף אחד לא נכנס בלי סיסמה" makes the password mandatory: it asks for a sign-in, it waives none.
_MANDATORY = re.compile(r"(?<![א-ת])(?:אף\s+אחד\s+לא|אי\s+אפשר|אין\s+(?:כניסה|גישה))(?:\s+[^\s.,;!?]+){0,2}?\s+(?:בלי|ללא)\s+(?:סיסמה|סיסמא|התחברות)")
_SIGN_ASKED = re.compile(
    r"(?<![א-ת])[ושה]{0,2}(?:נכנס|נכנסת|נכנסים|נכנסות|להיכנס|ייכנסו?|יכנסו?|כניסה|מתחבר|מתחברת|מתחברים|להתחבר|התחברו?)"
    r"(?:\s+[^\s.,;!?]+){0,2}?\s+(?:עם|באמצעות|דרך)\s+(?:ה)?(?:שם\s+(?:ה)?משתמש|סיסמה|סיסמא|קוד\s+אישי(?=\s+ל(?:מערכת|אתר|אפליקציה|אזור))|התחברות(?!\s+ל)|חשבון)"
    r"(?!\s+ל(?:בניין|חניה|דלת|שער))"
    r"|שם\s+משתמש\s*(?:ו-?|,\s*)\s*סיסמ"
    r"|(?<![א-ת])ו?(?:עם|כולל|מערכת|מסך|דף|נדרשת|הרשמה\s+ו-?)\s*(?:ה)?התחברות(?![א-ת])(?!\s+(?:ל(?!מערכת|אתר|חשבון|אפליקציה)|בין|פנימית|מחדש|ב))"
    r"|(?<![א-ת])[ובהלש]{0,3}התחברות\s+(?:למערכת|לאתר|לחשבון|לאפליקציה|עם\s+(?:סיסמה|שם\s+משתמש))"
    r"|(?<![א-ת])[ושה]{0,2}(?:להתחבר\s+(?:ל(?:מערכת|אתר|אפליקציה|חשבון)|לפני|כדי)|(?:צריך|צריכים|חייב|חייבים)\s+להתחבר)"
    r"|(?<![א-ת])סיסמ(?:ה|א)\s+(?:משלו|משלה|משלהם|משלהן)|משתמשים\s+רשומים|(?<![א-ת])[ובהל]{0,3}אזור\s+אישי"
    r"|(?<![a-z])(?<!a )(?:log[\s\-]?in|logs\s+in|logging\s+in|sign[\s\-]?in|signs\s+in)(?![a-z])(?!\s+language)|password[\s\-]protected"
    r"|(?<![a-z])(?:their\s+own|with\s+a)\s+passwords?(?![a-z])|username\s+and\s+password", re.I)
_NEGATORS = frozenset("בלי ובלי ללא אין ואין לא ולא שלא אל ואל מבלי מיותר להסיר תסירו no not never nobody without remove skip don't dont doesn't doesnt shouldn't shouldnt won't wont can't cannot איך how".split())
# "... אינה נדרשת": the refusal can follow the words it refuses
_REFUSED_AFTER = re.compile(r"[^.,;:!?]{0,20}?(?<![א-ת])(?:(?:אינה|אינו|אינם|לא)\s+(?:נדרש|נדרשת|נדרשים|צריך|צריכה|חובה)|אופציונלי[א-ת]*|מיותר[א-ת]*)(?![א-ת])"
                            r"|[^.,;:!?]{0,20}?(?<![a-z])(?:optional|unnecessary)(?![a-z])"
                            r"|[^.,;:!?]{0,20}?(?<![a-z])(?:not|isn['’]?t)\s+(?:be\s+)?(?:required|needed|necessary)(?![a-z])", re.I)


def _own_words(text: str) -> str:
    return " ".join(str(text).partition("--- Approved project brief")[0].split())


# a brochure site, or a button or link to some other system
_SOMEONE_ELSES = re.compile(r"תדמית|(?<![א-ת])[ובהל]{0,3}(?:כפתור|קישור|לינק)(?![א-ת])")


def asks_sign_in(text: str) -> bool:
    """A sign-in form that no refusal stands in front of, within its own clause."""
    said = _SIGN_WAIVED.sub(" . ", _MANDATORY.sub(" . כניסה עם סיסמה . ", _own_words(text)))
    for match in _SIGN_ASKED.finditer(said):
        sentence = said[max(said.rfind(c, 0, match.start()) for c in ".!?") + 1:match.start()]
        if _SOMEONE_ELSES.search(sentence):
            continue
        clause = re.split(r"[.,;:!?]|(?<![א-ת])(?:אבל|אלא|רק)(?![א-ת])", said[:match.start()])[-1]
        if (not _NEGATORS.intersection(clause.lower().replace("’", "'").split())
                and not _REFUSED_AFTER.match(said, match.end())):
            return True
    return False


# WHO SIGNS IN (2026-12-28). Sign-in for the public is never removed by a guess: only the plain case in which the owner is the
# sole person who signs in does that. A list of the OTHER people (tenants, patients, learners ...) can never be complete, so
# nothing here names them: any other sign-in word, any "their own", any further act of seeing or entering keeps the sign-in.
# What visitors leave is protected whatever is read here (the contract's platform-private requirement).
_OWNER_HE = r"(?:אני|ה?מנהל(?:ת)?|בעל(?:ת)?\s+העסק)"
_SENT_HE = r"(?:ה(?:הודעות|פניות|לידים|הזמנות|תורים)(?![א-ת])(?:\s+[מב](?:ה)?(?:טופס|אתר)(?![א-ת]))?|אות[םן](?![א-ת]))"
_SENT_EN = r"(?:them|the\s+(?:(?:contact\s+)?form\s+)?(?:messages|leads|enquiries|inquiries|submissions|bookings|orders|reservations))(?![a-z])"
_SENT_AR = r"(?:ال(?:رسائل|طلبات|حجوزات|استفسارات))"
_OWNER_AR = r"(?:(?:[أا]نا|المدير|صاحب\s+العمل)\s+فقط|فقط\s+(?:[أا]نا|المدير))"
_OWNER_ONLY = re.compile("|".join((
    rf"(?<![א-ת])ו?(?:רק\s+)?{_OWNER_HE}\s+(?:(?:יכול|יכולה|אוכל)\s+)?(?:נכנס|נכנסת|אכנס|מתחבר|מתחברת|אתחבר|להיכנס|להתחבר)(?![א-ת])",
    rf"(?<![א-ת])ו?ש?רק\s+{_OWNER_HE}\s+(?:(?:יכול|יכולה|אוכל)\s+)?(?:רואה|אראה|לראות|קורא|קוראת)\s+(?:את\s+)?{_SENT_HE}",
    rf"(?<![א-ת])ו?{_SENT_HE}\s+ש?רק\s+{_OWNER_HE}\s+(?:רואה|אראה|קורא|קוראת)(?![א-ת])",
    r"(?<![a-z])(?:I|the\s+owner|the\s+admin)\s+(?:(?:can|will|may|should)\s+)?(?:log|sign)s?\s*-?\s*in(?![a-z])",
    r"(?<![a-z])only\s+(?:the|our|my)\s+manager\s+(?:(?:can|will|may|should)\s+)?(?:log|sign)s?\s*-?\s*in(?![a-z])",
    rf"(?<![a-z])only\s+(?:I|(?:the|our|my)\s+(?:owner|manager|admin))\s+(?:(?:can|will|may|should)\s+)?(?:see|read)s?\s+{_SENT_EN}",
    rf"(?<![ء-ي])و?{_OWNER_AR}\s+(?:(?:يسجل|[أا]سجل)\s+(?:ال)?دخول|(?:يرى|[أا]رى|يقر[أا]|[أا]قر[أا])\s+{_SENT_AR})",
)), re.I)
# what visitors leave: the request must speak of it, or "only the admin logs in" says nothing about a public form
_CONTACT_PAGE = re.compile(r"טופס|לידים|פניות|הודעות|הזמנות|תורים|(?<![a-z])(?:contact\s+form|leads|messages|enquiries|inquiries|"
                           r"submissions|bookings|orders|reservations)(?![a-z])|نموذج|رسائل|طلبات|حجوزات", re.I)
# the owner's own words around their clause: how they get in, and what they then look at. Nothing else is taken away.
_OWN_TAIL = (r"(?:(?:אחרי|לאחר)\s+(?:התחברות|כניסה)|,?\s{0,4}(?:עם|ב)\s*סיסמת\s+ה?מנהל|(?:עם|ב)\s*סיסמה(?!\s+ל(?!ראות))|למערכת|(?:ו|כדי\s+)?(?:לראות|רואה|קורא|קוראת)\s+(?:את\s+)?"
             rf"{_SENT_HE}|after\s+(?:signing\s+in|logging\s+in|I\s+(?:log|sign)\s+in)|with\s+a\s+password(?!\s+for(?![a-z]))|"
             rf"(?:and|to)\s+(?:see|read)s?\s+{_SENT_EN}|بعد\s+تسجيل\s+الدخول|(?:و|ل)?(?:يرى|[أا]رى|رؤية)\s+{_SENT_AR})")
_TAIL_AFTER = re.compile(rf"\s{{0,4}}{_OWN_TAIL}(?![a-zא-תء-ي])", re.I)
_TAIL_BEFORE = re.compile(rf"(?:after\s+(?:signing|logging)\s+in|אחרי\s+התחברות|بعد\s+تسجيل\s+الدخول)\s*,?\s*$", re.I)
# any of these outside the owner's own clause: another person's sign-in cannot be ruled out
_MAYBE_ANOTHER = re.compile(
    r"(?<![א-ת])[ובהלשמכ]{0,3}(?:התחבר|מתחבר|יתחבר|אתחבר|תתחבר|אכנס|תיכנס|כניסה|נכנס|להיכנס|ייכנס|יכנס|נרשם|נרשמ|להירשם|ירשמ|הרשמ|סיסמ|חשבון|חשבונות|"
    r"משתמש|אזור אישי|רואה|רואים|רואות|יראה|יראו|לראות|שלו(?![א-ת])|שלה(?![א-ת])|שלהם|שלהן|משלו|משלה)"
    r"|(?<![a-z])(?:log[\s\-]?(?:in|on|ged|ging)|sign[\s\-]?(?:in|up|ed|ing)|regist|accounts?|passwords?|members?(?:hip)?|"
    r"sees?(?![a-z])|views?(?![a-z])|their(?![a-z])|his(?![a-z])|her(?![a-z])|own(?![a-z]))"
    r"|دخول|تسجيل|يسجل|حساب|كلمة\s+(?:المرور|السر)|يرى|يرون|الخاص[ةه]?\s+به", re.I)
# somebody is said to be the only one, or to have records of their own: who signs in is then worth one question
_SOME_ONLY = re.compile(
    r"(?<![א-ת])ו?ש?רק(?![א-ת])(?:\s+[^\s.,;:!?]+){0,4}?\s+[ושה]{0,2}(?:נכנס|נכנסת|נכנסים|נכנסות|להיכנס|ייכנס|מתחבר|מתחברת|מתחברים|"
    r"להתחבר|רואה|רואים|רואות|יראה|לראות|קורא|קוראים)(?![א-ת])"
    r"|(?<![a-z])only(?![a-z])(?:\s+[^\s.,;:!?]+){0,4}?\s+(?:logs?|signs?|sees?|reads?|views?)(?![a-z])"
    r"|(?:فقط(?![ء-ي])(?:\s+[^\s.,;:!?،]+){0,3}?\s+|(?<![ء-ي])(?:[أا]نا|المدير)\s+فقط\s+)(?:يرى|[أا]رى|يقر[أا]|يسجل|[أا]سجل|يدخل)"
    r"|(?:(?<![א-ת])(?:רואה|רואים|רואות)(?![א-ת])[^.;:!?]{0,40}?(?<![א-ת])(?:שלו|שלה|שלהם|שלהן)(?![א-ת]))"
    r"|(?<![a-z])(?:sees?|reads?)\s+(?:only\s+)?(?:his|her|their|its)\s+own(?![a-z])", re.I)
_OTHER_SITE = re.compile(r"מתחר|אתר\s+אחר|المنافس|(?<![a-z])(?:competitors?|another\s+(?:site|website)|other\s+(?:site|website)s?)(?![a-z])", re.I)
_ASKING = re.compile(r"^\s*(?:האם|هل(?![ء-ي])|(?:do|does|should|can|is|will)\s)", re.I)


def _plain_owner_clause(sentence: str, match: re.Match) -> str | None:
    """The sentence without the owner's own clause, or None when that clause is a question, refused or about another site."""
    if sentence.rstrip().endswith(("?", "؟")) or _ASKING.match(sentence) or _OTHER_SITE.search(sentence):
        return None
    before = re.split(r"[,،؛]|(?<![א-ת])(?:אבל|אלא)(?![א-ת])|(?<![a-z])but\s", sentence[:match.start()])[-1]
    if _NEGATORS.intersection(before.lower().replace("’", "'").split()):
        return None
    end = match.end()
    for _ in range(4):                                       # bounded: at most "with a password, to see them" and such
        tail = _TAIL_AFTER.match(sentence, end)
        if tail is None:
            break
        end = tail.end()
    return _TAIL_BEFORE.sub(" ", sentence[:match.start()]) + " . " + sentence[end:]


def sign_in_reading(text: str) -> str:
    """'alone': the owner is plainly the only one who signs in. 'unclear': the request limits who sees or enters and another
    person's sign-in cannot be ruled out, so it stays and one question is asked. '': the request says neither."""
    said = _SIGN_WAIVED.sub(" . ", _own_words(text))
    if not _CONTACT_PAGE.search(said):
        return ''
    alone, rest = False, []
    for sentence in re.split(r"(?<=[.!?;؟])\s+", said):
        for _ in range(4):
            match = _OWNER_ONLY.search(sentence)
            if match is None:
                break
            without = _plain_owner_clause(sentence, match)
            if without is None:
                return 'unclear'
            alone, sentence = True, without
        rest.append(sentence)
    others = " ".join(rest)
    if alone:
        return 'unclear' if _MAYBE_ANOTHER.search(others) else 'alone'
    return 'unclear' if _SOME_ONLY.search(said) else ''


def only_the_owner_signs_in(text: str) -> bool:
    """A contact page whose leads only the owner opens: the contract's admin-only management sign-in already covers it, and
    a general sign-in for "all users" would say less about who may read. Not when anyone else may sign in."""
    return sign_in_reading(text) == 'alone'


def waives_sign_in(text: str) -> bool:
    return bool(_SIGN_WAIVED.search(_MANDATORY.sub(" . ", _own_words(text))))


_READERS = re.compile(r"(?<![א-ת])[ובהלמש]{0,3}(?:קוראים|קוראות|קהל|גולשים|מבקרים|הורים|אורחים)(?![א-ת])"
                      r"|(?<![a-z])(?:visitors|readers|public|parents|guests)(?![a-z])", re.I)


def readers_need_no_sign_in(text: str) -> bool:
    """The waiver is said about people who only read or visit. "No sign up" for the staff is not that."""
    return any(waives_sign_in(s) and _READERS.search(s) and not asks_sign_in(s) for s in re.split(r"(?<=[.!?])\s+", _own_words(text)))


# A Hebrew word that stands inside another one ("מפרסם", "מתקשרת", "מנהג"): read as a word, with the letters that can
# stand in front of THIS word (מ is not one of them for these three).
_EXACT_HE = {
    "driver": re.compile(r"(?<![א-ת])(?:[ושהכלב]{0,3}|ו?מה)(?:נהג|נהגים|נהגת|נהגות|נהגי)(?![א-ת])"),
    "server": re.compile(r"(?<![א-ת])ו?(?:מה|[שהב]{0,2})(?:שרת|שרתים|שרתי)(?![א-ת])"),
    "publish": re.compile(r"(?<![א-ת])ו?ש?[לתינ]?(?:פרסם|פרסמו|פרסמי)(?![א-ת])"),
}


def has_exact_word(text: str, kind: str) -> bool:
    return bool(_EXACT_HE[kind].search(" ".join(str(text).split())))


# A shop's orders are not appointments.
_SHOP = re.compile(r"(?<![א-ת])[ובהלמש]{0,3}(?:חנות|חנויות|מוצרים|משלוח|משלוחים|קניות|עגלה|עגלת)(?![א-ת])"
                   r"|(?<![a-z])(?:shop|store|cart)(?![a-z])", re.I)


# a business that is booked keeps its bookings beside the shop
_BOOKABLE = re.compile(r"(?<![א-ת])[ובהלמש]{0,3}(?:טיפול|טיפולים|קליניקה|קוסמטיק[א-ת]*|מספרה|צימר|צימרים|מלון|חדר|חדרים|שולחן|"
                       r"שולחנות|שיעור|שיעורים|סטודיו|השכרה|השכרת)(?![א-ת])"
                       r"|(?<![a-z])(?:salon|hotel|rooms?|tables?|lessons?|rentals?|treatments?)(?![a-z])", re.I)


def shop_orders(text: str) -> bool:
    """True for a shop whose request names nothing that is booked: its "הזמנות" are orders."""
    from .vocabulary import BOOKING_WORDS, has_any
    return bool(_SHOP.search(str(text))) and not (_BOOKABLE.search(str(text)) or has_any(str(text), BOOKING_WORDS))


_TECHNICIAN = re.compile(r"טכנאי|(?<![a-z])technicians?(?![a-z])", re.I)
_WORK = re.compile(r"קריאה|קריאות|קריאת|שיבוץ|סטטוס|מעדכן|(?<![a-z])(?:tickets?|work\s+orders?|assign\w*|status)(?![a-z])", re.I)


def technician_works(text: str) -> bool:
    """A technician who works IN the product (calls, statuses), not a technician's own page."""
    return bool(_TECHNICIAN.search(str(text)) and _WORK.search(str(text)))


# A form on which a visitor leaves a phone or an address. The business showing its own is no form.
_LEFT_DETAILS = r"(?:(?:את\s+)?(?:ה)?(?:פרטים|פרטי\s+קשר|(?:(?:שם|טלפון|נייד|מייל|אימייל)\s*(?:,|ו)\s*){0,3}(?:טלפון|נייד|מייל|אימייל)))(?![א-ת])"
_FORM_WORDS = r"(?:יצירת|קשר|קצר|פשוט|פנייה|פניה|עם|להשארת|שבו|משאירים|שדה|שדות|שם|מלא)"
_LEAD_FORM = re.compile(
    rf"(?<![א-ת])[ובהל]{{0,3}}טופס(?:\s*(?:,|:)?\s*ו?{_FORM_WORDS}){{0,5}}?\s*[,:]?\s*(?<![א-ת])ו?(?:ה)?(?:טלפון|נייד|מייל|אימייל)(?![א-ת])"
    rf"|(?<![א-ת])[ושה]{{0,2}}(?:משאיר|משאירה|משאירים|ישאיר|ישאירו|תשאירו|להשאיר|השאירו|ממלאים|ימלאו)\s+{_LEFT_DETAILS}")


def lead_form(text: str) -> bool:
    """A visitor's phone or address left on a form. Not one that is refused, and not the details of a booking: a booking
    product already keeps them with the booking."""
    from .vocabulary import BOOKING_WORDS, has_any
    low = " ".join(str(text).split())
    if has_any(low, BOOKING_WORDS):
        return False
    return any(not _NEGATED_BEFORE.search(low[max(0, m.start() - 40):m.start()]) for m in _LEAD_FORM.finditer(low))


_MUST_KEEP = re.compile(r"(?<![א-ת])ו?ש?י?יישמרו?(?![א-ת])(?!\s+בסוד)")
_KEPT_LOOK = re.compile(r"(?:עיצוב|סגנון|צבע|צבעים|אופי|מראה|פורמט|מבנה|סוד|פרטיות|(?<![א-ת])(?:לא|בלי))(?:\s+[^\s.,;!?]+){0,2}\s*$")


def must_be_kept(text: str) -> bool:
    """"ושיישמר": what people write is kept. A design or a colour that stays, and "לא יישמר", are not that."""
    low = " ".join(str(text).split())
    return any(not _KEPT_LOOK.search(low[max(0, m.start() - 40):m.start()]) for m in _MUST_KEEP.finditer(low))


def without_non_requests(prompt: str) -> str:
    """The request without the exact forms above, line by line. The server's brief block and what follows it stay."""
    head, marker, block = str(prompt).partition("--- Approved project brief")
    # a game request says so outside its "use ..." sentences: those alone never make it one
    game = any(_GAME.search(s) for s in re.split(r"(?<=[.!?;])\s+|\n", head) if not _USE.search(s))
    refused = _payment_refused(head)
    # "do not send SMS" beside a requested e-mail: cutting the only sending verb would drop the e-mail with it
    nothing_else = not _CHANNEL.search(_NOT_SENDING.sub(" ", head))
    return "\n".join(_cut_refusals(_cut_line(line, game), refused, nothing_else) for line in head.split("\n")) + marker + block


_CONDITION = re.compile(r"(?<![א-ת])ו?(?:ב?שבת|ב?חג|ב?לילה|בלילות|אחרי|לפני|אם|למי|מי\s+ש|כש[א-ת]*|כאשר)(?![א-ת])"
                        r"|(?<![a-z])(?:night|weekends?|after|before|when|if)(?![a-z])", re.I)


_CHANNEL = re.compile(r"מייל|sms|סמס|וואטסאפ|ווטסאפ|תזכור|אישור|(?<![a-z])(?:e-?mails?|sms|whatsapp|reminders?|confirmations?)(?![a-z])", re.I)


def _cut_not_sending(sentence: str) -> str:
    def cut(match):
        before = sentence[:match.start()].strip()
        opens = not before or re.search(r"(?:[,;:]|(?<![א-ת])(?:אבל|רק)|(?<![a-z])(?:and|but))$", before)
        return " " if opens and not _CONDITION.search(sentence) else match.group()
    return _NOT_SENDING.sub(cut, sentence)


def _cut_refusals(line: str, payment_refused: bool, sends_nothing_else: bool) -> str:
    parts = re.split(r"(?<=[.!?;])(\s+)", line)
    for n in range(0, len(parts), 2):
        if sends_nothing_else:
            parts[n] = _cut_not_sending(parts[n])
        if payment_refused:
            parts[n] = _without_refused_payment(parts[n])
    return "".join(parts)
