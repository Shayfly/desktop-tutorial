"""A job on the self-hosted worker runner must not check out into the persisted workspace root unprotected.

The runner workspace (/home/omni/actions-runner/_work/desktop-tutorial/desktop-tutorial) holds the production worker's
gitignored infra/worker-host/.env. actions/checkout runs `git clean -ffdx` in the checkout directory and deletes it
(db-identity.yml). Safe: a nested `path:` (the root is never cleaned) or write-env.sh run after the checkout.
Standalone and static; covers 148ai-registry-refresh and t01-registry-repair, which had the hazard.
"""
from pathlib import Path
import unittest

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github' / 'workflows'
FIXED = ('148ai-registry-refresh.yml', 't01-registry-repair.yml')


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


class WorkerCheckoutEnvSafe(unittest.TestCase):
    def test_registry_jobs_do_not_clean_the_worker_env(self):
        for name in FIXED:
            workflow = yaml.safe_load((WORKFLOWS / name).read_text(encoding='utf-8'))
            self.assertEqual(unprotected(workflow), [], name)

    def test_registry_jobs_work_inside_the_nested_checkout(self):
        for name in FIXED:
            text = (WORKFLOWS / name).read_text(encoding='utf-8')
            workflow = yaml.safe_load(text)
            job = workflow['jobs']['refresh']
            self.assertEqual(job['defaults']['run']['working-directory'], 'repo-src', name)
            self.assertNotIn('$GITHUB_WORKSPACE:/workspace', text, name)
            self.assertIn('$GITHUB_WORKSPACE/repo-src:/workspace', text, name)

    def test_no_worker_job_in_any_workflow_checks_out_unprotected(self):
        found = {}
        for path in sorted(WORKFLOWS.glob('*.y*ml')):
            bad = unprotected(yaml.safe_load(path.read_text(encoding='utf-8')))
            if bad:
                found[path.name] = bad
        self.assertEqual(found, {})

    def test_the_detector_sees_each_unsafe_shape(self):
        def wf(*steps, runs_on=('self-hosted', 'omni-worker')):
            return {'jobs': {'j': {'runs-on': list(runs_on), 'steps': list(steps)}}}
        co = {'uses': 'actions/checkout@v5'}
        self.assertEqual(unprotected(wf(co)), ['j'])
        self.assertEqual(unprotected(wf({'uses': 'actions/checkout@v5', 'with': {'path': '.'}})), ['j'])
        self.assertEqual(unprotected(wf({'uses': 'actions/checkout@v5', 'with': {'path': 'repo-src'}})), [])
        self.assertEqual(unprotected(wf(co, {'run': 'bash infra/worker-host/write-env.sh'})), [])
        self.assertEqual(unprotected(wf({'run': 'bash infra/worker-host/write-env.sh'}, co)), ['j'])
        self.assertEqual(unprotected(wf(co, runs_on=('ubuntu-latest',))), [])


if __name__ == '__main__':
    unittest.main()
