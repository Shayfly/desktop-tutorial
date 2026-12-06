"""The language of the whole conversation: the language the customer WROTE (owner 2026-12-06, live production).

Root cause of "Arabic, then Hebrew mid-message" and "English chat, Hebrew cards": the turn took the language from the screen's
language picker (default Hebrew) before it looked at the customer's words, and the text-only fallback `interpreter.language_of`
counted Arabic as Hebrew. The conversation language is now read from the customer's own first request (script: Hebrew, Arabic or
Latin), is sticky: a later message in another script (an English phrase inside a Hebrew request) never flips it, because a conversation
that changes language mid-way is the bug. The picker is only the fallback when the customer has written no letters yet."""
from __future__ import annotations

import re

LANGS = ('he', 'ar', 'en')
_SCRIPT = {'he': re.compile(r'[֐-׿]'), 'ar': re.compile(r'[؀-ۿݐ-ݿ]'), 'en': re.compile(r'[A-Za-z]')}


def _counts(text: str) -> dict[str, int]:
    return {k: len(rx.findall(text or '')) for k, rx in _SCRIPT.items()}


def of_text(text: str) -> tuple[str | None, int, float]:
    """(language, letters in it, its share of all the letters), or (None, 0, 0.0) when the text has no letters."""
    c = _counts(text)
    total = sum(c.values())
    if not total:
        return None, 0, 0.0
    best = max(c, key=lambda k: (c[k], k == 'he'))
    return best, c[best], c[best] / total


def resolve(first_request: str | None, message: str | None, fallback: str | None = None) -> str:
    """The conversation's language: that of the first request (or of this message while there is no request yet); with no
    letters anywhere, `fallback` (the picker) when it is one of the three, else Hebrew."""
    base, _, _ = of_text(first_request or '')
    if base is None:
        base, _, _ = of_text(message or '')
    if base:
        return base
    return fallback if fallback in LANGS else 'he'
