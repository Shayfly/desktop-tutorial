"""Which test modules a browser CI job already runs, and would fail on a skip (2026-11-29, warehouse 166 follow-up).

AcceptanceW (tests/test_m4_acceptance.py) re-runs every non-fastapi test module in one subprocess. The browser modules
(test_rtl_verify alone 281-296 s) also run in .github/workflows/browser-python.yml, so W did the same work twice and timed
out on a loaded runner. W may leave a module out ONLY when this derivation proves a browser job runs it. Nothing is a
hand list: a module is proven when, in a job of browser-python.yml,

  * the workflow runs on every pull_request (no `paths` filter) and the job has no job-level `if`;
  * the job installs Chromium (`playwright install`);
  * a step runs `python -m pytest ... --junitxml=X tests/test_a.py ...` with whole files only (no `::`, `-k`, `-m`,
    `--deselect`, `--ignore`, `|| true`, `;`, `&&`), no `if`, no `continue-on-error`;
  * a step with `if: always()` and no `continue-on-error` reads that same X, counts `skipped`, and exits 1 on
    `skipped or failed or ... not cases` (a skipped test, a failed test or an empty report fails the job).

A job that drops any of those proves nothing, and the module goes back into W (fail closed).

  python scripts/browser_job_modules.py     # one `module <- job/step` line per proven module
"""
from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'browser-python.yml'
_FORBIDDEN_TOKENS = {'-k', '-m', '--deselect', '--ignore', '--lf', '--ff', '||', ';', '&&', '|', '--co', '--collect-only'}
_FILE = re.compile(r'^tests/(test_[A-Za-z0-9_]+)\.py$')


def _runs_on_every_pull_request(wf: dict) -> bool:
    on = wf.get('on') if 'on' in wf else wf.get(True)
    if isinstance(on, list):
        return 'pull_request' in on
    if isinstance(on, dict) and 'pull_request' in on:
        pr = on['pull_request']
        return not (isinstance(pr, dict) and any(k in pr for k in ('paths', 'paths-ignore', 'branches', 'branches-ignore', 'types')))
    return on == 'pull_request'


def _plain(step: dict) -> bool:
    return 'if' not in step and not step.get('continue-on-error')


def _pytest_step(step: dict):
    """(junit file, [module names]) when the step is a whole-file pytest run, else None."""
    run = step.get('run')
    if not isinstance(run, str) or not _plain(step):
        return None
    try:
        tokens = shlex.split(run.replace('\n', ' '))
    except ValueError:
        return None
    if tokens[:3] != ['python', '-m', 'pytest'] or any(t.split('=', 1)[0] in _FORBIDDEN_TOKENS for t in tokens[3:]):
        return None
    junit = [t.split('=', 1)[1] for t in tokens if t.startswith('--junitxml=')]
    if len(junit) != 1:
        return None
    rest = [t for t in tokens[3:] if not t.startswith('-')]
    if not rest or any(not _FILE.match(t) for t in rest):
        return None           # a path with `::`, a directory or a non-test file: not a whole-module run
    return junit[0], [f'tests.{_FILE.match(t).group(1)}' for t in rest]


def _guards(step: dict, junit: str) -> bool:
    run = step.get('run')
    return (isinstance(run, str) and step.get('if') == 'always()' and not step.get('continue-on-error')
            and f"ET.parse('{junit}')" in run and "c.find('skipped') is not None" in run
            and re.search(r'sys\.exit\(1 if skipped or failed or [^)]*not cases else 0\)', run) is not None)


def proven_modules(wf: dict | None = None, root: Path = ROOT) -> dict[str, str]:
    """{'tests.test_x': 'job/step name'} for every module a browser job runs whole, with skips failing."""
    if wf is None:
        wf = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
    if not _runs_on_every_pull_request(wf):
        return {}
    out: dict[str, str] = {}
    for job_id, job in (wf.get('jobs') or {}).items():
        steps = job.get('steps') or []
        if 'if' in job or not any('playwright install' in str(s.get('run', '')) for s in steps):
            continue
        for step in steps:
            found = _pytest_step(step)
            if not found:
                continue
            junit, modules = found
            if not any(_guards(g, junit) for g in steps):
                continue
            for m in modules:
                if (root / 'tests' / f'{m.split(".", 1)[1]}.py').is_file():
                    out.setdefault(m, f'{job_id}/{step.get("name", "?")}')
    return out


if __name__ == '__main__':
    for module, where in sorted(proven_modules().items()):
        print(f'{module} <- {where}')
    sys.exit(0)
