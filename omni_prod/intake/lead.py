"""The conversation's lead (Conversational Intelligence V2, WIP-0: the meter and the flag; the owner, 2026-12-14).

V2 moves the decision "infer, default, ask, offer an alternative, summarise" into one pure function here (WIP-4,
`decide`), which the supervisor carries out. WIP-0 adds only the flag and the meter, and changes nothing a customer sees:

  OMNI_INTAKE_LEAD=0      (or unset) off: the turn, the stored messages, brief_json, the fingerprint and the price quote
                          are byte for byte those of main before V2.
  OMNI_INTAKE_LEAD=owner  on only for the owner's account (pricing.owner_account). For that account each stored reply
                          also carries `lead`: how many times each question and each blocker has been shown in this
                          conversation, this turn included (`shown`). Nothing reads it yet; WIP-4 decides from it.

Any other value (an empty one included) raises on every turn, for every account, before anything is written: never a
silent default.
"""
from __future__ import annotations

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
