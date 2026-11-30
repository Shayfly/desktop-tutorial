"""CI runs on ONE central runner choice (the owner, 2026-11-30: GitHub-hosted minutes are exhausted; "move the checks to you").

Every job of a workflow that runs on a push or a pull request carries the expression of scripts/ci_runner.py, so the
whole of CI flips back to GitHub-hosted with one repository variable (CI_RUNS_ON = "ubuntu-latest") or one constant.
A job that names its runner by itself drifts silently: the next PR sits queued forever, or runs on the deploy host.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import ci_runner  # noqa: E402

SETUP = ROOT / 'infra' / 'worker-host' / 'ci-runner-setup.sh'


class CentralRunnerChoice(unittest.TestCase):
    def test_every_pull_request_and_push_job_uses_the_central_runner_choice(self):
        self.assertEqual(ci_runner.findings(), [])

    def test_the_choice_is_not_a_single_workflow_edit_away_from_the_deploy_runner(self):
        # The deploy runner's workspace holds the worker's .env and an actions/checkout there deletes it.
        self.assertNotIn('omni-worker', ci_runner.DEFAULT_RUNS_ON)
        self.assertIn('omni-ci', ci_runner.DEFAULT_RUNS_ON)

    def test_a_pull_request_from_another_repository_never_gets_a_self_hosted_runner(self):
        expr = ci_runner.EXPRESSION
        guard = "github.event.pull_request.head.repo.full_name != github.repository"
        self.assertIn(guard, expr)
        self.assertIn("startsWith(github.event_name, 'pull_request')", expr)
        # The guard comes first, then the variable, then the default: a fork cannot reach the variable's value.
        self.assertLess(expr.index(guard), expr.index('vars.CI_RUNS_ON'))
        self.assertLess(expr.index('vars.CI_RUNS_ON'), expr.index(ci_runner.DEFAULT_RUNS_ON))
        # Choosing the runner, not `if:`: a skipped required check reads as passing.
        for path in ci_runner.WORKFLOWS.glob('*.yml'):
            workflow = yaml.safe_load(path.read_text(encoding='utf-8'))
            for name, job in (workflow.get('jobs') or {}).items():
                if job.get('runs-on') == expr:
                    self.assertNotIn('head.repo.full_name', str(job.get('if', '')), f'{path.name}:{name}')

    def test_only_the_deploy_gate_stays_on_github_hosted_runners(self):
        for (name, job), reason in ci_runner.EXEMPT_HOSTED.items():
            workflow = yaml.safe_load((ci_runner.WORKFLOWS / name).read_text(encoding='utf-8'))
            self.assertEqual(workflow['jobs'][job]['runs-on'], 'ubuntu-latest', f'{name}:{job} ({reason})')
        self.assertEqual(set(ci_runner.EXEMPT_HOSTED), {('deploy-worker.yml', 'release-gate')})
        deploy = yaml.safe_load((ci_runner.WORKFLOWS / 'deploy-worker.yml').read_text(encoding='utf-8'))
        self.assertEqual(deploy['jobs']['deploy']['runs-on'], ['self-hosted', 'omni-worker'])

    def test_apply_is_a_no_op_on_the_committed_workflows_and_repairs_a_drifted_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / 'wf'
            shutil.copytree(ci_runner.WORKFLOWS, copy)
            self.assertEqual(ci_runner.apply(copy), 0)
            target = copy / 'v24-ci.yml'
            target.write_text(target.read_text(encoding='utf-8').replace(ci_runner.EXPRESSION, 'ubuntu-latest', 1),
                              encoding='utf-8')
            self.assertEqual(len(ci_runner.findings(copy)), 1)
            self.assertEqual(ci_runner.apply(copy), 1)
            self.assertEqual(ci_runner.findings(copy), [])


class CiRunnerSetupScript(unittest.TestCase):
    def run_script(self, env_extra, dry=True):
        env = {'PATH': os.environ['PATH'], **env_extra}
        if dry:
            env['CI_RUNNER_DRY_RUN'] = '1'
        return subprocess.run(['bash', str(SETUP)], env=env, capture_output=True, text=True, timeout=30)

    def test_the_script_parses(self):
        self.assertEqual(subprocess.run(['bash', '-n', str(SETUP)]).returncode, 0)

    def test_a_dry_run_names_its_own_label_user_and_directory_and_never_prints_the_token(self):
        token = 'AAAA-secret-registration-token-9f3'
        done = self.run_script({'RUNNER_TOKEN': token})
        self.assertEqual(done.returncode, 0, done.stderr)
        out = done.stdout + done.stderr
        self.assertNotIn(token, out)
        self.assertIn('--labels omni-ci', out)
        self.assertIn('/home/omnici/actions-runner', out)
        self.assertIn('CPUWeight=50', out)
        self.assertIn('MemoryMax=9G', out)
        self.assertNotIn('omni-worker', out.replace('label omni-worker', ''))

    def test_it_refuses_the_deploy_runners_label_and_user(self):
        for extra in ({'CI_LABEL': 'omni-worker'}, {'CI_USER': 'omni'}, {'CI_USER': 'root'}):
            done = self.run_script({'RUNNER_TOKEN': 'x', **extra})
            self.assertNotEqual(done.returncode, 0, extra)
            self.assertIn('ERROR', done.stderr)

    def test_it_stops_without_a_token_instead_of_registering_nothing_quietly(self):
        done = self.run_script({}, dry=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('no RUNNER_TOKEN', done.stderr)

    def test_the_setup_workflow_runs_on_the_deploy_runner_and_never_cleans_its_workspace(self):
        workflow = yaml.safe_load((ROOT / '.github' / 'workflows' / 'ci-runner-setup.yml').read_text(encoding='utf-8'))
        job = workflow['jobs']['setup']
        self.assertEqual(job['runs-on'], ['self-hosted', 'omni-worker'])
        checkout = [s for s in job['steps'] if str(s.get('uses', '')).startswith('actions/checkout')]
        self.assertEqual([s['with']['path'] for s in checkout], ['ci-setup-src'])
        self.assertEqual(workflow['permissions'], {'contents': 'read'})


class BootstrapRoles(unittest.TestCase):
    BOOT = ROOT / 'infra' / 'worker-host' / 'bootstrap.sh'

    def test_the_two_roles_never_share_a_label_or_a_user(self):
        text = self.BOOT.read_text(encoding='utf-8')
        self.assertIn('worker) RUNNER_USER=omni;   RUNNER_LABEL=omni-worker', text)
        self.assertIn('ci)     RUNNER_USER=omnici; RUNNER_LABEL=omni-ci', text)
        self.assertIn('--labels "$RUNNER_LABEL"', text)
        self.assertNotIn('--labels omni-worker', text)
        self.assertEqual(subprocess.run(['bash', '-n', str(self.BOOT)]).returncode, 0)

    def test_an_unknown_role_stops_before_anything_is_installed(self):
        done = subprocess.run(['bash', str(self.BOOT), 'tok'], env={'PATH': os.environ['PATH'], 'HOST_ROLE': 'both'},
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 1)
        self.assertIn('HOST_ROLE must be worker or ci', done.stdout)


if __name__ == '__main__':
    unittest.main()
