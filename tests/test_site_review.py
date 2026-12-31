"""How a site is reviewed (the owner, 2026-12-01): the reviewers see the whole site, and the design gate runs on a palette of
under four colours. Two flags, each default off (as it was), each raising on any other value.

PART 1 -- The reviewers see the whole site (the owner, 2026-12-01; OMNI_REVIEW_FULL_PAGE).

The design critic and G-APPLE's two reviewers judged a site by the first screen of its home page. With the flag on,
visual QA captures every page of the site whole, at both viewports -- one sheet per page and viewport, each its own
sandbox browser run -- and the three reviewers get those pictures and are told what they are.

Here the sandbox is scripted (the sheets a run returns); the real capture in a real Chromium is
tests/test_section_library.py (ASiteOfPages), which runs in the browser job.

  the flag      off | on, default off, any other value raises; off, no extra run and the reviewers get two first screens
  the capture   one run per page and viewport, bounded; a run that fails or returns no sheet is named, never dropped
  the reviewers every page whole, told so; a page past the picture bound is named as not shown; with no sheet at all they
                get the first screens and are told THAT

PART 2 -- G-APPLE runs for a brief whose palette has under four colours (the owner's build "גלידה של מאיה", 2026-11-30:
the design gate said NOT_RUN, "the Design line has no four-colour palette", and nobody judged the page).

OMNI_APPLE_COMPLETION = off | on, default off (as it was), any other value raises. On, the palette is completed with no
model -- the colours the customer stated keep their roles, the rest come from the business category's catalogue palette
(site_content.render.render_contract, the completion the content route already renders with) -- the gate holds that
contract, carries it to the generator, and its evidence says where the contract came from.

The Design lines are written by the real brief writer (discovery.requirements_text) for a customer's colour answer.
"""
import base64
import json
import os
import unittest
from unittest import mock

from tests.test_g_apple import CAFE, CLEAN, CONTRACT, _Vision, page

from omni_prod import g_apple as A
from omni_prod import visual_qa as VQ
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.design_review import _SYSTEM as CRITIC_SYSTEM, DesignCritic
from omni_prod.g_apple import reviewers as V

ON = {'OMNI_REVIEW_FULL_PAGE': 'on', 'OMNI_VISUAL_QA_ENFORCE': ''}
PAGES = ['/', '/menu.html', '/about.html']
from types import SimpleNamespace
from tests.test_colour_roles import OWNER, prompt_with
from tests.test_g_apple import CLEAN, _Inner, _Vision, page
from omni_prod import site_content as SC
from omni_prod import vertical_palettes as VP
from omni_prod.g_apple import contract as C



def first_screen(viewport):
    return ('OMNI_VISUAL_SHOT ' + base64.b64encode(b'\xff\xd8first-' + viewport.encode()).decode() + '\n'
            + 'OMNI_VISUAL_QA ' + json.dumps({'viewport': viewport, 'findings': [], 'controls': 3, 'text_elements': 5}))


def sheet(viewport, index, pages=PAGES, *, shot=True, cut=False, more=0, error=None):
    out = {'viewport': viewport, 'index': index, 'pages': pages, 'more_pages': more,
           'page': pages[index] if index < len(pages) else None, 'error': error,
           'sheet': {'columns': 2, 'column_px': 720, 'page_px': [1440, 4000], 'quality': 55, 'cut': cut}}
    line = 'OMNI_VISUAL_FULL ' + json.dumps(out)
    if shot:
        line = 'OMNI_VISUAL_FULL_SHOT ' + base64.b64encode(f'sheet-{viewport}-{index}'.encode()).decode() + '\n' + line
    return line


class Sandbox:
    """The chain below visual QA: it passed, and its sandbox returns what `full` scripts for each whole-page run."""

    def __init__(self, full=sheet):
        self.full, self.calls = full, []

    def execute(self, **k):
        return ExecutionReport(True, (), '')

    def _run(self, repo, argv, tag, profile=None):
        self.calls.append(tag)
        if tag.startswith('visual-full-'):
            _, _, viewport, index = tag.split('-')
            answer = self.full(viewport, int(index))
            if isinstance(answer, Exception):
                raise answer
            return {'returncode': 0, 'stdout': answer, 'stderr': ''}
        return {'returncode': 0, 'stdout': first_screen(argv[-1]), 'stderr': ''}


class Critic:
    def __init__(self):
        self.seen = []

    def review(self, **kw):
        self.seen.append(kw)
        return {'status': 'REVIEWED', 'findings': []}

    def failures(self, review):
        return ()


def checked(env, sandbox=None, critic=None):
    sandbox = sandbox or Sandbox()
    ex = VQ.VisualQAExecutor(sandbox)
    ex.design_critic = critic
    with mock.patch.dict(os.environ, env):
        if 'OMNI_REVIEW_FULL_PAGE' not in env:
            os.environ.pop('OMNI_REVIEW_FULL_PAGE', None)
        report = ex.execute(repository={}, spec=None)
    return ex, sandbox, report


class TheWholePageFlag(unittest.TestCase):
    def test_whole_pages_are_off_by_default_and_any_other_value_raises(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_REVIEW_FULL_PAGE', None)
            self.assertEqual(VQ.full_page_mode(), 'off')
        with mock.patch.dict(os.environ, {'OMNI_REVIEW_FULL_PAGE': 'all'}):
            with self.assertRaises(ValueError):
                VQ.full_page_mode()

    def test_off_no_extra_run_and_the_critic_gets_the_two_first_screens(self):
        critic = Critic()
        ex, sandbox, report = checked({'OMNI_VISUAL_QA_ENFORCE': ''}, critic=critic)
        self.assertTrue(report.passed)
        self.assertEqual(sandbox.calls, ['visual-desktop', 'visual-mobile'])
        self.assertIsNone(ex.last_full_shots)
        self.assertNotIn('full_page', ex.last_visual)
        self.assertEqual(sorted(critic.seen[0]), ['shots', 'spec'])                # no `full` keyword: the call it always was


class TheCapture(unittest.TestCase):
    def test_one_run_per_page_and_viewport_after_the_check_passed(self):
        critic = Critic()
        ex, sandbox, report = checked(ON, critic=critic)
        self.assertTrue(report.passed)
        self.assertEqual(sandbox.calls, ['visual-desktop', 'visual-mobile',
                                         'visual-full-desktop-0', 'visual-full-desktop-1', 'visual-full-desktop-2',
                                         'visual-full-tablet-0',          # 2026-12-30: a tablet, the home page of a site of pages
                                         'visual-full-mobile-0', 'visual-full-mobile-1', 'visual-full-mobile-2'])
        full = ex.last_visual['full_page']
        self.assertEqual((full['status'], full['pages'], full['not_captured']), ('CAPTURED', PAGES, []))
        self.assertEqual([(s['page'], s['viewport']) for s in full['sheets']],
                         [(p, 'desktop') for p in PAGES] + [('/', 'tablet')] + [(p, 'mobile') for p in PAGES])
        self.assertEqual([(s['page'], s['viewport'], s['image']) for s in ex.last_full_shots][0], ('/', 'desktop', b'sheet-desktop-0'))
        self.assertEqual(len(critic.seen[0]['full']), 7)

    def test_the_runs_are_bounded_and_the_pages_past_the_bound_are_counted(self):
        many = ['/'] + [f'/p{i}.html' for i in range(9)]
        # a sandbox that lists every page it found: the bound is the executor's own, whatever a run reports
        sandbox = Sandbox(lambda v, i: sheet(v, i, pages=many))
        ex, sandbox, _ = checked(ON, sandbox)
        self.assertEqual(len([c for c in sandbox.calls if c.startswith('visual-full-')]), 2 * VQ.MAX_FULL_PAGES)
        self.assertEqual(ex.last_visual['full_page']['more_pages'], 5)
        self.assertEqual(len(ex.last_full_shots), 2 * VQ.MAX_FULL_PAGES)

    def test_a_run_that_fails_or_returns_no_sheet_is_named_never_dropped(self):
        def full(viewport, index):
            if (viewport, index) == ('desktop', 1):
                return RuntimeError('sandbox lost')
            if (viewport, index) == ('mobile', 2):
                return sheet(viewport, index, shot=False, error='the sheet is larger than the sandbox returns at the lowest quality')
            return sheet(viewport, index)
        ex, _, report = checked(ON, Sandbox(full))
        self.assertTrue(report.passed)                                 # the review's pictures never decide the build
        full_page = ex.last_visual['full_page']
        self.assertEqual(full_page['status'], 'PARTIAL')
        self.assertEqual(full_page['not_captured'],
                         [{'viewport': 'desktop', 'index': 1, 'reason': 'RuntimeError: sandbox lost'},
                          {'viewport': 'mobile', 'index': 2, 'page': '/about.html',
                           'reason': 'the sheet is larger than the sandbox returns at the lowest quality'}])
        self.assertEqual(len(ex.last_full_shots), 5)

    def test_a_cancel_or_a_deadline_still_ends_the_build(self):
        from omni_prod.verification_verdict import control_exceptions
        for control in control_exceptions():
            with self.subTest(control=control.__name__):
                with self.assertRaises(control):
                    checked(ON, Sandbox(lambda v, i, control=control: control('stop')))

    def test_nothing_is_captured_on_a_round_the_check_failed(self):
        class Overflow(Sandbox):
            def _run(self, repo, argv, tag, profile=None):
                self.calls.append(tag)
                finding = [{'kind': 'h_overflow', 'detail': 'page width 600px', 'at': ''}]
                return {'returncode': 0, 'stderr': '', 'stdout': 'OMNI_VISUAL_QA ' + json.dumps(
                    {'viewport': argv[-1], 'findings': finding, 'controls': 3, 'text_elements': 5})}
        sandbox = Overflow()
        env = {k: v for k, v in ON.items() if k != 'OMNI_VISUAL_QA_ENFORCE'}
        with mock.patch.dict(os.environ, env):
            os.environ.pop('OMNI_VISUAL_QA_ENFORCE', None)
            report = VQ.VisualQAExecutor(sandbox).execute(repository={}, spec=None)
        self.assertFalse(report.passed)
        self.assertEqual(sandbox.calls, ['visual-desktop', 'visual-mobile'])


FULL = [{'page': p, 'viewport': v, 'image': f'{p}-{v}'.encode(), 'cut': p == '/menu.html' and v == 'mobile'}
        for v in ('desktop', 'mobile') for p in PAGES]
SHOTS = {'desktop': b'first-desktop', 'mobile': b'first-mobile'}


class TheReviewers(unittest.TestCase):
    def test_each_reviewer_gets_every_page_whole_page_by_page_and_is_told_so(self):
        for name in V.REVIEWERS:
            vision = _Vision([{'findings': [], 'category_marks': ['קפה נחמה']}])
            result = V.review(vision, name, SHOTS, business=CAFE, full=FULL)
            call = vision.calls[0]
            self.assertEqual(call['images'], (b'/-desktop', b'/-mobile', b'/menu.html-desktop', b'/menu.html-mobile',
                                              b'/about.html-desktop', b'/about.html-mobile'))
            self.assertIn(V.FULL_SITE, call['system'])
            self.assertNotIn(V.FIRST_SCREEN, call['system'])
            user = json.loads(call['user'])
            self.assertEqual(user['screenshots'][3], {'page': '/menu.html', 'viewport': 'mobile', 'cut': True})
            self.assertEqual(user['not_shown'], [])
            self.assertEqual(result['saw'], {'pictures': 'whole pages', 'pages': PAGES, 'images': 6, 'not_shown': []})

    def test_without_whole_pages_a_reviewer_gets_the_first_screens_and_is_told_that(self):
        for full in (None, []):
            vision = _Vision([{'findings': []}])
            result = V.review(vision, 'typography_layout', SHOTS, **({'full': full} if full is not None else {}))
            self.assertEqual(vision.calls[0]['images'], (b'first-desktop', b'first-mobile'))
            self.assertEqual(vision.calls[0]['system'], V.SYSTEM['typography_layout'])
            self.assertIn(V.FIRST_SCREEN, vision.calls[0]['system'])
            self.assertNotIn('saw', result)

    def test_a_page_past_the_picture_bound_is_left_out_whole_and_named(self):
        many = [{'page': f'/p{i}.html', 'viewport': v, 'image': b'x', 'cut': False} for i in range(7) for v in ('desktop', 'mobile')]
        images, labels, left = V.full_pictures(many)
        self.assertEqual((len(images), V.MAX_REVIEW_IMAGES), (10, 10))
        self.assertEqual(left, ['/p5.html', '/p6.html'])
        self.assertEqual({x['page'] for x in labels}, {f'/p{i}.html' for i in range(5)})

    def test_the_gate_hands_visual_qas_whole_pages_to_both_reviewers(self):
        class Inner:
            last_shots = SHOTS
            last_full_shots = FULL

            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), 'log')
        vision = _Vision(list(CLEAN))
        gate = A.AppleGateExecutor(Inner(), CONTRACT, 'warn', gateway=vision, business=CAFE)
        gate.execute(repository={'index.html': page()}, spec=None)
        self.assertEqual([len(c['images']) for c in vision.calls], [6, 6])
        self.assertEqual([r['saw']['pages'] for r in gate.last_apple['reviewers']], [PAGES, PAGES])

    def test_the_design_critic_gets_every_page_whole_and_is_told_so(self):
        vision = _Vision([{'score': 80, 'summary': 'x', 'findings': []}, {'score': 80, 'summary': 'x', 'findings': []}])
        critic = DesignCritic(vision, request_text=CAFE)
        review = critic.review(spec=None, shots=SHOTS, full=FULL)
        call = vision.calls[0]
        self.assertEqual(len(call['images']), 6)
        self.assertIn('pictures of every page of the site, each page whole', call['system'])
        self.assertNotIn('of the first screen, and the customer', call['system'])
        self.assertIn(V.FULL_SITE, call['system'])
        self.assertEqual(review['saw']['pages'], PAGES)
        critic.review(spec=None, shots=SHOTS)                          # without them: the instruction it always had
        self.assertEqual(vision.calls[1]['system'], CRITIC_SYSTEM)
        self.assertEqual(vision.calls[1]['images'], (b'first-desktop', b'first-mobile'))


class TheScript(unittest.TestCase):
    def test_the_sandbox_script_compiles_and_imports_nothing_of_the_platform(self):
        compile(VQ.FULL_SCRIPT, 'visual_full', 'exec')
        self.assertNotIn('omni_prod', VQ.FULL_SCRIPT)
        self.assertIn(f'MAX_PAGES, LIMIT, LAYOUT, TABLET_PAGES = {VQ.MAX_FULL_PAGES}, {VQ.SHOT_LIMIT}, {VQ.CAPTURE_LAYOUT!r}, '
                      f'{VQ.TABLET_PAGES}', VQ.FULL_SCRIPT)
        self.assertLess(VQ.SHOT_LIMIT * 1.0, 100000 - 2000)            # one sheet and its report fit the sandbox's 100,000
        # 2026-12-30: the page is photographed screen by screen as a visitor sees it (scrolled, waited for), never as one
        # full_page shot with motion off: that shot held empty sections wherever a site reveals them on scroll
        self.assertNotIn('full_page=True', VQ.FULL_SCRIPT)
        self.assertNotIn('reduced_motion', VQ.FULL_SCRIPT)
        self.assertIn('ready(page, vh)', VQ.FULL_SCRIPT)

    def test_a_report_that_is_not_the_scripts_is_no_report(self):
        self.assertEqual(VQ.parse_full('OMNI_VISUAL_FULL {"pages": "x"}'), (None, None))
        self.assertEqual(VQ.parse_full('OMNI_VISUAL_FULL not json'), (None, None))
        self.assertEqual(VQ.parse_full('nothing'), (None, None))
        data, shot = VQ.parse_full(sheet('desktop', 0))
        self.assertEqual((data['page'], shot), ('/', b'sheet-desktop-0'))


# ---- PART 2: the design gate on a palette of under four colours ----------------------------------------
ONE_COLOUR = prompt_with('כחול')                       # the customer named one colour
COMPLETE = {'OMNI_APPLE_COMPLETION': 'on'}


def installed(prompt, env, engine=None):
    engine = engine or SimpleNamespace(executor=_Inner())
    with mock.patch.dict(os.environ, env, clear=False):
        os.environ.pop('OMNI_GATE_APPLE', None)
        if 'OMNI_APPLE_COMPLETION' not in env:
            os.environ.pop('OMNI_APPLE_COMPLETION', None)
        built = A.install(engine, prompt=prompt, gateway=_Vision(list(CLEAN)))
    return engine, built


class TheBrief(unittest.TestCase):
    def test_the_brief_has_no_four_colour_palette(self):
        with self.assertRaises(C.ContractError) as caught:
            C.build(ONE_COLOUR)
        self.assertIn('no four-colour palette', str(caught.exception))


class TheCompletionFlag(unittest.TestCase):
    def test_completion_is_off_by_default_and_any_other_value_raises(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_APPLE_COMPLETION', None)
            self.assertEqual(A.completion_mode(), 'off')
        engine = SimpleNamespace(executor=_Inner())
        before = engine.executor
        with self.assertRaises(ValueError):
            installed(ONE_COLOUR, {'OMNI_APPLE_COMPLETION': 'yes'}, engine)
        self.assertIs(engine.executor, before)                     # the engine is not touched by a bad value

    def test_off_the_gate_says_not_run_as_it_did(self):
        engine, built = installed(ONE_COLOUR, {})
        self.assertEqual(built, ONE_COLOUR)                        # nothing added to the prompt
        with self.assertLogs(A.__name__, level='WARNING'):
            engine.executor.execute(repository={'index.html': page()}, spec=None)
        report = A.report(engine)
        self.assertEqual(report['last']['status'], 'NOT_RUN')
        self.assertIn('no four-colour palette', report['last']['reason'])
        self.assertIsNone(report['contract'])
        self.assertNotIn('contract_source', report)


class Completed(unittest.TestCase):
    def test_on_the_gate_holds_a_completed_contract_and_runs(self):
        with self.assertLogs(A.__name__, level='INFO') as logs:
            engine, built = installed(ONE_COLOUR, COMPLETE)
        self.assertTrue(any('APPLE_CONTRACT_COMPLETED' in line for line in logs.output))
        contract = engine.design_contract
        self.assertIsNotNone(contract)
        self.assertIn(f"Design contract {contract['fingerprint']}", built)       # carried to the generator, as written
        palette, colours = VP.palette_for('lawyers')
        self.assertEqual(contract['tokens']['--color-bg'], colours['background'])  # the roles nobody stated: the category's
        self.assertNotEqual(contract['tokens']['--color-primary'], colours['primary'])   # the stated colour keeps its role
        clean = page(root=contract['css'])
        engine.executor.execute(repository={'index.html': clean}, spec=None)
        last = A.report(engine)['last']
        self.assertNotEqual(last.get('reason'), 'no design contract')
        self.assertEqual(last['contract'], contract['fingerprint'])
        self.assertEqual(last['static'], [])
        self.assertEqual([r['status'] for r in last['reviewers']], ['REVIEWED', 'REVIEWED'])
        self.assertIn('completed: ', last['contract_source'])
        self.assertIn(f'palette {palette}', last['contract_source'])
        self.assertEqual(A.report(engine)['contract_source'], last['contract_source'])

    def test_a_page_that_ignores_the_completed_contract_is_found(self):
        engine, _ = installed(ONE_COLOUR, COMPLETE)
        engine.executor.execute(repository={'index.html': page()}, spec=None)     # another contract's :root block
        last = A.report(engine)['last']
        self.assertEqual(last['status'], 'fail')
        self.assertIn('CONTRACT_MISSING', {f['code'] for f in last['static']})

    def test_the_completion_is_the_same_every_time(self):
        first, _ = installed(ONE_COLOUR, COMPLETE)
        second, _ = installed(ONE_COLOUR, COMPLETE)
        self.assertEqual(first.design_contract, second.design_contract)
        self.assertEqual(first.design_contract_source, second.design_contract_source)

    def test_a_brief_with_four_colours_is_locked_from_the_brief_as_before(self):
        from tests.test_g_apple import CONTRACT, PROMPT
        engine, _ = installed(PROMPT, COMPLETE)
        self.assertEqual(engine.design_contract['fingerprint'], CONTRACT['fingerprint'])
        self.assertIsNone(engine.design_contract_source)
        self.assertNotIn('contract_source', A.report(engine))

    def test_a_raw_request_is_still_not_run_and_says_why_twice(self):
        engine, built = installed('אתר לבית קפה', COMPLETE)
        self.assertEqual(built, 'אתר לבית קפה')
        with self.assertLogs(A.__name__, level='WARNING'):
            engine.executor.execute(repository={'index.html': page()}, spec=None)
        reason = A.report(engine)['last']['reason']
        self.assertIn('no Design line', reason)
        self.assertIn('cannot be completed: a raw request has no approved brief', reason)

    def test_on_the_content_route_the_gate_holds_the_contract_the_page_is_rendered_with(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
            route = SC.decide(ONE_COLOUR, OWNER)
        self.assertEqual(route.route, 'section_library', route.reason)
        self.assertNotEqual(route.contract_source, 'brief')
        engine = SimpleNamespace(executor=_Inner(), site_route=route)
        engine, _ = installed(ONE_COLOUR, COMPLETE, engine)
        self.assertEqual(engine.design_contract['fingerprint'], route.contract_fp)   # the generator's own check passes
        self.assertEqual(engine.design_contract_source, f'content route: {route.contract_source}')

    def test_a_palette_that_cannot_be_completed_is_not_run_with_both_reasons(self):
        from omni_prod.site_content import render as R
        with mock.patch.object(R, 'render_contract', side_effect=C.ContractError('the palette cannot be made readable')):
            engine, _ = installed(ONE_COLOUR, COMPLETE)
        self.assertIsNone(engine.design_contract)
        self.assertIn('no four-colour palette', engine.apple_gate.not_run)
        self.assertIn('cannot be completed', engine.apple_gate.not_run)


if __name__ == '__main__':
    unittest.main()
