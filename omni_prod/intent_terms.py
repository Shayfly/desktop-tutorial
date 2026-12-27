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


def without_non_requests(prompt: str) -> str:
    """The request without the exact forms above, line by line. The server's brief block and what follows it stay."""
    head, marker, block = str(prompt).partition("--- Approved project brief")
    # a game request says so outside its "use ..." sentences: those alone never make it one
    game = any(_GAME.search(s) for s in re.split(r"(?<=[.!?;])\s+|\n", head) if not _USE.search(s))
    return "\n".join(_cut_line(line, game) for line in head.split("\n")) + marker + block
