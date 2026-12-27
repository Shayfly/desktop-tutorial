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
from omni_prod.preview_smoke import PreviewReadyExecutor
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
RESILIENCE, FIDELITY = 'skill.error_resilience', 'skill.request_fidelity'
NO_LOGIN = 'Build a page that lists our opening hours. No login.'
HOME = '<!doctype html><html><body><h1>Hours</h1><p>open 9 to 17</p></body></html>'
SIGN_IN = ('<!doctype html><html><body><form><h1>Sign in</h1><input aria-label="Password" type="password" '
           'autocomplete="current-password"></form></body></html>')


def untimed(value):
    """The evidence without what the wall clock put in it."""
    if isinstance(value, dict):
        return {k: untimed(v) for k, v in value.items() if k not in ('seconds', 'longest_run')}
    return [untimed(v) for v in value] if isinstance(value, list) else value


def job(*steps, checks='repair', first=None, prompt=None, transform=None, budget='20.00', compact=None):
    """The production job with the tools and, when `checks` says so, the skills' checks, as the worker installs both."""
    Provider.script(*steps, first=first or product(bug=False))
    runner, h = Runner(), BuildHarness()
    env = {k: v for k, v in os.environ.items() if not k.startswith('OMNI_')}
    env.update(SANDBOX, OMNI_RELEASE_POLICY='shadow', OMNI_STAGE_ROUTING='owner', OMNI_CODEGEN_TOOLS='owner')
    if checks is not None:
        env['OMNI_SKILL_CHECKS'] = checks
    if compact is not None:
        env['OMNI_CODEGEN_TOOLS_COMPACT'] = compact
    with mock.patch.dict(os.environ, env, clear=True), mock.patch('omni_prod.remote_sandbox.request.urlopen', runner):
        gw = gateway()
        chain = investor_app._verification_executor(gw)
        find_in_chain(chain, BehaviorAcceptanceExecutor).scope = NO_LOGIN_SCOPE
        engine = AutonomousProductEngine(
            architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
            generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
            repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')), executor=chain, max_repair_rounds=0)
        h.engine, h.gateway = engine, gw
        if transform:
            engine.repository_transform = transform
        h.jobs.request = {**h.jobs.request, 'user_id': OWNER_ACCOUNT_ID,
                          'economics_quote': {'components': {'llm_maximum_usd': budget}}}
        if prompt:
            h.jobs.request['prompt'] = prompt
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
        ev, _ = job(UNRELATED, RUN, SUBMIT)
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


class TheServedPageAndTheRedactorOnTheRealPath(unittest.TestCase):
    def test_the_job_judges_the_served_page_and_never_tells_request_fidelity(self):
        first = product(bug=False)
        first['staff.html'] = SIGN_IN
        first['app.py'] = 'raise RuntimeError(1)\n' + first['app.py']
        ev, _ = job(edit('raise RuntimeError(1)\n', ''), RUN, SUBMIT, first=first, prompt=NO_LOGIN)
        skill = ev['codegen_tools']['skill_findings']['skills'][FIDELITY]
        self.assertEqual((skill['status'], skill['cleared'], [r['file'] for r in skill['unjudged_in_delivered']]),
                         ('FINDING_OPEN', [], ['staff.html']))
        self.assertEqual(skill['judged_delivered']['_excluded_sign_in_page']['files'], ['(served page /)'])
        for call in Provider.sent('step'):
            self.assertNotIn('has a sign-in form', call['user'])

    def test_the_builds_own_redactor_is_applied_to_what_the_writer_reads(self):
        class Transform:
            def __call__(self, repo):
                return repo

            def redact_text(self, text):
                return text.replace('parses JSON', '[carried asset]')
        ev, _ = job(SUBMIT, transform=Transform())
        self.assertIn('[carried asset]', first_note()['skill_findings'][0]['problem'])
        self.assertIn('[carried asset]', ev['codegen_tools']['skill_findings']['skills'][RESILIENCE]['stayed'][0]['problem'])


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
        report = sent('report')                                           # observe only: the same calls and spend
        self.assertEqual(report[:3], main[:3])
        skill = report[3]['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['told_writer'], len(skill['stayed'])), (False, 1))


class OneVersion(unittest.TestCase):
    """The real checks and the real review that holds the mode, one version at a time."""

    def check(self, repository, mode='repair', redact=lambda t: t, request='bookings', served=None, earlier=None):
        review = ProductReviewExecutor(None, request_text=request)
        review.skill_checks = mode
        preview = PreviewReadyExecutor(None)
        preview.last_pages = served
        return C.for_version(review, repository, mock.Mock(title='', summary=''), preview, redact, earlier)

    def version(self, repository, name='v', **kwargs):
        return {'version': name, 'skills': self.check(repository, **kwargs)}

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
            return {'version': name, 'skills': {'mode': 'repair', 'findings': found, 'records': [
                {'skill': RESILIENCE, 'probe': '_request_can_drop', 'status': 'FINDINGS', 'findings': total,
                 'judged': ['app.py']}]}}
        before, after = version('a', 9, 'one', 'two'), version('b', 8, 'one')
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['status'], skill['cleared']), ('FINDING_OPEN', []))
        self.assertEqual(skill['found_by_checks_with_cut_lists'], {'_request_can_drop': 8})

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
        skill = C.writer_evidence([clean, later, clean], clean)['skill_findings']['skills']['skill.ui_states']
        self.assertEqual(skill['cleared'], [])

    def test_a_finding_the_writer_made_and_undid_is_no_effect(self):
        first, broke = self.version(fixture_repository(), 'a'), self.version(fixture_repository(feedback_bug=True), 'b')
        last = self.version(fixture_repository(), 'c')
        skill = C.writer_evidence([first, broke, last], last)['skill_findings']['skills']['skill.ui_states']
        self.assertEqual((skill['cleared'], 'message element' in json.dumps(skill['found'])), ([], True))

    def test_findings_are_matched_by_file_and_not_by_order(self):
        def version(name, *rows):
            found = [{'skill': FIDELITY, 'probe': '_page_in_another_language', 'file': f, 'line': None, 'problem': p, 'fix': 'f'}
                     for f, p in rows]
            return {'version': name, 'skills': {'mode': 'repair', 'findings': found, 'records': [
                {'skill': FIDELITY, 'probe': '_page_in_another_language', 'status': 'FINDINGS', 'findings': len(found),
                 'judged': ['a.html', 'b.html']}]}}
        before, after = version('a', ('a.html', 'only 5%'), ('b.html', 'only 4%')), version('b', ('a.html', 'only 6%'))
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][FIDELITY]
        self.assertEqual([r['file'] for r in skill['cleared']], ['b.html'])

    def test_a_page_that_the_delivered_run_did_not_judge_is_not_cleared(self):
        """The app did not start, so the files were judged; then only the served page was. Nobody touched staff.html."""
        repo = {'index.html': HOME, 'staff.html': SIGN_IN, 'app.py': 'x = 1\n'}
        before = self.version(repo, 'a', request=NO_LOGIN)
        after = self.version(repo, 'b', request=NO_LOGIN, served={'/': HOME}, earlier=before['skills'])
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][FIDELITY]
        self.assertEqual((skill['status'], skill['cleared'], [r['file'] for r in skill['unjudged_in_delivered']]),
                         ('FINDING_OPEN', [], ['staff.html']))
        self.assertEqual(skill['judged_delivered']['_excluded_sign_in_page'], {'files': ['(served page /)']})
        self.assertIn('staff.html', skill['judged_first']['_excluded_sign_in_page']['files'])

    def test_a_file_that_no_longer_parses_is_not_judged(self):
        before = self.version(product(False), 'a')
        broken = product(False)
        broken['app.py'] += '\n(\n'
        broken['other.py'] = 'import http.server\nclass H(http.server.BaseHTTPRequestHandler):\n    pass\n'
        after = self.version(broken, 'b', earlier=before['skills'])
        skill = C.writer_evidence([before, after], after)['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['cleared'], len(skill['unjudged_in_delivered'])), ([], 1))
        (told,) = C.for_writer(after['skills'])['skill_findings']               # and the writer is still told
        self.assertEqual((told['file'], told['checked_this_run']), ('app.py', False))

    def test_report_tells_the_writer_nothing(self):
        checked = self.check(product(False), mode='report')
        self.assertEqual((C.found_count(checked), C.for_writer(checked)), (1, {}))

    def test_request_fidelity_is_recorded_and_never_told(self):
        checked = self.check({'staff.html': SIGN_IN, 'app.py': 'x = 1\n'}, request=NO_LOGIN)
        self.assertEqual([f['skill'] for f in checked['findings']], [FIDELITY])
        self.assertEqual(C.for_writer(checked), {})
        version = {'version': 'a', 'skills': checked}
        self.assertFalse(C.writer_evidence([version], version)['skill_findings']['skills'][FIDELITY]['told_writer'])

    def test_a_finding_without_a_line_says_how_to_find_it(self):
        row = {'skill': RESILIENCE, 'probe': 'p', 'file': '(served page /)', 'line': None, 'problem': 'x', 'fix': 'f'}
        checked = {'mode': 'repair', 'findings': [row], 'carried': [],
                   'records': [{'skill': RESILIENCE, 'probe': 'p', 'status': 'FINDINGS', 'findings': 1}]}
        self.assertIn(C.NO_LINE_NOTE, C.for_writer(checked)['skill_findings_note'])
        checked['findings'] = [{**row, 'file': 'a.py', 'line': 3}]
        self.assertEqual(C.for_writer(checked)['skill_findings_note'], C.WRITER_NOTE)

    def test_the_real_redaction_runs_before_the_quote_is_cut(self):
        secret = 'sk_live_' + 'A1b2C3d4' * 4
        form = ('<form>Sign in<input type="password" autocomplete="current-password" data-label="the staff password of the '
                f'clinic" value="{secret}"></form>')
        self.assertLess(form.index(secret) - form.index('<input'), 120)          # the cut falls inside the key
        self.assertGreater(form.index(secret) + len(secret) - form.index('<input'), 120)
        checked = self.check({'staff.html': form}, request=NO_LOGIN)
        self.assertIn('sign-in form', checked['findings'][0]['problem'])
        self.assertNotIn('sk_live_', json.dumps(checked))

    def test_an_error_of_a_version_that_was_not_delivered_is_not_said(self):
        good = self.version(product(False), 'a')
        with mock.patch.object(ProductReviewExecutor, 'skill_context', side_effect=RuntimeError('boom')), \
                self.assertLogs('omni_prod.skill_checks', 'ERROR'):
            bad = self.version(product(False), 'b')
        self.assertNotIn('error', C.writer_evidence([good, bad], good)['skill_findings'])

    def test_what_is_sent_is_bounded_and_what_is_left_out_is_counted(self):
        methods = ''.join(f'    def do_{m}(self):\n        {PARSE}\n' for m in ('PUT', 'PATCH'))
        classes = ''.join(f'class H{i}(http.server.BaseHTTPRequestHandler):\n' + methods for i in range(6))
        checked = self.check({'app.py': 'import json, http.server\n' + classes}, redact=lambda t: t + 'x' * 1000)
        told = C.for_writer(checked)
        self.assertEqual(C.found_count(checked), 12)
        version = {'version': 'a', 'skills': checked}
        with mock.patch.object(C, 'MAX_RECORDED', 4), mock.patch.object(C, 'MAX_JUDGED', 0):
            skill = C.writer_evidence([version], version)['skill_findings']['skills'][RESILIENCE]
        self.assertEqual((skill['cut'], skill['found_by_checks_with_cut_lists']),
                         ({'found': 2, 'stayed': 2}, {'_request_can_drop': 12}))
        self.assertEqual(skill['judged_delivered']['_request_can_drop'], {'files': [], 'omitted': 1})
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
