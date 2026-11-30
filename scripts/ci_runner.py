"""The ONE place that says where CI jobs run (the owner, 2026-11-30: "move the checks to you until we have our own server").

GitHub-hosted minutes ran out ("recent account payments have failed or your spending limit needs to be increased"), so
every job that runs on a pull request or a push runs on a self-hosted runner for now. Workflow YAML has no variable
shared between files, so every such job carries the SAME `runs-on` expression, produced by this module and verified
by tests/test_ci_runner_central.py:

    runs-on: ${{ fromJSON(<fork guard> || vars.CI_RUNS_ON || '<DEFAULT_RUNS_ON>') }}

  * fork guard: a pull request from another repository gets "ubuntu-latest" and never a self-hosted runner. A job-level
    `if:` would SKIP the job, and a skipped required check reads as passing; choosing the runner cannot.
  * `vars.CI_RUNS_ON` (a repository variable, JSON): the switch that needs no commit. `"ubuntu-latest"` flips every job
    back to GitHub-hosted at once; `["self-hosted","omni-worker"]` moves them to the deploy runner.
  * DEFAULT_RUNS_ON: used while the variable is unset. Changing it and running `python scripts/ci_runner.py --apply`
    rewrites every workflow; `--check` (and the test) fails on any drift.

Exempt: jobs that already run on the deploy runner (`omni-worker`, deploys and post-merge evidence), and the entries of
EXEMPT_HOSTED (the owner: keep the deploy-worker gate as it is).

  python scripts/ci_runner.py --check     # exit 1 and name every job that does not use the central choice
  python scripts/ci_runner.py --apply     # rewrite every `runs-on: ubuntu-latest` (or the old expression) in place
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github' / 'workflows'

# The CI runner: a second runner process on the build host (own unix user, own work directory, label omni-ci), set up
# by infra/worker-host/ci-runner-setup.sh through .github/workflows/ci-runner-setup.yml. The deploy runner keeps its own label.
DEFAULT_RUNS_ON = '["self-hosted","omni-ci"]'
FORK_GUARD = ("startsWith(github.event_name, 'pull_request') "
              "&& github.event.pull_request.head.repo.full_name != github.repository "
              "&& '\"ubuntu-latest\"'")
EXPRESSION = "${{ fromJSON(" + FORK_GUARD + " || vars.CI_RUNS_ON || '" + DEFAULT_RUNS_ON + "') }}"

EVENTS = {'push', 'pull_request', 'pull_request_target', 'workflow_call'}
# (workflow file, job) that stays on GitHub-hosted runners, with the reason.
EXEMPT_HOSTED = {
    ('deploy-worker.yml', 'release-gate'): 'owner 2026-11-30: the deploy-worker jobs stay as they are',
}
LINE = re.compile(r'^(?P<indent>\s+)runs-on:\s*(?P<value>.*?)\s*$')


def events(workflow: dict) -> set[str]:
    on = workflow.get('on', workflow.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    return set(on or {})


def in_scope(workflow: dict) -> bool:
    return bool(events(workflow) & EVENTS)


def is_worker(runs_on) -> bool:
    return isinstance(runs_on, list) and 'omni-worker' in runs_on


def findings(root: Path = WORKFLOWS) -> list[str]:
    """Every job of a push / pull-request workflow that is neither on the central expression nor exempt."""
    bad = []
    for path in sorted(root.glob('*.y*ml')):
        workflow = yaml.safe_load(path.read_text(encoding='utf-8'))
        if not isinstance(workflow, dict) or not in_scope(workflow):
            continue
        for name, job in (workflow.get('jobs') or {}).items():
            if 'uses' in job and 'runs-on' not in job:
                continue
            runs_on = job.get('runs-on')
            if (path.name, name) in EXEMPT_HOSTED or is_worker(runs_on):
                continue
            if runs_on != EXPRESSION:
                bad.append(f'{path.name}:{name} runs-on={runs_on!r}')
    return bad


def apply(root: Path = WORKFLOWS) -> int:
    changed = 0
    for path in sorted(root.glob('*.y*ml')):
        workflow = yaml.safe_load(path.read_text(encoding='utf-8'))
        if not isinstance(workflow, dict) or not in_scope(workflow):
            continue
        raw = path.read_bytes().decode('utf-8')
        newline = '\r\n' if '\r\n' in raw else '\n'      # never rewrite the line endings of a file
        out, job = [], None
        for line in raw.split(newline):
            m = re.match(r'^  (?P<job>[A-Za-z0-9_-]+):\s*$', line)
            if m:
                job = m['job']
            lm = LINE.match(line)
            if lm and lm['indent'] == '    ' and job and (path.name, job) not in EXEMPT_HOSTED \
                    and (lm['value'] == 'ubuntu-latest' or lm['value'].startswith('${{ fromJSON(')):
                if lm['value'] != EXPRESSION:
                    line = f"{lm['indent']}runs-on: {EXPRESSION}"
                    changed += 1
            out.append(line)
        path.write_bytes(newline.join(out).encode('utf-8'))
    return changed


def main(argv: list[str]) -> int:
    if argv == ['--apply']:
        print(f'rewrote {apply()} runs-on lines')
        return 1 if findings() else 0
    if argv == ['--check']:
        bad = findings()
        for line in bad:
            print(f'::error title=ci-runner::{line}')
        print(f'{len(bad)} job(s) off the central runner choice')
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
