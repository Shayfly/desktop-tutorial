"""The conversation's lead (Conversational Intelligence V2, WIP-0: the meter and the flag; the owner, 2026-12-14).

V2 moves the decision "infer, default, ask, offer an alternative, summarise" into one pure function here (WIP-4,
`decide`), which the supervisor carries out. WIP-0 adds only the flag and the meter, and changes nothing a customer sees:

  OMNI_INTAKE_LEAD=0      (or unset) off: the turn, the stored messages, brief_json, the fingerprint and the price quote
                          are byte for byte those of main before V2.
  OMNI_INTAKE_LEAD=owner  on only for the owner's account (pricing.owner_account). For that account each stored reply
                          also carries `lead`: how many times each question and each blocker has been shown in this
                          conversation, this turn included (`shown`). Nothing reads it yet; WIP-4 decides from it.

Any other value raises on every turn, for every account, before anything is written: never a silent default.
"""
from __future__ import annotations

import os

FLAG = 'OMNI_INTAKE_LEAD'
VALUES = ('0', 'owner')
# The plan's limit (PLAN_V2 WIP-4): no finding or question is shown more than twice without new information. WIP-0 only
# measures against it (conversation_rehearsal.repeated_block); nothing enforces it yet.
SHOW_LIMIT = 2


def mode() -> str:
    """The flag's value. Unset or empty is '0'. Any value outside VALUES is an error."""
    raw = os.environ.get(FLAG, '0').strip() or '0'
    if raw not in VALUES:
        raise ValueError(f'{FLAG} must be one of {VALUES}, not {raw!r}')
    return raw


def active(account_id) -> bool:
    """On for this turn: the flag is `owner` and the account is the owner's. Reads (and so checks) the flag every time."""
    from ..pricing import owner_account
    return mode() == 'owner' and owner_account(account_id)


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


def record(previous: list[dict], current: dict) -> dict:
    """The meter for one reply: per key, the number of replies of this conversation that showed it (the earlier stored
    replies in `previous`, then `current`), and the keys over SHOW_LIMIT. Pure: reads its arguments only."""
    shown: dict[str, int] = {}
    for meta in [(m.get('interpretation') or {}) for m in previous if m.get('role') == 'assistant'] + [current]:
        for key in shown_keys(meta):
            shown[key] = shown.get(key, 0) + 1
    return {'shown': shown, 'limit': SHOW_LIMIT, 'over': sorted(k for k, n in shown.items() if n > SHOW_LIMIT)}
