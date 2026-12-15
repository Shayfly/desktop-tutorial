"""The conversation's lead (Conversational Intelligence V2, WIP-0: the meter and the flag; the owner, 2026-12-14).

V2 moves the decision "infer, default, ask, offer an alternative, summarise" into one pure function here (WIP-4,
`decide`), which the supervisor carries out. WIP-0 adds only the flag and the meter, and changes nothing a customer sees:

  OMNI_INTAKE_LEAD=0      (or unset) off: the turn, the stored messages, brief_json, the fingerprint and the price quote
                          are byte for byte those of main before V2.
  OMNI_INTAKE_LEAD=owner  on only for the owner's account (pricing.owner_account). For that account each stored reply
                          also carries `lead`: how many times each question and each blocker has been shown in this
                          conversation, this turn included (`shown`). Nothing reads it yet; WIP-4 decides from it.

WIP-1 (negation): with the flag on for the owner's account, what the customer excludes in the imperative or the plural
("אל תבנו תשלום", "לא נצטרך התחברות", "אין צורך בטופס") counts as an exclusion, like "בלי" always did (EXCLUDE below, read by
intake/contract.strip_negated, the interpreter's login rule and the semantic guard), and a negation stops at the end of its
line and at the next numbered item. The account is not an argument of those functions; `scope` (set once per turn by the
supervisor, next to the flag's own check) carries it, and everything outside a turn reads the flag as off.

Any other value (an empty one included) raises on every turn, for every account, before anything is written: never a
silent default.
"""
from __future__ import annotations

import contextvars
import os

FLAG = 'OMNI_INTAKE_LEAD'
VALUES = ('0', 'owner')
# The plan's limit (PLAN_V2 WIP-4): no finding or question is shown more than twice without new information. WIP-0 only
# measures against it (conversation_rehearsal.repeated_block); nothing enforces it yet.
SHOW_LIMIT = 2


def mode() -> str:
    """The flag's value. Unset is '0'. Any value outside VALUES is an error, an empty one included: a variable set to
    nothing is a configuration mistake, not "off" (review of #756)."""
    raw = os.environ.get(FLAG)
    if raw is None:
        return '0'
    if raw.strip() not in VALUES:
        raise ValueError(f'{FLAG} must be one of {VALUES} (or unset), not {raw!r}')
    return raw.strip()


def active(account_id) -> bool:
    """On for this turn: the flag is `owner` and the account is the owner's. Reads (and so checks) the flag every time."""
    from ..pricing import owner_account
    return mode() == 'owner' and owner_account(account_id)


# WIP-1: the words of an exclusion that main does not read. The prefix ו ("ואל תבנו") is allowed before the first word;
# no other prefix is ("שלא נצטרך" is not read).
# `אל` + an imperative (singular and plural, masculine) and `לא נצטרך` / `לא צריכים` / `לא צריכות` / `אין צורך`.
EXCLUDE_VERBS = (r'אל\s+(?:תבנה|תבנו|תוסיף|תוסיפו|תשים|תשימו|תכלול|תכללו|תעשה|תעשו)'
                 r'|לא\s+(?:נצטרך|נזדקק|צריכים|צריכות)|אין\s+צורך')

_SCOPE: contextvars.ContextVar[bool] = contextvars.ContextVar('intake_lead_scope', default=False)


def enter(account_id) -> contextvars.Token:
    """Called once at the start of a turn, after the turn's own mode() has checked the flag (and raised on a bad value):
    this turn is in V2's scope or not. The flag is read here again without raising, so that the turn's first line stays
    the one place that refuses a bad value (the control that removes it must still fail)."""
    from ..pricing import owner_account
    return _SCOPE.set(os.environ.get(FLAG, '0').strip() == 'owner' and bool(owner_account(account_id)))


def leave(handle: contextvars.Token) -> None:
    _SCOPE.reset(handle)


def scoped() -> bool:
    """True only inside a turn of the owner's account with the flag on. False everywhere else (main's behaviour)."""
    return _SCOPE.get()


def shown_keys(meta: dict | None) -> list[str]:
    """What one stored reply showed the customer, as keys: the questions it asked (catalog ids and the ones asked in
    words), the detector's question, the field it asked to confirm, and each blocker it said."""
    meta = meta or {}
    keys = list(meta.get('asked') or ())
    if meta.get('gap_field'):
        keys.append(str(meta['gap_field']))
    confirm = meta.get('confirm')
    if isinstance(confirm, dict) and confirm.get('field'):
        keys.append(str(confirm['field']))
    keys += [f'blocked:{b}' for b in meta.get('blocked') or ()]
    return list(dict.fromkeys(str(k) for k in keys))


def record(previous: list[dict], current: dict, *, read_limit: int | None = None) -> dict:
    """The meter for one reply: per key, the number of replies of this conversation that showed it (the earlier stored
    replies in `previous`, then `current`), and the keys over SHOW_LIMIT. `read_limit`: the most messages the caller
    could read; when `previous` fills it, earlier messages may be missing, and the record says so (`partial`) and logs
    it -- the counts are then a lower bound, never presented as whole. Pure apart from that log line."""
    shown: dict[str, int] = {}
    for meta in [(m.get('interpretation') or {}) for m in previous if m.get('role') == 'assistant'] + [current]:
        for key in shown_keys(meta):
            shown[key] = shown.get(key, 0) + 1
    out = {'shown': shown, 'limit': SHOW_LIMIT, 'over': sorted(k for k, n in shown.items() if n > SHOW_LIMIT)}
    if read_limit is not None and len(previous) >= read_limit:
        import logging
        logging.getLogger(__name__).warning('LEAD_METER_PARTIAL messages=%s read_limit=%s', len(previous), read_limit)
        out['partial'] = {'read': len(previous), 'read_limit': read_limit}
    return out
