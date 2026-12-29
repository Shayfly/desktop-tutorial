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


# OMNI_GAME_PLAYTEST: the playtest pass of the free game's probe (probe.playtest): the game turned mid-play, tapped fast and pinched on a phone, in a real
# Chromium. Its findings are INFORMATION in the build's evidence (measures['playtest']); they refuse nothing and start no repair round. `off` (default) or
# `owner` (the owner's own account, pricing.owner_account). Any other value raises (CLAUDE.md section 3).
PLAYTEST_MODES = ('off', 'owner')


def playtest_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_PLAYTEST') or 'off').strip().lower()
    if raw not in PLAYTEST_MODES:
        raise ValueError(f'OMNI_GAME_PLAYTEST must be one of {list(PLAYTEST_MODES)}, not {raw!r}')
    return raw


def playtest_enabled(is_owner: bool, env=None) -> bool:
    """`is_owner` is the build's own FreeState.owner (pricing.owner_account of the build's account), never a list of accounts."""
    if playtest_mode(env) == 'off':
        return False
    return bool(is_owner)


REVIEW_MODES = ('off', 'owner')


def playtest_review_mode(env=None) -> str:
    """OMNI_GAME_PLAYTEST_REVIEW (2026-12-22, the coordinator): the picture reviewer has a flag of its own, off by default, so that turning the playtest on (OMNI_GAME_PLAYTEST)
    never turns a paid model call on with it. An unknown value raises."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_PLAYTEST_REVIEW') or 'off').strip().lower()
    if raw not in REVIEW_MODES:
        raise ValueError(f'OMNI_GAME_PLAYTEST_REVIEW must be one of {list(REVIEW_MODES)}, not {raw!r}')
    return raw


def playtest_review_enabled(is_owner: bool, env=None) -> bool:
    """The reviewer needs its own flag AND the playtest's (the pictures exist only when the pass ran) AND the owner's build."""
    if playtest_review_mode(env) == 'off':
        return False
    return playtest_enabled(is_owner, env)


RETURNS_MODES = ('off', 'owner')


def playtest_returns_mode(env=None) -> str:
    """OMNI_GAME_PLAYTEST_RETURNS (2026-12-22): may a finding of the picture reviewer go back to the game's repairer before delivery (game_free/picture_returns.py)? A flag of
    its own, off by default, so that turning the reviewer on (information only) never starts a repair with it. An unknown value raises.
    WHEN it raises: where it is read, builder.free_game_engine, when a free-form game of the owner's account is about to be built (the nightly self-test and every other account
    or product never read it), before the first paid call and whatever the other two flags say: that build fails by name. The worker's start does not read it."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_PLAYTEST_RETURNS') or 'off').strip().lower()
    if raw not in RETURNS_MODES:
        raise ValueError(f'OMNI_GAME_PLAYTEST_RETURNS must be one of {list(RETURNS_MODES)}, not {raw!r}')
    return raw


def playtest_returns_enabled(is_owner: bool, env=None) -> bool:
    """The returns need their own flag AND the reviewer's AND the playtest's (nothing to return without a look, no look without pictures) AND the owner's build."""
    if playtest_returns_mode(env) == 'off':
        return False
    return playtest_review_enabled(is_owner, env)


# OMNI_GAME_REPO_CHARS (the owner 2026-12-23): the most characters of one free game's files together. 40 pictures as base64 text are about 10 million characters (6 of up to 360,000
# bytes and 34 of up to 160,000), over the 8 million every build is held to, so a full game was refused after its pictures were paid. `owner` (default) = 20 million on the
# owner's own account only; `off` = 8 million for him too. Any other value raises. The sandbox takes 25 million bytes a version and 26 million a request (sandbox_request_policy).
OWNER_REPO_CHARS = 20_000_000


def repo_chars(is_owner: bool, env=None) -> int:
    """`is_owner` is the build's own FreeState.owner (pricing.owner_account of the build's account), never a list of accounts."""
    from ..autonomous_core import AutonomousProductEngine
    raw = ((os.environ if env is None else env).get('OMNI_GAME_REPO_CHARS') or 'owner').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_REPO_CHARS must be one of {list(MODES)}, not {raw!r}')
    return OWNER_REPO_CHARS if raw == 'owner' and is_owner else AutonomousProductEngine.max_repo_chars


# OMNI_GAME_PHONE_PLAY (the owner 2026-12-23, after playing his own fighting game on an iPhone): a stick at the left for every game with movement, smaller action buttons, a movement game
# played sideways with a nearer view, hits that are seen, and two checks of the probe (every direction the stick offers does something visible; the hero is neither a thumbnail nor a wall).
# `off` (default) = the page, the model's input and the checks of before. `owner` = the owner's own account. Any other value raises.
def phone_play_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_PHONE_PLAY') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_PHONE_PLAY must be one of {list(MODES)}, not {raw!r}')
    return raw


def phone_play_enabled(is_owner: bool, env=None) -> bool:
    """`is_owner` is the build's own FreeState.owner (pricing.owner_account of the build's account), never a list of accounts."""
    return phone_play_mode(env) == 'owner' and bool(is_owner)


# OMNI_GAME_CLIPS (the owner 2026-12-24: each action plays as its own short video): beside every picture strip of a motion the build also carries the motion as an MP4 on green
# (game_motion.cut_clip), and the page plays that (studio.js), the strip being what a phone that cannot play it shows. `off` (default) or `owner`; any other value raises.
def clips_enabled(is_owner: bool, env=None) -> bool:
    """`is_owner` is the build's own FreeState.owner (pricing.owner_account of the build's account), never a list of accounts."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_CLIPS') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_CLIPS must be one of {list(MODES)}, not {raw!r}')
    return raw == 'owner' and bool(is_owner)


# OMNI_GAME_DRAWN_RETURN (the owner 2026-12-25: characters, arenas, pitches and worlds are pictures, never code): a game whose pictures are Google's and that still draws one of them with
# code goes back to its repairer ONCE before delivery (game_free/drawn_return.py). `off` (default) or `owner`; any other value raises. It costs one more model answer, so it is
# turned on only by the owner's word.
def drawn_return_enabled(is_owner: bool, env=None) -> bool:
    """`is_owner` is the build's own FreeState.owner (pricing.owner_account of the build's account), never a list of accounts."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_DRAWN_RETURN') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_DRAWN_RETURN must be one of {list(MODES)}, not {raw!r}')
    return raw != 'off' and bool(is_owner)


# OMNI_GAME_DEPTH (E10, 2.5D, 2026-12-25): every stage gets two more pictures, a middle and a near layer, that move at their own speeds (game_layers). `off` (default) or `owner`;
# any other value raises. At the approved 0.0336 USD a picture, at most 10 pictures: 0.336 USD a game, inside the caps every picture is held to.
def depth_enabled(is_owner: bool, env=None) -> bool:
    """`is_owner` is the build's own FreeState.owner (pricing.owner_account of the build's account), never a list of accounts."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_DEPTH') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_DEPTH must be one of {list(MODES)}, not {raw!r}')
    return raw != 'off' and bool(is_owner)


# OMNI_GAME_BUTTONS (the owner 2026-12-28: "I asked for 3 action buttons, got 2, and both only punched"): up to four action buttons, the request's count and actions told to the code writer, their
# clips bought first, no strike played in place of another, and one return to the repairer for a fault of the buttons (game_free/buttons.py). `off` (default) or `owner`; any other value raises.
def buttons_enabled(is_owner: bool, env=None) -> bool:
    """`is_owner` is the build's own FreeState.owner (pricing.owner_account of the build's account), never a list of accounts."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_BUTTONS') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_BUTTONS must be one of {list(MODES)}, not {raw!r}')
    return raw != 'off' and bool(is_owner)


# OMNI_GAME_CONTINUE (the owner 2026-12-28: "להמשיך את השלבים", "להוסיף עוד אויבים"): a game change may add stages, enemies, backgrounds and motions, buying only the new art
# after an estimate the owner approves (game_free/continue_game.py). It rides the change road, so OMNI_GAME_FREE_EDIT=owner is needed too. `off` (default) or `owner`; any other value raises.
# TWO hosts read it, in this order. On: first OMNI_GAME_CONTINUE=owner on the web host (Vercel production), confirmed live, then the worker release (infra/worker-host/write-env.sh adds it
# there). Off: the reverse, the worker first and with no addition queued (a queued one reaches a worker that refuses its mark aloud, with nothing bought and the plan kept), then the web host. Between the two the web host
# is the one that is on, and no proposal exists yet. The other way round is refused aloud: a web host with the flag off answers the approval of an addition with 503, "nothing was started".
def continue_enabled(is_owner: bool, env=None) -> bool:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_CONTINUE') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_CONTINUE must be one of {list(MODES)}, not {raw!r}')
    return raw != 'off' and bool(is_owner)
