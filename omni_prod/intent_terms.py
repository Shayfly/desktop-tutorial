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

__all__ = ["has_term", "mobile_intent", "ai_agent_intent", "map_intent", "without_screen_words", "without_machine_memory",
           "MOBILE_APP_PHRASE"]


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


# The explicit "<kind> app" phrases the planner treats as mobile. Intake (intake/families.py) keeps its own,
# narrower rule on purpose: a web request that mentions a phone app must stay a web request there.
MOBILE_APP_PHRASE = (
    r"(?<![a-z0-9])(?:mobile|native|smartphone|phone|iphone|ipad|ios|android|flutter|react[\s\-]+native)"
    r"[\s\-]+app(?:lication)?s?(?![a-z0-9])"
    r"|אפליקציה (?:לנייד|לטלפון|לסמארטפון|לאייפון|לאנדרואיד|סלולרית)|אפליקצי[הת] מובייל"
)
_MOBILE_APP_PHRASE = re.compile(MOBILE_APP_PHRASE)

# 2026-12-23 (the owner's game brief, locked on "a capability has no price"): words that describe the SCREEN the product runs
# on are no request for a native app. A browser is never one; "devices", "controls", "friendly" describe a screen too, unless
# the same sentence speaks of an app ("an app for mobile devices").
_PHONE = r"(?:mobile|smartphone|phone|android|ios|iphone|ipad)"
_BROWSER = re.compile(
    rf"(?<![a-z0-9]){_PHONE}(?:(?:\s*(?:,|/|&|and|or)\s*)(?:desktop|{_PHONE}))*[\s\-]+(?:(?:web[\s\-]+)?browsers?(?![a-z0-9])(?!\s+(?:app|that)(?![a-z]))|web(?![a-z0-9]))"
    rf"|(?<![a-z0-9])browsers?\s+(?:on|for|of)\s+(?:a\s+|the\s+)?{_PHONE}(?:s|\s+devices?|\s+phones?)?(?![a-z0-9])"
    r"|(?<![a-z0-9])desktop[\s\-]+(?:web[\s\-]+)?browsers?(?![a-z0-9])"
    r"|(?<![a-z0-9])mobile[\s\-]+(?:friendly|first|responsive)(?![a-z0-9])"
    r"|(?:(?<![א-ת])ו?בה?דפדפ[ןנ]|דפדפנ(?:ים|י))\s+(?:של\s+)?[בהלה]{0,2}(?:מובייל|אנדרואיד|נייד|אייפון)")
_SCREEN = re.compile(
    r"(?<![a-z0-9])mobile[\s\-]+(?:screens?|view|layout|controls?|resolutions?)(?![a-z0-9])"
    r"|(?<![a-z0-9])(?:on|across)\s+(?:(?:all|any|both)\s+)?mobile\s+(?:devices?|phones?)(?![a-z0-9])"
    r"|(?<![a-z0-9])(?:on|both)\s+mobile(?![\s\-]*[a-z0-9])"
    r"|(?<![a-z0-9])(?:mobile\s*(?:and|&|/|\+)\s*desktop|desktop\s*(?:and|&|/|\+)\s*mobile)(?![a-z0-9])"
    r"|[בו]{1,2}מובייל\s+ו(?:ב?מחשב|ב?דסקטופ)|(?:מחשב|דסקטופ)\s+ו[ב]?מובייל")
_APP_WORD = re.compile(r"(?<![a-z0-9])app(?:lication)?s?(?![a-z0-9])|אפליקצי")
_SENTENCE = re.compile(r"(?<=[.!?;•])\s+|\n+")


def without_screen_words(text: str) -> str:
    """The text without the words that only say which screens and browsers the product runs on."""
    out = []
    for sentence in _SENTENCE.split(str(text).lower()):
        sentence = _BROWSER.sub(" ", sentence)
        out.append(sentence if _APP_WORD.search(sentence) else _SCREEN.sub(" ", sentence))
    return " ".join(out)


def mobile_intent(text: str) -> bool:
    """True only for an explicit native-mobile request.

    Owner decision 2026-12-07: the bare word "app" / Hebrew "אפליקציה" no longer adds an
    Android target. It used to, and a Hebrew-letters web app for first graders was blocked
    on "Android source target" the customer never asked for. Explicit words only:
    android / ios / iphone / ipad / mobile, Hebrew "אנדרואיד" / "מובייל", an app store, or an
    explicit "<kind> app" phrase (MOBILE_APP_PHRASE: "אפליקציה לנייד", "smartphone app",
    "native app", "Flutter app" ...). Intake classification does not use these.
    """
    low = " ".join(without_screen_words(text).split())
    if _MOBILE_APP_PHRASE.search(low):
        return True
    return has_term(low, "android", "ios", "iphone", "ipad", "mobile", "app store", "play store",
                    "אנדרואיד", "מובייל", "חנות אפליקציות")


# Human roles that use the word "agent" ("travel-agent users", "real estate agents").
_HUMAN_AGENT = re.compile(
    r"(?<![a-z0-9])(travel|real[\s\-]+estate|estate|insurance|sales|support|service|booking|ticket(?:ing)?|"
    r"leasing|rental|shipping|customs|border|field|call[\s\-]+center|helpdesk|help[\s\-]+desk)[\s\-]+agents?(?![a-z0-9])")


# An instruction to whoever builds ("use ... development agents to produce high-quality game assets") names OUR tools, not
# what the product is. Only the agent words are cut, only from the part that says what to use, and only in a sentence that
# opens by telling us to use something for making the deliverable (or names coding agents) and serves nobody by name.
# Everything else stays: a visible "no price yet" is better than silently dropping what was asked.
_TO_USE = re.compile(
    r"^\W*(?:(?:please|also|you\s+(?:may|can|should)|feel\s+free\s+to)\s+)*(?:use|using|leverage|utili[sz]e|harness|employ)(?![a-z])"
    r"|^\W*(?:(?:אפשר|מותר|תוכלו|כדאי)\s+)?(?:ל?השתמש|תשתמש|השתמשו|היעזר|תיעזר|להיעזר)")
_FOR_THE_DELIVERABLE = re.compile(
    r"(?<![a-z])to\s+(?:help\s+)?(?:produce|create|generate|build|develop|design|make|craft|deliver|achieve|ensure)\s+"
    r"(?:(?!for\s)[\w\-]+[\s,]+){0,4}?(?:assets?|art|artwork|graphics|visuals?|animations?|sprites?|quality)(?![a-z])"
    r"|(?<![a-z])to\s+(?:help\s+)?(?:produce|create|build|develop|design)\s+(?:the|this)\s+(?:game|site|website|app|product)(?![a-z])"
    r"|(?:כדי|על\s+מנת|בשביל)\s+ל(?:ייצר|יצור|הפיק|בנות|עצב|פתח)\s+(?:את\s+)?(?:ה)?"
    r"(?:נכסים|גרפיקה|אנימציות|איורים|משחק|אתר|אפליקציה|קוד)")
_BUILDERS_AGENTS = re.compile(r"(?<![a-z])(?:development|developer|coding|dev)\s+agents?(?![a-z])|סוכני\s+(?:פיתוח|קוד)")
_AGENT_WORDS = re.compile(r"(?<![a-z])(?:(?:ai|autonomous|development|developer|coding|dev)[\s\-]+)*(?:agents?|agentic)(?![a-z])"
                          r"|סוכ(?:ן|ני)\s+(?:ai|פיתוח|קוד)", re.I)
_SERVES_SOMEONE = re.compile(r"(?<![a-z])(?:customers?|clients?|users?|visitors?)(?![a-z])|לקוח|משתמש|מבקרים")


def _without_builder_tools(sentence: str) -> str:
    if not _TO_USE.search(sentence) or _SERVES_SOMEONE.search(sentence):
        return sentence
    purpose = _FOR_THE_DELIVERABLE.search(sentence)
    if purpose:
        return _AGENT_WORDS.sub(" ", sentence[:purpose.start()]) + sentence[purpose.start():]
    return _BUILDERS_AGENTS.sub(" ", sentence)


# "Efficient memory management" is how the program treats the machine's memory, not an agent that remembers -- unless the
# same sentence says what is remembered.
_MACHINE_MEMORY = re.compile(
    r"(?<![a-z])(?:(?:gpu|ram|video|heap)\s+)?memory[\s\-]+"
    r"(?:management|usage|use|footprint|leaks?|consumption|allocation|optimi[sz]ation|efficiency)(?![a-z])"
    r"|(?<![a-z])(?:low|efficient|optimi[sz]ed)[\s\-]+memory(?![a-z])"
    r"|ניהול\s+(?:ה)?זיכרון|צריכת\s+(?:ה)?זיכרון|שימוש\s+(?:יעיל|חסכוני)\s+בזיכרון")
_REMEMBERS = re.compile(
    r"(?<![a-z])(?:sessions?|conversations?|chats?|remembers?|previous|past|history|long[\s\-]+term|agent\s+memory)(?![a-z])"
    r"|שיחות|שיחה|קודמ|היסטוריה|זוכר")


def without_machine_memory(text: str) -> str:
    return " ".join(s if _REMEMBERS.search(s) else _MACHINE_MEMORY.sub(" ", s) for s in _SENTENCE.split(str(text).lower()))


# A game's own maps (a screen the player picks a world on) and a site's map are no maps integration. In a game, "map" is the
# game's own unless the request also speaks of the real world.
_DRAWN_MAP = re.compile(
    r"(?<![a-z])(?:(?:world|level|stage|chapter|zone|mission|quest)[\s\-]+(?:selection|select)|selection|select|level|stage|"
    r"over[\s\-]*world|mini|treasure|site|road|heat|texture|tile|normal|mind|bit)[\s\-]*maps?(?![a-z])"
    r"|(?<![a-z])maps?[\s\-]+(?:selection|select)(?:[\s\-]+screen)?(?![a-z])"
    r"|(?<![a-z])maps?\s+of\s+(?:the\s+)?(?:levels?|stages?|worlds|game)(?![a-z])"
    r"|מפ(?:ה|ת)\s+(?:ה)?(?:עולם|עולמות|שלבים|משחק|בחירה|בחירת|אתר|אוצר)")
_REAL_WORLD = re.compile(
    r"(?<![a-z])(?:gps|google\s+maps?|mapbox|openstreetmap|geo[\s\-]*location|location|address|directions|navigat\w+|waze|"
    r"real[\s\-]+(?:world|city|map|location|place)s?|branch(?:es)?|find\s+us|located|city|cities|town|neighbou?rhoods?|"
    r"streets?|residents)(?![a-z])|(?<![א-ת])[בלמהו]{0,3}(?:עיר|שכונה|שכונות|רחוב|רחובות)(?![א-ת])|מיקום|סניפ|סניף|להגיע|ניווט|כתובת|הגעה|גוגל\s+מפ")


def map_intent(text: str) -> bool:
    """A real map of real places, not a screen the product draws. Read sentence by sentence (and line by line): a sentence
    that names a real place keeps its map, whatever kind it is called."""
    from .intake.families import is_game_request
    game = is_game_request(" ".join(str(text).split()))
    for sentence in _SENTENCE.split(str(text).lower()):
        if _REAL_WORLD.search(sentence) and has_term(sentence, "gps", "map", "maps", "מפה", "מפות"):
            return True
        if not game and has_term(_DRAWN_MAP.sub(" ", sentence), "gps", "map", "maps", "מפה", "מפות"):
            return True
    return False


def ai_agent_intent(text: str) -> bool:
    """AI-agent product intent: not a human job title that contains 'agent', and not the agents we are told to build with."""
    low = " ".join(" ".join(_without_builder_tools(s) for s in _SENTENCE.split(str(text).lower())).split())
    if has_term(low, "ai agent", "ai assistant", "voice assistant", "virtual assistant", "assistant bot", "agentic", "autonomous agent", "chatbot",
                "סוכן ai", "עוזר ai"):
        return True
    return has_term(_HUMAN_AGENT.sub(" ", low), "agent")
