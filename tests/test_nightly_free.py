"""The scheduled nightly self-test costs nothing and leaves nothing behind (the owner, 2026-12-26: "מעולה שתהיה חינמית").

On the real functions: the request gate inside the real HTTP client, the environment as the real spend policy reads it,
the real walk, and the workflow's own two scripts run by bash with a stand-in `docker`. No server, no model, no money.
Mutations: tests/negative_controls/nightly_free.json."""
import io
import re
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

import pytest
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
    OVER = {'project_id': 'prj_broken', 'status': 'failed', 'error_code': 'per_build_cap_exceeded'}

    def test_only_the_ids_this_run_printed_and_a_really_built_one_stays(self):
        self.assertEqual(F.to_remove(self.OUTPUTS, self.BUILDS), (['prj_smoke', 'prj_broken'], {'prj_built': 'ready'}))
        self.assertEqual(F.to_remove(self.OUTPUTS, [self.BUILDS[0], self.OVER]),
                         (['prj_smoke'], {'prj_built': 'ready', 'prj_broken': 'over_cap'}))

    def test_it_deletes_by_id_through_the_product_route_and_says_what_was_not_removed(self):
        calls, said = [], []

        def api(method, path, body=None, token=None):
            calls.append((method, path))
            if method == 'GET':
                return 200, {'build': None}
            return (409 if path.endswith('prj_busy') else 202), {}
        self.assertEqual(F.remove_projects(['prj_one', 'prj_busy'], 'T', api, said.append), 1)
        self.assertEqual([c for c in calls if c[0] == 'DELETE'],
                         [('DELETE', '/api/v28/projects/prj_one'), ('DELETE', '/api/v28/projects/prj_busy')])
        self.assertEqual(F.removal_outcome(['prj_one', 'prj_busy', 'prj_silent'], '\n'.join(said)),
                         (['prj_one'], {'prj_busy': 'HTTP 409', 'prj_silent': 'the removal did not report on it'}, {}))

    def test_a_project_is_removed_only_with_no_build_or_a_failed_one(self):
        # the body shape of GET .../builds/latest: {'build': None | {'build_id', 'status'}}
        states = {'prj_none': None, 'prj_failed': 'failed', 'prj_queued': 'queued', 'prj_running': 'running',
                  'prj_cancelled': 'cancelled', 'prj_ready': 'ready'}
        deleted, said = [], []

        def api(method, path, body=None, token=None):
            project = path.split('/')[4]
            if method == 'DELETE':
                deleted.append(project)
                return 202, {}
            F.gate(method, path)                                     # the read is one the neutralised process may send
            state = states[project]
            return 200, {'build': state and {'build_id': 'bld_x', 'status': state}}
        self.assertEqual(F.remove_projects(list(states), 'T', api, said.append), 0)
        self.assertEqual(deleted, ['prj_none', 'prj_failed'])
        self.assertEqual(F.removal_outcome(list(states), '\n'.join(said))[2],
                         {'prj_queued': 'queued', 'prj_running': 'running', 'prj_cancelled': 'cancelled', 'prj_ready': 'ready'})

    def test_a_build_state_that_cannot_be_read_removes_nothing(self):
        deleted, said = [], []

        def api(method, path, body=None, token=None):
            if method == 'DELETE':
                deleted.append(path)
            return 503, {}
        self.assertEqual(F.remove_projects(['prj_one'], 'T', api, said.append), 1)
        self.assertEqual((deleted, said), ([], ['NIGHTLY_NOT_REMOVED prj_one the build state could not be read (HTTP 503)']))

    def record(self, outputs, builds, removed_text):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / 'a.out').write_text(outputs)
            (state / 'builds.json').write_text(json.dumps(builds))
            with redirect_stdout(io.StringIO()) as out:
                rc = N._remove_record(state, removed_text)
        return rc, out.getvalue()

    def test_a_tick_is_printed_only_for_projects_that_were_removed(self):
        rc, text = self.record('NIGHTLY_PROJECT prj_late\n', [], 'NIGHTLY_KEPT prj_late queued\n')
        self.assertEqual(rc, 0)
        self.assertNotIn('✓', text)
        self.assertIn('○ הפרויקט prj_late לא נמחק: הבנייה עדיין בתור.', text)

    def test_against_an_older_worker_image_it_says_nothing_was_removed_and_why(self):
        # the older image prints no NIGHTLY_PROJECT line: its payload names the project, or nothing does
        rc, text = self.record('NIGHTLY_BUILD {}\n', [{'project_id': 'prj_oldimg', 'status': 'failed'}], '')
        self.assertNotIn('✓', text)
        self.assertIn('prj_oldimg לא נמחק: ה-image של ה-worker ישן', text)
        rc, text = self.record('usage: python -m omni_prod.nightly_selftest\n', [], '')
        self.assertNotIn('✓', text)
        self.assertIn('לא נמחק שום פרויקט', text)
        self.assertIn('ישן', text)


class ThePreviewCheckInAPublicLog(unittest.TestCase):
    def check(self, view, err):
        def api(method, path, body=None, token=None):
            if path == '/api/v28/projects':
                return 200, {'projects': [{'id': 'prj_abc', 'title': 'SECRET TITLE'}]}
            if path.endswith('/builds/latest'):
                return 200, {'build': {'build_id': 'bld_1', 'status': 'ready'}}
            return 200, {'result_version_id': 'ver_1'}
        return S.check_preview_tab(types.SimpleNamespace(token='T', api=api, launch_preview=lambda p, v: (view, err)))

    def test_it_prints_the_project_id_the_error_class_and_the_stage_only(self):
        for view, err, cls, stage in (
                ({'status': 'FAILED', 'error_message': 'container log: PASSWORD=x'}, None, 'preview_failed', 'run'),
                (None, "launch 500 {'log': 'PASSWORD=x'}", 'http_500', 'launch'),
                (None, 'preview did not settle', 'did_not_settle', 'wait')):
            ok, reason = self.check(view, err)
            self.assertEqual((ok, reason), (False, f'לשונית התצוגה לא נפתחה לבנייה האחרונה (פרויקט prj_abc, שגיאה {cls}, שלב {stage}).'))
        ok, reason = self.check({'status': 'RUNNING', 'preview_url': 'https://p'}, None)
        self.assertEqual((ok, reason), (True, 'לשונית התצוגה נפתחה לבנייה האחרונה (פרויקט prj_abc).'))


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
  remove-projects) shift; while [ $# -gt 0 ]; do case "$2" in prj_kind3) echo "NIGHTLY_KEPT $2 queued";; *) echo "NIGHTLY_REMOVED $2";; esac; shift 2; done;;
esac
'''


# ---- a pressed self-test build asks for no site or game art: its $2 quote prices none (review 2026-12-26) ---------------------------
OWNER_ID = 'usr_GCWlMxENgr9vpwph'


def quote(nightly):
    return {'components': {'llm_maximum_usd': '2', **({'nightly_selftest': True} if nightly else {})}}


class NoArtForAPressedSelfTest(unittest.TestCase):
    """The worker's own three art decisions, with the flags on for the owner's account: the self-test's quote switches each off,
    and the owner's own build (same account, same flags, an ordinary quote) keeps each."""

    def setUp(self):
        self.patch = pytest.MonkeyPatch()
        self.addCleanup(self.patch.undo)

    def test_the_site_pictures_are_not_asked(self):
        from tests.test_site_art import ON, _gates
        for nightly, asked in ((True, []), (False, ['bld_1'])):
            with self.subTest(nightly=nightly), pytest.MonkeyPatch.context() as patch:
                _, calls = _gates('bld_1', OWNER_ID, ON, patch, request_extra={'economics_quote': quote(nightly)})
                self.assertEqual([c['build_id'] for c in calls], asked)

    def test_the_free_game_gets_no_art_plan_and_no_provider(self):
        from tests.test_game_free_art import GAME, worker_engine
        env = {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}
        _, seen = worker_engine(self.patch, {**GAME, 'economics_quote': quote(True)}, env, image_provider=None)
        self.assertEqual((seen['art_plan'], seen['photos_read']), (None, 0))     # a provider was never asked for: None would have raised
        _, seen = worker_engine(self.patch, {**GAME, 'economics_quote': quote(False)}, env, image_provider=object())
        self.assertIsNotNone(seen['art_plan'])

    def test_the_kit_game_gets_no_provider_art(self):
        from omni_prod import worker_tasks as W
        self.patch.setenv('OMNI_GAME_ART', 'provider')
        self.patch.setenv('OMNI_GAME_FREE', 'off')
        for nightly, built in ((True, 0), (False, 1)):
            request = {'user_id': OWNER_ID, 'prompt': 'a game', 'economics_quote': quote(nightly)}
            asked = []
            with self.subTest(nightly=nightly), \
                    mock.patch('omni_prod.game_kit.builder.is_game_build', return_value=True), \
                    mock.patch('omni_prod.feature_flags.output_rollout', return_value=True), \
                    mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', return_value=object()), \
                    mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', return_value=object()), \
                    mock.patch('omni_prod.providers.image_provider.build_image_provider', lambda *a, **k: asked.append(1) or object()), \
                    mock.patch('omni_prod.game_kit.builder.game_engine', return_value='engine'):
                W.game_engine_for(types.SimpleNamespace(get_request=lambda _bid: request), 'bld_1', object(), None)
                self.assertEqual(len(asked), built)

    def test_the_planners_pictures_stay_because_the_quote_prices_them(self):
        from omni_prod import generated_images as G
        from omni_prod.a4 import ITEM_PURPOSE
        from tests.test_site_art_route import RESTAURANT, compile_contract, on, owner_engine
        plan = compile_contract(RESTAURANT).capability_plan
        with on():
            for nightly in (True, False):
                got = G.without_site_art_item_pictures(plan, engine=owner_engine(),
                                                       request={'user_id': OWNER_ID, 'economics_quote': quote(nightly)})
                self.assertEqual(got is plan, nightly)
        self.assertTrue([r for r in plan.requirements if r.purpose == ITEM_PURPOSE])

    def test_the_build_says_so_in_its_evidence(self):
        from tests.m5_worker_harness import ContractBuildHarness
        for nightly in (True, False):
            h = ContractBuildHarness(prompt='Build a website for a bakery')
            h.jobs.request = {**h.jobs.request, 'user_id': OWNER_ID, 'economics_quote': quote(nightly)}
            with self.subTest(nightly=nightly), mock.patch.dict(os.environ, {'OMNI_SITE_ART': 'owner'}), \
                    mock.patch('omni_prod.site_art.install', lambda engine, **kw: kw['prompt']):
                h.run()
                evidence = h.final['evidence_json']
                self.assertEqual('pictures_skipped' in evidence, nightly, sorted(evidence))

    def test_a_build_that_failed_says_so_too(self):
        from tests.m5_worker_harness import ContractBuildHarness
        h = ContractBuildHarness(prompt='Build a website for a bakery', engine_exc=RuntimeError('the model did not answer'))
        h.jobs.request = {**h.jobs.request, 'user_id': OWNER_ID, 'economics_quote': quote(True)}
        with mock.patch.dict(os.environ, {'OMNI_SITE_ART': 'owner'}), mock.patch('omni_prod.site_art.install', lambda engine, **kw: kw['prompt']):
            self.assertRaises(RuntimeError, h.run)
        self.assertIn('pictures_skipped', h.final['evidence_json'])


class _Rows:
    """A pool that answers the build queries of PostgresBuildRepository with rows as PostgreSQL returns them, so the
    real routes and the real repository give the answer the check reads."""

    def __init__(self, builds):
        self.builds, self.row = builds, None                  # {project key: (build id, status, version id)}

    def connection(self):
        return self

    cursor = connection

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args):
        if sql.startswith('SELECT to_regclass'):              # the status route's screenshots: no conversation store here
            self.row = (None,)
        elif 'ORDER BY created_at DESC LIMIT 1' in sql:
            build = self.builds.get(args[0])
            self.row = build and build[:2]
        elif 'FROM build_approvals a JOIN build_jobs b' in sql:     # the used approval that builds/latest reports: none here
            self.row = None
        elif sql.startswith('SELECT status, phase'):
            build = self.builds.get(args[1])
            self.row = build and build[0] == args[0] and (build[1], 'DONE', '', None, 0, build[2], 'art', None, {})
        else:
            raise AssertionError(f'a query this pool does not answer: {sql}')
        return self

    def fetchone(self):
        return self.row or None


class ThePreviewCheckAgainstTheRealRoutes(unittest.TestCase):
    def check(self, builds, *, denied=()):
        from fastapi.testclient import TestClient
        from omni_prod import investor_app as app

        def resolve(*, token, project_id):
            if project_id in denied:
                raise PermissionError('not yours')
            return object(), project_id
        client, opened = TestClient(app.app), []

        def api(method, path, body=None, token=None):
            if path == '/api/v28/projects':
                return 200, {'projects': [{'id': p, 'title': 't'} for p in ('prj_none', 'prj_failed', 'prj_built')]}
            F.gate(method, path)                              # the free run may send exactly these reads
            answer = client.request(method, path, headers={'Authorization': f'Bearer {token}'})
            return answer.status_code, answer.json()

        def launch(project, version):
            opened.append((project, version))
            return {'status': 'RUNNING', 'preview_url': 'https://p'}, None
        with mock.patch.object(app, '_v28', types.SimpleNamespace(resolve_project_key=resolve)), \
                mock.patch.object(app, '_v28_pool', _Rows(builds)):
            return S.check_preview_tab(types.SimpleNamespace(token='T', api=api, launch_preview=launch)), opened

    def test_it_opens_the_version_of_the_newest_ready_build(self):
        got, opened = self.check({'prj_failed': ('bld_f', 'failed', None), 'prj_built': ('bld_r', 'ready', 'ver_9')})
        self.assertEqual((got[0], opened), (True, [('prj_built', 'ver_9')]), got)

    def test_nothing_to_open_is_not_checked_and_says_so(self):
        got, opened = self.check({'prj_failed': ('bld_f', 'failed', None)})
        self.assertEqual((got[0], opened), (None, []))
        self.assertIn('לא נבדק', got[1])

    def test_an_answer_that_cannot_be_read_is_a_failure(self):
        got, opened = self.check({}, denied=('prj_none',))
        self.assertEqual((got[0], opened), (False, []))
        self.assertIn('http_403, שלב build_latest', got[1])


class SmokeErrorsInAPublicLog(unittest.TestCase):
    MARKER = 'text-of-the-error-7731'

    def test_a_check_that_raises_prints_its_class_and_a_fixed_sentence_only(self):
        def boom(_):
            raise RuntimeError(self.MARKER)
        result, = S.run_checks(None, checks=(('בדיקה', boom),))
        self.assertEqual((result['ok'], result['reason']),
                         (False, 'הבדיקה עצמה נכשלה (RuntimeError). פרטי השגיאה לא נכתבים ביומן הציבורי.'))

    def test_smoke_that_cannot_start_prints_the_class_only(self):
        with mock.patch.object(pd, 'start_api', side_effect=RuntimeError(self.MARKER)), redirect_stdout(io.StringIO()) as out:
            rc = N._smoke({'SELFTEST_EVENT': 'workflow_dispatch'})
        self.assertEqual(rc, 1)
        self.assertIn('RuntimeError', out.getvalue())
        self.assertNotIn(self.MARKER, out.getvalue())


# ---- an ordinary request with no quote is not a self-test (review of aecf0169) -----------------------------------------------------
NO_QUOTE = ({}, {'economics_quote': None}, {'economics_quote': {}}, {'economics_quote': {'components': {}}},
            {'economics_quote': 'unreadable'}, {'economics_quote': {'components': {'nightly_selftest': 'yes'}}})


class AMissingQuoteChangesNoArt(unittest.TestCase):
    def test_only_the_marker_itself_is_a_self_test(self):
        from omni_prod.stage_routing import request_is_selftest
        self.assertEqual([request_is_selftest(r) for r in (*NO_QUOTE, None)], [False] * 7)
        self.assertEqual((request_is_selftest({'economics_quote': quote(True)}), request_is_selftest({'economics_quote': quote(False)})),
                         (True, False))

    def test_a_free_game_with_no_quote_still_gets_its_art(self):
        from tests.test_game_free_art import GAME, worker_engine
        env = {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}
        for extra in NO_QUOTE[:5]:
            with self.subTest(quote=extra), pytest.MonkeyPatch.context() as patch:
                _, seen = worker_engine(patch, {**GAME, **extra}, env, image_provider=object())
                self.assertIsNotNone(seen['art_plan'])
        with pytest.MonkeyPatch.context() as patch:             # ... and its errors: no provider is still an error
            with self.assertRaisesRegex(RuntimeError, 'no image provider is configured'):
                worker_engine(patch, GAME, env, image_provider=None)

    def test_a_site_and_the_planner_are_unchanged_with_no_quote(self):
        from omni_prod import generated_images as G
        from omni_prod import worker_tasks as W
        from tests.test_site_art import ON, _gates
        from tests.test_site_art_route import RESTAURANT, compile_contract, on, owner_engine
        with pytest.MonkeyPatch.context() as patch:
            _, calls = _gates('bld_1', OWNER_ID, ON, patch)
            self.assertEqual([c['build_id'] for c in calls], ['bld_1'])
        plan = compile_contract(RESTAURANT).capability_plan
        with on():
            for extra in NO_QUOTE[:5]:
                request = {'user_id': OWNER_ID, 'prompt': 'Build a website for a bakery', **extra}
                self.assertIsNot(G.without_site_art_item_pictures(plan, engine=owner_engine(), request=request), plan, extra)
                self.assertEqual(W._selftest_pictures_evidence(request), {}, extra)


class TheResultLinesInAPublicLog(unittest.TestCase):
    TEXT = 'db host db.internal user owner: connection refused'

    def result(self, mode):
        return {'mode': mode, 'status': 'failed', 'step': 'discovery', 'stage': 'preview', 'error_code': 'OperationalError',
                'message': self.TEXT, 'kind': 'web_app', 'project_id': 'prj_abc', 'cost_known': False, 'cost_usd': None,
                'build_id': 'bld_1'}

    def test_a_free_failure_line_has_the_step_and_the_class_only(self):
        line = N.notice_line(self.result('free'))
        self.assertIn('שאלות ההבהרה לא הושלמו (שגיאה OperationalError).', line)
        self.assertNotIn('db.internal', line)

    def test_a_paid_failure_line_has_the_step_and_the_class_only(self):
        line = N.notice_line(self.result('paid'))
        self.assertIn('error_code=OperationalError', line)
        self.assertIn('step=discovery message=the error text is not written to the public log', line)
        self.assertNotIn('db.internal', line)

    def test_an_error_code_that_is_a_sentence_is_not_printed(self):
        line = N.notice_line({**self.result('free'), 'error_code': self.TEXT})
        self.assertIn('(שגיאה unknown)', line)
        self.assertNotIn('db.internal', line)

    def test_the_paid_notice_names_the_project_by_id_and_never_by_title(self):
        line = N.notice_line({**self.result('paid'), 'project_title': 'title-of-the-project-7731', 'status': 'ready'})
        self.assertIn('project_id=prj_abc ', line)
        self.assertNotIn('title-of-the-project', line)

    def test_a_crashed_build_leaves_class_and_our_frames_and_no_text(self):
        crash = ('Traceback (most recent call last):\n'
                 '  File "/app/omni_prod/worker_tasks.py", line 41, in run\n'
                 '    connect(secretline_7731)\n'
                 '  File "/usr/lib/python3/site-packages/psycopg/connection.py", line 9, in connect\n'
                 f'psycopg.OperationalError: {self.TEXT}\n'
                 f'psycopg.errors.UniqueViolation: {self.TEXT}\n'
                 f'::error title=selftest::{self.TEXT}\n')
        cause = N.cause_lines(crash)
        self.assertEqual(cause, ['Traceback (most recent call last)', 'omni_prod/worker_tasks.py:41',
                                 'psycopg.OperationalError', 'psycopg.errors.UniqueViolation', 'error annotation: selftest'])
        self.assertNotIn('db.internal', ' '.join(N.cause_notices({'cause': cause})))

    def test_the_workflow_filters_pass_the_frames_and_the_removal_log_drops_the_text(self):
        import subprocess
        from tests.test_nightly_selftest_review import nightly_script
        crash = ('Traceback (most recent call last):\n  File "/app/omni_prod/x.py", line 3, in f\n    secretline_7731\n'
                 f'psycopg.OperationalError: {self.TEXT}\n')
        script = nightly_script()
        for pattern in re.findall(r"grep -E '([^']+)'", script):          # the smoke filter and the build filter
            kept = subprocess.run(['grep', '-E', pattern], input=crash, capture_output=True, text=True).stdout
            self.assertIn('omni_prod/x.py', kept, pattern)
            self.assertIn('psycopg.OperationalError', kept, pattern)
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/golden-rehearsal.yml').read_text()
        start = workflow.index('# the log is public: of a crash only')
        command = workflow[workflow.index('grep -E', start):workflow.index('\n            fi', start)]
        with tempfile.TemporaryDirectory() as state:
            Path(state, 'removed.txt').write_text(crash)
            printed = subprocess.run(['bash', '-c', command], env={**os.environ, 'STATE': state}, capture_output=True,
                                     text=True).stdout
        self.assertEqual(printed.splitlines(), ['Traceback (most recent call last)', '  omni_prod/x.py:3', 'psycopg.OperationalError'])

    def test_a_removal_that_cannot_start_prints_the_class_only(self):
        with mock.patch.object(N, '_free_process'), mock.patch.object(pd, 'start_api', side_effect=RuntimeError(self.TEXT)), \
                redirect_stdout(io.StringIO()) as out:
            rc = N._remove_projects(['--id', 'prj_abc'])
        self.assertEqual(rc, 1)
        self.assertIn('RuntimeError', out.getvalue())
        self.assertNotIn('db.internal', out.getvalue())


class TheWorkflowItself(unittest.TestCase):
    def run_job(self, event, *, no_ledger_fetch=False):
        """The job's own run steps under bash, as Actions runs them: a later step runs after a failure only if it says
        `if: always()`. `no_ledger_fetch`: a pressed plan reads today's artifacts from GitHub; here that read answers
        "nothing spent today", and everything else of the module runs as it is."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'bin').mkdir()
            (tmp / 'bin' / 'docker').write_text(DOCKER)
            (tmp / 'bin' / 'docker').chmod(0o755)
            if no_ledger_fetch:
                (tmp / 'bin' / 'python3').write_text(
                    f'#!/bin/bash\n[ "$2" = omni_prod.nightly_selftest ] || exec {sys.executable} "$@"\nshift 2\n'
                    f'exec {sys.executable} -c "import sys; from omni_prod import nightly_selftest as N; '
                    'N.fetch_records = lambda *a, **k: []; sys.exit(N.main(sys.argv[1:]))" "$@"\n')
                (tmp / 'bin' / 'python3').chmod(0o755)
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
        self.assertEqual(result['cleanup']['removed'], ['prj_kind2', 'prj_kind4', 'prj_smoke'])
        self.assertEqual(result['cleanup']['kept'], {'prj_kind3': 'queued'})          # the step's filter passes the line on

    def test_only_a_manual_dispatch_runs_the_paid_subcommands(self):
        codes, log, _ = self.run_job('workflow_dispatch', no_ledger_fetch=True)
        # one paid build, which left no payload and is charged the whole $2 cap, so the $3 day has no room for a second
        self.assertEqual([line.split()[0] for line in log], ['smoke', 'platform-build', 'remove-projects'], codes)

    def test_no_job_that_can_spend_runs_on_the_schedule(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/golden-rehearsal.yml').read_text(encoding='utf-8'))
        conditions = {name: job['if'] for name, job in workflow['jobs'].items()}
        self.assertEqual(sorted(conditions), ['nightly-selftest', 'publish-taxonomy', 'rehearsal'])
        for name in ('publish-taxonomy', 'rehearsal'):
            self.assertIn("github.event_name == 'workflow_dispatch' && inputs.nightly_selftest == ''", conditions[name])
            self.assertNotIn('schedule', conditions[name])

    def test_an_event_it_does_not_know_starts_nothing(self):
        codes, log, _ = self.run_job('push')
        self.assertNotEqual(codes[0][0], 0)
        self.assertEqual(log, [])


if __name__ == '__main__':
    unittest.main()
