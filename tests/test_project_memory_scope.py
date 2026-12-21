"""#836 (independent review of 75f2876): project memory record/inject run on the OWNER's account only, and fix_marks never
store a secret.

- effective_project_memory_mode: the configured mode for pricing.OWNER_ACCOUNT_ID (the real check, pricing.owner_account,
  not patched here), `off` for any other account or no account; a wrong value raises for every account.
- The real change job (_run_modification_job through ModHarness): a non-owner change in record mode writes neither
  project_memory nor fix_marks; the owner's change writes both (the job is driven with a test id that memory._is_owner
  treats as the owner: the real owner id also turns on the owner's billing paths in the job, which the harness does not
  carry; the real check itself is ScopeTests), and a key in the customer's added line or in an acceptance
  criterion is stored as [REDACTED] (secret_redaction.redact, law 8).
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from omni_prod.conversation import memory as M
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.repository_patch import parse_patch
from tests.test_m3_preview_logic import BuildHarness
from tests.test_m4_worker import ModHarness

KEY = 'sk-live-' + 'A1b2C3d4E5f6G7h8J9k0'


class ScopeTests(unittest.TestCase):
    def test_the_owner_gets_the_configured_mode(self):
        for mode in ('record', 'inject'):
            self.assertEqual(M.effective_project_memory_mode(OWNER_ACCOUNT_ID, {'OMNI_PROJECT_MEMORY': mode}), mode)

    def test_any_other_account_is_off(self):
        for account in ('usr_someone_else', '', None, OWNER_ACCOUNT_ID + 'x'):
            self.assertEqual(M.effective_project_memory_mode(account, {'OMNI_PROJECT_MEMORY': 'record'}), 'off', account)

    def test_off_stays_off_for_the_owner(self):
        self.assertEqual(M.effective_project_memory_mode(OWNER_ACCOUNT_ID, {}), 'off')

    def test_a_wrong_value_raises_for_every_account(self):
        for account in (OWNER_ACCOUNT_ID, 'usr_someone_else'):
            with self.assertRaises(ValueError):
                M.effective_project_memory_mode(account, {'OMNI_PROJECT_MEMORY': 'recrod'})


REPO = {'index.html': '<h1>Welcome</h1>\n<ul id="old"></ul>\n'}


class _Repairer:
    def repair(self, **kwargs):
        return parse_patch({'files': [{'path': 'index.html', 'content':
                                       f'<h1>Welcome</h1>\n<script>const stripeKey = "{KEY}";</script>\nWORKING'}]})


class _Executor:
    def execute(self, *, repository, spec):
        from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
        if 'WORKING' in repository.get('index.html', ''):
            return ExecutionReport(True)
        return ExecutionReport(False, (AcceptanceFailure('A1', 'not working', 'index.html'),), 'failed log')


def _harness(user_id):
    h = ModHarness(repo=REPO, repairer=_Repairer(), executor=_Executor())
    h.jobs.request['user_id'] = user_id
    h.workspace.pool = None
    return h


TEST_OWNER = 'usr_test_owner'


class ChangeJobScopeAndRedactionTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(M, '_is_owner', side_effect=lambda account: account == TEST_OWNER)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_non_owner_change_records_nothing(self):
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'record'}):
            h = _harness('usr_someone_else')
            self.assertEqual(h.run(), 'READY_FOR_REVIEW')
        evidence = h.jobs.final['evidence_json']
        self.assertNotIn('project_memory', evidence)
        self.assertNotIn('fix_marks', evidence)

    def test_the_owners_change_records_and_a_key_is_redacted(self):
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'record'}):
            h = _harness(TEST_OWNER)
            self.assertEqual(h.run(), 'READY_FOR_REVIEW')
        evidence = h.jobs.final['evidence_json']
        self.assertIn('project_memory', evidence)
        marks = evidence['fix_marks']['marks']
        self.assertTrue(marks, evidence['fix_marks'])
        self.assertTrue(any('[REDACTED]' in m for m in marks), marks)
        self.assertNotIn(KEY.lower(), repr(evidence))
        self.assertNotIn(KEY, repr(evidence))

    def test_a_key_in_an_acceptance_criterion_is_redacted(self):
        from omni_prod.worker_tasks import _modification_fix_marks_evidence

        class _A:
            def __init__(self, i, text):
                self.id, self.text = i, text

        class _Spec:
            acceptance = (_A('A1', f'checkout uses api_key={KEY}'),)
        out = _modification_fix_marks_evidence('record', modification_id='mod_1', source_repository={},
                                                candidate_repository={}, spec=_Spec(), acceptance_ids=('A1',))
        self.assertEqual(len(out['fix_marks']['criteria']), 1)
        self.assertIn('[REDACTED]', out['fix_marks']['criteria'][0])
        self.assertNotIn(KEY, repr(out))


class BuildJobScopeTests(unittest.TestCase):
    """The real build job (_run_live_build_job through BuildHarness) asks with its own request's user_id."""

    def _run(self, user_id):
        h = BuildHarness()
        h.jobs.request = dict(h.jobs.request, public_project_id=None, user_id=user_id)
        h.workspace.pool = None
        with mock.patch.object(M, '_is_owner', side_effect=lambda account: account == TEST_OWNER), \
                mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'record'}):
            self.assertEqual(h.run(), 'ready')
        return h.final['evidence_json']

    def test_a_non_owner_build_records_nothing(self):
        self.assertNotIn('project_memory', self._run('usr_someone_else'))

    def test_the_owners_build_records(self):
        self.assertIn('project_memory', self._run(TEST_OWNER))


if __name__ == '__main__':
    unittest.main()
