"""visual_qa.motion (PR-1 of the visual plan, 2026-12-04): the section library's scroll motion is measured in a real browser.

Before this, nothing proved that the motion of a built site runs, or that it never leaves content hidden: the motion test
read string positions in motion.js (tests/test_open_resources.py), and the production gate's whole-page capture asks for
reduced motion. visual_qa.MOTION_SCRIPT is the script the browser sandbox runs; here it runs the same way, as a process,
against the site's own fixed server, on two sites built by the real code:

- the content route's repository for the owner's law-firm production row (build bld_b0eb47a5, read read-only; its prompt
  hash is asserted below), through site_content.render.repository -- the route that turns the motion on (render.py);
- section_library.page() with the hero photo across the page (placement full), the only hero with a parallax photo.

The browser classes need playwright and a Chromium; without them they are SKIPPED, with the reason. CI's browser-python
`visual-motion` job has a Chromium, runs them and fails on any skipped test. The executor's wiring (warn mode, NOT_RUN,
the flag) needs no browser and runs everywhere."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from omni_prod import visual_qa as VQ                     # noqa: E402
from omni_prod.autonomous_core import ExecutionReport     # noqa: E402


def _chromium() -> str | None:
    """A Chromium file the script can launch (OMNI_CHROMIUM), else the one playwright has installed; None when none."""
    try:
        import playwright  # noqa: F401  (the script imports it)
    except ImportError:
        return None
    for path in (os.environ.get('OMNI_CHROMIUM'), '/opt/pw-browsers/chromium', '/usr/bin/chromium'):
        if path and os.path.isfile(path):
            return path
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            path = p.chromium.executable_path
        return path if os.path.isfile(path) else None
    except Exception:
        return None


CHROMIUM = _chromium()
NO_BROWSER = 'needs playwright and a Chromium; CI runs it in browser-python visual-motion'


def run_motion(repository: dict) -> tuple[dict | None, str]:
    """MOTION_SCRIPT as the sandbox runs it (staged_script, the repository's own start command) on a free port."""
    from omni_prod.sandbox_script import staged_script
    repo = dict(repository)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    project = json.loads(repo['.omni/project.json'])
    project.update(port=port, start=[sys.executable, 'app.py'])
    repo['.omni/project.json'] = json.dumps(project)
    staged, argv = staged_script(repo, 'visual_motion', VQ.MOTION_SCRIPT)
    with tempfile.TemporaryDirectory() as d:
        for path, text in staged.items():
            full = os.path.join(d, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'w', encoding='utf-8') as fh:
                fh.write(text)
        run = subprocess.run([sys.executable, *argv[1:]], cwd=d, capture_output=True, text=True, timeout=170,
                             env={**os.environ, 'OMNI_CHROMIUM': CHROMIUM or '', 'OMNI_OFFLINE_FONTS': '1'})
    return VQ.parse_motion(run.stdout), (run.stdout[-400:] + run.stderr[-800:])


def production_repository() -> dict:
    """The content route's repository for the owner's production row (tests/site_publish_fixture.py)."""
    import test_site_content_render as T
    from site_publish_fixture import content_repository
    assert hashlib.sha256(T.PROMPT.encode('utf-8')).hexdigest() == T.FIXTURE['prompt_sha256'] == (
        '41d10d6333900cf116de9da2e3ed38cffb58398fad8143132b4cab1d1eb5db61'), 'not the production row'
    return content_repository()


HERO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1000" viewBox="0 0 1600 1000">'
            '<rect width="1600" height="1000" fill="#36597a"/><circle cx="800" cy="500" r="300" fill="#c9d6e2"/></svg>')


def parallax_repository() -> dict:
    """section_library.page() with the hero photo across the page and the motion on, served by the site's fixed server."""
    from omni_prod import section_library as L
    from omni_prod.section_library import demo_law_firm as D
    from omni_prod.section_library import open_resources as OR
    from omni_prod.site_content import render as R
    content = copy.deepcopy(D.CONTENT)
    content.update(motion='scroll', placement='full')
    content['hero']['image'] = {'src': 'assets/hero.svg', 'alt': 'משרדי כהן ושות׳', 'width': 1600, 'height': 1000}
    html, _ = L.page(content, D.build()[1])
    html = re.sub(r'<link[^>]+fonts\.g[^>]+>', '', html)             # offline: the fallback font
    assert 'data-parallax' in html and 'data-reveal' in html
    return {'app.py': R.app_py(['index.html']), 'public/index.html': html, 'assets/hero.svg': HERO_SVG,
            '.omni/project.json': json.dumps({'port': 8000, 'start': ['python', 'app.py'], 'health_path': '/'}),
            **OR.site_files(html)}


@unittest.skipUnless(CHROMIUM, NO_BROWSER)
class TheMotionOfARealSite(unittest.TestCase):
    """One browser run per site (about 25 s each), shared by the tests of the class."""

    @classmethod
    def setUpClass(cls):
        cls.raw, cls.tail = {}, {}
        for name, build in (('production', production_repository), ('parallax', parallax_repository)):
            cls.raw[name], cls.tail[name] = run_motion(build())
        cls.ev = {k: VQ.motion_evidence(v) if v is not None else None for k, v in cls.raw.items()}

    def evidence(self, name):
        self.assertIsNotNone(self.raw[name], self.tail[name])
        self.assertIsNone(self.raw[name]['error'], self.raw[name])
        return self.ev[name]

    def test_after_the_first_scroll_a_section_is_hidden_and_then_shown(self):
        for name in ('production', 'parallax'):
            ev = self.evidence(name)
            check = ev['checks']['reveal']
            self.assertEqual(check['status'], 'PASS', (name, check))
            for viewport in ('desktop', 'mobile'):
                self.assertEqual(check[viewport]['hidden_before_scroll'], 0, (name, viewport))   # nothing waits for a scroll
                self.assertGreaterEqual(check[viewport]['hidden_then_revealed'], 1, (name, viewport))

    def test_after_scrolling_to_the_end_no_content_stays_hidden(self):
        for name in ('production', 'parallax'):
            ev = self.evidence(name)
            self.assertEqual(ev['checks']['end_visible']['status'], 'PASS', (name, ev['checks']['end_visible']))
            self.assertEqual(ev['content_hidden'], {}, name)
            for viewport in ('desktop', 'mobile'):
                self.assertEqual(self.raw[name]['walks'][viewport]['still_hidden_at_end'], [], (name, viewport))

    def test_the_hero_photo_moves_with_the_scroll(self):
        ev = self.evidence('parallax')
        self.assertEqual(ev['checks']['parallax']['status'], 'PASS', ev['checks']['parallax'])
        self.assertEqual(self.evidence('production')['checks']['parallax']['status'], 'NOT_APPLICABLE')   # no hero photo

    def test_with_reduced_motion_nothing_animates_and_nothing_is_hidden(self):
        for name in ('production', 'parallax'):
            check = self.evidence(name)['checks']['reduced_motion']
            self.assertEqual(check['status'], 'PASS', (name, check))
            self.assertEqual((check['animations'], check['running'], check['hidden'], check['parallax_moved']),
                             (0, 0, 0, False), name)
            if self.evidence(name)['counts']['reduced']['effects']['gsap']:      # gsap on the page: its timeline stays empty
                self.assertEqual(check['gsap_tweens'], 0, name)

    def test_nothing_scrolls_sideways_while_the_page_moves(self):
        for name in ('production', 'parallax'):
            check = self.evidence(name)['checks']['no_h_scroll']
            self.assertEqual(check['status'], 'PASS', (name, check))

    def test_the_evidence_counts_images_the_menu_and_the_effects(self):
        counts = self.evidence('production')['counts']
        self.assertEqual((counts['desktop']['menu'], counts['mobile']['menu']), ('inline', 'disclosure'))
        effects = counts['desktop']['effects']
        self.assertGreaterEqual(effects['reveal'], 3)
        self.assertTrue(effects['gsap'] and effects['scroll_trigger'])
        self.assertEqual(effects['scripts'][-3:], ['gsap.min.js', 'ScrollTrigger.min.js', 'motion.js'])
        hero = self.evidence('parallax')['counts']['desktop']
        self.assertEqual(hero['effects']['parallax'], 1)
        self.assertGreaterEqual(hero['images']['total'], 1)
        self.assertGreaterEqual(hero['images']['loaded'], 1)

    def test_the_whole_pass_is_PASS_on_both_sites(self):
        for name in ('production', 'parallax'):
            ev = self.evidence(name)
            self.assertEqual((ev['status'], ev['alerts']), ('PASS', []), name)
            self.assertTrue(all(w['complete'] for w in ev['walks'].values()), ev['walks'])


def _walk(**over):
    w = {'complete': True, 'steps': 4, 'samples': 11, 'h_overflow': [], 'animations_max': 0, 'running_max': 0,
         'parallax_moved': False, 'hidden_max': 0, 'animations_at_load': 0, 'running_at_load': 0,
         'reveal_elements': 5, 'parallax_elements': 0, 'hidden_before_scroll': 0, 'hidden_after_first_scroll': 4,
         'still_hidden_at_end': [], 'hidden_then_revealed': 4,
         'info': {'images': {'total': 0, 'loaded': 0, 'lazy': 0}, 'menu': 'inline', 'effects': {}}}
    w.update(over)
    return w


def _report(**walks):
    base = {'desktop': _walk(), 'mobile': _walk(),
            'reduced': _walk(hidden_after_first_scroll=0, hidden_then_revealed=0)}
    base.update(walks)
    return 'OMNI_VISUAL_MOTION ' + json.dumps({'walks': base, 'error': None})


QA = 'OMNI_VISUAL_QA ' + json.dumps({'findings': [], 'controls': 3, 'text_elements': 5})
SITE = {'public/index.html': '<main><section data-reveal class="section"></section></main>'}


class _Inner:
    """The sandbox runner's interface: the two viewports answer a clean audit, the motion run answers `motion`."""

    def __init__(self, motion):
        self.motion, self.calls = motion, []

    def execute(self, **k):
        return ExecutionReport(True, (), '')

    def _run(self, repo, argv, tag, profile=None):
        self.calls.append(tag)
        if tag == 'visual-motion':
            if isinstance(self.motion, Exception):
                raise self.motion
            return {'returncode': 0, 'stdout': self.motion, 'stderr': ''}
        return {'returncode': 0, 'stdout': QA, 'stderr': ''}


def _control(left: float = 1000.0):
    """The real BuildControl on a clock that reads `left` seconds before the build's hard stop."""
    from omni_prod.build_control import BuildControl
    clock = [0.0]
    control = BuildControl(mock.MagicMock(checkpoint=mock.MagicMock(return_value=False)), 'bld_t', clock=lambda: clock[0])
    clock[0] = control.stop_at_seconds - left
    return control


def _check(motion, repository=SITE, env=None, left=1000.0):
    """One verification through the seam the build and the modification share (ControlledExecutor), then the one call
    each worker path makes after its engine returned (motion_after_verification)."""
    from omni_prod.build_control import ControlledExecutor
    inner = _Inner(motion)
    ex = VQ.VisualQAExecutor(inner)
    chain = ControlledExecutor(ex, _control(left))
    with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': '', **(env or {})}):
        report = chain.execute(repository=repository, spec=None)
        VQ.motion_after_verification(chain, repository, report.passed)
    return report, ex.last_visual.get('motion'), inner.calls


class TheMotionEvidenceInTheBuild(unittest.TestCase):
    def test_a_clean_pass_is_recorded_beside_the_viewports(self):
        report, motion, calls = _check(_report())
        self.assertTrue(report.passed)
        self.assertEqual(calls, ['visual-desktop', 'visual-mobile', 'visual-motion'])
        self.assertEqual((motion['status'], motion['mode'], motion['content_hidden']), ('PASS', 'warn', {}))
        self.assertEqual(motion['walked'], '/')                                  # N-1: the page that was walked

    def test_content_left_hidden_is_named_first_and_never_fails_the_build(self):
        stuck = _walk(still_hidden_at_end=['section#faq.section'])
        report, motion, _ = _check(_report(mobile=stuck))
        self.assertTrue(report.passed)                                    # warn mode: evidence, not a gate
        self.assertEqual(motion['status'], 'WARN')
        self.assertEqual(motion['content_hidden'], {'mobile': ['section#faq.section']})
        self.assertIn('content left hidden after scrolling to the end', motion['alerts'][0])
        self.assertEqual(motion['checks']['end_visible']['status'], 'FAIL')

    def test_a_reveal_that_never_hid_anything_and_a_moving_page_with_reduced_motion_warn(self):
        _, motion, _ = _check(_report(desktop=_walk(hidden_after_first_scroll=0, hidden_then_revealed=0),
                                      reduced=_walk(animations_at_load=4, hidden_then_revealed=0)))
        self.assertEqual(motion['checks']['reveal']['status'], 'FAIL')
        self.assertEqual(motion['checks']['reduced_motion']['status'], 'FAIL')
        self.assertEqual(motion['status'], 'WARN')

    def test_a_run_that_fails_or_answers_nothing_is_NOT_RUN_and_the_build_goes_on(self):
        for answer in (RuntimeError('sandbox down'), 'no report here', 'OMNI_VISUAL_MOTION {"walks": {}, "error": "Boom"}'):
            report, motion, _ = _check(answer)
            self.assertTrue(report.passed, answer)
            self.assertEqual(motion['status'], 'NOT_RUN', answer)
            self.assertTrue(motion['reason'], answer)

    def test_a_walk_that_did_not_reach_the_end_is_NOT_RUN_never_PASS(self):
        _, motion, _ = _check(_report(mobile=_walk(complete=False, stopped='the walk stopped at y 900 of 9000 (deadline)')))
        self.assertEqual(motion['status'], 'NOT_RUN')
        for name in ('reveal', 'end_visible', 'parallax', 'no_h_scroll'):
            self.assertEqual(motion['checks'][name]['status'], 'NOT_RUN', name)
            self.assertIn('deadline', motion['checks'][name]['detail'])
        self.assertTrue(any('NOT_RUN' in a for a in motion['alerts']))

    def test_a_site_without_motion_costs_no_browser_run_and_says_so(self):
        _, motion, calls = _check(_report(), repository={'public/index.html': '<main><section></section></main>'})
        self.assertEqual(calls, ['visual-desktop', 'visual-mobile'])
        self.assertEqual(motion['status'], 'NOT_APPLICABLE')

    def test_the_flag_is_off_or_warn_and_any_other_value_raises(self):
        _, motion, calls = _check(_report(), env={VQ.MOTION_FLAG: 'off'})
        self.assertEqual((motion['status'], calls), ('OFF', ['visual-desktop', 'visual-mobile']))
        with mock.patch.dict(os.environ, {VQ.MOTION_FLAG: 'enforce'}):
            with self.assertRaises(ValueError):
                VQ.motion_mode()
        env = dict(os.environ)
        env.pop(VQ.MOTION_FLAG, None)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(VQ.motion_mode(), 'warn')

    def test_a_version_the_visual_check_failed_runs_no_motion_pass_and_says_why(self):
        from omni_prod.build_control import ControlledExecutor
        inner = _Inner(_report())
        inner_run = inner._run
        inner._run = lambda repo, argv, tag, profile=None: (
            {'returncode': 0, 'stdout': 'OMNI_VISUAL_QA ' + json.dumps({'findings': [{'kind': 'h_overflow', 'detail': 'x', 'at': ''}],
                                                                        'controls': 3, 'text_elements': 5}), 'stderr': ''}
            if tag == 'visual-mobile' else inner_run(repo, argv, tag, profile))
        ex = VQ.VisualQAExecutor(inner)
        chain = ControlledExecutor(ex, _control())
        with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': 'h_overflow'}):
            report = chain.execute(repository=SITE, spec=None)
            self.assertFalse(report.passed)
            self.assertIn('has not run for this round', ex.last_visual['motion']['reason'])    # the round's own record
            VQ.motion_after_verification(chain, SITE, report.passed)
        self.assertEqual(ex.last_visual['motion']['status'], 'NOT_RUN')
        self.assertIn('did not pass the verification', ex.last_visual['motion']['reason'])
        self.assertNotIn('visual-motion', inner.calls)


class _LaterReview:
    """Stands where ProductReviewExecutor stands in investor_app's group: AFTER the visual check. Fails every round."""

    def __init__(self, inner):
        self._inner = inner

    def check(self, *, repository, spec, report):
        from omni_prod.autonomous_core import AcceptanceFailure
        return ExecutionReport(False, (AcceptanceFailure('REVIEW', 'review finding'),), '')


class TheMotionPassRunsOnceAfterTheVerification(unittest.TestCase):
    """Second review of #662 (80155267), decided by the coordinator: the motion pass is evidence only and runs ONCE per build
    or modification, after the version that is kept passed the whole verification group; never inside a round."""

    def test_rounds_that_fail_only_in_a_later_stage_run_no_motion_at_all(self):
        """The reviewer's p2: the review (after the visual check) fails three rounds; no browser motion run starts."""
        from omni_prod.build_control import ControlledExecutor
        from omni_prod.verification_group import VerificationGroup
        inner = _Inner(_report())
        visual = VQ.VisualQAExecutor(inner)
        chain = ControlledExecutor(VerificationGroup(inner, [visual, _LaterReview(visual)]), _control())
        with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):
            for _ in range(3):
                report = chain.execute(repository=SITE, spec=None)
                self.assertFalse(report.passed)
            VQ.motion_after_verification(chain, SITE, report.passed)
        self.assertEqual(inner.calls.count('visual-desktop'), 3)          # the visual check itself ran each round
        self.assertEqual(inner.calls.count('visual-motion'), 0, inner.calls)
        self.assertEqual(visual.last_visual['motion']['status'], 'NOT_RUN')

    def test_a_build_that_passes_in_round_two_runs_the_motion_pass_once_on_that_version(self):
        """The real engine and repair loop (the fakes of test_j3_three_repair_round_policy), the real install(): rounds 0
        and 1 fail, round 2 passes, and the worker's call after the engine returned runs one motion pass."""
        from types import SimpleNamespace
        from tests.test_j3_three_repair_round_policy import Architect, Generator, Repairer
        from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine
        from omni_prod.build_control import install

        class Verifier(_Inner):
            def execute(self, *, repository, spec):
                self.calls.append('round:' + repository['app.py'])
                ok = repository['app.py'] == 'v2'
                return ExecutionReport(ok, () if ok else (AcceptanceFailure('A1', 'failed at ' + repository['app.py']),), '')
        inner = Verifier(_report())
        engine = AutonomousProductEngine(architect=Architect(), generator=Generator(), repairer=Repairer(),
                                         executor=VQ.VisualQAExecutor(inner), max_repair_rounds=4)
        engine._summary = lambda repo, failures=(): {'files': [{'path': k, 'content': v} for k, v in repo.items()]}
        engine.repository_transform = lambda repo: {**repo, **SITE}
        install(engine, SimpleNamespace(), _control())
        with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):
            result = engine.build('site')
            self.assertEqual((result.status, result.repository['app.py']), ('ready', 'v2'))
            self.assertNotIn('visual-motion', inner.calls)                 # never inside a round
            for _ in range(2):                                             # a second call runs nothing more
                motion = VQ.motion_after_verification(engine.executor, result.repository, result.report.passed)
        self.assertEqual(inner.calls, ['round:v0', 'round:v1', 'round:v2', 'visual-desktop', 'visual-mobile',
                                       'visual-motion'])
        self.assertEqual(motion['status'], 'PASS')

    def test_the_motion_pass_never_runs_on_a_version_that_did_not_pass_here(self):
        from omni_prod.build_control import ControlledExecutor
        inner = _Inner(_report())
        chain = ControlledExecutor(VQ.VisualQAExecutor(inner), _control())
        with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):
            self.assertTrue(chain.execute(repository=SITE, spec=None).passed)
            other = {**SITE, 'public/about.html': '<main data-reveal></main>'}
            motion = VQ.motion_after_verification(chain, other, True)
        self.assertEqual(motion['status'], 'NOT_RUN')
        self.assertIn('did not pass the whole verification in this run', motion['reason'])
        self.assertNotIn('visual-motion', inner.calls)

    def test_low_or_unknown_time_left_is_NOT_RUN_with_its_reason_and_no_browser_run(self):
        report, motion, calls = _check(_report(), left=VQ.MOTION_MIN_SECONDS_LEFT - 1)
        self.assertTrue(report.passed)
        self.assertNotIn('visual-motion', calls)
        self.assertEqual(motion['status'], 'NOT_RUN')
        self.assertIn("before the build's hard stop", motion['reason'])
        _, motion, calls = _check(_report(), left=VQ.MOTION_MIN_SECONDS_LEFT + 1)
        self.assertEqual((motion['status'], calls.count('visual-motion')), ('PASS', 1))
        self.assertEqual(VQ.MOTION_MIN_SECONDS_LEFT, 150 + 90)              # the sandbox's 150 s browser run + 90 s
        # B-1: a time limit that is missing or not callable is NOT_RUN, never unlimited time
        inner = _Inner(_report())
        visual = VQ.VisualQAExecutor(inner)
        for missing in (None, 600):
            with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):
                motion = VQ.final_motion(visual, SITE, missing)
            self.assertEqual(motion['status'], 'NOT_RUN', missing)
            self.assertIn('time limit is not known', motion['reason'])
        self.assertNotIn('visual-motion', inner.calls)

    def test_a_chain_without_the_build_control_starts_no_motion_pass(self):
        inner = _Inner(_report())
        visual = VQ.VisualQAExecutor(inner)
        with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):
            self.assertTrue(visual.execute(repository=SITE, spec=None).passed)
            motion = VQ.motion_after_verification(visual, SITE, True)
        self.assertEqual(motion['status'], 'NOT_RUN')
        self.assertIn('no build control', motion['reason'])
        self.assertNotIn('visual-motion', inner.calls)


class _ModInner(_Inner):
    """The modification's chain under the visual check: a version passes once its app.py is WORKING."""

    def execute(self, *, repository, spec):
        from omni_prod.autonomous_core import AcceptanceFailure
        self.calls.append('round:' + repository.get('app.py', ''))
        ok = repository.get('app.py') == 'WORKING'
        return ExecutionReport(ok, () if ok else (AcceptanceFailure('A1', 'not working', 'app.py'),), '')


class TheMotionPassOnTheModificationPath(unittest.TestCase):
    """worker_tasks._run_modification_job builds its own BuildControl and ControlledExecutor and never calls install()
    (the reviewer's p1). The real job runs here, with the harness of tests/test_m4_worker.py and a clock that reads
    `left` seconds before the hard stop when the motion pass is asked."""

    def run_job(self, left):
        import test_m4_worker as M
        from omni_prod import build_control as BC
        from omni_prod import worker_tasks
        inner = _ModInner(_report())
        harness = M.ModHarness(category='missing_requirement', repo={'app.py': 'BROKEN', **SITE},
                               executor=VQ.VisualQAExecutor(inner))
        def make(jobs, mod_id):
            ticks = []

            def clock():           # the start reads 0; every later read is `left` seconds before the hard stop
                ticks.append(1)
                return 0.0 if len(ticks) == 1 else control.stop_at_seconds - left
            control = BC.BuildControl(jobs, mod_id, clock=clock)
            return control
        with mock.patch.object(worker_tasks, 'BuildControl', make), \
                mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):
            status = worker_tasks._run_modification_job(
                'mod_1', jobs=harness.jobs, spec_repo=harness.spec_repo, workspace=harness.workspace,
                subscriptions=harness.subs, components_factory=harness.factory,
                quality_fn=lambda **kw: harness.quality, security_fn=lambda repo: harness.security,
                rights_engine=harness.rights, control_jobs=mock.MagicMock(checkpoint=mock.MagicMock(return_value=False)))
        return status, harness.jobs.final['evidence_json']['visual_qa']['motion'], inner.calls

    def test_twenty_seconds_before_the_hard_stop_no_browser_run_starts(self):
        status, motion, calls = self.run_job(left=20)
        self.assertEqual(status, 'READY_FOR_REVIEW')                       # warn mode never changes the outcome
        self.assertNotIn('visual-motion', calls)
        self.assertEqual(motion['status'], 'NOT_RUN')
        self.assertIn("20 s remain before the build's hard stop", motion['reason'])

    def test_with_time_left_the_kept_version_gets_one_motion_pass(self):
        status, motion, calls = self.run_job(left=900)
        self.assertEqual(status, 'READY_FOR_REVIEW')
        self.assertEqual(calls.count('visual-motion'), 1, calls)
        self.assertEqual(calls[-1], 'visual-motion')                       # after the last round, not inside one
        self.assertEqual(motion['status'], 'PASS')


class TheMotionPassOnTheBuildPath(unittest.TestCase):
    """worker_tasks._run_live_build_job (the harness of tests/test_m3_preview_logic.py): the real install() wraps the
    chain, the engine's rounds go through it, and the worker's one call after engine.build records the motion of the kept
    version in the build's evidence (visual_qa.motion)."""

    def test_the_build_evidence_holds_one_motion_pass_of_the_kept_version(self):
        from tests.test_m3_preview_logic import BuildHarness
        harness = BuildHarness()
        inner = _ModInner(_report())
        harness.engine.executor = VQ.VisualQAExecutor(inner)
        kept = {'app.py': 'WORKING', **SITE}
        harness.result.repository = kept

        def build(prompt, **kw):              # round 0 fails, round 1 passes: the engine stops at its first pass
            for app in ('BROKEN', 'WORKING'):
                harness.engine.executor.execute(repository={**kept, 'app.py': app}, spec=None)
            return harness.result
        harness.engine.build.side_effect = build
        with mock.patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):
            harness.run()
        self.assertEqual(inner.calls, ['round:BROKEN', 'round:WORKING', 'visual-desktop', 'visual-mobile', 'visual-motion'])
        motion = harness.final['evidence_json']['visual_qa']['motion']
        self.assertEqual(motion['status'], 'PASS')


class TheMotionEvidenceIsHonest(unittest.TestCase):
    def test_an_unfinished_reduced_motion_walk_is_NOT_RUN_never_PASS(self):
        _, motion, _ = _check(_report(reduced=_walk(complete=False, stopped='the walk stopped at y 0 of 4000 (deadline)',
                                                    hidden_after_first_scroll=0, hidden_then_revealed=0)))
        self.assertEqual(motion['checks']['reduced_motion']['status'], 'NOT_RUN')
        self.assertIn('deadline', motion['checks']['reduced_motion']['detail'])
        self.assertEqual(motion['status'], 'NOT_RUN')

    def test_a_page_that_does_not_scroll_has_nothing_to_reveal(self):
        flat = _walk(scrollable=False, hidden_after_first_scroll=0, hidden_then_revealed=0, steps=0)
        _, motion, _ = _check(_report(desktop=flat, mobile=flat))
        self.assertEqual(motion['checks']['reveal']['status'], 'NOT_APPLICABLE')
        self.assertIn('fits the screen', motion['checks']['reveal']['detail'])
        self.assertEqual(motion['checks']['end_visible']['status'], 'PASS')
        self.assertEqual(motion['status'], 'PASS')

    def test_the_worker_refuses_a_wrong_flag_at_start_and_the_evidence_export_lists_it(self):
        import types
        from fake_modules import fake_modules
        from omni_prod import evidence_export, worker

        class Started(Exception):
            """The worker got past the flag check and started connecting to its queue."""
        redis = types.ModuleType('redis')
        redis.Redis = mock.MagicMock(**{'from_url.side_effect': Started})
        rq = types.ModuleType('rq')
        rq.Queue = rq.Worker = mock.MagicMock()
        with mock.patch.dict(os.environ, {VQ.MOTION_FLAG: 'enforce', 'OMNI_REDIS_URL': 'redis://127.0.0.1:1'}), \
                fake_modules({'redis': redis, 'rq': rq}), \
                mock.patch('omni_prod.secret_redaction.install_log_redaction'), \
                mock.patch('omni_prod.build_incidents.config_from_env'):
            with self.assertRaises(ValueError):
                worker.main()
            with mock.patch.dict(os.environ, {VQ.MOTION_FLAG: 'warn'}), self.assertRaises(Started):
                worker.main()                                                 # a right value goes on to the queue
        self.assertIn('OMNI_VISUAL_MOTION', evidence_export.NON_SECRET_FLAGS)

    def test_a_site_without_motion_says_which_files_were_read(self):
        _, motion, _ = _check(_report(), repository={'public/index.html': '<main></main>', 'public/app.js': 'data-reveal'})
        self.assertEqual(motion['status'], 'NOT_APPLICABLE')
        self.assertIn('no .html page', motion['reason'])

    def test_a_reveal_on_a_page_the_walk_did_not_open_is_NOT_RUN_not_NOT_APPLICABLE(self):
        """N-1 (the reviewer's p3): a site of pages where only about.html reveals; the walk opens "/" and finds none."""
        repo = {'public/index.html': '<main><h1>home</h1></main>',
                'public/about.html': '<main><section data-reveal class="section">team</section></main>'}
        home = _walk(reveal_elements=0, hidden_after_first_scroll=0, hidden_then_revealed=0)
        _, motion, calls = _check(_report(desktop=home, mobile=home, reduced=dict(home)), repository=repo)
        self.assertEqual(calls.count('visual-motion'), 1)
        for name in ('reveal', 'end_visible'):
            self.assertEqual(motion['checks'][name]['status'], 'NOT_RUN', name)
            self.assertIn('public/about.html', motion['checks'][name]['detail'])
        self.assertEqual((motion['status'], motion['walked']), ('NOT_RUN', '/'))
        flat = {'public/index.html': '<main><script src="assets/motion.js"></script></main>'}       # no page marks any
        _, motion, _ = _check(_report(desktop=home, mobile=home, reduced=dict(home)), repository=flat)
        self.assertEqual(motion['checks']['reveal']['status'], 'NOT_APPLICABLE')

    def test_reduced_motion_names_what_it_cannot_see_and_reads_gsaps_timeline(self):
        """N-3: document.getAnimations() does not see GSAP or rAF animation; gsap's own timeline is read instead."""
        _, motion, _ = _check(_report())
        self.assertTrue(any('requestAnimationFrame' in limit for limit in motion['limits']))
        quiet = _walk(hidden_after_first_scroll=0, hidden_then_revealed=0, gsap_tweens_max=0)
        _, motion, _ = _check(_report(reduced=quiet))
        self.assertEqual((motion['checks']['reduced_motion']['status'], motion['checks']['reduced_motion']['gsap_tweens']),
                         ('PASS', 0))
        tweening = dict(quiet, gsap_tweens_max=3)
        _, motion, _ = _check(_report(reduced=tweening))
        self.assertEqual(motion['checks']['reduced_motion']['status'], 'FAIL')
        self.assertIn('gsap_tweens', motion['checks']['reduced_motion']['detail'])


if __name__ == '__main__':
    unittest.main()
