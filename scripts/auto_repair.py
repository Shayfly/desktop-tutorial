"""The Claude agents on the owner's Anthropic API key (owner, 2026-12-05). Documented in docs/ops/claude-agents.md.

  * The repair agent: a build that failed because of a bug in OUR code is handed to Claude, which fixes the code on a
    branch and opens a draft pull request.
  * The builder agent: when nothing needs a repair, an open issue labelled `agent-task` that the owner's account wrote
    is handed to Claude, which builds it the same way.
Nothing merges by itself: Claude Code reviews and merges under CLAUDE.md §2 (CI green on the exact SHA).

Money (owner, 2026-12-05: "תעשה תקציב של $100 לשניהם"):
  * TOTAL_CAP_USD is the ceiling for both agents together. The spend is read from a global source, the ledger issue
    (CLAUDE.md §4), never from the branch. A run starts only while the ledger leaves at least RUN_RESERVE_USD.
  * The cost of each run is the one Claude Code reports in its execution file; it is appended to the ledger after the
    run, even when the run failed. A run whose cost cannot be read records RUN_RESERVE_USD (fail closed).
  * One run is bounded by turns (MAX_TURNS), not by dollars, so a single run can exceed RUN_RESERVE_USD (estimate).

Sub-commands (each prints ::notice / ::error lines and fails loudly):
  pick    choose one failed build to repair, or else one owner task -> GITHUB_OUTPUT build_id, kind, ...
  record  append the run's cost to the ledger
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import urllib.request

TOTAL_CAP_USD = 100.0
RUN_RESERVE_USD = 3.0
MAX_TURNS = 30
TASK_LABEL = 'agent-task'
LOOKBACK_HOURS = 72
LEDGER_TITLE = 'auto-repair ledger'
LEDGER_LABEL = 'auto-repair-ledger'
PR_LABEL = 'auto-repair'

# A failure the code can fix: the build broke inside our pipeline.
REPAIRABLE = frozenset({
    'verification_failed', 'image_mismatch', 'worker_exception', 'release_policy_failed', 'worker_lost',
    'unsupported_dependency', 'site_content_invalid', 'quality_gate_failed', 'site_render_defect',
})
# A failure code cannot fix: the customer's request, a provider, the owner's account or configuration. Reported, no spend.
NOT_REPAIRABLE = frozenset({
    'rights_gate_not_clear', 'model_unavailable', 'model_budget_exhausted', 'provider_liability_unknown',
    'infrastructure_not_configured', 'cancelled', 'customer_cancelled',
})
_BUILD_LINE = re.compile(r'\bbuild=(bld_[0-9a-f]{32}|task-\d+)\b')
_BUILD_ID = re.compile(r'bld_[0-9a-f]{32}')
_COST_LINE = re.compile(r'^cost_usd=(\d+(?:\.\d+)?) ', re.M)


def classify(error_code: str | None) -> str:
    """'repair' or 'skip'. An unknown code is an error (CLAUDE.md §3: no silent default)."""
    if error_code in REPAIRABLE:
        return 'repair'
    if error_code in NOT_REPAIRABLE:
        return 'skip'
    raise ValueError(f'unknown build error_code {error_code!r}: add it to REPAIRABLE or NOT_REPAIRABLE')


def spent(comment_bodies) -> float:
    return round(sum(float(m) for body in comment_bodies for m in _COST_LINE.findall(body or '')), 4)


OWNER_LOGIN = 'Shayfly'
CAP_NOTICE = 'auto-repair cap reached'


def cap_notice(spent_usd: float) -> str:
    """The one message to the owner when the cap stops the agent (owner 2026-12-05: "אם מגיעים $70 לעדכן")."""
    return (f'@{OWNER_LOGIN} {CAP_NOTICE}: ${spent_usd:.2f} of ${TOTAL_CAP_USD:.0f} spent. '
            'No repair starts until the cap is raised in scripts/auto_repair.py.')


def ledger_builds(comment_bodies) -> set[str]:
    """Every build a run was charged for. A run that failed before its pull request still marks its build attempted,
    so one build cannot take run after run (review of #680)."""
    return {m for body in comment_bodies for m in _BUILD_LINE.findall(body or '')}


def outside_allowed(paths) -> list[str]:
    """The changed paths the agent may not touch: everything outside omni_prod/ and tests/, and the controls."""
    return [p for p in paths if not p.startswith(('omni_prod/', 'tests/')) or p.startswith('tests/negative_controls/')]


def may_start(spent_usd: float) -> bool:
    return TOTAL_CAP_USD - spent_usd >= RUN_RESERVE_USD


def run_cost(execution: object) -> float:
    """The run's cost from Claude Code's execution file (a list of messages; the last 'result' has total_cost_usd).
    Unreadable -> RUN_RESERVE_USD, so a lost cost still counts against the cap."""
    items = execution if isinstance(execution, list) else [execution]
    for item in reversed(items):
        if isinstance(item, dict) and item.get('type') == 'result' and isinstance(item.get('total_cost_usd'), (int, float)):
            cost = float(item['total_cost_usd'])
            if math.isfinite(cost) and cost >= 0:                       # NaN or a negative cost is not read (review of #680)
                return cost
    return RUN_RESERVE_USD


# ---- GitHub ----
def _gh(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request('https://api.github.com/repos/' + os.environ['GITHUB_REPOSITORY'] + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
                                          'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or 'null')


def _ledger() -> int:
    issues = _gh('GET', f'/issues?labels={LEDGER_LABEL}&state=all&per_page=10') or []
    for i in issues:
        if i.get('title') == LEDGER_TITLE:
            return i['number']
    return _gh('POST', '/issues', {'title': LEDGER_TITLE, 'labels': [LEDGER_LABEL],
                                   'body': f'Spend of the automatic repair agent. Cap ${TOTAL_CAP_USD:.0f} (owner 2026-12-05). '
                                           'One line per run: `cost_usd=<x> build=<id> run=<run id>`. Do not edit.'})['number']


def _ledger_bodies(number: int) -> list[str]:
    out, page = [], 1
    while page <= 50:                                                   # bounded: 5000 runs
        batch = _gh('GET', f'/issues/{number}/comments?per_page=100&page={page}') or []
        out += [c.get('body') or '' for c in batch]
        if len(batch) < 100:
            return out
        page += 1
    raise RuntimeError('ledger has more than 5000 comments')


def _attempted() -> set[str]:
    """Build ids that already have a repair pull request (any state): one attempt per build."""
    ids, page = set(), 1
    while page <= 20:
        batch = _gh('GET', f'/issues?labels={PR_LABEL}&state=all&per_page=100&page={page}') or []
        for i in batch:
            ids.update(re.findall(r'\bbld_[0-9a-f]{32}\b', (i.get('title') or '') + ' ' + (i.get('body') or '')))
        if len(batch) < 100:
            return ids
        page += 1
    raise RuntimeError('more than 2000 repair pull requests')


def _failed_builds(build_id: str | None):
    import psycopg
    with psycopg.connect(os.environ['OMNI_DATABASE_URL'], connect_timeout=15) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            if build_id:
                cur.execute("select id, error_code, coalesce(error_message,'') from build_jobs where id=%s and status='failed'",
                            (build_id,))
            else:
                cur.execute("select id, error_code, coalesce(error_message,'') from build_jobs where status='failed' "
                            "and created_at > now() - make_interval(hours => %s) order by created_at desc limit 50",
                            (LOOKBACK_HOURS,))
            return cur.fetchall()


def _out(**kv):
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
        for k, v in kv.items():
            v = str(v).replace('\n', ' ')[:900]
            f.write(f'{k}={v}\n')


def cmd_pick(args) -> int:
    number = _ledger()
    bodies = _ledger_bodies(number)
    used = spent(bodies)
    print(f'::notice title=repair budget::spent ${used:.2f} of ${TOTAL_CAP_USD:.0f}')
    if not may_start(used):
        print(f'::error title=repair budget::cap reached: ${used:.2f} spent, a run needs ${RUN_RESERVE_USD:.0f} left; no repair starts')
        if not any(CAP_NOTICE in b for b in bodies):                   # the owner asked to be told once (2026-12-05)
            _gh('POST', f'/issues/{number}/comments', {'body': cap_notice(used)})
        _out(build_id='')
        return 1
    done = _attempted() | ledger_builds(bodies)
    rows = _failed_builds(args.build_id)
    if args.build_id and not rows:
        print(f'::error title=repair::{args.build_id} is not a failed build')
        return 1
    for bid, code, msg in rows:
        if not _BUILD_ID.fullmatch(bid or ''):
            print(f'::error title=repair::a build id of unexpected shape was skipped: {str(bid)[:40]!r}')
            continue
        try:
            kind = classify(code)
        except ValueError as exc:                                       # one unknown code must not stop every repair
            print(f'::error title=unknown failure code::{bid}: {exc}')
            continue
        if kind == 'skip':
            print(f'::notice title=not a code bug::{bid} {code}: needs the owner, the customer or a provider, not a code fix')
            continue
        if bid in done:
            continue
        print(f'::notice title=repair::{bid} {code}')
        _out(build_id=bid, kind='repair', error_code=code, error_message=msg, spent=f'{used:.2f}',
             remaining=f'{TOTAL_CAP_USD - used:.2f}')
        return 0
    print('::notice title=repair::no failed build needs a code repair')
    tasks = owner_tasks(_open_tasks(), done)
    if tasks:
        t = tasks[0]
        print(f"::notice title=build task::#{t['number']} {t.get('title', '')[:120]}")
        _out(build_id=f"task-{t['number']}", kind='build', task_number=t['number'], spent=f'{used:.2f}',
             remaining=f'{TOTAL_CAP_USD - used:.2f}')
        return 0
    print('::notice title=build task::no open agent-task issue from the owner')
    _out(build_id='')
    return 0


def owner_tasks(issues, done) -> list[dict]:
    """Open `agent-task` issues the owner's account wrote, oldest first, never one already charged. An issue anyone
    else wrote is not a task: its text would steer a paid agent (review of #680)."""
    out = []
    for i in issues or []:
        if 'pull_request' in i or (i.get('user') or {}).get('login') != OWNER_LOGIN:
            continue
        if f"task-{i['number']}" in done:
            continue
        out.append(i)
    return sorted(out, key=lambda i: i['number'])


def _open_tasks() -> list[dict]:
    return _gh('GET', f'/issues?labels={TASK_LABEL}&state=open&per_page=100') or []


def cmd_paths(_args) -> int:
    paths = [p for p in sys.stdin.buffer.read().decode('utf-8', 'replace').split('\0') if p]
    bad = outside_allowed(paths)
    if bad:
        print('::error title=repair::the agent changed a path outside omni_prod/ and tests/; nothing is pushed: ' + ', '.join(bad))
        return 1
    return 0


def cmd_record(args) -> int:
    try:
        with open(args.execution_file, encoding='utf-8') as f:
            cost = run_cost(json.load(f))
    except (OSError, ValueError):
        cost = RUN_RESERVE_USD
        print(f'::warning title=repair cost::execution file unreadable; ${RUN_RESERVE_USD:.0f} recorded')
    _gh('POST', f'/issues/{_ledger()}/comments', {'body': f'cost_usd={cost:.4f} build={args.build_id} run={args.run_id}'})
    print(f'::notice title=repair cost::${cost:.4f} recorded for {args.build_id}')
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('pick'); a.add_argument('--build-id', default='')
    b = sub.add_parser('record'); b.add_argument('--execution-file', required=True)
    b.add_argument('--build-id', required=True); b.add_argument('--run-id', required=True)
    sub.add_parser('paths')
    args = p.parse_args(argv)
    if args.cmd == 'paths':
        return cmd_paths(args)
    if args.cmd == 'pick':
        if args.build_id and not re.fullmatch(r'bld_[0-9a-f]{32}', args.build_id):   # a task is never named by hand
            print('::error title=repair::build id must look like bld_<32 hex>'); return 1
        return cmd_pick(args)
    return cmd_record(args)


if __name__ == '__main__':
    sys.exit(main())
