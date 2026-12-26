"""Neon preview-branch hygiene (Michael 2026-11-11, after 72): 166 preview branches, none used.

The Neon-Vercel integration creates `preview/<git branch>` in 148ai-db-v2 for every preview deployment and never
removes it. This tool:
  * --only <git ref>   deletes that one branch's database (the PR-closed policy)
  * (default)          prunes every `preview/*` branch whose git branch has no open PR and is older than --min-age-hours,
                       at most --max-delete per run (the daily run applies it with 24 hours only when the repository
                       variable NEON_PRUNE_APPLY is "true"; otherwise it lists)
  * --reset-before T   resets from its parent (main) every preview branch whose data was taken from main before T,
                       where T is the time the latest migration landed in main (Michael 2026-11-11). "Data taken"
                       = the later of the branch's creation and its last reset -- a testable condition, never "looks
                       old". Only preview/* branches; their data is disposable test data.
  * --check-schema-only  warehouse 110 (the owner 2026-11-29): a preview branch must hold no customer rows. The Neon
                       integration creates them with init_source=parent-data (a copy of Production). Such a branch is
                       reported red; with --apply it is deleted (its data is disposable), or, when its git branch has an
                       open PR and it is older than --min-age-hours, deleted and created again schema-only under the same
                       name (no customer row survives; a younger one is kept with a warning)
  * --create-schema-only REF   creates `preview/REF` from main as init_source=schema-only, empties public and applies the
                       bootstrap (schema + migration records + reference rows, no customer rows)
  * always             alerts (::error, exit 1) when more than --alert-over preview branches remain

Dry run unless --apply. Never touches a non-preview branch (main, backups), a protected or default branch; the prune never
touches the branch of an open PR (the schema-only check replaces it, see above). Every result line is its own GitHub annotation. No secret is printed: NEON_API_KEY and
GH_TOKEN come from the environment and are only sent to their own APIs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

NEON = 'https://console.neon.tech/api/v2'
GITHUB = 'https://api.github.com'
PREFIX = 'preview/'
HTTP_TIMEOUT_SECONDS = 60          # one Neon or GitHub request (urllib timeout)


def _call(base: str, method: str, path: str, token: str, accept: str = 'application/json'):
    req = urllib.request.Request(base + path, method=method,
                                 headers={'Authorization': 'Bearer ' + token, 'Accept': accept})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None


def _call_json(base: str, method: str, path: str, token: str, body: dict):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode(),
                                 headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
                                          'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None


SCHEMA_ONLY = 'schema-only'


def holds_customer_data(branch: dict) -> bool:
    """A preview branch is clean only when Neon says it was created schema-only. A missing or unknown init_source counts
    as holding data (fail closed): the tool never guesses that a branch is empty."""
    return branch.get('name', '').startswith(PREFIX) and branch.get('init_source') != SCHEMA_ONLY


def creation_body(parent_id: str, name: str) -> dict:
    return {'branch': {'name': name, 'parent_id': parent_id, 'init_source': SCHEMA_ONLY},
            'endpoints': [{'type': 'read_write'}]}


class NotEmptyBranch(RuntimeError):
    """Neon says schema-only but schema_migrations has rows: the branch may hold data and was not touched."""


def create_schema_only(project: str, ref: str, branches: list[dict], token: str, bootstrap_sql: str,
                       *, call_json=None, run_sql=None) -> tuple[str, str]:
    """(result, branch name). result: 'exists' | 'created'. Raises RuntimeError, loudly, on anything unexpected.
    The branch is emptied and bootstrapped ONLY if this call created it, Neon says it is schema-only, and
    schema_migrations is empty in it -- so a branch that holds data is never wiped by mistake."""
    call_json = call_json or _call_json
    run_sql = run_sql or _psql
    name = PREFIX + ref
    if not ref or ref.startswith('/') or '..' in ref:
        raise RuntimeError(f'refusing the branch ref {ref!r}')
    if any(b.get('name') == name for b in branches):
        return 'exists', name
    mains = [b for b in branches if b.get('default') or b.get('primary')]
    if len(mains) != 1:
        raise RuntimeError(f'expected exactly one default branch, found {len(mains)}')
    st, data = call_json(NEON, 'POST', f'/projects/{project}/branches', token, creation_body(mains[0]['id'], name))
    if st not in (200, 201) or not data:
        raise RuntimeError(f'creating {name} failed: HTTP {st}')
    made = data.get('branch') or {}
    if made.get('name') != name or made.get('init_source') != SCHEMA_ONLY or made.get('default') or made.get('primary'):
        raise RuntimeError(f'{name}: Neon did not create a non-default schema-only branch '
                           f'(init_source={made.get("init_source")!r}); not touching it')
    uris = data.get('connection_uris') or []
    if not uris:
        raise RuntimeError(f'{name}: no connection uri in the creation response')
    uri = uris[0]['connection_uri']
    print(f'::add-mask::{uri}')
    count = run_sql(uri, 'SELECT count(*) FROM schema_migrations').strip()
    if count != '0':
        raise NotEmptyBranch(f'{name}: schema_migrations holds {count!r} rows, so this is not an empty schema-only branch; '
                           'nothing was wiped')
    run_sql(uri, 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;')
    run_sql(uri, bootstrap_sql)
    return 'created', name


def _psql(uri: str, sql: str) -> str:
    """Runs `sql` (stdin) with ON_ERROR_STOP; the connection uri is never printed."""
    import subprocess
    try:
        r = subprocess.run(['psql', uri, '-v', 'ON_ERROR_STOP=1', '-tA'], input=sql, capture_output=True, text=True,
                           timeout=PSQL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:          # its own text carries the command line, which holds the uri
        raise RuntimeError(f'psql timed out after {PSQL_TIMEOUT_SECONDS} s') from None
    if r.returncode != 0:
        # redact BEFORE cutting: a cut in the middle of the uri would leave a piece that no longer matches it
        raise RuntimeError('psql failed: ' + (r.stderr.strip().splitlines() or ['?'])[-1].replace(uri, '***')[:200])
    return r.stdout


def neon_branches(project: str, token: str) -> list[dict]:
    out, cursor = [], None
    while True:
        path = f'/projects/{project}/branches?limit=400' + (f'&cursor={cursor}' if cursor else '')
        st, data = _call(NEON, 'GET', path, token)
        if st != 200:
            sys.exit(f'::error title=neon::listing branches failed: HTTP {st}')
        out += data.get('branches', [])
        cursor = (data.get('pagination') or {}).get('next')
        if not cursor or not data.get('branches'):
            return out


def open_pr_refs(repo: str, token: str) -> set[str]:
    refs, page = set(), 1
    while True:
        st, data = _call(GITHUB, 'GET', f'/repos/{repo}/pulls?state=open&per_page=100&page={page}', token,
                         'application/vnd.github+json')
        if st != 200:
            sys.exit(f'::error title=github::listing open PRs failed: HTTP {st}')
        if not isinstance(data, list):
            sys.exit(f'::error title=github::listing open PRs: page {page} is not a list')
        refs |= {p['head']['ref'] for p in data}
        if len(data) < 100:
            return refs
        page += 1


NEVER_DELETE_NAMES = ('main', 'master', 'production')


def never_delete_name(branch: dict) -> bool:
    """main or a backup (backup*, any case and separator), also under the preview/ prefix. Whatever the PR list says
    (protected, default and primary branches are kept by plan() and needs_reset() themselves)."""
    name = branch.get('name', '').lower().removeprefix(PREFIX)
    return name in NEVER_DELETE_NAMES or name.startswith('backup')


def pr_is_open_now(repo: str, ref: str, token: str) -> bool:
    """Asked again just before a delete: over 100 open PRs, one closing between two pages of the list hides another."""
    head = urllib.parse.quote(f'{repo.split("/")[0]}:{ref}', safe='')
    st, data = _call(GITHUB, 'GET', f'/repos/{repo}/pulls?state=open&head={head}&per_page=100&page=1', token,
                     'application/vnd.github+json')
    if st != 200 or not isinstance(data, list):
        raise RuntimeError(f'asking for an open PR of {ref} failed: HTTP {st}')
    return any(p['head']['ref'] == ref for p in data)


def refusal(open_refs: set[str], branches: list[dict]) -> str:
    """Why nothing at all may be deleted, or ''. A list that names none of the preview branches is not trusted: a wrong
    repository or token, or an integration that names its branches differently, would delete every open PR's database."""
    if not open_refs:
        return NO_OPEN_PRS
    if not any(b.get('name', '').removeprefix(PREFIX) in open_refs for b in branches if b.get('name', '').startswith(PREFIX)):
        return NO_MATCH
    return ''


def plan(branches: list[dict], open_refs: set[str], *, only: str | None, min_age_hours: float,
         now: dt.datetime) -> tuple[list[dict], list[tuple[dict, str]]]:
    """(delete, keep-with-reason) over the preview branches. Pure: the tests drive it."""
    delete, keep = [], []
    for b in branches:
        name = b.get('name', '')
        if not name.startswith(PREFIX):
            continue                                   # main, backups: never ours
        ref = name[len(PREFIX):]
        created = dt.datetime.fromisoformat(b['created_at'].replace('Z', '+00:00'))
        if b.get('protected') or b.get('default') or b.get('primary'):
            keep.append((b, 'protected'))
        elif never_delete_name(b):
            keep.append((b, 'protected'))
        elif only is not None and ref != only:
            continue
        elif ref in open_refs:                         # --only too: another open PR can use the same git branch
            keep.append((b, 'open PR'))
        elif only is None and (now - created).total_seconds() < min_age_hours * 3600:
            keep.append((b, 'younger than the minimum age'))
        else:
            delete.append(b)
    return delete, keep


def _created_at(branch: dict) -> dt.datetime | None:
    """The branch's creation time, or None when it is missing, not text, not a date, or has no time zone."""
    value = branch.get('created_at')
    if not isinstance(value, str):
        return None
    try:
        at = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def schema_only_plan(branches: list[dict], open_refs: set[str], *, min_age_hours: float,
                     now: dt.datetime) -> tuple[list[dict], list[dict], list[tuple[dict, str]]]:
    """(delete, replace, keep-with-reason) over the preview branches that hold a copy of Production data (warehouse 110:
    no customer rows may survive). It is plan() applied to those branches, so the protected and minimum-age rules are
    the same ones, not a second copy. `replace` = old enough and the git branch has an open PR: the branch is deleted and
    created again schema-only, so the PR keeps a preview database and no customer row. A branch with no readable
    creation time is never touched: plan() sees it as created now, and whatever it would delete is kept as 'age unknown'."""
    dirty = [b for b in branches if holds_customer_data(b)]
    unknown = {b['id'] for b in dirty if _created_at(b) is None}
    probe = [{**b, 'created_at': now.isoformat()} if b['id'] in unknown else b for b in dirty]
    original = {b['id']: b for b in dirty}
    old, kept = plan(probe, set(), only=None, min_age_hours=min_age_hours, now=now)
    delete, replace, keep = [], [], []
    for b in old:
        if b['id'] in unknown:
            keep.append((original[b['id']], 'age unknown'))
        elif b['name'][len(PREFIX):] in open_refs:
            replace.append(original[b['id']])
        else:
            delete.append(original[b['id']])
    for b, why in kept:
        keep.append((original[b['id']], why if why == 'protected' or b['id'] not in unknown else 'age unknown'))
    return delete, replace, keep


def _ts(value: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00')) if value else None


def data_taken_at(branch: dict) -> dt.datetime:
    """When the branch's data was copied from main: its creation, or its last reset if later."""
    times = [t for t in (_ts(branch.get('created_at')), _ts(branch.get('last_reset_at'))) if t]
    return max(times)


DEBOUNCE = dt.timedelta(hours=1)   # Michael 2026-11-11: migrations land in waves -- at most one reset per branch per hour


def needs_reset(branches: list[dict], migration_at: dt.datetime, now: dt.datetime | None = None) -> list[dict]:
    """Preview branches whose data predates the latest migration in main, and that were not reset in the last hour.
    Pure: the tests drive it."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for b in branches:
        if (not b.get('name', '').startswith(PREFIX) or b.get('protected') or b.get('default') or b.get('primary')
                or never_delete_name(b)):
            continue
        if b.get('init_source') == SCHEMA_ONLY:
            continue        # a reset restores the PARENT's rows: it would put Production's data back (warehouse 110)
        if not b.get('parent_id') or data_taken_at(b) >= migration_at:
            continue
        last = _ts(b.get('last_reset_at'))
        if last and now - last < DEBOUNCE:
            continue
        out.append(b)
    return out


def latest_migration_at(repo_root: str, ref: str = 'origin/main') -> tuple[str, str]:
    """(file, ISO time it landed on `ref`) -- read from git, never written down (Michael 2026-11-11 fix 1)."""
    import re
    import subprocess
    # The file list comes from `ref`'s tree, NOT the working tree -- probe #320, 2026-11-11: deployment-verify then checked
    # out the PREVIEW's commit, whose newest migration may be its own (not in main yet). Since #323 (2026-12-11) it checks
    # out main and only fetches the preview's commit; reading `ref` keeps the rule right for any checkout.
    names = subprocess.run(['git', '-C', repo_root, 'ls-tree', '--name-only', f'{ref}:infra/postgres'],
                           capture_output=True, text=True, check=True).stdout.split()
    files = sorted(n for n in names if re.fullmatch(r'\d{3}_.+\.sql', n))
    latest = files[-1]
    at = subprocess.run(['git', '-C', repo_root, 'log', '-1', '--diff-filter=A', '--format=%cI', ref, '--',
                         f'infra/postgres/{latest}'], capture_output=True, text=True).stdout.strip()
    if not at:
        raise RuntimeError(f'no landing time for {latest} on {ref}')
    return latest, at


KEEP_TEXT = {
    'protected': 'protected, default or primary; never touched',
    'younger than the minimum age': 'younger than the minimum age; replaced or deleted by a later run',
}


OPERATION_WAIT_SECONDS = 120      # the whole wait for Neon's asynchronous delete
OPERATION_POLL_SECONDS = 5        # fixed interval
CREATE_BACKOFF_SECONDS = (2, 4, 8, 16)   # retries after HTTP 423 only: one try plus four retries
PRUNE_TOTAL_SECONDS = 15 * 60     # a prune delete starts only if it can end by this; the steps after it need the rest
MAX_DELETE_PER_RUN = 50          # the default of --max-delete: what one run may delete
NO_OPEN_PRS = 'the list of open PRs is empty, so nothing is deleted'
NO_MATCH = 'no preview branch is named after any open PR, so the names are not trusted and nothing is deleted'
PSQL_TIMEOUT_SECONDS = 60         # one psql call
PSQL_CALLS_PER_REPLACEMENT = 3    # count of schema_migrations, DROP/CREATE SCHEMA, the bootstrap
JOB_TIMEOUT_SECONDS = 20 * 60     # = timeout-minutes of the job in neon-preview-branches.yml (a test compares them)
JOB_SAFETY_SECONDS = 60           # left over, for the summary line and for process start-up
JOB_START_ENV = 'JOB_STARTED_AT'  # epoch seconds, written by the first step of the job
# The longest ONE replacement can run, from this file's own limits: the DELETE; the wait (OPERATION_WAIT_SECONDS plus one
# request still in flight at its deadline); the create (every attempt at full timeout plus every backoff); the psql calls.
MAX_ONE_REPLACEMENT_SECONDS = (HTTP_TIMEOUT_SECONDS
                               + OPERATION_WAIT_SECONDS + HTTP_TIMEOUT_SECONDS
                               + (len(CREATE_BACKOFF_SECONDS) + 1) * HTTP_TIMEOUT_SECONDS + sum(CREATE_BACKOFF_SECONDS)
                               + PSQL_CALLS_PER_REPLACEMENT * PSQL_TIMEOUT_SECONDS)
REPLACE_TOTAL_SECONDS = JOB_TIMEOUT_SECONDS - JOB_SAFETY_SECONDS   # a replacement starts only if it can end inside this
# The longest ONE prune delete can run: the open-PR question, every DELETE attempt at full timeout, every backoff.
MAX_ONE_DELETE_SECONDS = HTTP_TIMEOUT_SECONDS * (len(CREATE_BACKOFF_SECONDS) + 2) + sum(CREATE_BACKOFF_SECONDS)
_wall = time.time
_clock = time.monotonic
_sleep = time.sleep


def wait_for_operations(project: str, delete_response, token: str) -> str:
    """Polls every operation the DELETE returned until it is 'finished'. '' on success, else the reason. Bounded."""
    ops = [o.get('id') for o in ((delete_response or {}).get('operations') or []) if isinstance(o, dict)]
    deadline = _clock() + OPERATION_WAIT_SECONDS
    for op in ops:
        if _clock() > deadline:                # one request at most after the deadline, however many operations there are
            return f'operation {op} not polled: the {OPERATION_WAIT_SECONDS} s wait is spent'
        while True:
            st, data = _call(NEON, 'GET', f'/projects/{project}/operations/{op}', token)
            status = ((data or {}).get('operation') or {}).get('status') if st == 200 else None
            if st != 200:
                return f'operation {op}: HTTP {st}'
            if status == 'finished':
                break
            if status in ('failed', 'error', 'cancelled', 'skipped'):
                return f'operation {op} ended {status!r}'
            if _clock() + OPERATION_POLL_SECONDS > deadline:
                return f'operation {op} still {status!r} after {OPERATION_WAIT_SECONDS} s'
            _sleep(OPERATION_POLL_SECONDS)
    return ''


OUTCOME_UNKNOWN = 'outcome unknown'
HOLDS_DATA = 'it may hold production data'


def still_holds_data(why: str) -> bool:
    """True when a failed replacement leaves customer rows (or may): the branch was not deleted, or the DELETE's outcome is
    unknown, or Neon created a branch that is not schema-only. 'DELETED but not created again' holds no rows."""
    return why.startswith(('not deleted', OUTCOME_UNKNOWN)) or HOLDS_DATA in why


def replace_schema_only(project: str, branch: dict, branches: list[dict], token: str) -> str:
    """Deletes `branch`, waits for Neon to finish deleting it, and creates preview/<ref> again, schema-only, through
    create_schema_only (the --create-schema-only path). Returns '' on success, else the reason. The bootstrap file is read
    BEFORE the delete. After the delete ANY exception is returned as text with its type: the ref is never lost. HTTP 423
    on the create (the name is still locked) is retried with a backoff; any other status fails at once."""
    import pathlib
    boot = pathlib.Path(__file__).resolve().parents[1] / 'infra/staging/bootstrap_neon_empty.sql'
    try:
        bootstrap = boot.read_text(encoding='utf-8')
    except OSError as exc:
        return f'not deleted: the bootstrap file is unreadable ({type(exc).__name__}: {exc})'
    try:
        st, data = _call(NEON, 'DELETE', f'/projects/{project}/branches/{branch["id"]}', token)
    except Exception as exc:  # noqa: BLE001 - a timeout can come after Neon took the request
        return f'{OUTCOME_UNKNOWN}: the DELETE raised {type(exc).__name__}: {exc}; the branch may or may not be deleted'
    if st not in (200, 202):
        return f'not deleted: HTTP {st}'
    seen = {'created': False, 'body': None}

    def create_call(*args):
        for delay in (*CREATE_BACKOFF_SECONDS, None):
            status, body = _call_json(*args)
            if status != 423 or delay is None:
                seen['created'] = status in (200, 201)
                seen['body'] = body
                return status, body
            _sleep(delay)

    stage = 'waiting for the delete'
    try:
        why = wait_for_operations(project, data, token)
        if why:
            return f'DELETED but not created again: {why}'
        stage = 'creating'
        create_schema_only(project, branch['name'][len(PREFIX):], [b for b in branches if b['id'] != branch['id']],
                           token, bootstrap, call_json=create_call)
    except Exception as exc:                      # noqa: BLE001 - after the delete nothing may hide the ref
        made = ((seen['body'] or {}).get('branch') or {}) if isinstance(seen['body'], dict) else {}
        if seen['created'] and (made.get('default') or made.get('primary') or made.get('init_source') != SCHEMA_ONLY):
            return (f'DELETED, then Neon created the branch but it is NOT schema-only '
                    f'(init_source={made.get("init_source")!r}); {HOLDS_DATA}, and it was not touched ({type(exc).__name__}: {exc})')
        if isinstance(exc, NotEmptyBranch):
            return (f'DELETED, then Neon created the branch and called it schema-only, but {exc}; {HOLDS_DATA}, '
                    f'and it was not touched')
        if seen['created']:
            return (f'DELETED, then the schema-only branch WAS created but its bootstrap failed '
                    f'({type(exc).__name__}: {exc}); it exists without the schema')
        return f'DELETED but not created again while {stage} ({type(exc).__name__}: {exc})'
    return ''


def delete_branch(project: str, branch_id: str, token: str):
    """HTTP status of the DELETE, or the error's type name. Neon answers 423 while the project runs another operation
    (the delete before this one), so that status alone is retried."""
    for delay in (*CREATE_BACKOFF_SECONDS, None):
        try:
            st, _ = _call(NEON, 'DELETE', f'/projects/{project}/branches/{branch_id}', token)
        except Exception as exc:              # noqa: BLE001 - one branch must not end the prune of the others
            return type(exc).__name__
        if st != 423 or delay is None:
            return st
        _sleep(delay)


def job_elapsed_seconds() -> float:
    """Seconds the job has run when this is called: now minus the epoch the first step wrote into JOB_STARTED_AT. Absent: a
    loud warning, and the run is measured from this process (the earlier steps are then not counted). Not a number: fatal."""
    raw = os.environ.get(JOB_START_ENV, '')
    if not raw:
        print(f'::warning title=job start unknown::{JOB_START_ENV} is not set; the time budget counts from this process only')
        return 0.0
    try:
        at = float(raw)
    except ValueError:
        raise SystemExit(f'{JOB_START_ENV}={raw!r} is not a number of epoch seconds') from None
    elapsed = _wall() - at
    if elapsed < 0:
        raise SystemExit(f'{JOB_START_ENV}={raw!r} is in the future')
    return elapsed


def _stop(rest: list[dict], reason: str) -> int:
    """Says, for every branch whose replacement was not started, `not replaced: <ref>`. Returns how many."""
    if rest:
        print(f'::error title=customer data in preview::stopped; not replaced: {", ".join(x["name"] for x in rest)} ({reason})')
    for x in rest:
        print(f'::error title=customer data in preview::not replaced: {x["name"]} (ref {x["name"][len(PREFIX):]})')
    return len(rest)


def check_schema_only(a, branches: list[dict], neon_key: str, gh_token: str) -> int:
    """warehouse 110, acceptance 2: no preview branch keeps customer rows. Dry run: red for each, saying what --apply would
    do. --apply: delete the old ones, REPLACE (delete, wait, create schema-only) the old ones whose PR is open, keep the
    young ones with a warning, fail on an unknown age. The first failed replace stops the run: the rest is untouched."""
    delete, replace, keep = schema_only_plan(branches, refs := open_pr_refs(a.repo, gh_token), min_age_hours=a.min_age_hours,
                                             now=dt.datetime.now(dt.timezone.utc))
    holding = delete + replace + [b for b, why in keep if why != 'protected']
    why_not = refusal(refs, branches)
    if a.apply and delete and why_not:                 # it would delete the branches it should replace
        print(f'::error title=prune refused::{why_not}')
        return 1
    failed, still = 0, 0
    started, before = _clock(), (job_elapsed_seconds() if a.apply and replace else 0.0)
    if not a.apply:
        for b, verb in [(b, 'would be deleted') for b in delete] + [(b, 'would be replaced by a schema-only branch') for b in replace]:
            print(f'::error title=customer data in preview::{b["name"]} holds a copy of Production '
                  f'(init_source={b.get("init_source")!r}); --apply: {verb}')
        for b, why in keep:
            if why == 'age unknown':
                print(f'::error title=customer data in preview::{b["name"]} has no readable created_at; kept, age unknown '
                      f'(--apply: fails)')
            elif why == 'protected':
                print(f'::notice title=customer data in preview::{b["name"]} ({KEEP_TEXT[why]})')
            else:
                print(f'::error title=customer data in preview::{b["name"]} holds a copy of Production '
                      f'(init_source={b.get("init_source")!r}); --apply: kept, {KEEP_TEXT[why]}')
        still = len(holding)
    else:
        for b, why in keep:
            if why == 'age unknown':
                failed += 1
                still += 1
                print(f'::error title=customer data in preview::{b["name"]} has no readable created_at; kept, age unknown')
            else:
                still += why != 'protected'
                print(f'::warning title=customer data in preview kept::{b["name"]} ({KEEP_TEXT[why]})')
        if len(delete) > a.max_delete:
            failed += 1
            still += len(delete) - a.max_delete
            print(f'::error title=customer data in preview::{len(delete) - a.max_delete} branches left for the next run '
                  f'(at most {a.max_delete} deletes per run)')
        for b in delete[:a.max_delete]:
            try:
                if pr_is_open_now(a.repo, b['name'][len(PREFIX):], gh_token):
                    still += 1
                    print(f'::warning title=customer data in preview::{b["name"]} kept: its PR is open')
                    continue
            except Exception as exc:              # noqa: BLE001 - unknown is not closed
                failed += 1
                still += 1
                print(f'::error title=customer data in preview::not deleted {b["name"]}: {type(exc).__name__}: {exc}')
                continue
            try:
                st, _ = _call(NEON, 'DELETE', f'/projects/{a.project}/branches/{b["id"]}', neon_key)
            except Exception as exc:              # noqa: BLE001 - name the ref, say the outcome is unknown
                failed += 1
                still += 1
                print(f'::error title=customer data in preview::{b["name"]}: {OUTCOME_UNKNOWN}: the DELETE raised '
                      f'{type(exc).__name__}: {exc}')
                continue
            level, word = ('notice', 'deleted') if st in (200, 202) else ('error', 'not deleted')
            failed += st not in (200, 202)
            still += st not in (200, 202)
            print(f'::{level} title=customer data in preview::{word} {b["name"]} (init_source={b.get("init_source")!r}) HTTP {st}')
        for i, b in enumerate(replace):
            elapsed = before + _clock() - started
            if elapsed + MAX_ONE_REPLACEMENT_SECONDS > REPLACE_TOTAL_SECONDS:
                failed += 1
                still += _stop(replace[i:], f'{elapsed:.0f} s of the job spent and one replacement can take {MAX_ONE_REPLACEMENT_SECONDS} s; '
                                            f'the job ends at {JOB_TIMEOUT_SECONDS} s')
                break
            why = replace_schema_only(a.project, b, branches, neon_key)
            if why:
                still += still_holds_data(why)
                failed += 1
                print(f'::error title=customer data in preview::{b["name"]} (ref {b["name"][len(PREFIX):]}): {why}')
                still += _stop(replace[i + 1:], 'stopped after a failed replacement')
                break
            print(f'::notice title=customer data in preview::replaced {b["name"]}: schema-only again')
    print(f'::notice title=schema-only summary::{still} preview branches {"hold" if not a.apply else "still hold"} '
          f'production data')
    return 1 if (holding and not a.apply) or failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--project', required=True)
    ap.add_argument('--repo', required=True)
    ap.add_argument('--only', help='git ref whose preview database to delete (PR closed)')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--min-age-hours', type=float, default=1.0)
    ap.add_argument('--alert-over', type=int, default=50)
    ap.add_argument('--max-delete', type=int, default=MAX_DELETE_PER_RUN, help='the most branches one run deletes')
    ap.add_argument('--reset-before', help='ISO time the latest migration landed in main')
    ap.add_argument('--check-schema-only', action='store_true',
                    help='report (red) every preview branch that holds a copy of Production data; --apply deletes it')
    ap.add_argument('--create-schema-only', metavar='REF', help='create preview/REF as a schema-only branch (if missing)')
    ap.add_argument('--reset-only', action='store_true', help='apply the reset rule and stop (no pruning, no alert)')
    a = ap.parse_args(argv)
    if a.max_delete < 0:                          # a negative slice would delete all but the last few
        ap.error('--max-delete must be 0 or more')
    neon_key, gh_token = os.environ.get('NEON_API_KEY', ''), os.environ.get('GH_TOKEN', '')
    if not neon_key:
        print('::error title=neon::NEON_API_KEY is not set (repository secret)')
        return 2
    branches = neon_branches(a.project, neon_key)
    if a.create_schema_only:
        import pathlib
        boot = pathlib.Path(__file__).resolve().parents[1] / 'infra/staging/bootstrap_neon_empty.sql'
        try:
            result, name = create_schema_only(a.project, a.create_schema_only, branches, neon_key,
                                              boot.read_text(encoding='utf-8'))
        except RuntimeError as exc:
            print(f'::error title=schema-only branch::{exc}')
            return 1
        print(f'::notice title=schema-only branch::{name} {result}')
        return 0
    if a.check_schema_only:
        return check_schema_only(a, branches, neon_key, gh_token)
    if a.reset_before:
        if a.reset_before == 'latest':           # read from git, never written down
            import pathlib
            latest, at = latest_migration_at(str(pathlib.Path(__file__).resolve().parents[1]))
            print(f'::notice title=latest migration::{latest} landed in main at {at}')
            a.reset_before = at
        migration_at = _ts(a.reset_before)
        stale = needs_reset(branches, migration_at, dt.datetime.now(dt.timezone.utc))
        for b in stale:
            if not a.apply:
                print(f'::notice title=would reset::{b["name"]} data from {data_taken_at(b).isoformat()} < '
                      f'latest migration {migration_at.isoformat()}')
                continue
            st, _ = _call_json(NEON, 'POST', f'/projects/{a.project}/branches/{b["id"]}/restore', neon_key,
                               {'source_branch_id': b['parent_id']})
            level, word = ('notice', 'reset') if st in (200, 201, 202) else ('warning', 'not reset')
            print(f'::{level} title={word}::{b["name"]} {b["id"]} (data from {data_taken_at(b).isoformat()}) HTTP {st}')
        print(f'::notice title=reset summary::{len(stale)} preview branches predate the latest migration '
              f'({migration_at.isoformat()}); {"reset" if a.apply else "would be reset"}')
    if a.reset_only:
        return 0
    open_refs = open_pr_refs(a.repo, gh_token)
    why_not = '' if a.only else refusal(open_refs, branches)     # one closed PR's branch needs no other match
    if a.apply and why_not:
        print(f'::error title=prune refused::{why_not}')
        return 1
    if why_not:                                     # the list below must not promise what --apply would refuse
        print(f'::warning title=prune would be refused::{why_not}')
    delete, keep = plan(branches, open_refs, only=a.only, min_age_hours=a.min_age_hours,
                        now=dt.datetime.now(dt.timezone.utc))
    for b, why in keep:
        print(f'::notice title=keep::{b["name"]} ({why})')
    deleted, failed = 0, 0
    started, before = _clock(), (job_elapsed_seconds() if a.apply and delete else 0.0)
    for i, b in enumerate(delete):
        if i >= a.max_delete:
            print(f'::warning title=prune cap::{len(delete) - i} preview branches left for the next run '
                  f'(at most {a.max_delete} per run)')
            break
        if not a.apply:
            print(f'::notice title=would delete::{b["name"]} {b["id"]} created {b["created_at"]}')
            continue
        if before + _clock() - started + MAX_ONE_DELETE_SECONDS > PRUNE_TOTAL_SECONDS:
            print(f'::warning title=prune time spent::{len(delete) - i} preview branches left for the next run')
            break
        try:
            if pr_is_open_now(a.repo, b['name'][len(PREFIX):], gh_token):
                print(f'::notice title=keep::{b["name"]} (its PR opened during this run)')
                continue
        except Exception as exc:              # noqa: BLE001 - unknown is not closed
            failed += 1
            print(f'::error title=not deleted::{b["name"]} {b["id"]}: {type(exc).__name__}: {exc}')
            continue
        st = delete_branch(a.project, b['id'], neon_key)
        if st in (200, 202, 404):                      # 404: someone else deleted it; it is gone
            deleted += 1
            print(f'::notice title=deleted::{b["name"]} {b["id"]} created {b["created_at"]} (HTTP {st})')
        else:
            failed += 1
            print(f'::error title=not deleted::{b["name"]} {b["id"]}: HTTP {st}')
    remaining = sum(1 for b in branches if b.get('name', '').startswith(PREFIX)) - deleted
    print(f'::notice title=summary::preview branches {remaining} remaining; '
          f'{deleted if a.apply else min(len(delete), a.max_delete)} {"deleted" if a.apply else "would be deleted"}')
    if remaining > a.alert_over:
        print(f'::error title=too many preview branches::{remaining} preview branches (limit {a.alert_over})')
        return 1
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
