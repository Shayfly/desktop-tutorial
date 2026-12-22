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


# The explicit "<kind> app" phrases the planner treats as mobile. Intake (intake/families.py) keeps its own,
# narrower rule on purpose: a web request that mentions a phone app must stay a web request there.
MOBILE_APP_PHRASE = (
    r"(?<![a-z0-9])(?:mobile|native|smartphone|phone|iphone|ipad|ios|android|flutter|react[\s\-]+native)"
    r"[\s\-]+app(?:lication)?s?(?![a-z0-9])"
    r"|אפליקציה (?:לנייד|לטלפון|לסמארטפון|לאייפון|לאנדרואיד|סלולרית)|אפליקצי[הת] מובייל"
)
_MOBILE_APP_PHRASE = re.compile(MOBILE_APP_PHRASE)


def mobile_intent(text: str) -> bool:
    """True only for an explicit native-mobile request.

    Owner decision 2026-12-07: the bare word "app" / Hebrew "אפליקציה" no longer adds an
    Android target. It used to, and a Hebrew-letters web app for first graders was blocked
    on "Android source target" the customer never asked for. Explicit words only:
    android / ios / iphone / ipad / mobile, Hebrew "אנדרואיד" / "מובייל", an app store, or an
    explicit "<kind> app" phrase (MOBILE_APP_PHRASE: "אפליקציה לנייד", "smartphone app",
    "native app", "Flutter app" ...). Intake classification does not use these.
    """
    low = " ".join(str(text).lower().split())
    if _MOBILE_APP_PHRASE.search(low):
        return True
    return has_term(low, "android", "ios", "iphone", "ipad", "mobile", "app store", "play store",
                    "אנדרואיד", "מובייל", "חנות אפליקציות")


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
