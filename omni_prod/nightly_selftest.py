"""Nightly self-test of everything 148AI builds today (the owner, 2026-11-29; free since 2026-12-26).

Two modes, and the workflow picks one by how it was started (the owner, 2026-12-26: "מעולה שתהיה חינמית"):
  * FREE, the schedule: tonight's requests are walked up to an approved plan (discovery answers, spec approval, plan,
    price, plan approval) and stop there. No build, no paid call (omni_prod.nightly_free holds that in the process), no
    ledger and no cap, cost $0. The subcommands are `platform-check` and `free-smoke`: an image too old to know them
    fails instead of running the paid ones.
  * PAID, only a workflow_dispatch the owner presses: the builds described below (`platform-build`, `smoke`; both refuse
    any other event).
Either way the run removes the projects it created (`remove-list` / `remove-projects` / `remove-record`), except a
project that a paid run really built.

The paid run, as the owner ordered it on 2026-11-29:

"no Sentry. Instead, an automatic self-test: Claude itself runs real builds of everything 148AI can build today ... to
see the errors that arise, and from those errors we know what to fix." On 2026-11-30 the owner cut the
hard daily cap to $3 ("yes at 3 dollars, and I want to SEE results") and ordered the build INSIDE the platform ("1 תבנה את
זה בתוך הפלטפורמה", then "2 אני איתך": a server-issued token for his account). The per-build cap of $2 is unchanged
(DECISIONS.md). $3 funds ONE build a night (3 // 2): the kind rotates each day, so every kind is built once every
len(kinds) days.

A paid run builds projects on the owner's account through the production routes, like omni_prod.postdeploy_checks
(which this reuses: the local API, discovery, contract, approval, build, the ledger read), so the build is in his History
and opens in his preview tab. This module adds only what a daily run needs:
  * WHICH build: derived from the output_profile registry (a profile per executable family, and for a page family one
    kind per page type), never a hand list. A kind with no brief, or a brief for no kind, stops the run. A family the
    registry declares unsupported is named, loudly, in every run.
  * WHO: `owner_token` issues a session for pricing.OWNER_ACCOUNT_ID only, for at most an hour, purpose-tagged.
  * HOW MUCH: a hard daily cap, checked before every build against the cost of every selftest build recorded earlier
    today (the `nightly-selftest-result` artifacts of this workflow) plus this run's own. A build whose cost was not
    captured counts as the whole per-build cap, never as zero. A run that was refused before it sent POST .../builds
    counts $0.
  * WHAT HAPPENED: one result per build (status, stage of failure, error code, provider cost, project and build id, the
    link to open it), a notice per result, a JSON artifact, and the failure as a build incident record
    (omni_prod.build_incidents, record mode only, no GitHub issue is opened here; PR #585).

Every value that is not known raises (CLAUDE.md section 3).
"""
from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import nightly_free

BRIEFS = Path(__file__).with_name('selftest_briefs.json')
SCHEMA = 'omni_prod.selftest_briefs/1'
ARTIFACT = 'nightly-selftest-result'          # the workflow uploads `<ARTIFACT>-<run_id>-<run_attempt>`
MAX_ARTIFACT_PAGES = 30

# The owner's decisions: 2026-11-29 ("once a day, ~6 builds, one per output type, estimated up to ~$12/day; the
# existing $2-per-build cap stays"), then 2026-11-30 ("כן ב3 דולר ואני רוצה לראות תוצאה"): $3 a day. Code, not
# configuration: changing a cap is a reviewed change. The owner, 2026-11-30 (morning): "if one real build cost $1, you
# still have $2 to spend on another ... whatever the budget allowed": builds start while the remaining budget still
# covers the per-build cap, so $3 is used as fully as it can be and never exceeded (check_cap).
DAILY_CAP_USD = Decimal('3')
PER_BUILD_CAP_USD = Decimal('2')
PLATFORM_WAIT_SECONDS = 25 * 60  # queue wait plus the build, which stops itself at 1020 s (queueing.BUILD_*)
BUILD_TIMEOUT_SECONDS = 28 * 60  # only bounds a hung container: the wait above ends first
PURPOSE = 'nightly_selftest'     # written into the session id of every token this module issues (creator_sessions)
TOKEN_TTL_SECONDS = 3600         # the most IdentityService.issue_purpose_session allows
TITLE_PREFIX = 'בדיקה לילית'      # the project title: "<prefix> \u2013 DD.MM"
TERMINAL = ('ready', 'failed', 'cancelled', 'canceled')
MAX_BUILDS_PER_RUN = 3     # kinds planned per night; check_cap decides how many start (two $1 builds, one $2 build, ...)

READY, FAILED = 'ready', 'failed'
PLANNED = 'planned'        # the free run's pass: an approved, priced plan and no build
PRESSED = 'workflow_dispatch'   # SELFTEST_EVENT of the only runs that may spend


class SelftestError(RuntimeError):
    """The self-test cannot run honestly (a missing brief, a cap that cannot be checked): it stops, it never defaults."""


class NotStarted(SelftestError):
    """A configuration error found BEFORE the build's first API call (no project, no discovery, no model call): nothing
    was spent. It is printed under NOT_STARTED_TITLE, the one line `result_from_output` accepts as proof of that."""


NOT_STARTED_TITLE = 'selftest not started'


class DailyCapReached(SelftestError):
    pass


# ---- which builds ---------------------------------------------------------------------------------------------

def kinds() -> list[str]:
    """Every kind of build the output_profile registry says the pipeline builds today, in a fixed order: a profile
    with page types (a website) yields `family:page_type`, any other profile yields its family."""
    from .output_profile import PROFILES
    out: list[str] = []
    for family in sorted(PROFILES):
        types = PROFILES[family].page_types
        out.extend(f'{family}:{t}' for t in types) if types else out.append(family)
    return out


def unsupported() -> dict[str, str]:
    """Families the registry declares unsupported, with the registry's own reason: named in every run, never built."""
    from .output_profile import UNSUPPORTED
    return {family: u.reason for family, u in sorted(UNSUPPORTED.items())}


def load_briefs(path: Path = BRIEFS, expected: list[str] | None = None) -> dict[str, dict]:
    """The fixed briefs, checked against the registry both ways: a kind without a brief, or a brief for a kind the
    registry does not have, raises. Each brief is a realistic Hebrew request and the customer's answers."""
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema') != SCHEMA:
        raise SelftestError(f'{path.name}: unknown schema {data.get("schema")!r}')
    briefs = data.get('briefs')
    if not isinstance(briefs, dict) or not briefs:
        raise SelftestError(f'{path.name}: no briefs')
    want = kinds() if expected is None else list(expected)
    missing, extra = sorted(set(want) - set(briefs)), sorted(set(briefs) - set(want))
    if missing or extra:
        raise SelftestError(f'the briefs do not match the output_profile registry: no brief for {missing}, '
                            f'a brief for no kind {extra}')
    for kind, b in briefs.items():
        request = b.get('request')
        if not isinstance(request, str) or len(request.strip()) < 40 or not re.search('[א-ת]', request):
            raise SelftestError(f'brief {kind!r}: the request must be a Hebrew customer request, not {request!r}')
        if not isinstance(b.get('answers'), dict):
            raise SelftestError(f'brief {kind!r}: answers must be an object')
    return briefs


def select(day: date, all_kinds: list[str], cap: Decimal = DAILY_CAP_USD, per_build: Decimal = PER_BUILD_CAP_USD,
           count: int = MAX_BUILDS_PER_RUN):
    """Tonight's kinds in order: a window of `count` that moves ONE kind a day, so each kind comes first once every
    len(kinds) days and the budget (check_cap, before each build) decides how far down the window the night gets.
    Returns (kinds tonight, kinds not tonight). Deterministic in the date."""
    if per_build <= 0 or cap < per_build:
        raise SelftestError(f'the daily cap {cap} cannot fund one build of {per_build}')
    n = count
    if len(all_kinds) <= n:
        return list(all_kinds), []
    start = day.toordinal() % len(all_kinds)
    rotated = all_kinds[start:] + all_kinds[:start]
    return rotated[:n], rotated[n:]


# ---- how much -------------------------------------------------------------------------------------------------

def _money(value) -> Decimal | None:
    if value is None:
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise SelftestError(f'a cost that is not a number: {value!r}')
    if not d.is_finite() or d < 0:
        raise SelftestError(f'a cost that is not a non-negative number: {value!r}')
    return d


def charged(build: dict, per_build: Decimal = PER_BUILD_CAP_USD) -> Decimal:
    """What a result counts against the cap: its recorded cost, or the whole per-build cap when the cost is unknown."""
    cost = _money(build.get('cost_usd'))
    return per_build if cost is None else cost


def spent_on(day: date, records: list[dict], per_build: Decimal = PER_BUILD_CAP_USD) -> Decimal:
    """Total charged by the result records of one UTC day. A record of another day is not counted; a record with no
    date raises, because a number that cannot be placed in a day cannot be checked against a daily cap."""
    total = Decimal('0')
    for rec in records:
        if not isinstance(rec.get('date'), str):
            raise SelftestError('a result record has no date')
        if rec['date'] == day.isoformat():
            total += sum((charged(b, per_build) for b in rec.get('builds') or []), Decimal('0'))
    return total


def check_cap(spent: Decimal, cap: Decimal = DAILY_CAP_USD, per_build: Decimal = PER_BUILD_CAP_USD) -> None:
    """Called before every build: the worst case of the next build (its whole per-build cap) must fit under the cap."""
    if spent + per_build > cap:
        raise DailyCapReached(f'daily cap reached: ${spent} charged today, the next build may cost up to ${per_build}, '
                              f'the cap is ${cap}')


class _KeepNoAuth(HTTPRedirectHandler):
    """The artifact download redirects to blob storage, which must not receive the GitHub token."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.headers.pop('Authorization', None)
            new.unredirected_hdrs.pop('Authorization', None)
        return new


def _get(url: str, token: str) -> bytes:
    req = Request(url, headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                                'X-GitHub-Api-Version': '2022-11-28'})
    with build_opener(_KeepNoAuth).open(req, timeout=30) as response:
        return response.read()


def fetch_records(repo: str, token: str, day: date, get=_get) -> list[dict]:
    """Every selftest result recorded on `day` (UTC): the artifacts of earlier runs of this workflow. Any failure to
    read them raises: a run that cannot see what was spent today does not spend."""
    if not token or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo or ''):
        raise SelftestError('the daily cap cannot be checked: GITHUB_TOKEN and GITHUB_REPOSITORY are required')
    records: list[dict] = []
    for page in range(1, MAX_ARTIFACT_PAGES + 1):
        query = urlencode({'per_page': 100, 'page': page})
        rows = json.loads(get(f'https://api.github.com/repos/{repo}/actions/artifacts?{query}', token))['artifacts']
        for art in rows:
            name = str(art.get('name', ''))
            if art.get('expired') or str(art.get('created_at', ''))[:10] != day.isoformat():
                continue
            if name != ARTIFACT and not name.startswith(ARTIFACT + '-'):   # one artifact per run attempt: ALL attempts count
                continue
            blob = zipfile.ZipFile(io.BytesIO(get(art['archive_download_url'], token)))
            names = [n for n in blob.namelist() if n.endswith('result.json')]
            if len(names) != 1:
                raise SelftestError(f'artifact {art.get("id")} holds {len(names)} result.json files, not one')
            records.append(json.loads(blob.read(names[0])))
        # newest first: once a row is older than `day`, every later row is too
        if len(rows) < 100 or any(str(a.get('created_at', ''))[:10] < day.isoformat() for a in rows):
            return records
    raise SelftestError(f'the selftest artifacts of today were not reached within {MAX_ARTIFACT_PAGES} pages: refusing to guess what was spent')


# ---- the owner's token ----------------------------------------------------------------------------------------

def owner_token(identity, user_id: str | None = None) -> str:
    """A short session token for the OWNER'S account and for nothing else (the owner, 2026-11-30: "2 אני איתך"): the
    self-test builds on his account through the production routes, so each build is in his History and opens in his
    preview tab. The lock is here, not in the caller: any account id other than pricing.OWNER_ACCOUNT_ID raises; the
    session lives TOKEN_TTL_SECONDS (an hour at most, IdentityService refuses more) and its durable session id carries the
    purpose (`ses_nightly_selftest_...` in creator_sessions), so every such session is auditable. The token is returned
    to the caller and never printed or logged here; the workflow exposes no way to pass an account id."""
    from .pricing import OWNER_ACCOUNT_ID
    if user_id is not None and user_id != OWNER_ACCOUNT_ID:
        raise SelftestError('the self-test token is issued for the owner account only')
    if not hasattr(identity, 'issue_purpose_session'):
        raise SelftestError('the self-test needs the durable account store (OMNI_CREATOR_PERSISTENCE=postgres)')
    return identity.issue_purpose_session(OWNER_ACCOUNT_ID, purpose=PURPOSE, ttl_seconds=TOKEN_TTL_SECONDS)


def project_title(day: date) -> str:
    return f'{TITLE_PREFIX} – {day:%d.%m}'


def open_link(base_url: str | None) -> str:
    """Where the owner opens the build: the platform's own address (OMNI_PUBLIC_BASE_URL). The app has no per-project
    address (it opens the last project of the signed-in account), so the project is found by its title in the list."""
    base = (base_url or '').strip().rstrip('/')
    if not re.fullmatch(r'https://[^\s<>"\']+', base):
        raise SelftestError('OMNI_PUBLIC_BASE_URL must be set to the platform\'s https address: the notice must carry a link '
                            'the owner can open, so no build is started without one')
    return base


# ---- the build, through the platform ---------------------------------------------------------------------------

def cost_of(reservation: dict | None) -> str | None:
    """The build's provider cost from its credit reservation: settled, else actual; None when neither is recorded (the cap
    then counts the whole per-build cap). The API's build view strips every `*_usd` key, so the ledger row is read."""
    for key in ('settled', 'actual'):
        value = (reservation or {}).get(key)
        if value is not None:
            return str(_money(value))
    return None


def run_platform_build(kind: str, brief: dict, *, day: date, base_url: str, identity, api, discover, approve_spec,
                       plan_approve, start_build, reservation, clock, sleep, free: bool = False, say=None,
                       wait_seconds: int = PLATFORM_WAIT_SECONDS, poll_seconds: int = 20) -> dict:
    """`kind` as the owner through the production routes: a project titled for tonight, discovery with the brief's own
    answers, spec approval, the priced plan and its approval. `free` stops there. Otherwise the build is started and
    waited for. The project's id is said (`say`) the moment it exists, so the removal step knows it even if this process
    dies. The session is revoked at the end, whatever happened. A build that does not finish in `wait_seconds` is
    reported as failed, never as ready."""
    link = open_link(base_url)                                   # before any token and any spend
    say = say or (lambda line: print(line, flush=True))
    token = owner_token(identity)
    started = clock()
    out = {'kind': kind, 'project_title': project_title(day), 'link': link, 'project_id': None, 'build_id': None,
           'mode': 'free' if free else 'paid'}
    step, build_requested = 'create_project', False
    try:
        status, body = api('POST', '/api/v28/projects', {'title': out['project_title']}, token)
        if status != 200:
            raise SelftestError(f'create project: HTTP {status}')
        out['project_id'] = body.get('id') or body.get('project_id') or body['project']['id']
        say(nightly_free.created_line(out['project_id']))
        step = 'discovery'
        discover(token, out['project_id'], brief['request'], brief['answers'])
        step = 'spec_approval'
        revision = approve_spec(token, out['project_id'])      # the approval may save a new revision: plan that one
        step = 'plan_approval'
        approved = plan_approve(token, out['project_id'], revision, brief['request'])
        if free:
            out.update(status=PLANNED, error_code=None, message='', contract_id=approved['plan'],
                       approval_id=approved['approval'], cost_usd='0')
        else:
            step, build_requested = 'build', True                # from here on a build may exist, whatever the answer
            out['build_id'] = start_build(token, out['project_id'], brief['request'], approved)
            deadline = started + wait_seconds
            view = {}
            while clock() < deadline:
                status, view = api('GET', f"/api/v28/projects/{out['project_id']}/builds/{out['build_id']}", None, token)
                if status == 200 and str(view.get('status', '')).lower() in TERMINAL:
                    break
                sleep(poll_seconds)
            else:
                out.update(status=FAILED, error_code='build_wait_timeout',
                           message=f'the build did not finish within {wait_seconds} s (status {view.get("status")!r})')
                view = None
            if view is not None:
                ready = str(view.get('status', '')).lower() == 'ready'
                evidence = view.get('evidence') or {}
                out.update(status=READY if ready else FAILED, error_code=None if ready else (view.get('error_code') or 'unknown'),
                           message='' if ready else str(view.get('error_message') or view.get('message') or '')[:600],
                           version_id=view.get('result_version_id'), repair_rounds=view.get('repair_rounds'),
                           failure_taxonomy=(evidence.get('failure_taxonomy') or [])[:20])
            out['cost_usd'] = cost_of(reservation(out['build_id']))
    except Exception as exc:                                     # a route, the database, a timeout: failed loudly, with the step
        out.update(status=FAILED, error_code=type(exc).__name__, message=str(exc)[:600], step=step)
        out.setdefault('cost_usd', None if build_requested else '0')   # nothing was asked to be built: nothing was spent
    finally:
        try:
            identity.logout(token)
        except Exception as exc:                                 # it expires in an hour either way, but it is said, never silent
            print(f'::warning title=selftest logout::the self-test session could not be revoked ({type(exc).__name__}); it expires within an hour')
    if out['status'] == FAILED:
        out.setdefault('step', step)
    out['seconds'] = int(clock() - started)
    return out


# ---- what happened --------------------------------------------------------------------------------------------

def parse_platform(text: str) -> dict | None:
    """The platform build's payload: the LAST `NIGHTLY_BUILD {json}` line of the container's output, else None."""
    payload = None
    for line in text.splitlines():
        if line.startswith('NIGHTLY_BUILD '):
            try:
                payload = json.loads(line[len('NIGHTLY_BUILD '):])
            except json.JSONDecodeError:
                payload = None
    return payload if isinstance(payload, dict) else None


MAX_CAUSE_LINES = 12
MAX_CAUSE_LINE_CHARS = 300
# The log is public, so a cause line carries what diagnoses a crash and never an error's TEXT or a source line: a message can
# hold a host, a user, a log tail or what a customer wrote.
_CLASS = re.compile(r'((?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*(?:Error|Exception)|psycopg\.errors\.\w+)(?::|$)')
_FRAME = re.compile(r'File "(?:[^"]*/)?((?:omni_prod|scripts)/[A-Za-z0-9_/]+\.py)", line (\d+)')
_ANNOTATION = re.compile(r'::(error|warning) title=([A-Za-z0-9 _-]{1,40})::')
_MISSING_ALONE = re.compile(r"(?:[\w/.-]*python[\d.]*: |ModuleNotFoundError: )?No module named '?[A-Za-z_][\w.]*'?")


def _cause_of(line: str) -> str | None:
    """The part of one output line that may be published, or None."""
    if line.startswith('Traceback ('):
        return 'Traceback (most recent call last)'
    if frame := _FRAME.match(line):
        return f'{frame[1]}:{frame[2]}'
    if _MISSING_ALONE.fullmatch(line):                       # a module name and nothing else: a worker image without this module
        return line
    if note := _ANNOTATION.match(line):
        return f'{note[1]} annotation: {note[2]}'
    if cls := _CLASS.match(line):
        return cls[1]
    return None


def cause_lines(text: str) -> list[str]:
    """Why a container failed, from the filtered lines the workflow keeps of its output (`$i.out`, `smoke.out`): the
    traceback header, the frames of our own code as file:line, each exception's class, the title of each error or warning
    annotation, and a `No module named` line. Message text and source lines are dropped. The payload lines are not causes.
    Every line is redacted and cut, the last MAX_CAUSE_LINES are kept (a traceback ends with its cause). Before this the
    result said only `exit code 1 and no payload`, and the cause was thrown away (review of #594, 2026-11-30)."""
    from .secret_redaction import redact
    found = []
    for raw in (text or '').splitlines():
        line = raw.strip()
        if not line or line.startswith(('NIGHTLY_BUILD ', 'NIGHTLY_SMOKE ')):
            continue
        if kept := _cause_of(line):
            found.append(redact(kept)[:MAX_CAUSE_LINE_CHARS])
    return found[-MAX_CAUSE_LINES:]


def failure_stage(taxonomy) -> str:
    """The deepest verification layer of the build's failure taxonomy; 'platform_build' when it records none."""
    best, best_round = '', -1
    for item in taxonomy or []:
        if isinstance(item, dict) and isinstance(item.get('round_index'), int) and item.get('layer') \
                and item['round_index'] >= best_round:
            best, best_round = str(item['layer']), item['round_index']
    return best or 'platform_build'


def result_from_output(kind: str, index: int, text: str, rc: int, run_id: str, free: bool = False) -> dict:
    """One build's result from what its container printed and its exit code. A payload with a nonzero exit, or a zero
    exit with no payload, is a failure; so is a ready build with no link, no project or no build id."""
    payload = parse_platform(text)
    spend = _money(payload.get('cost_usd')) if payload else None
    # A build refused before its first API call spent nothing: the container said so under NOT_STARTED_TITLE and printed
    # no payload. Only that pair counts as $0; any other missing payload stays charged the whole per-build cap.
    # The refusal prints exactly one line and exits 1; a marker among other output (a crash, a timeout) is not it.
    kept = [ln.strip() for ln in (text or '').splitlines() if ln.strip()]
    refused_before_start = (payload is None and rc == 1 and len(kept) == 1
                            and kept[0].startswith(f'::error title={NOT_STARTED_TITLE}::'))
    if refused_before_start:
        spend = Decimal('0')
    if free:                      # a free check cannot pay (nightly_free), and it is never charged, whatever it printed
        spend = Decimal('0')
    known = spend is not None
    over = known and spend > PER_BUILD_CAP_USD            # the $2 cap is the platform's job; a build past it is a defect
    wanted, needed = ((PLANNED, ('contract_id', 'approval_id', 'project_id', 'link')) if free
                      else (READY, ('build_id', 'project_id', 'link')))
    ok = (payload is not None and rc == 0 and payload.get('status') == wanted and not over
          and all(payload.get(k) for k in needed) and not (free and payload.get('build_id')))
    code = 'per_build_cap_exceeded' if over else (payload or {}).get('error_code')
    if free and (payload or {}).get('build_id'):
        code = 'build_started_in_free_run'
    message = (payload or {}).get('message') or ''
    if over:
        message = f'the build cost ${spend}, over the per-build cap of ${PER_BUILD_CAP_USD}'
    if not ok and not message:
        message = f'exit code {rc}' + ('' if payload else ' and no NIGHTLY_BUILD payload in its output')
    return {
        'kind': kind, 'index': index, 'build_id': (payload or {}).get('build_id') or (None if free else f'nightly-{run_id}-{index}'),
        'project_id': (payload or {}).get('project_id'), 'project_title': (payload or {}).get('project_title'),
        'link': (payload or {}).get('link'),
        'status': wanted if ok else FAILED, 'mode': 'free' if free else 'paid', 'step': (payload or {}).get('step'),
        'stage': '-' if ok else ('per_build_cap' if over else (payload or {}).get('step') if free and payload else
                                 failure_stage((payload or {}).get('failure_taxonomy')) if payload else 'no_payload'),
        'error_code': None if ok else (code or ('no_payload' if payload is None else 'unknown')),
        'cost_usd': str(spend) if known else None, 'cost_known': known,
        'cost_basis': ('free run: no build and no paid call' if free else
                       'refused before the build started: no project, no model call' if refused_before_start else
                       'no build was requested' if payload and not payload.get('build_id') and spend == 0 else
                       'credit reservation of the build' if known else 'not captured: counted as the per-build cap'),
        'seconds': (payload or {}).get('seconds'), 'exit_code': rc,
        'message': message if not ok else '', 'failure_taxonomy': ((payload or {}).get('failure_taxonomy') or [])[:20],
        'cause': [] if ok else cause_lines(text),
    }


def provisional_result(kind: str, index: int, run_id: str) -> dict:
    """The entry written to the ledger BEFORE a build's container starts (review of #594, 2026-11-30): charged the whole
    per-build cap and failed, so a run that dies, is cancelled or times out while the build runs still leaves its
    spend in result.json, which the workflow uploads even then. `record` replaces it with the real result."""
    return {'kind': kind, 'index': index, 'build_id': f'nightly-{run_id}-{index}', 'project_id': None, 'project_title': None,
            'link': None, 'status': FAILED, 'stage': 'in_flight', 'error_code': 'build_not_recorded',
            'cost_usd': str(PER_BUILD_CAP_USD), 'cost_known': False,
            'cost_basis': 'provisional, written before the build started: counted as the per-build cap',
            'seconds': None, 'exit_code': None, 'provisional': True,
            'message': 'the build was started and no result was recorded for it (the run died, was cancelled or timed out)',
            'failure_taxonomy': []}


def put_result(builds: list, result: dict) -> list:
    """`result` replaces the provisional entry of the same index, else it is appended. A recorded (non-provisional)
    result is never replaced: a second result for one index raises."""
    for i, old in enumerate(builds):
        if old.get('index') == result['index']:
            if not old.get('provisional'):
                raise SelftestError(f"build {result['index']} already has a recorded result")
            return builds[:i] + [result] + builds[i + 1:]
    return builds + [result]


def record_incident(result: dict, build_incidents=None) -> dict:
    """A failed build as a build incident RECORD (omni_prod.build_incidents, PR #585, mode `record`): scrubbed, signed,
    with no account and no GitHub issue. Where that module is not on this commit the result says so; the failure is
    still in the result and the workflow still fails."""
    if build_incidents is None:
        try:
            from . import build_incidents
        except ImportError:
            return {'state': 'not_recorded', 'reason': 'omni_prod.build_incidents is not on this commit (PR #585)'}
    build_incidents.config_from_env({'OMNI_BUILD_INCIDENTS': 'record'})    # the mode this uses, validated by its own parser
    return {'state': 'recorded', 'record': build_incidents.build_record(
        build_id=result['build_id'], user_id='nightly-selftest', error_code=result['error_code'] or 'unknown',
        error_message=result['message'] or result['error_code'] or 'unknown',
        evidence={'failure_taxonomy': result.get('failure_taxonomy') or []}, env={'OMNI_BUILD_INCIDENTS': 'record'})}


def notice_line(result: dict) -> str:
    """One workflow line per result (CLAUDE.md section 9): status, cost, project and build ids, and where to open it."""
    if result.get('mode') == 'free':
        ok = result['status'] == PLANNED
        why = nightly_free.PLANNED_REASON
        if not ok:
            why = f"{nightly_free.STEPS.get(result.get('step'), 'הבדיקה לא רצה עד הסוף')} (שגיאה {_code(result['error_code'])})."
        return nightly_free.check_line(result['kind'], ok, why, result.get('project_id'))
    ok = result['status'] == READY
    body = (f"kind={result['kind']} status={result['status']} stage={result['stage']} error_code={result['error_code'] or '-'} "
            f"cost_usd={result['cost_usd'] if result['cost_known'] else 'unknown'} build_id={result['build_id']} "
            f"project_id={result.get('project_id') or '-'} "
            f"open={result.get('link') or 'none'}")
    if not ok:
        body += f" step={_code(result.get('step'))} message=the error text is not written to the public log"
    return f"::{'notice' if ok else 'error'} title=selftest build::{body}"


def cause_notices(result: dict) -> list[str]:
    """One `::error title=selftest cause::` line per cause line of a failed build, so the log says why, not only that."""
    return [f"::error title=selftest cause::{_escape(line)}" for line in result.get('cause') or []]


def _code(value) -> str:
    """An error class, code or step name as it may appear in the public log: a single short word, else 'unknown'.
    A build's or a database's error TEXT can carry a log tail, a host or a user, and is never printed."""
    text = str(value or '-')
    return text if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', text) else 'unknown'


def _escape(text: str) -> str:
    from .secret_redaction import redact
    return redact(text).replace('%', '%25').replace('\r', '').replace('\n', '%0A')


def redact_json(value):
    """Every string of a JSON-shaped value (dict keys and values, list items, at any depth) through the platform's one
    redactor, omni_prod.secret_redaction. result.json is uploaded as an artifact and read from other runs, so nothing
    free text (an error message, a failure taxonomy item, a smoke reason) may reach it raw (review of #594, 2026-11-30)."""
    from .secret_redaction import redact
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {(redact(k) if isinstance(k, str) else k): redact_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_json(v) for v in value]
    return value


# ---- the run ---------------------------------------------------------------------------------------------------

@dataclass
class Summary:
    day: str
    builds: list
    skipped_today: list
    unsupported: dict
    cap_reached: str | None = None
    smoke: list | None = None
    budget_stop: str | None = None
    free: bool = False

    @property
    def bad(self) -> list:
        passed = PLANNED if self.free else READY
        return [b for b in self.builds if b['status'] != passed]

    @property
    def smoke_failed(self) -> list:
        return [c for c in (self.smoke or []) if c.get('ok') is False]

    @property
    def failed(self) -> bool:
        return (self.cap_reached is not None or bool(self.bad) or bool(self.smoke_failed) or self.smoke is None)

    def to_dict(self) -> dict:
        """The one machine-readable summary the main session reads each morning (uploaded as the workflow artifact)."""
        charged_usd = sum((charged(b) for b in self.builds), Decimal('0'))
        return redact_json({   # free text (messages, taxonomy, smoke reasons) never reaches the artifact raw
            'schema': 'omni_prod.nightly_selftest_result/2', 'date': self.day, 'ok': not self.failed,
            'mode': 'free' if self.free else 'paid', 'smoke': self.smoke, 'builds': [
                {k: b.get(k) for k in ('kind', 'project_title', 'status', 'stage', 'error_code', 'cost_usd', 'cost_known',
                                       'link', 'project_id', 'build_id', 'message', 'seconds', 'failure_taxonomy', 'cause')}
                for b in self.builds],
            'not_run_today': self.skipped_today, 'unsupported': self.unsupported, 'cap_reached': self.cap_reached,
            'budget_stop': self.budget_stop,
            'budget': {'cap_usd': str(DAILY_CAP_USD), 'per_build_cap_usd': str(PER_BUILD_CAP_USD),
                       'charged_this_run_usd': str(charged_usd), 'remaining_usd': str(DAILY_CAP_USD - charged_usd)},
            'charged_usd': str(charged_usd)})


def finish_lines(summary: Summary) -> list[str]:
    lines = [f'::warning title=selftest unsupported::{fam}: not built, the registry says: {why}'
             for fam, why in summary.unsupported.items()]
    if summary.skipped_today:
        lines.append("::notice title=selftest rotation::not run tonight: " + ', '.join(summary.skipped_today))
    if summary.budget_stop:
        lines.append(f'::notice title=selftest budget::{_escape(summary.budget_stop)}')
    if summary.smoke is None:
        lines.append('::error title=selftest smoke::the smoke checks left no result')
    if summary.cap_reached:
        lines.append(f'::error title=selftest daily cap::{_escape(summary.cap_reached)}')
    bad = summary.bad
    total = sum((charged(b) for b in summary.builds), Decimal('0'))
    if summary.free:
        lines.append(nightly_free.NOT_COVERED)
        lines.append(f"::{'error' if summary.failed else 'notice'} title=selftest result::{len(summary.builds)} plans checked, "
                     f"{len(summary.builds) - len(bad)} passed, {len(bad)} failed, {len(summary.smoke_failed)} smoke checks "
                     "failed, $0: nothing was built")
        return lines
    lines.append(f"::{'error' if summary.failed else 'notice'} title=selftest result::{len(summary.builds)} builds, "
                 f"{len(summary.builds) - len(bad)} ready, {len(bad)} failed, {len(summary.smoke_failed)} smoke checks failed, "
                 f"charged ${total} of the ${DAILY_CAP_USD} daily cap")
    return lines


# ---- command line, called by the workflow ---------------------------------------------------------------------

def _summary(state: Path, builds: list, today_file: Path) -> Summary:
    info = json.loads(today_file.read_text())
    def read(name):
        f = state / name
        return f.read_text() if f.exists() else None
    smoke = json.loads(read('smoke.json')) if read('smoke.json') else None
    ran = {b['kind'] for b in builds}
    return Summary(info['date'], builds, [k for k in info['kinds'] if k not in ran] + info['not_today'], info['unsupported'],
                   read('cap_reached.txt'), smoke, read('budget_stop.txt'), bool(info.get('free')))


def _state(argv: list[str]) -> Path:
    if '--state' not in argv:
        raise SelftestError('--state <dir> is required')
    return Path(argv[argv.index('--state') + 1])


def _arg(argv: list[str], name: str) -> str:
    if name not in argv:
        raise SelftestError(f'{name} is required')
    return argv[argv.index(name) + 1]


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _require_pressed(env) -> None:
    """A run that may spend is one the owner pressed. The workflow passes its own event name."""
    if env.get('SELFTEST_EVENT') != PRESSED:
        raise NotStarted(f'SELFTEST_EVENT={env.get("SELFTEST_EVENT")!r}: only a {PRESSED} run may spend')


def _free_process(pd) -> None:
    """Before the API is imported: no key, no spend, and only the listed requests (omni_prod.nightly_free)."""
    import os
    nightly_free.neutralise(os.environ)
    pd.REQUEST_GATE = nightly_free.gate


def _smoke(env, free: bool = False) -> int:
    """smoke / free-smoke: the checks of omni_prod.nightly_smoke, inside the worker image like platform-build. Prints one
    `NIGHTLY_SMOKE [json]` line. The owner token is issued the same locked way and revoked at the end."""
    from . import nightly_smoke
    from . import postdeploy_checks as pd
    try:
        if free:
            _free_process(pd)
        else:
            _require_pressed(env)
        pd.start_api()
        identity = pd.pool_identity()
        token = owner_token(identity)
    except SelftestError as exc:                  # this module's own fixed sentences
        print(f'::error title=selftest smoke::{_escape(f"{type(exc).__name__}: {exc}")}')
        return 1
    except Exception as exc:                      # anything else may quote a connection string or a log: its class only
        print(f'::error title=selftest smoke::בדיקות העשן לא התחילו ({type(exc).__name__}). פרטי השגיאה לא נכתבים ביומן הציבורי.')
        return 1
    try:
        from .pricing import OWNER_ACCOUNT_ID
        project: list = []

        def smoke_project():
            if not project:
                project.append(pd.new_project(token, f'בדיקת עשן לילית – {_today():%d.%m}'))
                print(nightly_free.created_line(project[0]), flush=True)
            return project[0]

        def get_page(path):
            from urllib import request as ur, error as ue
            try:
                with ur.urlopen(pd.BASE + path, timeout=20) as r:
                    return r.status, r.read(200000).decode('utf-8', 'replace')
            except ue.HTTPError as exc:
                return exc.code, ''

        def workers():
            from redis import Redis
            from rq import Worker
            conn = Redis.from_url(env['OMNI_REDIS_URL'])
            return len([w for w in Worker.all(connection=conn) if 'omni-builds' in w.queue_names()])

        def guards():
            from .pricing import m5_founder_account, owner_account
            bad = []
            if not owner_account(OWNER_ACCOUNT_ID):
                bad.append('חשבון הבעלים לא מזוהה כבעלים')
            if m5_founder_account('usr_not_the_owner'):
                bad.append('פטור המייסד חל על חשבון נוסף')
            return bad

        probe = nightly_smoke.Probe(
            token=token, owner_id=OWNER_ACCOUNT_ID, api=pd.api, get_page=get_page, smoke_project=smoke_project,
            build_workers=workers, sandbox_health=env.get('SANDBOX_HEALTH', 'unknown'),
            launch_preview=lambda p, v: pd.preview_launch(token, p, v, seconds=240),
            sql=pd.sql, founder_guards=guards, free=free)
        results = nightly_smoke.run_checks(probe)
    finally:
        try:
            identity.logout(token)
        except Exception as exc:
            print(f'::warning title=selftest logout::the smoke session could not be revoked ({type(exc).__name__}); it expires within an hour')
    print('NIGHTLY_SMOKE ' + json.dumps(results, ensure_ascii=False))
    return 0


def _platform_build(argv: list[str], env, free: bool = False) -> int:
    """platform-build --kind K: runs INSIDE the worker image on the worker host, like omni_prod.postdeploy_checks (the
    local API, the production database and queue, a worker that picks the build up). The brief comes in the environment
    (SELFTEST_REQUEST, SELFTEST_ANSWERS); it takes no account id. Prints one `NIGHTLY_BUILD {json}` line, never the token."""
    import time
    try:
        if env.get('OMNI_NIGHTLY_SELFTEST') != '1':      # without the marker the owner's build would be unbounded (pricing.nightly_selftest_build)
            raise NotStarted('OMNI_NIGHTLY_SELFTEST=1 is required: it is what bounds a self-test build at the per-build cap')
        kind = _arg(argv, '--kind')
        try:
            answers = json.loads(env.get('SELFTEST_ANSWERS', ''))
        except json.JSONDecodeError as exc:
            raise NotStarted(f'SELFTEST_ANSWERS is not JSON: {exc}')
        brief = {'request': env.get('SELFTEST_REQUEST', ''), 'answers': answers}
        if not brief['request'].strip() or not isinstance(answers, dict):
            raise NotStarted('SELFTEST_REQUEST and SELFTEST_ANSWERS are required')
        try:
            open_link(env.get('OMNI_PUBLIC_BASE_URL'))     # the link the notice carries: checked before the API starts
        except SelftestError as exc:
            raise NotStarted(str(exc)) from exc
        if not free:
            _require_pressed(env)
        from . import postdeploy_checks as pd
        if free:
            _free_process(pd)
        pd.start_api()
        payload = run_platform_build(
            kind, brief, day=_today(), base_url=env.get('OMNI_PUBLIC_BASE_URL', ''), identity=pd.pool_identity(),
            api=pd.api, discover=lambda t, p, r, a: pd.run_discovery(t, p, r, known=a), approve_spec=pd.approve_spec,
            plan_approve=pd.plan_and_approve, start_build=pd.start_build, reservation=pd.reservation, clock=time.monotonic,
            sleep=time.sleep, free=free)
    except NotStarted as exc:
        print(f'::error title={NOT_STARTED_TITLE}::{_escape(str(exc))}')
        return 1
    except SelftestError as exc:
        print(f'::error title=selftest::{_escape(str(exc))}')
        return 1
    print('NIGHTLY_BUILD ' + json.dumps(payload, ensure_ascii=False))
    return 0 if payload.get('status') == (PLANNED if free else READY) else 1


def _remove_projects(argv: list[str]) -> int:
    """remove-projects --id A [--id B]: inside the worker image; DELETE each project as the owner, one line per id. The
    process is neutralised like a free check: removing a project never needs a provider."""
    from . import postdeploy_checks as pd
    ids = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == '--id']
    try:
        _free_process(pd)
        pd.start_api()
        identity = pd.pool_identity()
        token = owner_token(identity)
    except Exception as exc:
        print(f'::error title=selftest remove::המחיקה לא התחילה ({type(exc).__name__}). פרטי השגיאה לא נכתבים ביומן הציבורי.')
        return 1
    try:
        return nightly_free.remove_projects(ids, token, pd.api, lambda line: print(line, flush=True))
    finally:
        try:
            identity.logout(token)
        except Exception as exc:
            print(f'::warning title=selftest logout::the removal session could not be revoked ({type(exc).__name__}); it expires within an hour')


def _builds(state: Path) -> list[dict]:
    return json.loads((state / 'builds.json').read_text()) if (state / 'builds.json').exists() else []


def _run_outputs(state: Path) -> tuple[list[str], dict[str, str]]:
    """(remove, {kept id: why}) from what this run's containers printed (`*.out` under the state directory of this run)."""
    outputs = [f.read_text(encoding='utf-8', errors='replace') for f in sorted(state.glob('*.out'))]
    return nightly_free.to_remove(outputs, _builds(state))


def _remove_record(state: Path, text: str) -> int:
    """What the removal did, into result.json and the log: every project that stays is named with its reason, a tick is
    printed only for projects that were removed, and a project that should have been removed fails the run."""
    remove, kept = _run_outputs(state)
    removed, failed, by_state = nightly_free.removal_outcome(remove, text)
    kept = {**kept, **by_state}
    # a result can name a project whose container never printed its NIGHTLY_PROJECT line: the worker image predates it
    unreported = sorted({b['project_id'] for b in _builds(state) if b.get('project_id')} - set(remove) - set(kept))
    for project_id, why in failed.items():
        print(f'::error title=selftest removal::✗ הפרויקט {project_id} לא נמחק ({_escape(why)}). צריך למחוק אותו ידנית.')
    for project_id, why in kept.items():
        print(f'::notice title=selftest removal::○ הפרויקט {project_id} לא נמחק: {_escape(nightly_free.KEPT_WHY.get(why, why))}.')
    for project_id in unreported:
        print(f'::warning title=selftest removal::○ הפרויקט {project_id} לא נמחק: ה-image של ה-worker ישן ולא דיווח שהוא נוצר '
              'בריצה הזו. צריך למחוק אותו ידנית.')
    if removed:
        print(f'::notice title=selftest removal::✓ נמחקו {len(removed)} פרויקטים שהריצה יצרה.')
    elif not (failed or kept or unreported):
        print('::warning title=selftest removal::○ לא נמחק שום פרויקט: אף קונטיינר לא דיווח על מזהה פרויקט. אם ה-image של '
              'ה-worker ישן, פרויקט שנוצר נשאר בחשבון; אחרת לא נוצר פרויקט.')
    path = state / 'result.json'
    if path.exists():
        data = json.loads(path.read_text())
        data['cleanup'] = {'removed': removed, 'not_removed': failed, 'kept': kept, 'unreported': unreported}
        data['ok'] = bool(data.get('ok')) and not failed
        path.write_text(json.dumps(redact_json(data), ensure_ascii=False, indent=1))
    return 1 if failed else 0


def main(argv: list[str] | None = None, env=None) -> int:
    """plan [--free] --state D: print how many builds run today (N); write N.kind, N.request, N.answers and the ledger of today
    (the GITHUB_REPOSITORY and GITHUB_TOKEN of the environment read the artifacts).
    gate --state D: exit 3, loudly, when the next build may not fit under the daily cap.
    provisional --state D --kind K --index N --run-id I: write the build's $2 entry to result.json BEFORE it starts.
    record --state D --kind K --index N --output F --rc C --run-id I: append one result, print its notice.
    finish --state D: print the summary, write result.json, exit 1 when anything failed.
    The free run uses `plan --free`, `free-smoke`, `platform-check --kind K` and `record --free`, and neither gate nor
    provisional. After either run: remove-list --state D prints the ids to remove, remove-projects --id ... removes them
    (inside the image), remove-record --state D --output F records the outcome."""
    import os
    argv = list(sys.argv[1:] if argv is None else argv)
    env = os.environ if env is None else env
    if not argv or argv[0] not in ('plan', 'gate', 'record', 'finish', 'platform-build', 'smoke', 'smoke-record', 'provisional',
                                   'platform-check', 'free-smoke', 'remove-list', 'remove-projects', 'remove-record'):
        print('usage: python -m omni_prod.nightly_selftest plan|gate|provisional|record|finish|remove-list|remove-record '
              '--state DIR ... | platform-build|platform-check --kind K | smoke|free-smoke | remove-projects --id ID',
              file=sys.stderr)
        return 2
    if argv[0] in ('platform-build', 'platform-check'):
        return _platform_build(argv, env, free=argv[0] == 'platform-check')
    if argv[0] in ('smoke', 'free-smoke'):
        return _smoke(env, free=argv[0] == 'free-smoke')
    if argv[0] == 'remove-projects':
        return _remove_projects(argv)
    cmd, state = argv[0], _state(argv)
    state.mkdir(parents=True, exist_ok=True)
    ledger, today_file, results = state / 'ledger.json', state / 'today.json', state / 'builds.json'
    try:
        if cmd == 'remove-list':
            print(' '.join(_run_outputs(state)[0]))
            return 0
        if cmd == 'remove-record':
            return _remove_record(state, Path(_arg(argv, '--output')).read_text(encoding='utf-8', errors='replace'))
        if cmd == 'plan':
            day = _today()
            free = '--free' in argv
            briefs = load_briefs()
            todays, later = select(day, list(briefs))        # load_briefs proved the briefs ARE kinds()
            ledger.write_text(json.dumps([] if free else       # a free run spends nothing: there is no cap to check
                              fetch_records(env.get('GITHUB_REPOSITORY', ''), env.get('GITHUB_TOKEN', ''), day)))
            today_file.write_text(json.dumps({'date': day.isoformat(), 'kinds': todays, 'not_today': later,
                                              'unsupported': unsupported(), 'free': free}))
            results.write_text('[]')
            (state / 'limits.env').write_text(f'BUILD_TIMEOUT_SECONDS={BUILD_TIMEOUT_SECONDS}\n')
            for i, kind in enumerate(todays, 1):                 # the files the workflow's loop reads: no JSON in shell
                (state / f'{i}.kind').write_text(kind)
                (state / f'{i}.request').write_text(briefs[kind]['request'], encoding='utf-8')
                (state / f'{i}.answers').write_text(json.dumps(briefs[kind]['answers']))
            print(len(todays))
            return 0
        if cmd == 'smoke-record':
            from . import nightly_smoke
            text = Path(_arg(argv, '--output')).read_text(encoding='utf-8', errors='replace')
            rc = int(_arg(argv, '--rc'))
            payload = None
            for line in text.splitlines():
                if line.startswith('NIGHTLY_SMOKE '):
                    try:
                        payload = json.loads(line[len('NIGHTLY_SMOKE '):])
                    except json.JSONDecodeError:
                        payload = None
            causes: list[str] = []
            if not isinstance(payload, list) or not payload:           # the container died: one loud failed line, never a pass
                causes = cause_lines(text)
                payload = [{'name': 'בדיקות העשן', 'ok': False, 'mark': nightly_smoke.FAIL,
                            'reason': f'בדיקות העשן לא רצו עד הסוף (קוד יציאה {rc}).', 'cause': causes}]
            (state / 'smoke.json').write_text(json.dumps(payload, ensure_ascii=False))
            print('\n'.join([*nightly_smoke.notice_lines(payload), *cause_notices({'cause': causes})]))
            return 0
        builds = json.loads(results.read_text())
        if cmd == 'gate':
            day = date.fromisoformat(json.loads(today_file.read_text())['date'])
            records = json.loads(ledger.read_text()) + [{'date': day.isoformat(), 'builds': builds}]
            try:
                check_cap(spent_on(day, records))
            except DailyCapReached as exc:
                if builds:       # this run already built: the budget is used as far as it goes, which is the plan, not a failure
                    (state / 'budget_stop.txt').write_text(str(exc))
                    print(f'::notice title=selftest budget::the budget is used, no further build tonight: {_escape(str(exc))}')
                    return 4
                (state / 'cap_reached.txt').write_text(str(exc))          # nothing built and no room: loud, and the run fails
                print(f'::error title=selftest daily cap::{_escape(str(exc))}')
                return 3
            return 0
        if cmd == 'provisional':
            kind, index = _arg(argv, '--kind'), int(_arg(argv, '--index'))
            builds = put_result(builds, provisional_result(kind, index, _arg(argv, '--run-id')))
            results.write_text(json.dumps(builds, ensure_ascii=False))
            (state / 'result.json').write_text(json.dumps(   # on disk BEFORE the container starts: the artifact has it even if the run dies
                _summary(state, builds, today_file).to_dict(), ensure_ascii=False, indent=1))
            return 0
        if cmd == 'record':
            kind, index = _arg(argv, '--kind'), int(_arg(argv, '--index'))
            text = Path(_arg(argv, '--output')).read_text(encoding='utf-8', errors='replace')
            result = result_from_output(kind, index, text, int(_arg(argv, '--rc')), _arg(argv, '--run-id'),
                                        free='--free' in argv)
            if result['status'] == FAILED:
                result['incident'] = record_incident(result)
                if result['incident']['state'] != 'recorded':
                    print(f"::warning title=selftest incident::{result['incident']['reason']}")
            builds = put_result(builds, result)
            results.write_text(json.dumps(builds, ensure_ascii=False))
            (state / 'result.json').write_text(json.dumps(   # result.json after EVERY build: a run that dies keeps its spend
                _summary(state, builds, today_file).to_dict(), ensure_ascii=False, indent=1))
            print('\n'.join([notice_line(result), *cause_notices(result)]))
            return 0
        summary = _summary(state, builds, today_file)
        planned = len(json.loads(today_file.read_text())['kinds'])
        if len(builds) != planned and summary.cap_reached is None and summary.budget_stop is None:
            raise SelftestError(f'{len(builds)} results for {planned} planned builds: a build left no result')
        (state / 'result.json').write_text(json.dumps(summary.to_dict(), ensure_ascii=False, indent=1))
        print('\n'.join(finish_lines(summary)))
        return 1 if summary.failed else 0
    except SelftestError as exc:
        print(f'::error title=selftest::{_escape(str(exc))}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
