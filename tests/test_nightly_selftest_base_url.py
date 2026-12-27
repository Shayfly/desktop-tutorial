"""Run 47590056478 (2026-12-06): the nightly self-test's one build failed before it started ("OMNI_PUBLIC_BASE_URL must be set":
the worker's .env does not carry the platform address) and stayed charged the whole $2 cap, and the conversation smoke check
failed every night because the in-process API of the smoke container had no model route (OMNI_INTAKE_VIA_WORKER is a Vercel
flag, not in the worker's .env), so the product answered with its own "the model could not answer" line, which the check read
as "not a numbered list". Nothing here spends money. Mutations: tests/negative_controls/nightly_selftest_base_url.json."""
import io
import json
import re
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

import yaml

from omni_prod import nightly_selftest as N
from omni_prod import nightly_smoke as S
from omni_prod.conversation.supervisor import _TXT

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'golden-rehearsal.yml'
SCRIPT = next(s['run'] for s in yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))['jobs']['nightly-selftest']['steps']
              if s.get('run') and 'platform-build' in s['run'])


def docker_run(marker: str) -> str:
    """The one `docker run` command (continuation lines joined) whose command line names `marker`."""
    joined = SCRIPT.replace('\\\n', ' ')
    return next(ln for ln in joined.splitlines() if 'docker run' in ln and marker in ln)


class BaseUrlReachesTheBuildContainer(unittest.TestCase):
    def test_both_containers_get_the_platform_address_with_the_production_default(self):
        for marker in ('nightly_selftest "$BUILD"', 'nightly_selftest "$SMOKE"'):
            self.assertIn('-e "$PUBLIC_BASE_ENV"', docker_run(marker), marker)
        self.assertIn('PUBLIC_BASE_ENV="OMNI_PUBLIC_BASE_URL=${PUBLIC_BASE_URL:-https://148aiv28.vercel.app}"', SCRIPT)
        self.assertLess(SCRIPT.index('PUBLIC_BASE_ENV='), SCRIPT.index('timeout 600 docker run'))

    def test_a_value_already_in_the_env_file_wins(self):
        self.assertIn("grep -m1 '^OMNI_PUBLIC_BASE_URL=' .env", SCRIPT)

    def test_the_default_is_an_https_address_the_build_accepts(self):
        self.assertEqual(N.open_link('https://148aiv28.vercel.app'), 'https://148aiv28.vercel.app')


class RefusedBeforeStartIsNotCharged(unittest.TestCase):
    NOT_STARTED = f'::error title={N.NOT_STARTED_TITLE}::OMNI_PUBLIC_BASE_URL must be set to the platform\'s https address'

    def test_the_container_refuses_before_the_api_starts_and_says_so(self):
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            with mock.patch('omni_prod.postdeploy_checks.start_api', side_effect=AssertionError('the API was started')):
                rc = N.main(['platform-build', '--kind', 'web_app'], env={
                    'OMNI_NIGHTLY_SELFTEST': '1', 'SELFTEST_REQUEST': 'build me a site', 'SELFTEST_ANSWERS': '{}'})
        finally:
            sys.stdout = old
        self.assertEqual(rc, 1)
        self.assertIn(self.NOT_STARTED, buf.getvalue())
        self.assertNotIn('NIGHTLY_BUILD ', buf.getvalue())

    def test_that_refusal_is_a_failure_charged_zero(self):
        r = N.result_from_output('web_app', 1, self.NOT_STARTED + '\n', 1, '9')
        self.assertEqual(r['status'], N.FAILED)
        self.assertEqual(r['cost_usd'], '0')
        self.assertTrue(r['cost_known'])
        self.assertEqual(N.charged(r), Decimal('0'))
        self.assertIn('error annotation: selftest not started', r['cause'])      # the refusal's title; its text stays out of the log

    def test_any_other_missing_payload_is_still_charged_the_whole_cap(self):
        for text in ('::error title=selftest::the build blew up\n', 'Traceback (most recent call last):\n', ''):
            r = N.result_from_output('web_app', 1, text, 1, '9')
            self.assertFalse(r['cost_known'], text)
            self.assertEqual(N.charged(r), N.PER_BUILD_CAP_USD, text)

    def test_the_marker_among_other_output_or_with_another_exit_is_charged_the_whole_cap(self):
        crash = self.NOT_STARTED + '\nTraceback (most recent call last):\nRuntimeError: mid-build crash\n'
        for text, rc in ((crash, 1), (crash, 124), (crash, 137), (self.NOT_STARTED + '\n', 124),
                         (self.NOT_STARTED + '\n', 0)):
            r = N.result_from_output('web_app', 1, text, rc, '9')
            self.assertFalse(r['cost_known'], (text, rc))
            self.assertEqual(N.charged(r), N.PER_BUILD_CAP_USD, (text, rc))

    def test_the_marker_never_zeroes_a_build_that_printed_a_payload(self):
        payload = 'NIGHTLY_BUILD ' + json.dumps({'status': 'failed', 'cost_usd': '1.4', 'error_code': 'x', 'message': 'm'})
        r = N.result_from_output('web_app', 1, self.NOT_STARTED + '\n' + payload + '\n', 1, '9')
        self.assertEqual(r['cost_usd'], '1.4')


class ConversationSmoke(unittest.TestCase):
    def probe(self, reply):
        def api(method, path, body=None, token=None):
            return 200, {'messages': [{'role': 'user', 'content': 'x'}, {'role': 'assistant', 'content': reply}]}
        return S.Probe(token='T', owner_id='o', api=api, get_page=None, smoke_project=lambda: 'prj', build_workers=None,
                       sandbox_health='200', launch_preview=None, sql=None, founder_guards=None)

    def test_the_pressed_smoke_container_alone_has_a_model_route(self):
        self.assertIn('SMOKE=smoke; BUILD=platform-build; SMOKE_ROUTE=(-e OMNI_INTAKE_VIA_WORKER=1)', SCRIPT)
        self.assertIn('SMOKE=free-smoke; BUILD=platform-check; SMOKE_ROUTE=()', SCRIPT)
        self.assertIn('"${SMOKE_ROUTE[@]}"', docker_run('nightly_selftest "$SMOKE"'))
        self.assertNotIn('OMNI_INTAKE_VIA_WORKER', docker_run('nightly_selftest "$BUILD"'))

    def test_the_products_own_model_failure_line_is_named_as_such_in_both_languages(self):
        for lang in ('he', 'en'):
            for key in ('model_unavailable', 'model_refused', 'model_cut', 'model_garbled'):
                ok, reason = S.check_conversation(self.probe(_TXT[lang][key]))
                self.assertFalse(ok)
                self.assertIn('מהמודל', reason, (lang, key))
                self.assertNotIn('ממוספרת', reason, (lang, key))

    def test_a_real_answer_that_is_not_a_list_is_still_a_failure_about_the_list(self):
        ok, reason = S.check_conversation(self.probe('אני יכול לבנות אתרים ואפליקציות.'))
        self.assertFalse(ok)
        self.assertIn('ממוספרת', reason)

    def test_a_numbered_answer_passes(self):
        self.assertEqual(S.check_conversation(self.probe('1. אתר\n2. אפליקציה'))[0], True)


if __name__ == '__main__':
    unittest.main()
