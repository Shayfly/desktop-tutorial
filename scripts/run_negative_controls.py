"""Negative controls in CI, readable without log access (2026-10-27).

Every tests/negative_controls/*.json spec names a deliberate breakage (exact text replaced once in a file) and the
EXACT set of tests that must fail because of it. For each control this copies the repository to a temp dir, applies
the mutation, runs pytest on the targets, and prints one ::notice with PASS|FAIL and the NAMES of the tests that
failed. A control that did not run -- mutation not applied, nothing collected, pytest crashed, an expected test
skipped -- is FAIL, never a silent pass. The sha256 of each spec's evidence files is printed as a ::notice too.
Exit 1 when any control FAILs.

  python scripts/run_negative_controls.py            # every spec
  python scripts/run_negative_controls.py pr154      # specs whose file name starts with pr154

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
import threading
import xml.etree.ElementTree as ET
import atexit
import signal

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPECS = ROOT / 'tests' / 'negative_controls'
IGNORE = shutil.ignore_patterns('.git', 'node_modules', '__pycache__', '*.pyc', '.pytest_cache')

# --- 2026-11-29 (warehouse 161): copies left in /tmp after a killed run ------------------------------------------------
# The `finally` that removes a control's copy does not run on SIGKILL or a hard timeout, so /tmp/nc-* stayed on the machine.
# Three layers: every copy carries the pid of its runner (.nc-pid); a run starts by removing the copies whose runner is
# dead (or, with no pid file, that are over an hour old); SIGTERM/SIGINT end the run through SystemExit and an atexit hook
# removes this run's own copies. SIGKILL cannot be trapped: the next run's sweep is its cleanup.
_OWN: set = set()
STALE_SECONDS = 3600


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def sweep_stale(tmp_root: str | None = None, now: float | None = None) -> list[str]:
    """Remove nc-* copies whose runner is gone. Returns the names removed (printed by the caller, never silent)."""
    import time
    root = pathlib.Path(tmp_root or tempfile.gettempdir())
    now = time.time() if now is None else now
    removed = []
    for d in sorted(root.glob('nc-*')):
        if not d.is_dir() or str(d) in _OWN:
            continue
        marker = d / '.nc-pid'
        try:
            try:
                if marker.is_file():
                    stale = not _alive(int(marker.read_text().strip()))
                else:
                    stale = now - d.stat().st_mtime > STALE_SECONDS
            except (ValueError, OSError):
                stale = now - d.stat().st_mtime > STALE_SECONDS
        except FileNotFoundError:
            continue              # a sibling worker (NC_JOBS>1) finished and removed its own copy while we looked: gone is not stale
        if stale:
            shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
    return removed


def _new_tmp() -> pathlib.Path:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='nc-'))
    (tmp / '.nc-pid').write_text(str(os.getpid()))
    _OWN.add(str(tmp))
    return tmp


def _cleanup_own() -> None:
    for d in list(_OWN):
        shutil.rmtree(d, ignore_errors=True)
        _OWN.discard(d)


def _on_signal(signum, _frame):
    raise SystemExit(128 + signum)


# --- 2026-11-29 (warehouse 162): a test that fails without the mutation proves nothing -----------------------------------
_BASELINES: dict = {}
_BASELINE_LOCKS: dict = {}
_BASELINE_GUARD = threading.Lock()


def baseline_failed(repo: pathlib.Path, targets: list, proc_env: dict) -> set:
    """Names that FAIL on the unmutated copy, once per distinct target list (the copy is the same for every control of it).
    Never guessed: a pytest that left no report is an error, not an empty set."""
    key = (str(ROOT), tuple(targets))
    with _BASELINE_GUARD:
        lock = _BASELINE_LOCKS.setdefault(key, threading.Lock())
    with lock:
        if key not in _BASELINES:
            report = repo.parent / 'baseline.xml'
            subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', f'--junitxml={report}', *targets],
                           cwd=repo, env=proc_env, capture_output=True, text=True, timeout=1200)
            if not report.exists():
                raise RuntimeError(f'baseline run of {list(targets)} left no report')
            _BASELINES[key] = {c.get('name') for c in ET.parse(report).getroot().iter('testcase')
                               if c.find('failure') is not None or c.find('error') is not None}
        return _BASELINES[key]

# --- 2026-11-29 (warehouse 139): a control that needs Chromium but is not marked for it ---------------------------------
# v24-ci has no Chromium, so an expected test that skips there is "DID NOT RUN" and the job fails (#558, #573, #569, #568:
# four times in two days). The set of tests that skip without Chromium is DERIVED from the test code: a test (or its class)
# under a skipUnless/skipIf/skipif gate that names the browser, a skipTest on the browser flag inside it, or any such gate
# that is not a decorator (then the whole file). A control that expects one of them to fail must say where it runs:
# `envs` (browser, or the job that has one: a2 ...) or its own `expect_failed_<env>`. check_browser_marked() returns the offenders.
_GATE = re.compile(r'(skip(Unless|If|if)\b|importorskip|skipTest|SkipTest).*(BROWSER|CHROMIUM|[Pp]laywright|[Cc]hromium)'
                   r'|(BROWSER|CHROMIUM|[Pp]laywright|[Cc]hromium).*(skip(Unless|If|if)\b|skipTest|SkipTest)')


_MODGATE = re.compile(r'^if not \w*(BROWSER|CHROMIUM|PLAYWRIGHT)\w*\s*:', re.M | re.I)   # module level: nothing is collected
_WORDS = re.compile(r'BROWSER|CHROMIUM|playwright|chromium', re.I)
_BODY = re.compile(r'(self\.skipTest|pytest\.skip|SkipTest)\(')


def browser_gated_tests(path: pathlib.Path) -> set | None:
    """Names of the tests in a file that skip without a browser; None = the whole file (a gate that is not a decorator)."""
    import ast
    text = path.read_text(encoding='utf-8', errors='replace')
    if _MODGATE.search(text):
        return None
    if not _GATE.search(text):
        return set()
    tree = ast.parse(text)
    lines = text.splitlines()

    def seg(node, decorators_only=False):
        if decorators_only:
            return ' '.join('@' + (ast.get_source_segment(text, d) or '') for d in node.decorator_list)
        return '\n'.join(lines[node.lineno - 1:node.end_lineno])
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    # a helper or decorator that holds the gate (needs_browser, a setUp that skips): tests that use it are gated too
    helpers = {f.name for f in funcs if not f.name.startswith('test') and _GATE.search(seg(f))}

    def uses_helper(src, as_decorator):
        # a decorator is named (@needs_browser); a body calls it (self._page(...)): a test that only mentions it is not gated
        pat = (lambda h: rf'@{re.escape(h)}\b|\b{re.escape(h)}\(') if as_decorator else (lambda h: rf'\.{re.escape(h)}\(')
        return any(re.search(pat(h), src) for h in helpers)

    def skips_on_browser(src):
        # a skip CALL with a browser word on its own line or in the three lines above it (the `if`/`except` that decides it)
        body = src.splitlines()
        return any(_BODY.search(ln) and _WORDS.search('\n'.join(body[max(0, i - 3):i + 1])) for i, ln in enumerate(body))

    def gated(node, decorators_only=False):
        src = seg(node, decorators_only)
        if decorators_only or isinstance(node, ast.ClassDef):
            return bool(_GATE.search(src) or uses_helper(src, True))
        # in a body only a skip CALL is a gate: a test that merely talks about skips (a test of the gate itself) is not
        return bool(skips_on_browser(src) or uses_helper(src, False))
    names: set = set()
    found_decorator = bool(helpers)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and gated(node, True):
            found_decorator = True
            names |= {f.name for f in node.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test'):
            if gated(node, True):
                found_decorator = True
                names.add(node.name)
            elif gated(node):
                names.add(node.name)          # the gate is a skipTest inside the test, or a helper it calls
        elif isinstance(node, ast.ClassDef) and any(f.name in helpers or f.name in ('setUp', 'setUpClass') and _GATE.search(seg(f))
                                                     for f in node.body if isinstance(f, ast.FunctionDef)):
            found_decorator = True            # a setUp/setUpClass that skips gates every test of its class
            names |= {f.name for f in node.body if isinstance(f, ast.FunctionDef) and f.name.startswith('test')}
    return names


def check_browser_marked(specs_dir: pathlib.Path = None, root: pathlib.Path = None) -> list[str]:
    specs_dir, root = specs_dir or SPECS, root or ROOT
    cache: dict = {}
    out = []
    for path in sorted(specs_dir.glob('*.json')):
        spec = json.loads(path.read_text(encoding='utf-8'))
        for c in spec['controls']:
            if c.get('envs') or any(k.startswith('expect_failed_') for k in c):
                continue          # it names the environment it runs in (browser, a2, pg ...): v24-ci does not run it
            expected = set(c['expect_failed'])
            for t in c['targets']:
                f = root / str(t).split('::')[0]
                if not f.is_file():
                    continue
                if f not in cache:
                    cache[f] = browser_gated_tests(f)
                gated = cache[f]
                hit = sorted(expected & (gated if gated is not None else expected)) if gated != set() else []
                if hit:
                    out.append(f"{path.name} {c['id']}: expects {hit} of {f.relative_to(root)}, which skip without Chromium "
                               f"(v24-ci has none), but the control names no environment (envs: [browser] or expect_failed_<env>)")
    return out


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


COSTS_FILE = ROOT / 'scripts' / 'nc_spec_costs.json'
SECONDS_PER_CONTROL = 1.57         # a spec the table does not list: the table's mean (3,101 s over 1,973 controls, run 46238870336)


def spec_costs() -> dict:
    """Measured seconds per spec file (2026-11-29). Raises when the table is unreadable: a shard is never balanced on a guess."""
    costs = json.loads(COSTS_FILE.read_text(encoding='utf-8'))['costs']
    bad = [k for k, v in costs.items()
           if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0]
    if bad:
        raise ValueError(f'{COSTS_FILE.name}: a cost must be a finite positive number: {bad[:3]}')
    return costs


def cost(path, spec: dict, costs: dict) -> float:
    return float(costs.get(path.name, work(spec) * SECONDS_PER_CONTROL))


def shards(loaded: list, n: int) -> list[list[int]]:
    """The spec indexes of each of n shards. Every spec is in exactly one shard, whole (its SPEC notice stays one
    line): the costliest specs go first (measured seconds, scripts/nc_spec_costs.json), each to the shard with the least
    cost so far, the lowest shard on a tie. The same specs always give the same shards. 2026-11-29: they were balanced by
    the NUMBER of controls, but controls differ 100-fold in time (spec evidence-runs alone 434 s): on main 6e33832 the shards
    took 6.8, 17.5, 17.5 and 10.1 minutes, and shard 2 of #577, #570, #583, #586, #558, #589 and #587 hit its 18-minute limit."""
    costs = spec_costs()
    weight = [cost(p, spec, costs) for p, spec in loaded]
    totals, out = [0.0] * n, [[] for _ in range(n)]
    for i in sorted(range(len(loaded)), key=lambda i: (-weight[i], loaded[i][0].name)):
        k = min(range(n), key=lambda s: (totals[s], s))
        out[k].append(i)
        totals[k] += weight[i]
    return [sorted(x) for x in out]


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


def run_control(spec: dict, cid: str = 'NC', nc_env: str | None = None, out=None, env_extra=None) -> tuple[bool, str]:
    out = out or (lambda line: print(line, flush=True))
    tmp = _new_tmp()
    try:
        repo = tmp / 'repo'
        shutil.copytree(ROOT, repo, ignore=IGNORE)
        files = sorted({m['file'] for m in spec['mutations']})
        # The mutated files are tracked in a throw-away git repo of the copy, so the evidence is git's own diff and
        # a clean status after the restore -- not a claim by this script.
        _git(repo, 'init', '-q', check=True)
        _git(repo, 'add', '--', *files, check=True)
        _git(repo, 'commit', '-q', '-m', 'baseline', check=True)
        proc_env = {**os.environ, **(env_extra or {}), 'PYTHONPATH': str(repo), 'OMNI_EVIDENCE_NOTICES': ''}
        for key in RUNNER_SETTINGS:           # the runner's own settings never reach the tests it runs: a test of the
            proc_env.pop(key, None)           # runner itself must see a plain environment (baseline and mutated run alike)
        try:
            base_failed = baseline_failed(repo, spec['targets'], proc_env)
        except (subprocess.TimeoutExpired, RuntimeError) as exc:
            return False, f'DID NOT RUN: the baseline (no mutation) did not run: {exc}'
        env0 = ENV if nc_env is None else nc_env
        already = sorted(set(expected_for(spec, env0 if isinstance(env0, str) else '')) & base_failed)
        if already:
            out(f"NC-EVIDENCE BASELINE {cid} FAILED: {already} fail without the mutation")
            return False, f'BASELINE FAILS: {already} fail on the unmutated code, so this control proves nothing'
        applied = []
        for m in spec['mutations']:
            path = repo / m['file']
            text = path.read_text(encoding='utf-8')
            if m['old'] == m['new']:
                out(f"NC-EVIDENCE MUTATION {cid} FAILED: git diff is empty, the mutation changed nothing (old == new)")
                return False, f"DID NOT RUN: the mutation changed nothing ({m['file']}: old == new, a no-op)"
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
        _OWN.discard(str(tmp))


def main(argv: list[str]) -> int:
    prefix = argv[0] if argv else ''
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, _on_signal)
    atexit.register(_cleanup_own)
    swept = sweep_stale()
    if swept:
        print(f'NC-EVIDENCE sweep: removed {len(swept)} stale copies of killed runs: {swept[:5]}', flush=True)
    specs = sorted(p for p in SPECS.glob('*.json') if p.name.startswith(prefix))
    if not specs:
        notice('negative-controls', f'FAIL no spec matched {prefix!r} in {SPECS.relative_to(ROOT)}')
        return 1
    # GitHub shows at most 10 notices per step and keeps the FIRST ones (2026-10-28: the controls of pr162/pr170 were
    # cut). So each control's result is a plain log line, and every spec gets ONE ::notice summary after all its
    # controls ran -- one notice per spec, all of them visible. A FAIL is also an ::error with its full detail.
    all_ok = True
    loaded = [(path, json.loads(path.read_text(encoding='utf-8'))) for path in specs]
    if SHARD is not None:
        index, count = SHARD
        mine = shards(loaded, count)[index - 1]
        if not mine:
            notice('negative-controls', f'FAIL shard {index}/{count} holds no spec ({len(loaded)} specs matched)')
            return 1
        notice(f'negative-controls shard {index}/{count}',
               f"{len(mine)} of {len(loaded)} specs; {sum(work(loaded[i][1]) for i in mine)} of the "
               f"{sum(work(spec) for _p, spec in loaded)} controls that run here; the other shards run the rest")
        loaded = [loaded[i] for i in mine]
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
                if runs_here(c):
                    results[(si, ci)] = pool.submit(job, c)
    for si, (path, spec) in enumerate(loaded):
        digests = []
        for f in spec.get('sha256', []):
            digest = hashlib.sha256((ROOT / f).read_bytes()).hexdigest()
            digests.append(f'{f} {digest[:16]}')
            print(f"NC-EVIDENCE {spec['pr']} sha256 {f} {digest}", flush=True)
        passed, failed, infos, elsewhere = [], [], [], []
        here = [c for c in spec['controls'] if runs_here(c)]
        for c in spec['controls']:
            if c not in here:                 # e.g. a real-Postgres race: said in the SPEC line, never silently dropped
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
        notice(f"SPEC {spec['pr']}", f"{len(passed)}/{n} {verdict} (" + ' '.join(c['id'] for c in here)
               + ')' + (f' failed={failed}' if failed else '') + (f" | INFO {'; '.join(infos)}" if infos else '')
               + (f" | not run here: {', '.join(elsewhere)}" if elsewhere else '')
               + (f" | sha256 {'; '.join(digests)}" if digests else ''))
    if pool is not None:
        pool.shutdown()
    return 0 if all_ok else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
