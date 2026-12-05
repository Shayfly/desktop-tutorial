"""Negative controls in CI, readable without log access (2026-10-27).

Every tests/negative_controls/*.json spec names a deliberate breakage (exact text replaced once in a file) and the
EXACT set of tests that must fail because of it. For each control this copies the repository to a temp dir, applies
the mutation, runs pytest on the targets, and prints one ::notice with PASS|FAIL and the NAMES of the tests that
failed. A control that did not run -- mutation not applied, nothing collected, pytest crashed, an expected test
skipped -- is FAIL, never a silent pass. The sha256 of each spec's evidence files is printed as a ::notice too.
Exit 1 when any control FAILs.

  python scripts/run_negative_controls.py            # every spec
  python scripts/run_negative_controls.py pr154      # specs whose file name starts with pr154
  python scripts/run_negative_controls.py a b        # the union of both, each spec once; a name that matches nothing is FAIL

Parallel (2026-11-17): NC_JOBS=N runs N controls at once; each control's lines are buffered and printed in the same
order and format as a serial run. The pg job's step had been raised 5 -> 10 -> 14 minutes in two days and still ran
over (main: 8:56 to 11:37; a branch with one more spec: over 14). The owner's rule is to investigate, not to raise a
limit again: the time is 574 pytest starts in a row on a 4-core runner. On a real database (NC_ENV=pg) every worker
gets its own copy of the migrated database (CREATE DATABASE ... TEMPLATE, from NC_DB_URL) and its own Redis database
index (from NC_REDIS_URL): a test that empties build_jobs in one control never touches another control's data.
NC_JOBS=1 (the default) is the serial run, unchanged.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPECS = ROOT / 'tests' / 'negative_controls'
IGNORE = shutil.ignore_patterns('.git', 'node_modules', '__pycache__', '*.pyc', '.pytest_cache')


def notice(title: str, message: str) -> None:
    clean = ' '.join(str(message).replace('%', '%25').split())
    print(f'::notice title={title}::{clean}'[:4000], flush=True)


def _git(repo, *args, check=False):
    return subprocess.run(['git', '-c', 'user.name=nc', '-c', 'user.email=nc@localhost', *args], cwd=repo,
                          capture_output=True, text=True, check=check)


ENV = (os.getenv('NC_ENV') or '').strip()      # '' (v24-ci, no Postgres) | 'pg' (intake-budget-pg, real Postgres)
JOBS = int(os.getenv('NC_JOBS') or '1')        # not a number -> ValueError at start, never a silent default
RUNNER_SETTINGS = ('NC_JOBS', 'NC_DB_URL', 'NC_REDIS_URL', 'NC_SCOPE')
RUNNER_SETTINGS += ('NC_SHARD',)               # 2026-11-26: the shard (parse_shard below) never reaches a test either
RUNNER_SETTINGS += ('NC_COSTS',)               # 2026-11-30: nor does the cost table (CUSTOM_COSTS below)
if JOBS < 1:
    raise ValueError(f'NC_JOBS must be at least 1, not {JOBS}')
# NC_SCOPE (2026-11-22): 'all' runs every control that may run in this environment (v24-ci, and the default);
# 'declared' runs only the controls that say this environment matters to them -- `envs` names it, the control has
# its own `expect_failed_<env>`, or a target is a test of that environment (pg: a *_pg.py / *postgres* file). The pg
# job ran every spec a second time after v24-ci had run them all, grew past its 14-minute step limit on #499 (every
# control PASS, killed two specs before the end), and the job may not exceed 20 minutes. Any other value raises.
SCOPE = (os.getenv('NC_SCOPE') or 'all').strip()
if SCOPE not in ('all', 'declared'):
    raise ValueError(f"NC_SCOPE must be 'all' or 'declared', not {SCOPE!r}")
_ENV_TARGETS = {'pg': ('_pg', 'postgres')}


def parse_shard(value: str) -> tuple[int, int] | None:
    """NC_SHARD (2026-11-26): 'i/n' runs shard i of n (1 <= i <= n); unset or empty runs every spec. v24-ci ran every
    control in one job on 4 workers. Counted as the controls that run in v24-ci (not the pg job's own): all 1,200 of
    main 4690d01 took 9.6 minutes (run 45711355778); of the 1,217 of main 18dba53, 1,186 had run and 31 had not when
    the step's 18-minute limit stopped it (run 45713038574), on a runner about 1.9 times slower (the specs both runs
    share: 71.5 worker-minutes instead of 37.9). The job may not exceed 20 minutes, so parallel jobs share the controls
    instead of a raised limit. Any other value raises: a shard is never guessed."""
    if not value:
        return None
    m = re.fullmatch(r'(\d+)/(\d+)', value)
    if not m or not 1 <= int(m.group(1)) <= int(m.group(2)):
        raise ValueError(f"NC_SHARD must be 'i/n' with 1 <= i <= n, not {value!r}")
    return int(m.group(1)), int(m.group(2))


SHARD = parse_shard((os.getenv('NC_SHARD') or '').strip())


def work(spec: dict) -> int:
    """The controls of a spec that run here (runs_here): what a shard's time follows, and what its notice counts. A
    control for another environment only is named in its spec's SPEC line, not run."""
    return sum(1 for c in spec['controls'] if runs_here(c))


# NC_COSTS (2026-11-30): a cost table measured in THIS job's own environment, relative to the repository (browser-python:
# scripts/nc_browser_costs.json, seconds of the controls that run there, measured on main with NC_JOBS=2). Unset: v24-ci's table.
# The v24-ci table counts only the controls that run in v24-ci, so in a browser job it would weigh a spec by controls that
# do not run there; a table of the job's own seconds is used as measured, not scaled (cost() below).
CUSTOM_COSTS = (os.getenv('NC_COSTS') or '').strip()
COSTS_FILE = ROOT / (CUSTOM_COSTS or 'scripts/nc_spec_costs.json')
SECONDS_PER_CONTROL = 1.41         # a spec the table does not list: the table's mean (4,230 s over 3,006 controls, run 47434563518, a push to main with 15 shards, runner core count not printed)


def spec_costs() -> dict:
    """Measured seconds per spec file (2026-11-29). Raises when the table is unreadable: a shard is never balanced on a guess."""
    costs = json.loads(COSTS_FILE.read_text(encoding='utf-8'))['costs']
    bad = [k for k, v in costs.items()
           if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0]
    if bad:
        raise ValueError(f'{COSTS_FILE.name}: a cost must be a finite positive number: {bad[:3]}')
    return costs


def measured_work(spec: dict) -> int:
    """The controls of a spec that ran where scripts/nc_spec_costs.json was measured: v24-ci (no NC_ENV, every scope)."""
    return sum(1 for c in spec['controls'] if not c.get('envs') or '' in c['envs'])


def spec_counts() -> dict:
    """The controls each spec had when its seconds in the table were measured (2026-12-05, review of #669, S1). Without it
    a spec that GREW since the run (domain_profiles 10 -> 29 controls, crash_drill_safety 3 -> 20) was planned at the seconds of
    its old size. A table of the job's own seconds (NC_COSTS) has none: it is used as measured. Raises when the table lists a
    spec's seconds without its count: a shard is never balanced on a guess."""
    if CUSTOM_COSTS:
        return {}
    table = json.loads(COSTS_FILE.read_text(encoding='utf-8'))
    if 'controls' not in table:
        raise ValueError(f"{COSTS_FILE.name}: no 'controls' key: the seconds do not say how many controls they cover")
    counts, costs = table['controls'], table['costs']
    bad = [k for k, v in counts.items() if isinstance(v, bool) or not isinstance(v, int) or v <= 0]
    if bad or set(counts) != set(costs):
        raise ValueError(f"{COSTS_FILE.name}: 'controls' must give a positive whole number for exactly the specs of 'costs': "
                         f"{bad[:3] or sorted(set(counts) ^ set(costs))[:3]}")
    return counts


def cost(path, spec: dict, costs: dict) -> float:
    """Seconds a spec adds to its shard. The table is v24-ci's, where every control without `envs` runs, measured over the
    controls the spec had then (spec_counts): the seconds are scaled to the controls it has now. In another
    environment or scope (the pg job: NC_SCOPE=declared) only some of a spec's controls run, so its measured seconds are
    scaled by the share that does (2026-11-29: unscaled, the 94 controls of the pg job were spread by the seconds of
    specs that run nothing there, and one shard of four held most of them)."""
    if CUSTOM_COSTS and path.name in costs:
        return float(costs[path.name])
    if path.name not in costs or measured_work(spec) == 0:
        return float(work(spec) * SECONDS_PER_CONTROL)
    measured = spec_counts().get(path.name) or measured_work(spec)       # a name the counts lack (a test's own table): as it is
    seconds = float(costs[path.name]) * measured_work(spec) / measured
    if (ENV, SCOPE) == ('', 'all'):
        return seconds
    return max(0.01, seconds * min(1.0, work(spec) / measured_work(spec)))


MAX_UNIT_SECONDS = 120.0   # measured seconds above which one spec is cut into parts; see units()


def units(loaded: list, costs: dict) -> list[tuple[int, int, int, list[int], float]]:
    """The pieces the shards share: (spec index, part, parts, indexes of the controls that run here, seconds).
    A spec is ONE piece unless it costs more than MAX_UNIT_SECONDS: then it is cut into the fewest runs of consecutive
    controls that each stay under it (every control in exactly one part, each part at least one control). 2026-11-30:
    the repository turned private and `ubuntu-latest` went from 4 to 2 vCPU: the same specs ran 1.9 to 3.6 times slower
    (evidence-runs 527 s -> over 922 s for 45 of its 52 controls; image-weight 271 -> 706 s) and one spec of 527 s would
    not fit an 18-minute step on any shard however many there are. A spec with no control that runs here is one piece
    with no control: its SPEC line says so, as before."""
    out = []
    for si, (path, spec) in enumerate(loaded):
        here = [ci for ci, c in enumerate(spec['controls']) if runs_here(c)]
        seconds = cost(path, spec, costs)
        per = seconds / len(here) if here else seconds          # seconds of one control; a part holds as many as stay under the cap
        parts = math.ceil(len(here) / max(1, int(MAX_UNIT_SECONDS // per))) if here and per > 0 else 1
        size, extra = divmod(len(here), parts)
        at = 0
        for part in range(parts):
            take = size + (1 if part < extra else 0)
            chunk = here[at:at + take]
            at += take
            out.append((si, part + 1, parts, chunk, seconds * len(chunk) / len(here) if here else seconds))
    return out


def plan(loaded: list, n: int) -> list[list[tuple[int, int, int, list[int], float]]]:
    """The pieces of each of n shards. Every control that runs here is in exactly one piece of exactly one shard: the
    costliest pieces go first (measured seconds, scripts/nc_spec_costs.json), each to the shard with the least cost so
    far, the lowest shard on a tie. The same specs always give the same shards. 2026-11-29: they were balanced by the
    NUMBER of controls, but controls differ 100-fold in time (spec evidence-runs alone 434 s): on main 6e33832 the shards
    took 6.8, 17.5, 17.5 and 10.1 minutes, and shard 2 of #577, #570, #583, #586, #558, #589 and #587 hit its 18-minute limit."""
    pieces = units(loaded, spec_costs())
    totals, out = [0.0] * n, [[] for _ in range(n)]
    for piece in sorted(pieces, key=lambda u: (-u[4], loaded[u[0]][0].name, u[1])):
        k = min(range(n), key=lambda s: (totals[s], s))
        out[k].append(piece)
        totals[k] += piece[4]
    return [sorted(x, key=lambda u: (u[0], u[1])) for x in out]


def shards(loaded: list, n: int) -> list[list[int]]:
    """The spec indexes each of n shards touches (a spec cut into parts is in several; see plan())."""
    return [sorted({u[0] for u in part}) for part in plan(loaded, n)]


_marked: dict = {}


def _target_marked(target: str, env: str) -> bool:
    """A target test that reaches a real database or Redis when one is configured behaves differently in the pg job even
    when its name does not say so (48 controls on 2026-11-22, e.g. tests/test_venice_in_conversation.py). The rule is the
    repository's own (scripts/ci_test_coverage.needs_pg: a *_pg.py name or M4D2_DATABASE_URL), plus the Redis the pg job
    also provides (OMNI_TEST_REDIS_URL)."""
    key = (str(target), env)
    if key not in _marked:
        path = ROOT / str(target)
        hit = False
        if env == 'pg' and path.is_file():
            import importlib.util
            spec = importlib.util.spec_from_file_location('ci_test_coverage', pathlib.Path(__file__).with_name('ci_test_coverage.py'))
            cov = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cov)
            hit = cov.needs_pg(path) or 'OMNI_TEST_REDIS_URL' in path.read_text(encoding='utf-8', errors='replace')
        _marked[key] = hit
    return _marked[key]


def declares_env(control: dict, env: str = None) -> bool:
    env = ENV if env is None else env
    if env in (control.get('envs') or ()) or f'expect_failed_{env}' in control:
        return True
    targets = [str(t) for t in control.get('targets', ())]
    return (any(word in t for t in targets for word in _ENV_TARGETS.get(env, ()))
            or any(_target_marked(t, env) for t in targets))


def runs_here(control: dict) -> bool:
    if control.get('envs') and ENV not in control['envs']:
        return False
    return SCOPE == 'all' or declares_env(control)


def _with_path(url: str, path: str) -> str:
    from urllib.parse import urlsplit, urlunsplit
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, '/' + path, parts.query, parts.fragment))


def slot_env(slot: int, environ=None) -> dict:
    """The environment of one parallel worker: every variable that holds the job's database URL points at the
    worker's own database (nc_<slot>), every one that holds the job's Redis URL at its own index (slot + 1; 0 stays
    the job's). Only exact values are replaced; nothing else changes."""
    environ = os.environ if environ is None else environ
    extra = {}
    db, redis = (environ.get('NC_DB_URL') or '').strip(), (environ.get('NC_REDIS_URL') or '').strip()
    for source, target in ((db, _with_path(db, f'nc_{slot}') if db else ''),
                           (redis, _with_path(redis, str(slot + 1)) if redis else '')):
        if source:
            extra.update({k: target for k, v in environ.items() if v == source and k not in ('NC_DB_URL', 'NC_REDIS_URL')})
    return extra


def prepare_databases(jobs: int) -> None:
    """One copy of the migrated job database per worker. Loud on any failure: a shared database is never assumed."""
    db = (os.getenv('NC_DB_URL') or '').strip()
    if not db:
        raise SystemExit('NC_JOBS > 1 on a real database (NC_ENV=pg) needs NC_DB_URL: one database per worker')
    import psycopg
    from urllib.parse import urlsplit
    source = urlsplit(db).path.lstrip('/')
    import time
    with psycopg.connect(_with_path(db, 'template1'), autocommit=True) as conn:
        for slot in range(jobs):
            conn.execute(f'DROP DATABASE IF EXISTS nc_{slot}')
            for attempt in range(1, 6):          # a template cannot be copied while a session is on it: bounded
                try:
                    conn.execute(f'CREATE DATABASE nc_{slot} TEMPLATE "{source}"')
                    break
                except psycopg.errors.ObjectInUse:
                    if attempt == 5:
                        raise
                    print(f'NC-EVIDENCE databases: {source} is in use, copy {slot} retried ({attempt}/5)', flush=True)
                    time.sleep(2)
    print(f'NC-EVIDENCE databases: {jobs} copies of {source} (nc_0..nc_{jobs - 1})', flush=True)


def expected_for(spec: dict, env: str) -> list[str]:
    """The tests this environment must see fail. A control may name its own set per environment
    (`expect_failed_pg`): in pg the real-store tests run, so a mutation breaks them too."""
    return sorted(spec.get(f'expect_failed_{env}') or spec['expect_failed']) if env else sorted(spec['expect_failed'])


def verdict(failed, expected, env: str) -> tuple[bool, str]:
    """An expected test that did not fail is ALWAYS a FAIL (the control proves nothing). A test that failed beyond
    the expected set is a FAIL too -- except in pg, where it is reported as INFO: there the real-store tests also
    run and a mutation may break more than the set the spec names. Never the other way round."""
    missing = sorted(set(expected) - set(failed))
    extra = sorted(set(failed) - set(expected))
    ok = not missing and (not extra or env == 'pg')
    return ok, ((f' missing={missing}' if missing else '') + (f' extra={extra}' if extra and not ok else '')
                + (f' INFO extra failures in {env}: {extra}' if extra and ok else ''))


# #662 N-d, N-1: which environments run their controls without a browser. Every NC_ENV used in .github/workflows/*.yml
# (a2, browser, game, pg) and every `envs` / `expect_failed_<env>` of tests/negative_controls/*.json (a2, browser, game, pg),
# plus '' (v24-ci), is listed; a value in neither list is an error, never a silent default (CLAUDE.md 3).
ENVS_WITHOUT_A_BROWSER = ('', 'pg', 'a2')        # v24-ci, the Postgres jobs, the a2 job: no Chromium is wanted there
ENVS_WITH_A_BROWSER = ('browser', 'game')        # a real Chromium runs, under the browser lock in CI / on the shared machine


def no_browser(env: str) -> bool:
    """True when the controls of this environment run with OMNI_TESTS_NO_BROWSER=1: a test file with a real-browser class
    (tests/test_visual_motion.py) skips it where playwright and Chromium exist, so a control that expects none does not
    launch one outside the browser lock (CLAUDE.md 8a). `browser` and `game` keep their browser."""
    if env in ENVS_WITHOUT_A_BROWSER:
        return True
    if env in ENVS_WITH_A_BROWSER:
        return False
    raise ValueError(f'unknown NC_ENV {env!r}: expected one of {ENVS_WITHOUT_A_BROWSER + ENVS_WITH_A_BROWSER}')


def run_control(spec: dict, cid: str = 'NC', nc_env: str | None = None, out=None, env_extra=None) -> tuple[bool, str]:
    out = out or (lambda line: print(line, flush=True))
    without_browser = no_browser(ENV if nc_env is None else nc_env)       # an unknown environment raises before any work
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='nc-'))
    try:
        repo = tmp / 'repo'
        shutil.copytree(ROOT, repo, ignore=IGNORE)
        files = sorted({m['file'] for m in spec['mutations']})
        # The mutated files are tracked in a throw-away git repo of the copy, so the evidence is git's own diff and
        # a clean status after the restore -- not a claim by this script.
        _git(repo, 'init', '-q', check=True)
        _git(repo, 'add', '--', *files, check=True)
        _git(repo, 'commit', '-q', '-m', 'baseline', check=True)
        applied = []
        for m in spec['mutations']:
            path = repo / m['file']
            text = path.read_text(encoding='utf-8')
            found = text.count(m['old'])
            if found != 1:
                return False, f"DID NOT RUN: mutation not applied ({m['file']}: target text found {found} times, need 1)"
            line_no = text[:text.index(m['old'])].count('\n') + 1
            before = text.splitlines()[line_no - 1].strip()
            path.write_text(text.replace(m['old'], m['new']), encoding='utf-8')
            # Read the mutated file back: the evidence is the line as it now IS, not the line we meant to write.
            after = path.read_text(encoding='utf-8').splitlines()[line_no - 1].strip()
            applied.append(f"{m['file']}:{line_no} {m['old'].strip()!r} -> {after!r}")
            out(f"NC-EVIDENCE MUTATION {cid} applied: {m['file']}:{line_no}")
            out(f"NC-EVIDENCE MUTATION {cid}   before: {before}")
            out(f"NC-EVIDENCE MUTATION {cid}   after:  {after}")
        # A mutation that changed nothing must fail LOUDLY, never become a green control that tests nothing
        # (the code control of #162 went stale exactly like that in a759a13).
        if _git(repo, 'diff', '--quiet', '--', *files).returncode == 0:
            out(f"NC-EVIDENCE MUTATION {cid} FAILED: git diff is empty, the mutation changed nothing")
            return False, 'DID NOT RUN: the mutation changed nothing (git diff --quiet succeeded)'
        for line in _git(repo, 'diff', '-U0', '--', *files).stdout.splitlines():
            out(f"NC-EVIDENCE MUTATION {cid} diff: {line}")
        report = tmp / 'report.xml'
        proc_env = {**os.environ, **(env_extra or {}), 'PYTHONPATH': str(repo), 'OMNI_EVIDENCE_NOTICES': ''}
        for key in RUNNER_SETTINGS:           # the runner's own settings never reach the tests it runs: a test of the
            proc_env.pop(key, None)           # runner itself must see a plain environment
        if without_browser:
            proc_env['OMNI_TESTS_NO_BROWSER'] = '1'      # see no_browser()
        try:
            proc = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                                   f'--junitxml={report}', *spec['targets']],
                                  cwd=repo, env=proc_env, capture_output=True, text=True, timeout=1200)
        except subprocess.TimeoutExpired:
            return False, 'DID NOT RUN: pytest timed out'
        finally:
            # Restore and prove nothing leaks: tracked files back to baseline, status clean.
            _git(repo, 'checkout', '-q', '--', *files)
            status = _git(repo, 'status', '--porcelain', '--untracked-files=no').stdout.strip()
            out(f"NC-EVIDENCE restore {cid}: {'clean' if not status else 'DIRTY ' + status}")
        if status:
            return False, f'restore not clean: {status}'
        if not report.exists():
            return False, f'DID NOT RUN: no pytest report (exit {proc.returncode}) {proc.stdout[-300:]}'
        cases = list(ET.parse(report).getroot().iter('testcase'))
        if not cases:
            return False, 'DID NOT RUN: no test was collected'
        failed = sorted({c.get('name') for c in cases
                         if c.find('failure') is not None or c.find('error') is not None})
        skipped = {c.get('name') for c in cases if c.find('skipped') is not None}
        env = ENV if nc_env is None else nc_env       # a name, never the process environment (2026-10-28 bug)
        if not isinstance(env, str):
            return False, 'DID NOT RUN: the environment name is not a string'
        expected = expected_for(spec, env)
        not_run = sorted(set(expected) & skipped)
        if not_run:
            return False, f'DID NOT RUN: expected tests were skipped {not_run} (ran={len(cases)})'
        ok, note = verdict(failed, expected, env)
        if not ok:   # 2026-11-15 (#393): an unexpected failure is shown with its own assertion, not only its name
            for c in cases:
                f = c.find('failure') if c.find('failure') is not None else c.find('error')
                if f is not None and c.get('name') not in expected:
                    detail = ' '.join(((f.get('message') or '') + ' ' + (f.text or '')[-600:]).split())[:900]
                    out(f"NC-EVIDENCE UNEXPECTED {cid} {c.get('name')}: {detail}")
        return ok, (f"mutation {'; '.join(applied)} | failed={failed} expected[{env or 'default'}]={expected} "
                    f"ran={len(cases)}" + note)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def select_specs(argv: list[str]):
    """The spec files named by the command line (2026-12-05): every argument is a file-name prefix and the specs run are
    the union of what they match, each once, in file-name order (one argument, or none, selects exactly what it did when
    only argv[0] was read). Before this main() read argv[0] and dropped the rest without a word: two reviewers named four
    specs and got one. A prefix that matches no spec is a FAIL that names it, and so is an empty prefix beside others
    (it would silently widen the run to every spec). Returns None after printing the FAIL."""
    if len(argv) > 1 and '' in argv:
        notice('negative-controls', 'FAIL an empty spec prefix among several arguments would match every spec')
        return None
    chosen, unmatched = {}, []
    for prefix in (argv or ['']):
        found = [p for p in SPECS.glob('*.json') if p.name.startswith(prefix)]
        if not found:
            unmatched.append(prefix)
        chosen.update({p.name: p for p in found})
    if unmatched:
        notice('negative-controls', f'FAIL no spec matched {", ".join(repr(u) for u in unmatched)} in {SPECS.relative_to(ROOT)}')
        return None
    return [chosen[name] for name in sorted(chosen)]


def main(argv: list[str]) -> int:
    specs = select_specs(argv)
    if specs is None:
        return 1
    # GitHub shows at most 10 notices per step and keeps the FIRST ones (2026-10-28: the controls of pr162/pr170 were
    # cut). So each control's result is a plain log line, and every spec gets ONE ::notice summary after all its
    # controls ran -- one notice per spec, all of them visible. A FAIL is also an ::error with its full detail.
    all_ok = True
    loaded = [(path, json.loads(path.read_text(encoding='utf-8'))) for path in specs]
    only = [None] * len(loaded)                       # per entry: (part, parts, control indexes) when a shard runs a piece
    if SHARD is not None:
        index, count = SHARD
        mine = plan(loaded, count)[index - 1]
        if not mine:
            notice('negative-controls', f'FAIL shard {index}/{count} holds no spec ({len(loaded)} specs matched)')
            return 1
        notice(f'negative-controls shard {index}/{count}',
               f"{len(mine)} pieces of {len(loaded)} specs; {sum(len(u[3]) for u in mine)} of the "
               f"{sum(work(spec) for _p, spec in loaded)} controls that run here; the other shards run the rest")
        only = [(part, parts, set(chunk)) for _si, part, parts, chunk, _s in mine]
        loaded = [loaded[u[0]] for u in mine]
    results = {}                                      # (spec index, control index) -> future of (ok, detail, lines)
    pool = None
    if JOBS > 1:
        import queue
        from concurrent.futures import ThreadPoolExecutor
        if ENV == 'pg':
            prepare_databases(JOBS)
        slots = queue.Queue()
        for slot in range(JOBS):
            slots.put(slot)

        def job(control):
            slot, lines = slots.get(), []
            try:
                ok, detail = run_control(control, control['id'], out=lines.append,
                                         env_extra=slot_env(slot) if ENV == 'pg' else None)
            finally:
                slots.put(slot)
            return ok, detail, lines
        pool = ThreadPoolExecutor(max_workers=JOBS)
        for si, (_, spec) in enumerate(loaded):
            for ci, c in enumerate(spec['controls']):
                if runs_here(c) and (only[si] is None or ci in only[si][2]):
                    results[(si, ci)] = pool.submit(job, c)
    for si, (path, spec) in enumerate(loaded):
        digests = []
        for f in spec.get('sha256', []):
            digest = hashlib.sha256((ROOT / f).read_bytes()).hexdigest()
            digests.append(f'{f} {digest[:16]}')
            print(f"NC-EVIDENCE {spec['pr']} sha256 {f} {digest}", flush=True)
        passed, failed, infos, elsewhere = [], [], [], []
        here = [c for ci, c in enumerate(spec['controls']) if runs_here(c) and (only[si] is None or ci in only[si][2])]
        for c in spec['controls']:
            if not runs_here(c):                 # e.g. a real-Postgres race: said in the SPEC line, never silently dropped
                where = f"{'/'.join(c['envs'])} only" if c.get('envs') and ENV not in c['envs'] else 'runs in v24-ci'
                elsewhere.append(f"{c['id']} ({where})")
        for control in here:
            if pool is None:
                ok, detail = run_control(control, control['id'])
            else:                             # the lines of this control, in order, after it finished
                ok, detail, lines = results[(si, spec['controls'].index(control))].result()
                for line in lines:
                    print(line, flush=True)
            all_ok &= ok
            (passed if ok else failed).append(control['id'])
            if ok and ' INFO ' in detail:                     # an extra failure in pg: in the SPEC line, not buried
                infos.append(control['id'] + ' ' + detail.split(' INFO ', 1)[1])
            print(f"NC-EVIDENCE RESULT {spec['pr']} {control['id']} {'PASS' if ok else 'FAIL'} "
                  f"{control['what']} -> {detail}", flush=True)
            if not ok:
                clean = ' '.join(f"{control['what']} -> {detail}".replace('%', '%25').split())
                print(f"::error title={spec['pr']} {control['id']} FAIL::{clean}"[:4000], flush=True)
        n = len(here)
        verdict = 'PASS' if not failed and here else 'FAIL'
        if not here and elsewhere:            # every control runs in another job: said, never shown as a failure
            verdict = 'NOT RUN HERE'
        part = f' part {only[si][0]}/{only[si][1]}' if only[si] is not None and only[si][1] > 1 else ''
        notice(f"SPEC {spec['pr']}{part}", f"{len(passed)}/{n} {verdict} (" + ' '.join(c['id'] for c in here)
               + ')' + (f' failed={failed}' if failed else '') + (f" | INFO {'; '.join(infos)}" if infos else '')
               + (f" | not run here: {', '.join(elsewhere)}" if elsewhere else '')
               + (f" | sha256 {'; '.join(digests)}" if digests else ''))
    if pool is not None:
        pool.shutdown()
    return 0 if all_ok else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
