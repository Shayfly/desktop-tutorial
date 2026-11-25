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


def review_gateway(gateway):
    """The gateway every production site gives the A7 reviewers: the design critic (design_review.install_design_critic)
    and G-APPLE in a customer's build (worker_tasks._run_live_build_job) and in the rehearsal (rehearsal.run).

    TaskTaggedGateway REPLACES the caller's task with its own (attempt_ledger.TaskTaggedGateway.complete_json), so the
    reviewers' own task never reaches the router. #526 wrapped them with 'review' at all three sites, and with the flag
    on A7 still routed as 'review'. The wrapper itself carries the A7 task."""
    from .attempt_ledger import TaskTaggedGateway
    return TaskTaggedGateway(getattr(gateway, '_inner', gateway), visual_review_task())


def route_fallback(gateway, task: str) -> str | None:
    """Why the router served this visual_review call by the review route (RoutedModelGateway.last_visual_fallback:
    the build's cost class, its authors or its budget left visual_review no route), None when it did not."""
    if task != 'visual_review':
        return None
    why = getattr(gateway, 'last_visual_fallback', None)
    return why if isinstance(why, str) and why else None


def refusal(gateway, task: str) -> str | None:
    """Why `gateway` would not bring the task 'visual_review' to the router; None when it would, or for another task.

    A gateway without task tags cannot choose the route, and a TaskTaggedGateway sends its own task, whatever its
    caller asks for (it also answers accepts_task_tag for its inner gateway, so that alone proves nothing)."""
    if task != 'visual_review':
        return None
    from .attempt_ledger import TaskTaggedGateway
    tagged = getattr(gateway, 'accepts_task_tag', False)
    sent = (gateway.task if isinstance(gateway, TaskTaggedGateway) else task) if tagged else None
    if sent != task:
        return f'gateway cannot enforce the visual review route (it sends the task {sent!r})'
    return None
