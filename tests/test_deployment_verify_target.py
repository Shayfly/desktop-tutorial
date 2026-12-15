"""Stage 2 of deployment-verify trusts only a deployment id from stage 1, and only after the API confirms it (#323)."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('deployment_verify_target', ROOT / 'tools' / 'deployment_verify_target.py')
T = importlib.util.module_from_spec(_spec)
sys.modules['deployment_verify_target'] = T
_spec.loader.exec_module(T)

SHA = 'a' * 40


def api(dep=None, statuses=None):
    dep = {'sha': SHA, 'creator': {'login': 'vercel[bot]'}, 'environment': 'Preview', **(dep or {})}
    statuses = [{'state': 'success', 'environment_url': 'https://x-shayflys-projects.vercel.app',
                 'creator': {'login': 'vercel[bot]'}}] if statuses is None else statuses
    calls = []

    def gh(path, token):
        calls.append(path)
        return statuses if path.endswith('/statuses?per_page=1') else dep
    gh.calls = calls
    return gh


class Request(unittest.TestCase):
    def test_only_the_exact_run_name_names_a_deployment(self):
        self.assertEqual(T.requested_id('deployment-verify request 4242'), 4242)
        self.assertIsNone(T.requested_id('deployment-verify'))                         # an older stage 1
        self.assertIsNone(T.requested_id('deployment-verify request 1; curl evil'))
        self.assertIsNone(T.requested_id('deployment-verify request '))


class Resolve(unittest.TestCase):
    def test_a_ready_vercel_preview_at_the_requested_commit_is_verified(self):
        gh = api()
        self.assertEqual(T.resolve('o/r', 7, SHA, 't', gh=gh),
                         {'url': 'https://x-shayflys-projects.vercel.app', 'sha': SHA})
        self.assertEqual(gh.calls, ['/repos/o/r/deployments/7', '/repos/o/r/deployments/7/statuses?per_page=1'])

    def test_a_deployment_of_another_commit_is_refused(self):
        with self.assertRaisesRegex(T.Refused, 'the request ran at'):
            T.resolve('o/r', 7, SHA, 't', gh=api({'sha': 'b' * 40}))

    def test_a_deployment_not_made_by_vercel_is_refused(self):
        with self.assertRaisesRegex(T.Refused, 'not vercel'):
            T.resolve('o/r', 7, SHA, 't', gh=api({'creator': {'login': 'someone'}}))

    def test_production_and_unfinished_deployments_are_skipped(self):
        self.assertIn('skip', T.resolve('o/r', 7, SHA, 't', gh=api({'environment': 'Production'})))
        self.assertIn('skip', T.resolve('o/r', 7, SHA, 't', gh=api(statuses=[{'state': 'pending',
                                                                              'creator': {'login': 'vercel[bot]'}}])))
        self.assertIn('skip', T.resolve('o/r', 7, SHA, 't', gh=api(statuses=[])))

    def test_a_status_not_written_by_vercel_is_refused(self):
        # review 2 of #722, F2: a later status by another app points the bypass header at a look-alike host
        forged = [{'state': 'success', 'environment_url': 'https://attacker-shayflys-projects.vercel.app',
                   'creator': {'login': 'github-actions[bot]'}}]
        with self.assertRaisesRegex(T.Refused, 'latest status was created by'):
            T.resolve('o/r', 7, SHA, 't', gh=api(statuses=forged))
        with self.assertRaises(T.Refused):
            T.resolve('o/r', 7, SHA, 't', gh=api(statuses=[{'state': 'success', 'environment_url': 'https://x'}]))

    def test_a_later_non_vercel_status_of_any_state_is_an_error_not_a_skip(self):
        # review 3 of #722, N3: an `inactive` status by another app must not turn the run into "nothing to verify"
        for state in ('inactive', 'failure', 'pending'):
            with self.subTest(state), self.assertRaisesRegex(T.Refused, 'latest status was created by'):
                T.resolve('o/r', 7, SHA, 't', gh=api(statuses=[{'state': state, 'creator': {'login': 'github-actions[bot]'}}]))

    def test_no_https_url_is_refused(self):
        with self.assertRaisesRegex(T.Refused, 'no https URL'):
            T.resolve('o/r', 7, SHA, 't', gh=api(statuses=[{'state': 'success', 'target_url': 'http://x',
                                                             'creator': {'login': 'vercel[bot]'}}]))

    def test_a_malformed_head_sha_is_refused_before_any_call(self):
        gh = api()
        with self.assertRaises(T.Refused):
            T.resolve('o/r', 7, 'main', 't', gh=gh)
        self.assertEqual(gh.calls, [])


if __name__ == '__main__':
    unittest.main()
