"""OMNI_GAME_FREE: who gets the free-form game builder instead of the four-kind one. `off` (default) or `owner` (the owner's own
account, as OMNI_OUTPUT_GAME=owner: pricing.owner_account, never an operator list). Any other value raises (CLAUDE.md section 3)."""
from __future__ import annotations

import os

MODES = ('off', 'owner')


def free_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_FREE') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_FREE must be one of {list(MODES)}, not {raw!r}')
    return raw


def free_enabled(account_id, env=None) -> bool:
    if free_mode(env) == 'off':
        return False
    from ..pricing import owner_account
    return owner_account(account_id)


def edit_mode(env=None) -> str:
    """OMNI_GAME_FREE_EDIT: who may change a free-form game after it was built (game_free/edit.py). `off` (default) or `owner`; any other value raises."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_FREE_EDIT') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_FREE_EDIT must be one of {list(MODES)}, not {raw!r}')
    return raw


def edit_enabled(account_id, env=None) -> bool:
    if edit_mode(env) == 'off':
        return False
    from ..pricing import owner_account
    return bool(owner_account(account_id))
