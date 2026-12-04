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
_BLANKS = frozenset('\u3164\u2800\u115f\u1160\uffa0')     # letters/symbols that draw nothing: Hangul fillers, Braille blank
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
    # Invisible characters. (1) Format characters (category Cf: zero-width space, bidi overrides and isolates, BOM, word
    # joiner, soft hyphen, ALM, LRM/RLM, tag characters...) are refused, except ZWNJ and ZWJ, which real names need
    # (Persian/Arabic-script words, emoji sequences); the two are capped (not adjacent, at most _JOINERS_MAX in all).
    # (2) The text must hold at least one character that draws something: a letter, number, symbol or punctuation
    # (categories L*, N*, S*, P*), not one of the blank-looking letters/symbols below. So a name made of format
    # characters, combining marks or variation selectors alone, or of Hangul fillers or Braille blanks, cannot be stored.
    # Known limit (decided with the review of #665): the England/Scotland/Wales flags are tag sequences and are refused.
    hidden = next((c for c in text if unicodedata.category(c) == 'Cf' and c not in _JOINERS), None)
    if hidden is not None:
        raise ProfileError(field, 'contains an invisible formatting character')
    if sum(c in _JOINERS for c in text) > _JOINERS_MAX or any(a in _JOINERS and b in _JOINERS for a, b in zip(text, text[1:])):
        raise ProfileError(field, 'contains too many joiner characters')
    if not any(unicodedata.category(c)[0] in 'LNSP' and c not in _BLANKS for c in text):
        raise ProfileError(field, 'contains an invisible formatting character' if all(unicodedata.category(c) == 'Cf' for c in text)
                           else 'must contain a visible letter, number, symbol or punctuation mark')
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
