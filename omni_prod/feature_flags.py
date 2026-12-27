"""Feature flags -- the ONLY place a flag is read (Michael 2026-11-10, work order 001, mapped to this codebase).

site_auth_v2: hardened sign-in in the products 148AI builds (password hashing, rate limits, __Host- cookie, token
rotation, uniform errors, reset stub, form accessibility). Off by default; while off, every instruction, prompt and
acceptance check is byte-identical to baseline 2c1d6cb (tests/test_site_auth_v2.py, the identity test). Turned on only
after the frozen run (13.11 17:53) and its own gates.
"""
from __future__ import annotations

import os


def _on(name: str) -> bool:
    return os.getenv(name, '0').strip().lower() in ('1', 'true', 'on', 'yes')


SITE_AUTH_V2: bool = _on('OMNI_SITE_AUTH_V2')


# ---- output rollout (the owner, 2026-11-27; plan S9.2) ---------------------------------------------------------------
# One question per output type: may THIS account have it? OMNI_OUTPUT_<TYPE> = off | owner | all. A type whose profile
# exists but whose rollout excludes the account gets today's "not yet" sentence from the A0 router
# (omni_prod/output_profile). Only `game` has a rollout. Sites and web apps have none and no variable: they are always
# through, their behaviour is byte for byte what it was, and asking for their rollout raises (a documented variable that
# nothing reads would accept `OMNI_OUTPUT_WEBSITE=bogus` silently, F3 of the pre-merge review 2026-11-28). Any other value of
# OMNI_OUTPUT_GAME raises -- a mistyped rollout is never read as `off` or as `all` (CLAUDE.md section 3).
OUTPUT_ROLLOUTS = ('off', 'owner', 'all')
_OUTPUT_DEFAULT = {'game': 'off'}


def output_rollout_mode(kind: str) -> str:
    """The validated mode (off | owner | all) of one output type's rollout; any other value raises."""
    if kind not in _OUTPUT_DEFAULT:
        raise ValueError(f'no output rollout is defined for {kind!r}; defined: {sorted(_OUTPUT_DEFAULT)}')
    mode = (os.getenv(f'OMNI_OUTPUT_{kind.upper()}') or _OUTPUT_DEFAULT[kind]).strip().lower()
    if mode not in OUTPUT_ROLLOUTS:
        raise ValueError(f'OMNI_OUTPUT_{kind.upper()} must be one of {list(OUTPUT_ROLLOUTS)}, not {mode!r}')
    return mode


def output_rollout(kind: str, account_id=None) -> bool:
    mode = output_rollout_mode(kind)
    if mode == 'all':
        return True
    if mode == 'owner':
        # The owner's own account, hard-coded (pricing.OWNER_ACCOUNT_ID). Deliberately NOT m5_founder_account: that reads
        # OMNI_FOUNDER_ACCOUNT_IDS, so an operator value there would widen `owner` to another account (pre-merge review of #570).
        from .pricing import owner_account
        return owner_account(account_id)
    return False


# ---- the approved plan drives the build ------------------------------------------------------------------------------
# OMNI_PLAN_DRIVEN is read in TWO places, each from its own environment: the API (Vercel) when a plan is made (the team of the
# product, planning/architect.py) and the worker when it builds (whether the plan drives). Set it in both; on a driven build whose
# plan has no team the evidence says so (plan_execution.team). The rollback is the flag off, not a revert: see team.py's pull request.
# OMNI_PLAN_DRIVEN = off | owner, default off. `owner` is the owner's account only (pricing.owner_account). Any other value
# raises, the old '1' included: it made every account's build obey the plan, and a value that changes scope is never guessed.
def plan_driven(account_id=None) -> bool:
    mode = (os.getenv('OMNI_PLAN_DRIVEN') or 'off').strip().lower()
    if mode not in ('off', 'owner'):
        raise ValueError(f"OMNI_PLAN_DRIVEN must be 'off' or 'owner', not {mode!r}")
    if mode == 'off':
        return False
    from .pricing import owner_account
    return owner_account(account_id)


# ---- web-app quality contract (the owner, 2026-12-12; docs/work/web-app-quality-audit.md) --------------------------------
# OMNI_WEBAPP_QUALITY = off | owner | all, default off. On, a web-app build is checked by the APP_DESIGN gate
# (omni_prod/app_design) and its generator is told the design-and-code contract. Off, nothing is installed and the spec and
# the build evidence are byte for byte what they were. `owner` is the owner's account only (pricing.owner_account, as
# OMNI_OUTPUT_GAME). Any other value raises -- a mistyped rollout is never read as `off` or as `all`.
def webapp_quality_mode() -> str:
    mode = (os.getenv('OMNI_WEBAPP_QUALITY') or 'off').strip().lower()
    if mode in OUTPUT_ROLLOUTS:
        return mode
    raise ValueError(f'OMNI_WEBAPP_QUALITY must be one of {list(OUTPUT_ROLLOUTS)}, not {mode!r}')


def webapp_quality(account_id=None) -> bool:
    mode = webapp_quality_mode()
    if mode == 'all':
        return True
    if mode == 'owner':
        from .pricing import owner_account as _is_the_owner
        return _is_the_owner(account_id)
    return False


# ---- skill focus in repair rounds (skill selection stage B; designed, NOT switched on) -------------------------------------
# OMNI_SKILL_FOCUS = off | on, default off. On, a repair round whose failures are ALL review findings of named skills gets
# the guidance of those skills plus a fixed core, instead of every skill of the role (omni_prod/skill_selection). Off, the
# repair prompt is byte for byte what it was. Any other value raises: a mistyped switch is never read as off or as on.
def skill_focus_on() -> bool:
    value = (os.getenv('OMNI_SKILL_FOCUS') or 'off').strip().lower()
    if value in ('off', 'on'):
        return value == 'on'
    raise ValueError(f"OMNI_SKILL_FOCUS must be 'off' or 'on', not {value!r}")


# ---- a build whose only open checks never ran (the owner has not decided yet, 2026-12-25) ------------------------------------
# OMNI_CHECK_NOT_RUN_ENDS = off | on, default off. A check that found the sandbox runner busy runs again (verification_group), with this on or
# off. When it never ran: off, the round goes to repair as it always did; on, the build ends as failed with the reason
# check_not_run and no repair is paid for. Any other value raises.
# Before it is switched on: a modification (modifier_engine.run_free_repair) does not know this ending, and would throw away a repaired
# version whose check never ran and pay for a second repair.
def check_not_run_ends() -> bool:
    value = (os.getenv('OMNI_CHECK_NOT_RUN_ENDS') or 'off').strip().lower()
    if value in ('off', 'on'):
        return value == 'on'
    raise ValueError(f"OMNI_CHECK_NOT_RUN_ENDS must be 'off' or 'on', not {value!r}")
