"""The scheduled nightly self-test costs nothing and leaves nothing behind (the owner, 2026-12-26: "מעולה שתהיה חינמית").

On the real functions: the request gate inside the real HTTP client, the environment as the real spend policy reads it,
the real walk, and the workflow's own two scripts run by bash with a stand-in `docker`. No server, no model, no money.
Mutations: tests/negative_controls/nightly_free.json."""
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest import mock

import yaml

from omni_prod import nightly_free as F
from omni_prod import nightly_selftest as N
from omni_prod import nightly_smoke as S
from omni_prod import postdeploy_checks as pd
from omni_prod.intake import mode as intake_mode
from omni_prod.model_policy import ModelPolicyViolation, authorize_model_call, external_spend_enabled
from omni_prod.model_runtime_config import ModelRuntimeConfig
from tests.test_nightly_selftest import DAY

ROOT = Path(__file__).resolve().parents[1]
JOB = yaml.safe_load((ROOT / '.github/workflows/golden-rehearsal.yml').read_text(encoding='utf-8'))['jobs']['nightly-selftest']

DEPLOYED = {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_INTAKE_MODEL': '1',
            'OMNI_INTAKE_VIA_WORKER': '1', 'OMNI_INTAKE_MODEL_BUDGET_USD': '1', 'OMNI_INTAKE_DAILY_BUDGET_USD': '5',
            'OMNI_EXTERNAL_BUDGET_USD': '0.50', 'OMNI_EXTERNAL_CALLS_PER_BUILD': '40', 'ANTHROPIC_API_KEY': 'sk-real-a',
            'GEMINI_API_KEY': 'g-real', 'VENICE_API_KEY1': 'v-real', 'REPLICATE_API_TOKEN': 'r-real',
            'UNSPLASH_ACCESS_KEY': 'u-real', 'OMNI_S3_ACCESS_KEY': 'storage',
            'OMNI_EXTERNAL_MODELS_JSON': json.dumps([{'name': 'x', 'base_url': 'https://x.invalid', 'model': 'm',
                                                      'api_key': 'sk-inline', 'quality': 80}])}
BASE_ENV = {'OMNI_PUBLIC_BASE_URL': 'https://app.example', 'SELFTEST_REQUEST': 'בקשה', 'SELFTEST_ANSWERS': '{}',
            'OMNI_NIGHTLY_SELFTEST': '1'}


def walk(free, *, fail_at=None):
    """The real run_platform_build with the routes stood in; returns (payload, what was asked, what was said)."""
    calls, said = [], []

    def step(name, result):
        def f(*a, **kw):
            calls.append(name)
            if fail_at == name:
                raise RuntimeError(f'{name} refused')
            return result
        return f
    identity = types.SimpleNamespace(issue_purpose_session=lambda *a, **kw: 'TOKEN', logout=lambda t: None)
    payload = N.run_platform_build(
        'web_app', {'request': 'בקשה', 'answers': {}}, day=DAY, base_url='https://app.example', identity=identity,
        api=lambda m, p, b=None, t=None: (200, {'id': 'prj_new1', 'status': 'ready', 'evidence': {}}),
        discover=step('discover', (1, {})), approve_spec=step('approve_spec', 2),
        plan_approve=step('plan_approve', {'plan': 'bc_1', 'approval': 'apr_1'}), start_build=step('start_build', 'bld_1'),
        reservation=lambda b: None, clock=lambda: 0.0, sleep=lambda s: None, free=free, say=said.append)
    return payload, calls, said


class TheFreeWalk(unittest.TestCase):
    def test_it_ends_at_an_approved_plan_and_never_asks_for_a_build(self):
        payload, calls, said = walk(free=True)
        self.assertEqual(calls, ['discover', 'approve_spec', 'plan_approve'])
        self.assertEqual((payload['status'], payload['build_id'], payload['cost_usd']), (N.PLANNED, None, '0'))
        self.assertEqual(said, ['NIGHTLY_PROJECT prj_new1'])
        result = N.result_from_output('web_app', 1, 'NIGHTLY_BUILD ' + json.dumps(payload), 0, '9', free=True)
        self.assertEqual((result['status'], result['cost_usd'], result['build_id']), (N.PLANNED, '0', None))

    def test_a_pressed_walk_approves_the_spec_and_really_builds(self):
        payload, calls, _ = walk(free=False)
        self.assertEqual(calls, ['discover', 'approve_spec', 'plan_approve', 'start_build'])
        self.assertEqual(payload['build_id'], 'bld_1')

    def test_a_refusal_before_the_build_request_costs_nothing_and_after_it_the_whole_cap(self):
        for where in ('discover', 'approve_spec', 'plan_approve'):
            payload, _, _ = walk(free=False, fail_at=where)
            result = N.result_from_output('web_app', 1, 'NIGHTLY_BUILD ' + json.dumps(payload), 1, '9')
            self.assertEqual((result['status'], N.charged(result)), (N.FAILED, Decimal('0')), where)
        payload, _, _ = walk(free=False, fail_at='start_build')                  # the request left: a build may exist
        result = N.result_from_output('web_app', 1, 'NIGHTLY_BUILD ' + json.dumps(payload), 1, '9')
        self.assertEqual(N.charged(result), N.PER_BUILD_CAP_USD)

    def test_a_free_result_that_names_a_build_fails(self):
        payload = {'status': 'planned', 'build_id': 'bld_1', 'project_id': 'p', 'link': 'l', 'contract_id': 'c', 'approval_id': 'a'}
        result = N.result_from_output('web_app', 1, 'NIGHTLY_BUILD ' + json.dumps(payload), 0, '9', free=True)
        self.assertEqual((result['status'], result['error_code']), (N.FAILED, 'build_started_in_free_run'))


class NoPaidCall(unittest.TestCase):
    def test_the_real_http_client_refuses_to_send_a_build_or_a_conversation_turn(self):
        with mock.patch.object(pd, 'REQUEST_GATE', F.gate), \
                mock.patch.object(pd.urlrequest, 'urlopen', side_effect=AssertionError('sent')):
            with self.assertRaises(F.PaidRouteInFreeRun):
                pd.start_build('t', 'prj_1', 'x', {'plan': 'c', 'approval': 'a'})
            for path in ('conversation', 'photos/search', 'logo/offer', 'modifications', 'sketches'):
                with self.assertRaises(F.PaidRouteInFreeRun, msg=path):
                    pd.api('POST', f'/api/v28/projects/prj_1/{path}', {}, 't')

    def test_the_container_installs_both_guards_before_the_api_starts(self):
        seen = {}

        def start():
            seen.update(gate=pd.REQUEST_GATE, env=dict(os.environ))
            raise SystemExit(0)                                        # nothing past this point is needed
        with mock.patch.dict(os.environ, DEPLOYED), mock.patch.object(pd, 'REQUEST_GATE', None), \
                mock.patch.object(pd, 'start_api', start):
            with self.assertRaises(SystemExit):
                N.main(['platform-check', '--kind', 'web_app'], env=BASE_ENV)
            self.assertIs(seen['gate'], F.gate)
        env = seen['env']
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertFalse(external_spend_enabled())
            cfg = ModelRuntimeConfig.from_env()                        # the plan quote reads this: it must not raise
            with self.assertRaises(ModelPolicyViolation):
                authorize_model_call(endpoint=types.SimpleNamespace(external=True), policy=cfg.policy,
                                     state=types.SimpleNamespace())
            self.assertFalse(intake_mode.resolve(worker_route_available=True).paid)
        self.assertEqual({env[k] for k in ('ANTHROPIC_API_KEY', 'GEMINI_API_KEY', 'VENICE_API_KEY1',
                                           'REPLICATE_API_TOKEN', 'UNSPLASH_ACCESS_KEY')}, {F.NO_KEY})
        self.assertNotIn('sk-inline', env['OMNI_EXTERNAL_MODELS_JSON'])
        self.assertEqual(env['OMNI_S3_ACCESS_KEY'], 'storage')                        # storage is not a paid provider

    def test_the_paid_subcommands_refuse_every_run_the_owner_did_not_press(self):
        for argv in (['platform-build', '--kind', 'web_app'], ['smoke']):
            for event in ({}, {'SELFTEST_EVENT': 'schedule'}):
                buf = io.StringIO()
                with mock.patch.object(pd, 'start_api', side_effect=AssertionError('started')), redirect_stdout(buf):
                    self.assertEqual(N.main(argv, env={**BASE_ENV, **event}), 1)
                self.assertIn('only a workflow_dispatch run may spend', buf.getvalue(), (argv, event))

    def test_the_free_smoke_does_not_talk_to_a_model_and_does_not_call_that_a_pass(self):
        probe = S.Probe(token='T', owner_id='o', api=mock.Mock(side_effect=AssertionError('asked')), get_page=None,
                        smoke_project=mock.Mock(side_effect=AssertionError('made')), build_workers=None,
                        sandbox_health='200', launch_preview=None, sql=None, founder_guards=None, free=True)
        ok, reason = S.check_conversation(probe)
        self.assertIsNone(ok)
        self.assertIn('לא נבדק בריצה החינמית', reason)


class Removal(unittest.TestCase):
    OUTPUTS = ['NIGHTLY_PROJECT prj_smoke\n::notice title=x::prj_older1 is mentioned\n',
               'NIGHTLY_PROJECT prj_built\nNIGHTLY_BUILD {"message": "like prj_foreign"}\n',
               'NIGHTLY_PROJECT prj_broken\nTraceback (most recent call last):\n']
    BUILDS = [{'project_id': 'prj_built', 'status': 'ready'}, {'project_id': 'prj_broken', 'status': 'failed'}]

    def test_only_the_ids_this_run_printed_and_a_really_built_one_stays(self):
        self.assertEqual(F.to_remove(self.OUTPUTS, self.BUILDS), (['prj_smoke', 'prj_broken'], ['prj_built']))

    def test_it_deletes_by_id_through_the_product_route_and_says_what_was_not_removed(self):
        calls, said = [], []

        def api(method, path, body=None, token=None):
            calls.append((method, path))
            return (409 if path.endswith('prj_busy') else 202), {}
        self.assertEqual(F.remove_projects(['prj_one', 'prj_busy'], 'T', api, said.append), 1)
        self.assertEqual(calls, [('DELETE', '/api/v28/projects/prj_one'), ('DELETE', '/api/v28/projects/prj_busy')])
        self.assertEqual(F.removal_outcome(['prj_one', 'prj_busy', 'prj_silent'], '\n'.join(said)),
                         (['prj_one'], {'prj_busy': 'HTTP 409', 'prj_silent': 'the removal did not report on it'}))


DOCKER = r'''#!/bin/bash
# stands in for docker on the worker host: logs each container's subcommand and prints what it would
case "$1 $2" in "compose ps") echo c1; exit 0;; "compose exec") echo 200; exit 0;; "inspect --format") echo img; exit 0;; esac
[ "$1" = rm ] && exit 0
while [ $# -gt 0 ] && [ "$1" != omni_prod.nightly_selftest ]; do shift; done; shift
echo "$*" >> "$DOCKER_LOG"
n=$(wc -l < "$DOCKER_LOG")
case "$1" in
  free-smoke|smoke) echo "NIGHTLY_PROJECT prj_smoke"; echo 'NIGHTLY_SMOKE [{"name": "a", "ok": true, "mark": "v", "reason": "r"}]';;
  platform-*) echo "NIGHTLY_PROJECT prj_kind$n"; echo "Traceback (most recent call last):"; exit 1;;
  remove-projects) shift; while [ $# -gt 0 ]; do echo "NIGHTLY_REMOVED $2"; shift 2; done;;
esac
'''


class TheWorkflowItself(unittest.TestCase):
    def run_job(self, event):
        """The job's own run steps under bash, as Actions runs them: a later step runs after a failure only if it says
        `if: always()`."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'bin').mkdir()
            (tmp / 'bin' / 'docker').write_text(DOCKER)
            (tmp / 'bin' / 'docker').chmod(0o755)
            (tmp / 'compose').mkdir()
            (tmp / 'compose' / '.env').write_text('')
            (tmp / 'selftest-src').symlink_to(ROOT)
            env = {**os.environ, 'PATH': f'{tmp}/bin:{os.environ["PATH"]}', 'DOCKER_LOG': str(tmp / 'docker.log'),
                   'RUNNER_TEMP': str(tmp), 'GITHUB_WORKSPACE': str(tmp), 'GITHUB_RUN_ID': '7', 'GITHUB_RUN_ATTEMPT': '1',
                   'GITHUB_EVENT_NAME': event, 'GITHUB_TOKEN': '', 'GITHUB_REPOSITORY': '',
                   'PYTHONDONTWRITEBYTECODE': '1'}
            failed, codes = False, []
            for step in (s for s in JOB['steps'] if 'run' in s):
                if failed and step.get('if') != 'always()':
                    continue
                script = step['run'].replace('/home/omni/actions-runner/_work/desktop-tutorial/desktop-tutorial/infra/worker-host',
                                             str(tmp / 'compose'))
                done = subprocess.run(['bash', '-e', '-c', script], env=env, capture_output=True, text=True, timeout=60)
                failed = failed or done.returncode != 0
                codes.append((done.returncode, done.stdout))
            log = (tmp / 'docker.log').read_text().splitlines() if (tmp / 'docker.log').exists() else []
            result = tmp / 'selftest' / 'result.json'
            return codes, log, json.loads(result.read_text()) if result.exists() else None

    def test_the_schedule_runs_only_the_free_subcommands_and_removes_its_projects_after_failures(self):
        codes, log, result = self.run_job('schedule')
        self.assertEqual([line.split()[0] for line in log],
                         ['free-smoke', 'platform-check', 'platform-check', 'platform-check', 'remove-projects'], codes)
        self.assertEqual(log[-1], 'remove-projects --id prj_kind2 --id prj_kind3 --id prj_kind4 --id prj_smoke')
        self.assertNotEqual(codes[0][0], 0)                                       # every check crashed: red
        self.assertEqual((result['mode'], result['ok'], result['charged_usd']), ('free', False, '0'))
        self.assertEqual(result['cleanup']['removed'], ['prj_kind2', 'prj_kind3', 'prj_kind4', 'prj_smoke'])

    def test_an_event_it_does_not_know_starts_nothing(self):
        codes, log, _ = self.run_job('push')
        self.assertNotEqual(codes[0][0], 0)
        self.assertEqual(log, [])


if __name__ == '__main__':
    unittest.main()
