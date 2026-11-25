"""A7 (owner directive #523): the design critic and the two G-APPLE reviewers on their own vision route.

Staged behind OMNI_VISUAL_REVIEW_GEMINI, OFF by default. Off, both keep the existing 'review' task exactly as before.
On, both call the router with the task 'visual_review' (intelligence/task_policy.py: gemini-3.8-flash only).

The flag is read here and not in feature_flags.py: feature_flags.py is a site_auth_v2 identity file
(.github/workflows/identity.yml, SITE_AUTH_FILES), and the identity tool strips a feature_flags import from every
file that has one (tests/test_site_auth_v2.py, test_stripping_is_reported_per_file).

CLAUDE.md section 3: an unknown flag value raises. It is never read as off.
"""
from __future__ import annotations

import os

FLAG = 'OMNI_VISUAL_REVIEW_GEMINI'
_ON = frozenset({'1', 'true', 'on', 'yes'})
_OFF = frozenset({'', '0', 'false', 'off', 'no'})


def enabled() -> bool:
    """True when OMNI_VISUAL_REVIEW_GEMINI is on. Unset or empty is off; a value that is not on or off raises."""
    raw = os.getenv(FLAG, '')
    value = raw.strip().lower()
    if value in _ON:
        return True
    if value in _OFF:
        return False
    raise ValueError(f'{FLAG}={raw!r} is not a known value: use 1/0, true/false, on/off or yes/no (empty is off)')


def visual_review_task() -> str:
    """The router task of the A7 reviewers: 'visual_review' when the flag is on, else the existing 'review'."""
    return 'visual_review' if enabled() else 'review'
