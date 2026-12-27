"""The skills' checks reach the code writer (skill_checks.for_version, told in codegen_tools' `run`).

The path is the real one of tests/test_codegen_tools.py: the worker job, the production chain WITH its product review (which
holds OMNI_SKILL_CHECKS), the sandbox client and the owner's stage plan; only the model provider, the sandbox's HTTP endpoint
and the job's database are stubs. The product is the booking server of those tests, whose do_POST parses JSON with nothing
catching a failure: the real check `_request_can_drop` finds it at app.py.
"""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from omni_prod import autonomous_agents as AA
from omni_prod import codegen_tools as CT
from omni_prod import investor_app
from omni_prod import skill_checks as C
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
from omni_prod.browser_fixtures import fixture_repository
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.product_review import ProductReviewExecutor
from tests.test_behavior_acceptance_in_build import NO_LOGIN_SCOPE
from tests.test_codegen_tools import RUN, SANDBOX, SUBMIT, Provider, Runner, edit, gateway, product
from tests.test_m3_preview_logic import BuildHarness

PARSE = 'body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")'
GUARDED = ('try:\n            ' + PARSE + '\n        except ValueError:\n'
           '            return self._j(400, {"error": "the body is not JSON"})')
CATCH = edit(PARSE, GUARDED)
UNRELATED = edit('<h1>Bookings</h1>', '<h1>Bookings</h1><p>Book a visit</p>')
LINE = product(False)['app.py'].split('\n').index('        ' + PARSE) + 1
RESILIENCE = 'skill.error_resilience'


def untimed(value):
    """The evidence without what the wall clock put in it."""
    if isinstance(value, dict):
        return {k: untimed(v) for k, v in value.items() if k not in ('seconds', 'longest_run')}
    return [untimed(v) for v in value] if isinstance(value, list) else value


def job(*steps, checks='report', first=None):
    """The production job with the tools and, when `checks` says so, the skills' checks, as the worker installs both."""
    Provider.script(*steps, first=first or product(bug=False))
    runner, h = Runner(), BuildHarness()
    env = {k: v for k, v in os.environ.items() if not k.startswith('OMNI_')}
    env.update(SANDBOX, OMNI_RELEASE_POLICY='shadow', OMNI_STAGE_ROUTING='owner', OMNI_CODEGEN_TOOLS='owner')
    if checks is not None:
        env['OMNI_SKILL_CHECKS'] = checks
    with mock.patch.dict(os.environ, env, clear=True), mock.patch('omni_prod.remote_sandbox.request.urlopen', runner):
        gw = gateway()
        chain = investor_app._verification_executor(gw)
        find_in_chain(chain, BehaviorAcceptanceExecutor).scope = NO_LOGIN_SCOPE
        engine = AutonomousProductEngine(
            architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
            generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
            repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')), executor=chain, max_repair_rounds=0)
        h.engine, h.gateway = engine, gw
        h.jobs.request = {**h.jobs.request, 'user_id': OWNER_ACCOUNT_ID,
                          'economics_quote': {'components': {'llm_maximum_usd': '20.00'}}}
        h.jobs.seconds_since_first_start = lambda build_id: 0.0
        h.jobs.cancel_requested = lambda build_id: False
        h.run()
    return h.final['evidence_json'], gw


def first_note():
    return json.loads(Provider.sent('step')[0]['user'])['failures'][-1]


def result_of(step: int):
    """What the writer was given back for its step number `step` (from 1), read from the next step's history."""
    return json.loads(Provider.sent('step')[step]['user'])['history'][step - 1]['result']


class TheFindingsReachTheWriter(unittest.TestCase):
    def test_the_platforms_run_carries_file_line_and_fix_and_the_writers_fix_is_recorded_as_cleared(self):
        ev, _ = job(CATCH, RUN, SUBMIT)
        note = first_note()
        self.assertEqual(note['acceptance_id'], 'FIRST_RUN')
        (found,) = note['skill_findings']
        self.assertEqual((found['skill'], found['file'], found['line']), (RESILIENCE, 'app.py', LINE))
        self.assertIn('nothing catches a failure', found['problem'])
        self.assertIn('try/except', found['fix'])
        self.assertEqual(note['skill_findings_note'], C.WRITER_NOTE)
        self.assertIn('1 finding(s) of the skill checks', note['message'])
        self.assertNotIn('skill_findings', result_of(2))                  # the fixed version has none
        stage = ev['codegen_tools']
        self.assertEqual([t['skill_findings'] for t in stage['tools']], [1, 0])
        self.assertEqual(stage['status'], 'IMPROVED')
        skill = stage['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], [r['line'] for r in skill['cleared']], skill['stayed']), ('FINDING_CLEARED', [LINE], []))
        self.assertEqual(stage['skill_findings']['version'], stage['delivered'])

    def test_a_run_the_writer_asks_for_carries_them_and_what_stayed_is_recorded(self):
        ev, _ = job(UNRELATED, RUN, SUBMIT, checks='repair')
        result = result_of(2)
        self.assertTrue(result['passed'])                                 # a finding fails no run
        self.assertEqual([(f['file'], f['line']) for f in result['skill_findings']], [('app.py', LINE)])
        skill = ev['codegen_tools']['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], skill['cleared'], [r['line'] for r in skill['stayed']]), ('FINDING_OPEN', [], [LINE]))

    def test_a_fix_in_a_version_that_is_not_delivered_is_no_effect(self):
        broken = {**CATCH, 'edits': CATCH['edits'] + edit('BUG = False', 'BUG = True')['edits']}
        ev, _ = job(broken, RUN, SUBMIT)
        stage = ev['codegen_tools']
        self.assertEqual((stage['status'], [t['skill_findings'] for t in stage['tools']]), ('KEPT_FIRST', [1, 0]))
        skill = stage['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], skill['cleared'], len(skill['stayed'])), ('FINDING_OPEN', [], 1))

    def test_a_skill_that_could_not_be_judged_is_not_recorded_as_passed(self):
        ev, _ = job(SUBMIT)
        skills = ev['codegen_tools']['skill_findings']['skills']
        for key in ('skill.ui_states', 'skill.request_fidelity'):
            self.assertEqual((skills[key]['status'], skills[key]['found']), ('GUIDANCE_ONLY', []), key)
            self.assertTrue(all(r['status'] in (C.NOT_JUDGED, C.REPORTED_BY_GATE) and r['reason'] for r in skills[key]['not_judged']), key)
        self.assertEqual({r['probe'] for r in skills['skill.ui_states']['not_judged']},
                         {'_message_never_returns', '_second_send_open', '_data_states_missing'})


class TheFlagOff(unittest.TestCase):
    def test_prompts_spend_and_evidence_are_those_of_a_build_without_the_checks(self):
        def sent(checks):
            ev, gw = job(UNRELATED, RUN, SUBMIT, checks=checks)
            return ([(c['role'], c['system'], c['user'], c['max_tokens']) for c in Provider.log],
                    str(gw.state.external_spend_usd), gw.state.external_calls, untimed(ev['codegen_tools']),
                    ev.get('product_review') and untimed(ev['product_review']))
        nothing = mock.Mock(for_version=lambda *a: None, for_writer=lambda *a: {}, writer_evidence=lambda *a: {})
        with mock.patch.object(CT, 'skill_checks', nothing):             # the writer's run of main: no such calls
            main = sent(None)
        for checks in (None, 'off'):
            got = sent(checks)
            self.assertEqual(got, main, checks)
            self.assertNotIn('skill_findings', json.dumps(got, ensure_ascii=False, default=str))


class OneVersion(unittest.TestCase):
    """The real checks and the real review that holds the mode, one version at a time."""

    def check(self, repository, mode='report', redact=lambda t: t, request='bookings'):
        review = ProductReviewExecutor(None, request_text=request)
        review.skill_checks = mode
        return C.for_version(review, repository, mock.Mock(title='', summary=''), None, redact)

    def version(self, repository, name='v'):
        return {'version': name, 'skills': self.check(repository)}

    def test_a_review_with_the_mode_off_checks_nothing(self):
        self.assertIsNone(self.check(product(False), mode=None))
        self.assertEqual((C.for_writer(None), C.writer_evidence([{'version': 'v'}], {'version': 'v'})), ({}, {}))

    def test_a_check_that_stops_judging_clears_nothing(self):
        before = self.version(product(False), 'a')
        other = product(False)
        other['app.py'] = other['app.py'].replace('http.server.BaseHTTPRequestHandler', 'Framework')
        after = self.version(other, 'b')
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], skill['cleared'], len(skill['unjudged_in_delivered'])), ('FINDING_OPEN', [], 1))

    def test_a_finding_that_only_moved_is_not_cleared(self):
        before = self.version(product(False), 'a')
        moved = product(False)
        moved['app.py'] = '# one more line\n' + moved['app.py']
        after = self.version(moved, 'b')
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], skill['cleared'], skill['stayed'][0]['line']), ('FINDING_OPEN', [], LINE + 1))
        self.assertEqual(len(skill['found']), 1)

    def test_a_finding_that_fell_off_a_cut_list_is_not_cleared(self):
        """The check made more findings than it lists: one that is no longer listed may still be there."""
        def version(name, total, *names):
            found = [{'skill': RESILIENCE, 'probe': '_request_can_drop', 'file': 'app.py', 'line': 1, 'problem': n, 'fix': 'f'}
                     for n in names]
            return {'version': name, 'skills': {'findings': found, 'records': [
                {'skill': RESILIENCE, 'probe': '_request_can_drop', 'status': 'FINDINGS', 'findings': total}]}}
        before, after = version('a', 9, 'one', 'two'), version('b', 8, 'new', 'one')
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], skill['cleared']), ('FINDING_OPEN', []))

    def test_one_of_two_fixed_is_cleared_and_the_other_stays(self):
        two = product(False)
        two['app.py'] = two['app.py'].replace('    def do_DELETE(self):\n', '    def do_PUT(self):\n        ' + PARSE + '\n'
                                              '    def do_DELETE(self):\n')
        one = dict(two)
        one['app.py'] = one['app.py'].replace('        ' + PARSE + '\n        if BUG', '        ' + GUARDED + '\n        if BUG')
        before, after = self.version(two, 'a'), self.version(one, 'b')
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], len(skill['found']), len(skill['cleared']), len(skill['stayed'])),
                         ('FINDING_OPEN', 2, 1, 1))
        self.assertIn('do_POST', skill['cleared'][0]['problem'])

    def test_a_finding_of_a_later_version_that_was_not_delivered_is_not_counted(self):
        clean = self.version(fixture_repository(), 'a')
        later = self.version(fixture_repository(feedback_bug=True), 'b')
        skill = C.writer_evidence([clean, later], clean)['skill_findings']['skills']['skill.ui_states']
        self.assertEqual((skill['cleared'], [r for r in skill['found'] if r['probe'] == '_message_never_returns']), ([], []))

    def test_what_is_sent_is_bounded_and_what_is_left_out_is_counted(self):
        methods = ''.join(f'    def do_{m}(self):\n        {PARSE}\n' for m in ('PUT', 'PATCH'))
        classes = ''.join(f'class H{i}(http.server.BaseHTTPRequestHandler):\n' + methods for i in range(6))
        checked = self.check({'app.py': 'import json, http.server\n' + classes}, redact=lambda t: t + 'x' * 1000)
        told = C.for_writer(checked)
        self.assertEqual(C.found_count(checked), 12)
        self.assertEqual((len(told['skill_findings']), told['skill_findings_omitted']), (6, 6))     # MAX_FINDINGS_PER_CHECK
        self.assertTrue(all(len(f[k]) <= C.MAX_WRITER_CHARS for f in told['skill_findings'] for k in ('problem', 'fix', 'file')))
        with mock.patch.object(C, 'MAX_WRITER_FINDINGS', 2):
            told = C.for_writer(checked)
        self.assertEqual((len(told['skill_findings']), told['skill_findings_omitted']), (2, 10))

    def test_a_secret_in_a_finding_is_redacted_before_the_writer_reads_it(self):
        told = C.for_writer(self.check(product(False), redact=lambda t: t.replace('JSON', '[REDACTED]')))
        self.assertNotIn('JSON', told['skill_findings'][0]['problem'] + told['skill_findings'][0]['fix'])

    def test_checks_that_break_are_said_and_lose_no_run(self):
        with mock.patch.object(ProductReviewExecutor, 'skill_context', side_effect=RuntimeError('boom')), \
                self.assertLogs('omni_prod.skill_checks', 'ERROR'):
            checked = self.check(product(False))
        self.assertEqual((checked['findings'], checked['error']), ([], 'RuntimeError: boom'))
        version = {'version': 'a', 'skills': checked}
        out = C.writer_evidence([version], version)['skill_findings']
        self.assertEqual(out['error'], 'RuntimeError: boom')
        self.assertEqual({s['status'] for s in out['skills'].values()}, {'GUIDANCE_ONLY'})

    def test_a_request_checks_judge_the_pages_the_run_served(self):
        review = ProductReviewExecutor(None, request_text='bookings')
        review.skill_checks = 'report'
        ctx = review.skill_context(mock.Mock(title='T', summary='S'), {'/': '<p>served</p>'})
        self.assertEqual((ctx['rendered_pages'], ctx['approved_request'], ctx['request'], ctx['skill_checks']),
                         ({'/': '<p>served</p>'}, 'bookings', 'bookings T S', 'report'))


if __name__ == '__main__':
    unittest.main()
