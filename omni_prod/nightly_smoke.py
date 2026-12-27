"""Free smoke checks before the nightly builds (the owner, 2026-11-30, in the morning clarification).

Each night, before any build: is the platform up for the owner? Six checks, each ONE line: a mark and a plain-Hebrew reason.
In a pressed (paid) run they spend no model money except one cheap conversation turn; in the free run that turn is
"not checked" and nothing is spent (omni_prod.nightly_free). They reuse the post-deploy pieces (the local API, the
RQ worker registration, the preview launch, the money ledger reads) instead of a second set of probes (law 9).

A check returns (ok, reason): True = passed, False = failed, None = could not be judged tonight (nothing to check yet), which
is shown as "not checked" and never counted as a pass. A check that raises is a failure with the exception named: nothing
here defaults to green. `run_checks` takes its collaborators as one object so the checks run in tests without a server.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

OK, FAIL, SKIP = '✓', '✗', '○'
CONVERSATION_PROMPT = 'מה אתה יכול לבנות עבורי? ענה ברשימה ממוספרת קצרה.'
_NUMBERED = re.compile(r'(?m)^\s*1[.)]\s+\S[\s\S]*?^\s*2[.)]\s+\S')


@dataclass
class Probe:
    """What the checks touch, injected: the real wiring is nightly_selftest._smoke_probe."""
    token: str
    owner_id: str
    api: Callable            # (method, path, body, token) -> (status, json)
    get_page: Callable       # (path) -> (status, text): the app's own page
    smoke_project: Callable  # () -> project id of tonight's smoke project
    build_workers: Callable  # () -> number of RQ workers on the build queue
    sandbox_health: str      # the sandbox runner's HTTP status as the host measured it ('200' = up)
    launch_preview: Callable  # (project_id, version_id) -> (view or None, error text)
    sql: Callable            # (query) -> rows
    founder_guards: Callable  # () -> list of failure texts (empty = the guards hold)
    free: bool = False        # the free run: no check that needs a model (omni_prod.nightly_free)


def _projects(p: Probe) -> list[dict]:
    status, body = p.api('GET', '/api/v28/projects', None, p.token)
    if status != 200:
        raise RuntimeError(f'projects: HTTP {status}')
    return list((body or {}).get('projects') or [])


def check_signin(p: Probe):
    status, me = p.api('GET', '/api/v28/me', None, p.token)
    who = ((me or {}).get('id') or ((me or {}).get('user') or {}).get('id')) if status == 200 else None
    page_status, page = p.get_page('/')
    if status != 200 or who != p.owner_id:
        return False, 'ההתחברות לחשבון הבעלים נכשלה: השרת לא זיהה אותו.'
    if page_status != 200 or '148' not in (page or ''):
        return False, f'ההתחברות עובדת, אבל מסך הפתיחה לא נטען (קוד {page_status}).'
    return True, 'ההתחברות לחשבון הבעלים עובדת ומסך הפתיחה נטען.'


def _model_failure_text(text: str) -> str | None:
    """Which of the supervisor's own model-failure replies this is (model_unavailable, model_refused, model_cut,
    model_garbled), else None. Read from its text table, in both languages, so a reworded line is still known."""
    from .conversation.supervisor import _TXT
    clean = (text or '').strip()
    for lang in _TXT.values():
        for key in ('model_unavailable', 'model_refused', 'model_cut', 'model_garbled'):
            if lang.get(key) and clean == str(lang[key]).strip():
                return key
    return None


def _model_failure_code(view) -> str | None:
    """The closed code of why this turn got no model answer (supervisor.model_failure_code), None when the turn says none.
    A value outside the closed set is printed as 'unknown_code', never as it arrived."""
    from .conversation.supervisor import MODEL_FAILURE_CODES
    code = (((view or {}).get('turn') or {}).get('interpretation') or {}).get('model_failure')
    if code is None:
        return None
    return code if code in MODEL_FAILURE_CODES else 'unknown_code'


def check_conversation(p: Probe):
    if p.free:
        return None, 'לא נבדק בריצה החינמית: תשובה בשיחה דורשת קריאה למודל בתשלום.'
    project = p.smoke_project()
    status, view = p.api('POST', f'/api/v28/projects/{project}/conversation?lang=he',
                         {'message': CONVERSATION_PROMPT}, p.token)
    if status != 200:
        return False, f'השיחה לא ענתה (קוד {status}).'
    replies = [m for m in (view or {}).get('messages') or [] if m.get('role') != 'user']
    text = str(replies[-1].get('content')) if replies else ''
    if not text.strip():
        return False, 'השיחה לא החזירה תשובה.'
    failure = _model_failure_text(text)
    code = _model_failure_code(view)
    if code:
        said = f': {text.strip()[:120]}' if failure else ''           # the platform's own line only, never a model's words
        return False, f'השיחה לא קיבלה תשובה מהמודל ({failure or "model_failure"}, סוג: {code}){said}'
    if failure:
        # The product answered with its own "the model did not answer" line (supervisor T['model_*']): the check must say
        # that, not "not a numbered list" (2026-12-06: six nights read as a format failure while no model call was made).
        return False, f'השיחה לא קיבלה תשובה מהמודל ({failure}): {text.strip()[:120]}'
    if not _NUMBERED.search(text):
        return False, 'השיחה ענתה, אבל לא ברשימה ממוספרת כפי שנתבקש.'
    return True, 'השיחה ענתה ברשימה ממוספרת.'


def check_history(p: Probe):
    mine = p.smoke_project()
    ids = {x.get('id') for x in _projects(p)}
    if mine not in ids:
        return False, 'ההיסטוריה לא מציגה פרויקט שנוצר הרגע.'
    return True, f'ההיסטוריה מציגה {len(ids)} פרויקטים, כולל זה שנוצר הרגע.'


def check_preview_tab(p: Probe):
    """The newest READY build among the 15 newest projects opens in the preview. The answers are the routes' own:
    builds/latest is {'build': None | {'build_id', 'status'}} and carries no version; builds/{build_id} is the build
    itself, with `result_version_id`. An answer that cannot be read is a failure; nothing to open is "not checked"."""
    recent = _projects(p)[:15]                                          # newest first
    for project in recent:
        # The run's log is public: the project's id, the error class and the stage. Never the title, and never the
        # preview's error text, which can carry the container's log tail.
        def closed(error_class: str, stage: str):
            return False, (f"לשונית התצוגה לא נפתחה לבנייה האחרונה (פרויקט {project['id']}, שגיאה {error_class}, "
                           f'שלב {stage}).')
        path = f"/api/v28/projects/{project['id']}/builds"
        status, latest = p.api('GET', f'{path}/latest', None, p.token)
        if status != 200:
            return closed(f'http_{status}', 'build_latest')
        if not isinstance(latest, dict) or 'build' not in latest:
            return closed('unexpected_answer', 'build_latest')
        build = latest['build']
        if not build or str(build.get('status', '')).lower() != 'ready':
            continue
        status, details = p.api('GET', f"{path}/{build['build_id']}", None, p.token)
        if status != 200:
            return closed(f'http_{status}', 'build_status')
        version = (details or {}).get('result_version_id')
        if not version:
            return closed('ready_without_version', 'build_status')
        try:
            view, err = p.launch_preview(project['id'], version)
        except Exception as exc:
            return closed(type(exc).__name__, 'launch')
        if view and view.get('status') == 'RUNNING' and view.get('preview_url'):
            return True, f"לשונית התצוגה נפתחה לבנייה האחרונה (פרויקט {project['id']})."
        if view:
            return closed(f"preview_{str(view.get('status') or 'unknown').lower()}", 'run')
        refused = re.match(r'launch (\d{3}) ', err or '')
        return closed(f'http_{refused.group(1)}', 'launch') if refused else closed('did_not_settle', 'wait')
    return None, (f'לא נבדק: באף אחד מ-{len(recent)} הפרויקטים האחרונים הבנייה האחרונה לא הצליחה, ולכן אין מה לפתוח '
                  'בלשונית התצוגה.')


def check_worker_health(p: Probe):
    workers = p.build_workers()
    if not workers:
        return False, 'אין עובד בנייה רשום בתור: בנייה חדשה לא תתחיל.'
    if p.sandbox_health != '200':
        return False, f'עובד הבנייה רשום, אבל סביבת הבדיקות המבודדת (שגם המשחקים רצים בה) לא עונה (מצב: {p.sandbox_health}).'
    return True, f'{workers} עובדי בנייה רשומים, וסביבת הבדיקות המבודדת (גם למשחקים) עונה.'


# Review of #645 (N2). A reservation over a day old is stuck -- unless the reconciler is still entitled to wait for it: its
# build has a provider call left 'unknown' that is younger than the reconciler's own staleness bound
# (reservation_reconciler.UNKNOWN_ATTEMPT_STALE_HOURS) plus one hour for the maintenance loop to run. The call is made
# after the reservation, so for that stretch the guard reported "stuck" while the reconciler was correctly holding, and
# the reconciler then released it unaided. Once that bound passes, the row counts again.
RECONCILER_GRACE_HOURS = 1


def stuck_reservations_sql() -> str:
    from .reservation_reconciler import UNKNOWN_ATTEMPT_STALE_HOURS
    hours = int(UNKNOWN_ATTEMPT_STALE_HOURS) + RECONCILER_GRACE_HOURS
    return ("SELECT count(*) FROM credit_reservations cr WHERE cr.status = 'RESERVED' "
            "AND cr.created_at < now() - interval '1 day' AND NOT EXISTS (SELECT 1 FROM task_attempts a "
            "WHERE a.build_id = cr.build_id AND a.kind = 'provider_call' AND a.outcome = 'unknown' "
            f"AND a.created_at >= now() - interval '{hours} hours')")


def check_money_and_account_guards(p: Probe):
    problems = list(p.founder_guards())
    stuck = p.sql(stuck_reservations_sql())[0][0]
    no_cost = p.sql("SELECT count(*) FROM credit_reservations WHERE status = 'SETTLED' AND settled_provider_cost_usd IS NULL")[0][0]
    if stuck:
        problems.append(f'{stuck} שריונות כסף תקועים מעל יום')
    if no_cost:
        problems.append(f'{no_cost} שריונות סגורים בלי עלות רשומה')
    if problems:
        return False, 'בקרות הכסף והחשבונות נכשלו: ' + '; '.join(problems) + '.'
    return True, 'פטור המייסד חל על חשבון הבעלים בלבד, אין שריונות כסף תקועים, וכל שריון סגור נושא עלות.'


CHECKS = (
    ('התחברות ומסך פתיחה', check_signin),
    ('שיחה עם רשימה ממוספרת', check_conversation),
    ('ההיסטוריה מציגה פרויקטים', check_history),
    ('לשונית התצוגה של הבנייה האחרונה', check_preview_tab),
    ('בריאות עובד הבנייה וסביבת המשחקים', check_worker_health),
    ('בקרות כסף וחשבונות', check_money_and_account_guards),
)


def run_checks(p: Probe, checks=CHECKS) -> list[dict]:
    out = []
    for name, fn in checks:
        try:
            ok, reason = fn(p)
        except Exception as exc:
            ok, reason = False, f'הבדיקה עצמה נכשלה ({type(exc).__name__}). פרטי השגיאה לא נכתבים ביומן הציבורי.'
        out.append({'name': name, 'ok': ok, 'mark': OK if ok else (SKIP if ok is None else FAIL), 'reason': reason})
    return out


def notice_lines(results: list[dict]) -> list[str]:
    """One annotation per check: a failure is an error, a pass or a not-checked is a notice."""
    lines = []
    for r in results:
        level = 'error' if r['ok'] is False else 'notice'
        reason = r['reason'].replace('%', '%25').replace('\r', '').replace('\n', '%0A')
        lines.append(f"::{level} title=smoke {r['mark']} {r['name']}::{reason}")
    return lines
