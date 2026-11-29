"""A job on the self-hosted worker runner must not check out into the persisted workspace unprotected.

The runner's workspace (/home/omni/actions-runner/_work/desktop-tutorial/desktop-tutorial) holds the worker's gitignored
.env. actions/checkout runs `git clean -ffdx` there and deletes it (db-identity.yml:28-29). A job is safe if it checks out
into a nested `path:` (a separate repository: the root is never cleaned), or regenerates the file afterwards with
infra/worker-host/write-env.sh, or is a listed, reported exception.
"""
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github' / 'workflows'

# Known, reported hazards that predate this check: they commit evidence and never read the worker's .env, but their
# checkout still cleans it. Do not add to this list; give the new job a `path:` or a write-env.sh step.
KNOWN_UNPROTECTED = {
    ('148ai-registry-refresh.yml', 'refresh'),
    ('t01-registry-repair.yml', 'refresh'),
}


def on_worker(job) -> bool:
    runs_on = job.get('runs-on')
    return 'omni-worker' in (runs_on if isinstance(runs_on, list) else [runs_on])


def unprotected(workflow: dict) -> list[str]:
    bad = []
    for name, job in (workflow.get('jobs') or {}).items():
        if not on_worker(job):
            continue
        steps = job.get('steps') or []
        for index, step in enumerate(steps):
            if not str(step.get('uses', '')).startswith('actions/checkout'):
                continue
            path = str((step.get('with') or {}).get('path', '')).strip()
            nested = path not in ('', '.', './') and not path.startswith(('/', '..'))
            regenerated = any('write-env.sh' in str(later.get('run', '')) for later in steps[index + 1:])
            if not nested and not regenerated:
                bad.append(name)
    return bad


class WorkerRunnerCheckout(unittest.TestCase):
    def test_no_job_on_the_worker_runner_checks_out_into_the_persisted_workspace_unprotected(self):
        found = set()
        for path in sorted(WORKFLOWS.glob('*.y*ml')):
            workflow = yaml.safe_load(path.read_text(encoding='utf-8'))
            found |= {(path.name, job) for job in unprotected(workflow)}
        self.assertEqual(found - KNOWN_UNPROTECTED, set(), 'checkout into the worker workspace deletes its .env')
        self.assertEqual(KNOWN_UNPROTECTED - found, set(), 'a listed exception that is now protected: remove it from the list')

    def test_the_detector_sees_each_unsafe_shape(self):
        def job(*steps, runs_on=('self-hosted', 'omni-worker')):
            return {'jobs': {'j': {'runs-on': list(runs_on), 'steps': list(steps)}}}
        checkout = {'uses': 'actions/checkout@v5'}
        self.assertEqual(unprotected(job(checkout)), ['j'])
        self.assertEqual(unprotected(job({'uses': 'actions/checkout@v5', 'with': {'path': '.'}})), ['j'])
        self.assertEqual(unprotected(job({'uses': 'actions/checkout@v5', 'with': {'path': '../x'}})), ['j'])
        self.assertEqual(unprotected(job({'uses': 'actions/checkout@v5', 'with': {'path': 'src'}})), [])
        self.assertEqual(unprotected(job(checkout, {'run': 'bash infra/worker-host/write-env.sh'})), [])
        self.assertEqual(unprotected(job({'run': 'bash infra/worker-host/write-env.sh'}, checkout)), ['j'])
        self.assertEqual(unprotected(job(checkout, runs_on=('ubuntu-latest',))), [])

    def test_the_nightly_selftest_is_covered(self):
        workflow = yaml.safe_load((WORKFLOWS / 'golden-rehearsal.yml').read_text(encoding='utf-8'))
        self.assertIn('nightly-selftest', workflow['jobs'])
        self.assertEqual(unprotected(workflow), [])


if __name__ == '__main__':
    unittest.main()
