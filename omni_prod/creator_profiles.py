"""A profile per account (migration 054; the owner 2026-11-29): the customer's name, language and business, so the system
knows who it is talking to.

Rules, each with its test (tests/test_creator_profiles.py):
  * a profile belongs to one account and is read and written only through that account's id, which the route takes from
    the session and never from the request (no method here accepts another id from a caller);
  * no row means "no name given yet": nothing is invented, `get` returns None and the screen asks once;
  * every value is validated and a bad one raises ProfileError (-> 422) naming the field. No value is replaced by a default,
    cut to fit or ignored: a name of 81 characters is refused, not shortened;
  * the database repeats the same limits as CHECK constraints (infra/postgres/054_creator_profiles.sql), so a writer that
    skips this module is stopped by the table;
  * code that runs before migration 054 is applied (a release reaches the API before the worker's deploy migrates the
    database) never answers 500: a missing table raises ProfileNotReady, sign-in and GET /api/v28/me go on with
    `profile_ready: false` (logged once per process), and the profile routes answer 503 naming the migration. The repository
    precedent: investor_app._conversation_store ("missing schema is a known, explained state, never a server error").
"""
from __future__ import annotations

import logging
import threading
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

LANGS = ('he', 'en', 'ar')
DISPLAY_NAME_MAX = 80
BUSINESS_NAME_MAX = 120
_JOINERS_MAX = 8
_MARKS_MAX = 4
# Characters that are letters or symbols by category but draw nothing. Source: their names in the Unicode character
# database (unicodedata.name): Braille pattern BLANK, musical symbol NULL notehead, Egyptian hieroglyph FULL/HALF BLANK,
# ideographic HALF FILL SPACE, and the Hangul fillers.
_BLANKS = frozenset('\u2800\U0001d159\U00013441\U00013442\u303f\u3164\u115f\u1160\uffa0')
# Default_Ignorable_Code_Point (Unicode DerivedCoreProperties.txt, including the unassigned ones), as code point ranges.
_DEFAULT_IGNORABLE = ((0xAD, 0xAD), (0x34F, 0x34F), (0x61C, 0x61C), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F),
                      (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
                      (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
_VARIATION_SELECTORS_TEXT_EMOJI = ('\ufe0e', '\ufe0f')
_JOINERS = ('\u200c', '\u200d')          # ZWNJ, ZWJ: the only invisible format characters a name may hold


class ProfileError(ValueError):
    """A value the profile refuses. `field` names it; str(error) is safe to show the customer."""

    def __init__(self, field: str, message: str):
        super().__init__(f'{field}: {message}')
        self.field = field


MIGRATION = '054_creator_profiles'


class ProfileNotReady(RuntimeError):
    """The creator_profiles table is not in this database yet (migration 054 pending). Never a 500: see the module notes."""

    def __init__(self):
        super().__init__(f'the profile is not installed on this server yet (database migration {MIGRATION} pending)')
        self.migration = MIGRATION


@dataclass(frozen=True)
class Profile:
    account_id: str
    display_name: str
    preferred_lang: str | None
    business_name: str | None
    created_at: str
    updated_at: str

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop('account_id')          # the caller knows its own id; the profile body never repeats it
        return d


def _is_default_ignorable(c: str) -> bool:
    cp = ord(c)
    return any(lo <= cp <= hi for lo, hi in _DEFAULT_IGNORABLE)


def _draws(c: str) -> bool:
    """A character that draws something: a letter, number, symbol or punctuation mark that is not blank-looking."""
    return unicodedata.category(c)[0] in 'LNSP' and c not in _BLANKS and not _is_default_ignorable(c)


def _text(field: str, value, *, maximum: int) -> str:
    if not isinstance(value, str):
        raise ProfileError(field, 'must be text')
    # whitespace runs become one space, so "  Noa   Levi " and "Noa Levi" are the same name and the CHECK (btrim) holds
    text = ' '.join(unicodedata.normalize('NFC', value).split())
    if not text:
        raise ProfileError(field, 'is required' if field == 'display_name' else 'must not be empty (send null to clear it)')
    if len(text) > maximum:
        raise ProfileError(field, f'is too long ({len(text)} characters, at most {maximum})')
    bad = next((c for c in text if unicodedata.category(c) in ('Cc', 'Cs', 'Co')), None)
    if bad is not None:
        raise ProfileError(field, 'contains a control character')
    # Invisible characters, in four rules (each with a test and a control, tests/test_creator_profiles.py).
    # (1) Format characters (category Cf: zero-width space, bidi overrides and isolates, BOM, word joiner, soft hyphen, ALM,
    #     LRM/RLM, tag characters...) are refused, except ZWNJ and ZWJ, which real names need (Persian/Arabic-script words,
    #     emoji sequences). Those two never touch each other, never start or end a word, and are capped at _JOINERS_MAX.
    # (2) Every other Default_Ignorable_Code_Point (_DEFAULT_IGNORABLE, Unicode DerivedCoreProperties, assigned or not: CGJ,
    #     Hangul fillers, variation selectors, U+2065, U+FFF0..., U+E0100..) is refused, except ONE variation selector 15/16
    #     directly after a visible character (the text/emoji presentation of "heart" or "keycap").
    # (3) A run of combining marks (Mn/Me) is capped at _MARKS_MAX per base (ZWJ/ZWNJ between marks do not reset the count; an unassigned code point counts as a mark), so a name cannot hide a letter under a pile.
    # (4) EVERY word (the greeting shows the first one alone) holds a character that draws something: a letter, number,
    #     symbol or punctuation mark (L*, N*, S*, P*) that is not one of the blank-looking ones in _BLANKS.
    # Known limit (decided with the review of #665): the England/Scotland/Wales flags are tag sequences and are refused.
    for i, c in enumerate(text):
        if unicodedata.category(c) == 'Cf' and c not in _JOINERS:
            raise ProfileError(field, 'contains an invisible formatting character')
        if c in _VARIATION_SELECTORS_TEXT_EMOJI:
            if i == 0 or not _draws(text[i - 1]):
                raise ProfileError(field, 'contains an invisible formatting character')
        elif _is_default_ignorable(c) and c not in _JOINERS:
            raise ProfileError(field, 'contains an invisible formatting character')
    if sum(c in _JOINERS for c in text) > _JOINERS_MAX or any(a in _JOINERS and b in _JOINERS for a, b in zip(text, text[1:])):
        raise ProfileError(field, 'contains too many joiner characters')
    run = 0
    for c in text:
        if unicodedata.category(c) in ('Mn', 'Me', 'Cn'):
            # an unassigned code point (Cn) counts as a mark: U+0897 and U+1ACF.. are marks in a newer Unicode (the browser's) than this interpreter's,
            # so they neither reset the run nor go uncounted (cost: more than _MARKS_MAX unassigned characters in a row, e.g. brand-new emoji, are refused)
            run += 1
        elif c not in _JOINERS:      # ZWJ/ZWNJ pass through the count: they do not start a fresh run of marks on the same base
            run = 0
        if run > _MARKS_MAX:
            raise ProfileError(field, f'has more than {_MARKS_MAX} combining marks on one character')
    for word in text.split(' '):
        if word[0] in _JOINERS or word[-1] in _JOINERS:
            raise ProfileError(field, 'has a joiner character at the start or end of a word')
        if not any(_draws(c) for c in word):
            raise ProfileError(field, 'contains an invisible formatting character' if all(unicodedata.category(c) == 'Cf' for c in word)
                               else 'every word must contain a visible letter, number, symbol or punctuation mark')
    return text


def validate(*, display_name, preferred_lang, business_name) -> tuple[str, str | None, str | None]:
    """The three values as they will be stored, or ProfileError. `preferred_lang` and `business_name` are None or valid."""
    name = _text('display_name', display_name, maximum=DISPLAY_NAME_MAX)
    lang = None
    if preferred_lang is not None:
        if not isinstance(preferred_lang, str) or preferred_lang not in LANGS:
            raise ProfileError('preferred_lang', f'must be one of {", ".join(LANGS)} or null')
        lang = preferred_lang
    business = None if business_name is None else _text('business_name', business_name, maximum=BUSINESS_NAME_MAX)
    return name, lang, business


def first_name(display_name: str) -> str:
    """The word a greeting uses: the first of the display name. The server never guesses a name; this only splits one."""
    return display_name.split(' ', 1)[0]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryProfileRepository:
    """Development and test persistence (OMNI_CREATOR_PERSISTENCE=memory), the same contract as PostgresProfileRepository."""

    def __init__(self):
        self._rows: dict[str, Profile] = {}
        self._lock = threading.Lock()

    def get(self, account_id: str) -> Profile | None:
        with self._lock:
            return self._rows.get(account_id)

    def upsert(self, account_id: str, *, display_name: str, preferred_lang: str | None, business_name: str | None) -> Profile:
        with self._lock:
            old = self._rows.get(account_id)
            now = _now()
            row = Profile(account_id, display_name, preferred_lang, business_name, old.created_at if old else now, now)
            self._rows[account_id] = row
            return row


class PostgresProfileRepository:
    def __init__(self, pool):
        self._pool = pool

    @staticmethod
    def _profile(row) -> Profile:
        iso = lambda v: v.isoformat() if hasattr(v, 'isoformat') else str(v)
        return Profile(str(row[0]), str(row[1]), row[2], row[3], iso(row[4]), iso(row[5]))

    _COLUMNS = 'account_id, display_name, preferred_lang, business_name, created_at, updated_at'

    def get(self, account_id: str) -> Profile | None:
        import psycopg
        try:
            with self._pool.connection() as conn:
                row = conn.execute(f'SELECT {self._COLUMNS} FROM creator_profiles WHERE account_id = %s', (account_id,)).fetchone()
        except psycopg.errors.UndefinedTable as exc:      # only the missing table; any other error stays an error
            raise ProfileNotReady() from exc
        return self._profile(row) if row else None

    def upsert(self, account_id: str, *, display_name: str, preferred_lang: str | None, business_name: str | None) -> Profile:
        import psycopg
        try:
            return self._upsert(account_id, display_name, preferred_lang, business_name)
        except psycopg.errors.UndefinedTable as exc:
            raise ProfileNotReady() from exc

    def _upsert(self, account_id, display_name, preferred_lang, business_name) -> Profile:
        with self._pool.connection() as conn:
            with conn.transaction():
                row = conn.execute(
                    'INSERT INTO creator_profiles(account_id, display_name, preferred_lang, business_name) VALUES (%s, %s, %s, %s) '
                    'ON CONFLICT (account_id) DO UPDATE SET display_name = EXCLUDED.display_name, '
                    'preferred_lang = EXCLUDED.preferred_lang, business_name = EXCLUDED.business_name, updated_at = now() '
                    f'RETURNING {self._COLUMNS}', (account_id, display_name, preferred_lang, business_name)).fetchone()
        return self._profile(row)


class ProfileService:
    def __init__(self, repository):
        self._repo = repository

    def get(self, account_id: str) -> Profile | None:
        return self._repo.get(account_id)

    def save(self, account_id: str, *, display_name, preferred_lang=None, business_name=None) -> Profile:
        name, lang, business = validate(display_name=display_name, preferred_lang=preferred_lang, business_name=business_name)
        return self._repo.upsert(account_id, display_name=name, preferred_lang=lang, business_name=business)

    def me_fields(self, account_id: str) -> dict:
        """What GET /api/v28/me adds: the three values, each None when there is no profile (the screen then asks once),
        and `profile_ready`. Before migration 054 the values are unknown, not empty: `profile_ready` is False, the screen
        asks nothing, and the missing migration is logged (once per process) instead of failing the sign-in."""
        try:
            p = self._repo.get(account_id)
        except ProfileNotReady as exc:
            if not _NOT_READY_LOGGED:
                _NOT_READY_LOGGED.append(True)
                logging.getLogger(__name__).error('%s; GET /api/v28/me answers profile_ready=false until it is applied', exc)
            return {'display_name': None, 'preferred_lang': None, 'business_name': None, 'profile_ready': False}
        return {'display_name': p.display_name if p else None, 'preferred_lang': p.preferred_lang if p else None,
                'business_name': p.business_name if p else None, 'profile_ready': True}


_NOT_READY_LOGGED: list = []
