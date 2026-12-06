"""The language of the whole conversation: the language the customer WROTE (owner 2026-12-06, live production).

Root cause of "Arabic, then Hebrew mid-message" and "English chat, Hebrew cards": the turn took the language from the screen's
language picker (default Hebrew) before it looked at the customer's words, and the text-only fallback `interpreter.language_of`
counted Arabic as Hebrew. The conversation language is now read from the customer's own first request (script: Hebrew, Arabic or
Latin), is sticky: a later message in another script (an English phrase inside a Hebrew request) never flips it, because a conversation
that changes language mid-way is the bug. The picker is only the fallback when the customer has written no letters yet.

Review 2026-12-06 (B1): the script with the MOST letters is not the language: a Hebrew brief with an e-mail, a URL, an @handle or an
English brand name ("אתר לחברת TechNova Solutions ... info@technovasolutions.com") has more Latin letters than Hebrew ones. Addresses,
handles and code are removed before counting, and Hebrew or Arabic wins from 8 letters of its own when they are at least half as many as the Latin ones (a quoted Hebrew name in an English brief does not make it Hebrew); otherwise the larger script wins.
The language is kept per conversation on the customer's messages (`conv_lang`), so it is not read again from a prompt that grows with
platform lines, and an explicit choice of the customer (the picker) is stored the same way and wins from then on."""
from __future__ import annotations

import re

LANGS = ('he', 'ar', 'en')
_SCRIPT = {'he': re.compile(r'[֐-׿]'), 'ar': re.compile(r'[؀-ۿݐ-ݿ]'), 'en': re.compile(r'[A-Za-z]')}
MIN_OWN_LETTERS = 8          # letters of its own script from which Hebrew or Arabic can be the language of a text that also holds Latin
# what is not the customer's language even when written in Latin letters: a URL, an e-mail, an @handle, code in back-ticks or tags
_NOT_PROSE = re.compile(r'https?://\S+|www\.\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?<![\w])@[\w.]+|`[^`]*`|<[^>]*>')


# a name is not the language either (review 2026-12-06, S1): text inside quotes, a Latin word that starts with a capital letter and a Latin
# token that holds a digit are brand and model names ("Barber Shop Kings Cuts", "iPhone 15 Pro Max", "S24"); they are removed before counting
_QUOTED = re.compile(r'(?<!\w)"[^"\n]*"(?!\w)|“[^”\n]*”|«[^»\n]*»|(?<!\w)״[^״\n]*״(?!\w)|(?<!\w)\'[^\'\n]{1,80}\'(?!\w)')
_NAME = re.compile(r'(?<![A-Za-z])[A-Z][A-Za-z]*|[A-Za-z0-9_-]*\d[A-Za-z0-9_-]*')


def _count(text: str) -> dict[str, int]:
    return {k: len(rx.findall(text)) for k, rx in _SCRIPT.items()}


def _counts(text: str) -> dict[str, int]:
    text = _NOT_PROSE.sub(' ', text or '')
    c = _count(_NAME.sub(' ', _QUOTED.sub(' ', text)))
    # nothing left to count ("Hello", "TechNova"): the plain count of the text, names included
    return c if sum(c.values()) else _count(text)


def of_text(text: str) -> tuple[str | None, int, float]:
    """(language, letters in it, its share of all the letters), or (None, 0, 0.0) when the text has no letters."""
    c = _counts(text)
    total = sum(c.values())
    if not total:
        return None, 0, 0.0
    own = max(c['he'], c['ar'])
    if own >= MIN_OWN_LETTERS and own * 2 >= c['en']:      # Hebrew or Arabic wins when it is a real share of the text, not a quoted name
        best = 'he' if c['he'] >= c['ar'] else 'ar'
    else:                                                    # otherwise the script with the most letters (ties: Hebrew, Arabic, Latin)
        best = max(('he', 'ar', 'en'), key=lambda k: (c[k], k == 'he', k == 'ar'))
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


def of_conversation(messages, message: str | None = None, explicit: str | None = None) -> str:
    """The language of a stored conversation. Order: the customer's explicit choice (this call), else the last language stored on one
    of the customer's messages (`conv_lang`: the first request's, or an earlier explicit choice), else the first customer message,
    else this message. Never the brief's prompt: that grows with the platform's own Hebrew lines."""
    if explicit in LANGS:
        return explicit
    for m in reversed(list(messages or [])):
        stored = (m.get('interpretation') or {}).get('conv_lang')
        if stored in LANGS:
            return stored
    first = next((m.get('content') for m in messages or [] if m.get('role') == 'customer' and (m.get('content') or '').strip()), None)
    return resolve(first, message, None)
