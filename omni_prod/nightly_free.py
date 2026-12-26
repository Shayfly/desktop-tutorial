"""The free half of the nightly self-test (the owner, 2026-12-26: "מעולה שתהיה חינמית"; DECISIONS.md).

The scheduled run walks each request up to an APPROVED PLAN and stops there: no build and no paid call. "No paid call"
is held by two things in the process that makes the walk, not by a promise:
  * `neutralise` -- every provider key in the environment is replaced by a placeholder, the spend switches are set to
    off, and the paid conversation route is off. It runs before the API is imported. The keys are replaced and not
    removed, so admission still sees which providers this deployment has configured and quotes the plan as a build would.
  * `gate` -- the only requests the process may send to its own API are the ones listed in ALLOWED. POST .../builds,
    the conversation, a photo search and a logo sketch are not listed, so they raise before they are sent. A request
    that is allowed cannot queue paid work: the routes on the list call no model (discovery and admission are
    deterministic; the spec approval reaches a model only through the reservation route `neutralise` switched off).

Here too is the removal of the projects a run created, by the exact ids that run printed, through the product's own
DELETE (a soft delete, restorable for 30 days). Nothing is ever removed by title.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

NO_KEY = 'free-run-no-key'
_KEY_NAME = re.compile(r'(API_KEY\d*|API_TOKEN)$|^UNSPLASH_ACCESS_KEY$')
# ALLOW_EXTERNAL_FALLBACK=0 alone refuses every paid call (model_policy). OMNI_ZERO_COST_MODE is left as deployed: with
# the worker's budget set it makes ModelUsePolicy raise, and every plan quote would answer 500.
SWITCHES = {'OMNI_ALLOW_EXTERNAL_FALLBACK': '0', 'OMNI_INTAKE_MODEL': '0', 'OMNI_INTAKE_VIA_WORKER': '0'}

_ID = r'[A-Za-z0-9_-]+'
_PROJECT = rf'/api/v28/projects/{_ID}'
ALLOWED = (
    ('GET', r'/api/status'), ('GET', r'/api/v28/me'), ('GET', r'/api/v28/projects'),
    ('POST', r'/api/v28/projects'), ('DELETE', _PROJECT),
    ('GET', _PROJECT + r'/discovery'), ('POST', _PROJECT + r'/discovery'), ('POST', _PROJECT + r'/discovery/answers'),
    ('POST', _PROJECT + r'/spec-approval'), ('POST', _PROJECT + r'/build-contracts'), ('POST', _PROJECT + r'/approvals'),
    ('GET', _PROJECT + r'/builds/latest'),
    # the smoke check's preview of an earlier build: the preview worker runs the stored files, no model is involved
    ('POST', _PROJECT + rf'/versions/{_ID}/previews'), ('GET', _PROJECT + rf'/previews/{_ID}'),
)

CREATED = 'NIGHTLY_PROJECT '
REMOVED = 'NIGHTLY_REMOVED '
NOT_REMOVED = 'NIGHTLY_NOT_REMOVED '
_PROJECT_ID = re.compile(r'[A-Za-z0-9_-]{4,80}')


class PaidRouteInFreeRun(RuntimeError):
    """The free run tried to send a request that is not on its list: nothing was sent."""


def neutralise(env) -> None:
    """Change `env` (os.environ in the container) so that nothing in this process can pay a provider."""
    for name in list(env):
        if _KEY_NAME.search(name) and env[name]:
            env[name] = NO_KEY
    raw = (env.get('OMNI_EXTERNAL_MODELS_JSON') or '').strip()
    if raw:                                                     # this list carries its keys inline
        env['OMNI_EXTERNAL_MODELS_JSON'] = json.dumps([{**item, 'api_key': NO_KEY} for item in json.loads(raw)])
    env.update(SWITCHES)


def gate(method: str, url: str) -> None:
    path = urlsplit(url).path
    if not any(method == m and re.fullmatch(p, path) for m, p in ALLOWED):
        raise PaidRouteInFreeRun(f'the free run does not send {method} {path}')


def created_line(project_id: str) -> str:
    return CREATED + project_id


def _ids(text: str, prefix: str) -> list[str]:
    found = []
    for line in (text or '').splitlines():
        if line.startswith(prefix):
            value = line[len(prefix):].strip().split(' ')[0]
            if _PROJECT_ID.fullmatch(value) and value not in found:
                found.append(value)
    return found


def to_remove(outputs: list[str], builds: list[dict]) -> tuple[list[str], list[str]]:
    """(remove, keep) out of the projects THIS run's containers printed. Kept: a project that was really built in a
    pressed run (a `ready` result), because the owner wants to see it."""
    created: list[str] = []
    for text in outputs:
        created += [i for i in _ids(text, CREATED) if i not in created]
    built = {b.get('project_id') for b in builds if b.get('status') == 'ready'}
    return [i for i in created if i not in built], [i for i in created if i in built]


def remove_projects(ids: list[str], token: str, api, say) -> int:
    """DELETE each project by its id. One line per id, printed as it happens; 1 when any was not removed."""
    failed = 0
    for project_id in ids:
        try:
            if not _PROJECT_ID.fullmatch(project_id):
                raise ValueError('not a project id')
            status, _ = api('DELETE', f'/api/v28/projects/{project_id}', None, token)
            why = None if status in (200, 202) else f'HTTP {status}'
        except Exception as exc:
            why = type(exc).__name__
        failed += why is not None
        say(REMOVED + project_id if why is None else f'{NOT_REMOVED}{project_id} {why}')
    return 1 if failed else 0


def removal_outcome(requested: list[str], text: str) -> tuple[list[str], dict[str, str]]:
    """(removed, {id: why not}). An id with no line at all was not removed: a container that died proves nothing."""
    done = set(_ids(text, REMOVED))
    why = {}
    for line in (text or '').splitlines():
        if line.startswith(NOT_REMOVED):
            parts = line[len(NOT_REMOVED):].split(' ', 1)
            why[parts[0]] = parts[1] if len(parts) > 1 else 'unknown'
    return ([i for i in requested if i in done],
            {i: why.get(i, 'the removal did not report on it') for i in requested if i not in done})


# ---- the walk -----------------------------------------------------------------------------------------------------

STEPS = {                                   # the step a walk stopped at, as the owner reads it
    'sign_in': 'לא הצלחנו להתחבר לחשבון הבעלים',
    'create_project': 'לא הצלחנו ליצור פרויקט',
    'discovery': 'שאלות ההבהרה לא הושלמו',
    'spec_approval': 'אישור ההבנה של הבקשה לא עבר',
    'plan_approval': 'לא הגענו לתוכנית מאושרת עם מחיר',
    'build': 'הבנייה נעצרה',
}


def check_line(kind: str, ok: bool, reason: str, project_id: str | None) -> str:
    """One annotation for one checked kind, in plain Hebrew. `reason` is already redacted and escaped by the caller."""
    body = f'{"✓" if ok else "✗"} {kind}: {reason}' + (f' (פרויקט {project_id})' if project_id else '')
    return f"::{'notice' if ok else 'error'} title=selftest plan::{body}"


PLANNED_REASON = 'הגענו לתוכנית מאושרת עם מחיר. לא התחילה בנייה ולא הייתה קריאה בתשלום.'
NOT_COVERED = ('::notice title=selftest not checked::○ בריצה החינמית לא נבדקו: הבנייה עצמה, בדיקת הדפדפן, ביקורת האיכות, '
               'תשובה של מודל בשיחה, יצירת תמונות ומדיה, והתצוגה של תוצר חדש. אלה נבדקים רק בריצה בתשלום שמפעילים ידנית.')
