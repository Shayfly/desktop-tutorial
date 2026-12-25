"""The visual check at tablet size (track E08, OMNI_SITE_TABLET, omni_prod/site_content/tablet_returns.py).

The builds here are the REAL worker job of tests/test_site_crew_code_review.py (its stubs: the model provider, the sandbox and the database). What the browser says of a
page at tablet size is scripted per version of the page; the exact script in a real browser at this size is in tests/test_visual_qa.py."""
from __future__ import annotations

import contextlib
import json
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import site_content as SC
from omni_prod import visual_qa as VQ
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.site_content import crew_review as CR
from omni_prod.site_content import css_guard as G
from omni_prod.site_content import fluid_widths as F
from omni_prod.site_content import render as R
from omni_prod.site_content import tablet_returns as T
from tests import test_site_crew_code_review as C
from tests import test_site_crew_route as L

ON = {**C.CREW_ON, 'OMNI_SITE_TABLET': 'owner'}
WIDE = {'kind': 'h_overflow', 'at': 'main.menu', 'detail': 'page width 900px > viewport 768px'}
OFF = {'kind': 'offscreen_control', 'at': 'a.book', 'detail': 'x 760..900'}
PALE = {'kind': 'low_contrast', 'at': 'p', 'detail': '3.90:1 (needs 4.5)'}


def tablet(h):
    return h.final['evidence_json']['site_route']['tablet']


def ids(h):
    return C.version(C.committed(h)['index.html'])


def run_worker(says, *, repairs=(), env=ON, phone=None, left=lambda: 5000, hook=None, **kw):
    """`says`: {version: the tablet findings, or an Exception, or a raw result}; `phone`: {version: findings at mobile}. `left`: the seconds the build has left: an owner's
    build has 5,400 (queueing.OWNER_BUILD_CEILING_SECONDS), the harness binds no stage routing and gets the 1,020 of every other account. `hook`: the checkpoint writer."""
    original, review_crew = C.Sandbox._run, SC.review_crew

    def after_the_loop(engine, result, **k):
        core = getattr(engine, 'core', engine)
        core.time_left = left
        if hook is not None:
            core.checkpoint_hook = hook
        return review_crew(engine, result, **k)

    def _run(self, staged, argv, label, profile=None):
        version = C.version(staged.get('index.html', ''))
        found = None
        if label == 'visual-tablet':
            self.runs.append(label)
            found = says[version]
        elif label == 'visual-mobile' and (phone or {}).get(version):
            self.runs.append(label)
            found = phone[version]
        if found is None:
            return original(self, staged, argv, label, profile)
        if isinstance(found, BaseException):
            raise found
        if isinstance(found, dict):
            return found
        return {'returncode': 0, 'stderr': '', 'stdout': 'OMNI_VISUAL_QA ' + json.dumps({'findings': found, 'controls': 3, 'text_elements': 6})}
    with mock.patch.object(C.Sandbox, '_run', _run), mock.patch.object(SC, 'review_crew', after_the_loop):
        return C.run_worker(env=env, repairs=repairs, **kw)


class AFindingIsRepairedAndNeverStopsTheBuild(unittest.TestCase):
    def test_a_layout_finding_goes_to_the_developer_and_the_better_page_ships(self):
        h, _, outcome, sandbox = run_worker({'V1': [WIDE, PALE], 'V2': [PALE]}, repairs=(C.PAGE_V2,))
        self.assertEqual((outcome, ids(h)), ('ready', 'V2'))
        ev = tablet(h)
        self.assertEqual((ev['status'], ev['result'], len(ev['looks']), len(ev['returns'])), ('repaired', 'replaced', 2, 1))
        (told,) = C.calls('developer')
        self.assertIn('visual (tablet 768x1024) h_overflow: main.menu page width 900px', told['user'])
        self.assertNotIn('low_contrast', told['user'])                                    # recorded, not returned (the next change returns it)
        self.assertEqual([(f['kind'], f['returned_for_repair']) for f in ev['open_findings']], [('low_contrast', False)])
        self.assertEqual(len(sandbox.executions), 2)                                      # the revision went through the whole chain
        self.assertEqual(h.final['evidence_json']['visual_qa']['status'], 'PASS')

    def test_when_the_repairs_run_out_the_site_is_delivered_with_what_is_open(self):
        h, _, outcome, _ = run_worker({'V1': [WIDE, OFF, OFF], 'V2': [WIDE, OFF], 'V3': [WIDE]}, repairs=(C.PAGE_V2, C.PAGE_V3))
        self.assertEqual((outcome, ids(h)), ('ready', 'V3'))
        ev = tablet(h)
        self.assertEqual((ev['status'], ev['reason'], len(ev['returns'])), ('open', '2 returns made', T.MAX_RETURNS))
        self.assertEqual(ev['open_findings'], [dict(WIDE, returned_for_repair=True)])
        self.assertEqual([r['round_index'] for r in ev['returns']], [1, 2])

    def test_a_revision_a_gate_refuses_is_not_taken(self):
        h, _, outcome, _ = run_worker({'V1': [WIDE]}, repairs=(C.BROKEN,))
        self.assertEqual((outcome, ids(h)), ('ready', 'V1'))
        ev = tablet(h)
        self.assertEqual((ev['status'], ev['result'], ev['open_findings']), ('open', 'unchanged', [dict(WIDE, returned_for_repair=True)]))
        self.assertIn('failed the gates', ev['reason'])

    def test_a_revision_that_is_no_clear_gain_is_not_taken(self):
        for name, says, phone, why in (
                ('as broken as before', {'V1': [WIDE], 'V2': [WIDE]}, None, 'still shows every layout finding'),
                ('repaired, and new text nobody can read', {'V1': [WIDE], 'V2': [PALE]}, None, 'low_contrast 0 -> 1'),
                ('repaired, and worse on the phone', {'V1': [WIDE], 'V2': []}, {'V2': [PALE]}, 'says less of the revision'),
                ('the second look did not run', {'V1': [WIDE], 'V2': {'returncode': 1, 'stdout': ''}}, None, 'no usable visual report')):
            with self.subTest(name):
                h, _, outcome, _ = run_worker(says, phone=phone, repairs=(C.PAGE_V2,))
                self.assertEqual((outcome, ids(h), tablet(h)['result']), ('ready', 'V1', 'unchanged'))
                self.assertIn(why, tablet(h)['reason'])
                self.assertEqual(h.final['evidence_json']['visual_qa']['viewports']['mobile']['counts'], {})       # the evidence is V1's

    def test_a_page_with_no_layout_finding_costs_no_model_call(self):
        h, _, outcome, sandbox = run_worker({'V1': [PALE]})
        self.assertEqual((outcome, tablet(h)['status'], C.calls('developer')), ('ready', 'passed', []))
        self.assertEqual((len(sandbox.executions), sandbox.runs.count('visual-tablet')), (1, 1))

    def test_a_look_that_did_not_run_is_said_and_never_read_as_a_pass(self):
        for name, says in (('crashed', {'returncode': 1, 'stdout': '', 'stderr': 'x'}), ('raised', RuntimeError('sandbox lost')),
                           ('no list', {'returncode': 0, 'stdout': 'OMNI_VISUAL_QA {"findings": 3}'}),
                           ('nothing inspected', {'returncode': 0, 'stdout': 'OMNI_VISUAL_QA {"findings": [], "controls": 0, "text_elements": 0}'})):
            with self.subTest(name):
                h, _, outcome, _ = run_worker({'V1': says})
                self.assertEqual((outcome, tablet(h)['status'], ids(h)), ('ready', 'not_run', 'V1'))
                self.assertTrue(tablet(h)['reason'])


class WhatEndsTheStageAndWhatEndsTheBuild(unittest.TestCase):
    def test_a_defect_a_budget_and_a_deadline_end_the_stage_only(self):
        from omni_prod.build_control import BuildDeadline
        from omni_prod.model_policy import ModelPolicyViolation
        for exc in (RuntimeError('a defect'), ModelPolicyViolation('the build budget is spent'), BuildDeadline('out of time')):
            with self.subTest(type(exc).__name__), mock.patch.object(T.TabletReturns, '_return', side_effect=exc):
                h, _, outcome, _ = run_worker({'V1': [WIDE]})
                self.assertEqual((outcome, ids(h), tablet(h)['status']), ('ready', 'V1', 'failed'))
                self.assertEqual(tablet(h)['open_findings'], [dict(WIDE, returned_for_repair=True)])

    def test_a_developer_that_fails_leaves_the_site(self):
        h, _, outcome, _ = run_worker({'V1': [WIDE]})                                       # no scripted revision: the developer's call raises
        self.assertEqual((outcome, ids(h), tablet(h)['reason']), ('ready', 'V1', 'developer_error'))

    def test_the_owners_stop_ends_the_build(self):
        from omni_prod.build_control import BuildCancelled
        with mock.patch.object(T.TabletReturns, '_return', side_effect=BuildCancelled('stop')):
            _, _, outcome, _ = run_worker({'V1': [WIDE]})
        self.assertEqual(outcome, 'cancelled')

    def test_a_build_that_failed_is_not_looked_at(self):
        h, engine, outcome, sandbox = run_worker({'BROKEN': [WIDE], 'V1': [WIDE]}, broken=True, repairs=(C.PAGE_V2,))
        self.assertEqual((outcome, sandbox.runs.count('visual-tablet'), engine.site_tablet.record['status']), ('failed', 0, 'not_run'))


class WhenNoReturnIsStarted(unittest.TestCase):
    def assert_only_looked(self, h, outcome, why):
        self.assertEqual((outcome, ids(h), C.calls('developer')), ('ready', 'V1', []))
        self.assertEqual((tablet(h)['status'], tablet(h)['returns'], tablet(h)['open_total']), ('open', [], 1))
        self.assertIn(why, tablet(h)['reason'])

    def test_too_little_time_is_left(self):
        h, _, outcome, _ = run_worker({'V1': [WIDE]}, repairs=(C.PAGE_V2,), left=lambda: 1799)
        self.assert_only_looked(h, outcome, 'under the 1800 s')

    def test_the_revision_is_not_verified_when_the_developer_used_the_time(self):
        clock = iter((5000, 899))
        h, _, outcome, sandbox = run_worker({'V1': [WIDE]}, repairs=(C.PAGE_V2,), left=lambda: next(clock))
        self.assertEqual((outcome, ids(h), len(sandbox.executions)), ('ready', 'V1', 1))
        self.assertIn('under the 900 s', tablet(h)['reason'])

    def test_a_build_that_already_lost_a_worker(self):
        h, _, outcome, _ = run_worker({'V1': [WIDE]}, repairs=(C.PAGE_V2,), hook=SimpleNamespace(epoch=1))      # build_checkpoint.CheckpointWriter.epoch, the claim's
        self.assert_only_looked(h, outcome, 'lost a worker')

    def test_a_build_that_continued_from_a_checkpoint(self):
        with mock.patch.dict(os.environ, {'OMNI_SOURCE_COMMIT': 'c' * 40}):
            _, first, _, _ = run_worker({'V1': []})
            h, _, outcome, _ = run_worker({'V1': [WIDE]}, resume_from=C.checkpoint(first, 'finished'))
        self.assert_only_looked(h, outcome, 'continued from a checkpoint')

    def test_a_plan_governed_build(self):
        from omni_prod.agent_os.recorder import PlanAdmittedExecutor
        core = SimpleNamespace(executor=PlanAdmittedExecutor(VQ.VisualQAExecutor(None), None), time_left=lambda: 5000)
        self.assertIn('plan-governed', T.TabletReturns(None)._may_not_return(core, None))
        core.executor = VQ.VisualQAExecutor(None)
        self.assertEqual(T.TabletReturns(None)._may_not_return(core, None), '')


class WithTheReviewersReturns(unittest.TestCase):
    def test_the_tablet_look_is_the_last_and_its_round_follows_the_reviewers(self):
        h, _, outcome, _ = run_worker({'V2': [WIDE], 'V3': []}, env={**ON, 'OMNI_SITE_CREW_CODE_REVIEW': 'owner'},
                                      reviews=(C.review('fix', [C.FINDING]), C.review()), repairs=(C.PAGE_V2, C.PAGE_V3))
        self.assertEqual((outcome, ids(h)), ('ready', 'V3'))
        self.assertEqual(([r['round_index'] for r in C.evidence(h)['returns']], [r['round_index'] for r in tablet(h)['returns']]), ([1], [2]))


class OnTheLibraryRoute(unittest.TestCase):
    """The website crew's own route: the developer answers with edits to the stylesheet, and a revision that is not taken leaves the route's record as it was."""
    OLD = '.hero h1{font-size:var(--text-56);line-height:1.08;max-inline-size:20ch}'
    EDIT = {'edits': [{'group': 'opening', 'old': OLD, 'new': '.hero h1{font-size:var(--text-40);line-height:1.1;max-inline-size:16ch}.hero-copy{width:900px}'}]}

    def built(self, after):
        """A page of the route, its stage run on it: `after` is what the tablet shows once the edit is in the page."""
        class Box:
            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), 'log', tests_executed=3)

            def _run(self, staged, argv, label, profile=None):
                found = [] if label != 'visual-tablet' else after if 'max-inline-size:16ch' in staged[R.PAGE] else [WIDE]
                return {'returncode': 0, 'stdout': 'OMNI_VISUAL_QA ' + json.dumps({'findings': found, 'controls': 3, 'text_elements': 6})}
        L.Provider.reset(art_director=[L.brief_for(L.PROMPT)], content=[L.content_for(L.PROMPT)], developer_revision=[self.EDIT])
        with mock.patch.object(L, 'Passing', lambda: VQ.VisualQAExecutor(Box())):
            engine, _ = L.crew_engine(OMNI_SITE_TABLET='owner')
        core = getattr(engine, 'core', engine)
        core.time_left = lambda: 5000
        spec = engine.architect.create_spec(L.PROMPT)
        files = {f.path: f.content for f in engine.generator.generate(spec)}
        core._preflight = lambda candidate, spec, index: candidate
        report = core.executor.execute(repository=files, spec=spec)
        self.assertTrue(report.passed, report.failures)
        from omni_prod.autonomous_core import AutonomousResult
        result = AutonomousResult('ready', spec, files, 0, report, 'passed')
        before = (core.site_design, json.dumps(core.site_report, default=str, sort_keys=True), list(core.site_feedback))
        return core, files, before, SC.review_crew(engine, result)

    def test_the_page_developer_repairs_it(self):
        core, files, _, result = self.built([])
        self.assertEqual(SC.report(core)['tablet']['status'], 'repaired', SC.report(core)['tablet'])
        self.assertIn('max-inline-size:16ch', result.repository[R.PAGE])
        self.assertIn(F.BETWEEN + ' { .hero-copy { width: min(900px, 100%) } }', result.repository[R.PAGE])      # a repaired page as well
        self.assertEqual(result.repository['app.py'], files['app.py'])

    def test_a_revision_that_is_not_taken_leaves_the_routes_record(self):
        core, files, before, result = self.built([WIDE, PALE])
        self.assertEqual((SC.report(core)['tablet']['status'], result.repository), ('open', files))
        self.assertEqual((core.site_design, json.dumps(core.site_report, default=str, sort_keys=True), list(core.site_feedback)), before)
        self.assertIn('opening', core.site_design['css'])
        self.assertIn('max-inline-size:20ch', core.site_design['css']['opening'])


class AFixedWidthMayShrinkBetweenTheTwoSizes(unittest.TestCase):
    """fluid_widths.py: written by code, no call; at 390 and 1440 the page is the developer's own, because the added rules do not match there."""
    PAGE = ('<style>.track{overflow-x:auto}</style><div class="cards"></div><div class="track"><img src="x"><div class="slide"><p class="note">a</p></div></div>'
            '<div class="after"></div>')

    def added(self, css):
        """What was added after the rules, as {selector: declarations}; the rest must be the developer's text."""
        out = F.fluid(css, [self.PAGE])
        copies = re.findall(re.escape(F.BETWEEN) + r' \{ ([^{}]+) \{ ([^{}]*) \} \}', out)
        flat = lambda text: re.sub(r'\s', '', text)
        self.assertEqual(flat(re.sub(re.escape(F.BETWEEN) + r' \{ [^{}]+ \{ [^{}]* \} \}', '', out)), flat(css))
        return dict(copies)

    def test_a_width_and_columns_that_do_not_fit_a_tablet_may_shrink(self):
        for css, wanted in (('.a{width:900px}', 'width: min(900px, 100%)'), ('.a{min-width:40rem;color:red}', 'min-width: min(40rem, 100%)'),
                            ('.a{inline-size:700px}', 'inline-size: min(700px, 100%)'),
                            ('.a{grid-template-columns:repeat(3,300px)}', 'grid-template-columns: repeat(3, minmax(0, 300px))'),
                            ('.a{grid-template-columns:repeat(4,minmax(240px,1fr))}', 'grid-template-columns: repeat(4, minmax(0, 1fr))'),
                            ('.a{grid-template-columns:560px 480px}', 'grid-template-columns: minmax(0, 560px) minmax(0, 480px)'),
                            ('.after{width:900px}', 'width: min(900px, 100%)')):
            with self.subTest(css=css):
                self.assertEqual(list(self.added(css).values()), [wanted])

    def test_what_is_left_as_it_is(self):
        for css in ('.slide{width:700px}', '.track .note{width:700px}', 'p{width:700px}', '.b,.slide{width:700px}', 'table{width:900px}', '.t td{min-width:300px}',
                    '.icon{width:48px}', '.photo{width:600px;height:400px}', '.a{max-width:900px}', '.a{width:60vw}', '.a{width:100%}',
                    '.a{grid-template-columns:200px 1fr}', '.a{grid-template-columns:repeat(2,300px)}', '.a{grid-template-columns:repeat(auto-fit,minmax(700px,1fr))}',
                    '@keyframes k{from{width:300px}to{width:900px}}'):
            with self.subTest(css=css):
                self.assertEqual(F.fluid(css, [self.PAGE]), css)

    def test_the_copy_keeps_its_place_and_its_media(self):
        css = '@media (min-width:600px){.a{width:900px}}.a{width:700px}'
        out = ' '.join(F.fluid(css, [self.PAGE]).split())
        self.assertRegex(out, r'^@media \(min-width:600px\) \{ \.a \{width:900px\} @media [^{]+\{ \.a \{ width: min\(900px, 100%\) \} \} \} \.a \{width:700px\} @media [^{]+\{ \.a')
        self.assertEqual(F.BETWEEN, '@media (min-width: 391px) and (max-width: 1439px)')          # neither of visual_qa's two sizes
        self.assertEqual({v['width'] for v in VQ.VIEWPORTS.values()}, {1440, 390})

    def test_with_no_room_on_the_page_nothing_is_written(self):
        css = '.a{width:900px}' + '.b{color:red}' * ((G.MAX_CHARS - 20) // 13)
        self.assertLessEqual(len(css), G.MAX_CHARS)
        self.assertEqual(F.fluid(css, [self.PAGE]), css)

    WIDE_CSS = '.faq{width:900px}'

    def route_build(self, flag, *, pages='off', **patched):
        L.Provider.reset(art_director=[L.brief_for(L.PROMPT)], content=[L.content_for(L.PROMPT)], developer_proof=[{'css': self.WIDE_CSS}])
        with contextlib.ExitStack() as stack:
            for name, value in patched.items():
                stack.enter_context(mock.patch.object(F, name, value))
            engine, _ = L.crew_engine(OMNI_SITE_TABLET=flag, OMNI_SITE_PAGES=pages)
            files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(L.PROMPT))}
        return files, len(L.Provider.log)

    def test_on_the_route_the_page_changes_and_the_stored_stylesheet_does_not(self):
        off, calls = self.route_build('off')
        on, same_calls = self.route_build('owner')
        self.assertEqual(calls, same_calls)
        self.assertIn(self.WIDE_CSS, off[R.PAGE])
        self.assertNotIn(F.BETWEEN, off[R.PAGE])
        self.assertIn(F.BETWEEN + ' { .faq { width: min(900px, 100%) } }', on[R.PAGE])
        self.assertEqual({k: v for k, v in on.items() if k != R.PAGE}, {k: v for k, v in off.items() if k != R.PAGE})
        self.assertEqual(json.loads(on[R.DESIGN_JSON])['css']['proof'], self.WIDE_CSS)
        self.assertIn(F.BETWEEN, self.route_build('owner', pages='on')[0][R.PAGE])                   # production's setting

    def test_a_defect_of_the_rewrite_leaves_the_page_as_it_was(self):
        off, _ = self.route_build('off')
        with self.assertLogs('omni_prod.site_content.agents', 'ERROR'):
            self.assertEqual(self.route_build('owner', _written=mock.Mock(side_effect=RuntimeError('x')))[0], off)


class TheFlag(unittest.TestCase):
    def test_off_nothing_is_installed_and_the_two_sizes_are_what_every_build_is_held_to(self):
        self.assertEqual(list(VQ.VIEWPORTS), ['desktop', 'mobile'])
        for env in (C.CREW_ON, {**C.CREW_ON, 'OMNI_SITE_TABLET': 'off'}):
            h, engine, outcome, sandbox = run_worker({}, env=env)
            self.assertEqual((outcome, 'visual-tablet' in sandbox.runs, hasattr(engine, 'site_tablet')), ('ready', False, False))
            self.assertNotIn('tablet', h.final['evidence_json']['site_route'])

    def test_off_the_build_is_the_one_with_the_flag_on_and_a_clean_page(self):
        off, _, _, _ = run_worker({}, env=C.CREW_ON)
        on, _, _, _ = run_worker({'V1': []})
        self.assertEqual(C.committed(off), C.committed(on))

    def test_the_owners_account_only(self):
        _, engine, outcome, sandbox = run_worker({}, account='usr_someone_else')
        self.assertEqual((outcome, 'visual-tablet' in sandbox.runs, hasattr(engine, 'site_tablet')), ('ready', False, False))

    def test_a_wrong_value_raises_and_only_where_the_crew_works(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_TABLET': 'yes'}):
            self.assertRaises(ValueError, SC.tablet_mode)
        with self.assertRaises(ValueError):
            L.crew_engine(OMNI_SITE_TABLET='yes')
        L.crew_engine(account='usr_someone_else', OMNI_SITE_TABLET='yes')

    def test_the_script_is_visual_qas_own_with_one_size_more(self):
        script = T.tablet_script()
        self.assertIn('"mobile": (390, 844, True), "tablet": (768, 1024, True)}[sys.argv[1]]', script)
        self.assertEqual(script.replace(', "tablet": (768, 1024, True)', ''), VQ.SCRIPT)
        compile(script, 'visual_qa', 'exec')
        with mock.patch.object(T, 'SCRIPT', 'VIEW = {}'):
            self.assertRaises(ValueError, T.tablet_script)


if __name__ == '__main__':
    unittest.main()
