"""The Python checks that need a real Chromium run in CI (2026-11-21, the review of the content-document route): v24-ci
installs no Python playwright, so the section library's visual check and the content route's real-chain engine tests
skipped there, and the library's browser-only negative controls ran nowhere. browser-python runs them with a
bounded, retried Chromium install, fails on any skipped test, and runs the browser-only controls."""
import json
import pathlib
import re
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
BROWSER_ONLY = ('test_every_variant_in_every_direction_passes_every_gate_and_never_scrolls_sideways',
                'test_nothing_scrolls_sideways_in_any_direction_or_shape',
                'test_nothing_scrolls_sideways_on_a_phone_or_a_wide_screen',
                'test_round_two_holds_on_every_palette_at_phone_and_desktop_width',
                # caps-a 2 (2026-11-26): ItemMaxima renders the largest page in Chromium (skipTest without playwright)
                'test_the_largest_page_fits_every_width_and_stays_readable',
                # site-art PR3b: the same page with a picture on every service and step
                'test_the_largest_page_with_a_picture_on_every_service_and_step_fits_every_width',
                # site-art 40: the price list with a picture on every dish
                'test_the_largest_price_list_with_a_picture_on_every_dish_fits_every_width',
                'test_the_production_visual_check_finds_nothing_it_enforces_on_a_phone_or_a_desktop',
                'test_the_purged_page_is_pixel_identical_to_the_full_stylesheet',
                'test_the_render_check_sees_every_element_settled_after_300ms',
                'test_the_render_check_waits_for_animations_that_start_late',
                # site-structure (2026-12-01): the multi-page site in Chromium (menu sheet, every page, whole-page capture)
                'test_no_page_scrolls_sideways_and_the_production_visual_check_finds_nothing_it_enforces',
                'test_on_a_phone_the_menu_opens_as_a_sheet_that_fills_the_screen_and_leads_to_a_page',
                'test_the_menu_leads_to_every_page_and_marks_the_page_it_is_on',
                'test_the_whole_page_capture_returns_one_readable_sheet_per_page_of_the_site')


class TheBrowserJob(unittest.TestCase):
    def setUp(self):
        wf = yaml.safe_load((ROOT / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))
        self.events = wf.get('on') or wf.get(True)
        self.job = wf['jobs']['browser-python']
        self.steps = self.job['steps']

    def run_of(self, name):
        return next(s for s in self.steps if s.get('name') == name)

    def shards(self):
        return self.job['strategy']['matrix']['shard']

    def steps_of(self, k):
        """The steps shard k runs: those with no `matrix.shard` condition, and those whose condition names k."""
        out = []
        for step in self.steps:
            cond = str(step.get('if', ''))
            if 'matrix.shard' not in cond:
                out.append(step)
                continue
            self.assertRegex(cond, r'^(always\(\) && )?matrix\.shard == \d+$', cond)   # the only form the check understands
            if int(cond.rsplit('==', 1)[1]) == k:
                out.append(step)
        return out

    def test_it_runs_on_every_pull_request_within_the_ci_cost_limit(self):
        self.assertIn('pull_request', self.events)
        self.assertLessEqual(self.job['timeout-minutes'], 34)     # 20 until the library's 24 controls (2026-11-21), 27 until run 45982884969 (2026-11-27)
        install = self.run_of('Install Chromium (bounded attempts, retried)')
        # the last command, so its status is the step's; the script itself: tests/test_ci_playwright_install.py
        per_try = int(re.search(r'\nbash scripts/ci_install_chromium\.sh (\d+) "[^"]+" python -m playwright install --with-deps chromium\s*$', install['run']).group(1))
        self.assertLessEqual(per_try * 3 + 50, install['timeout-minutes'] * 60)
        for k in self.shards():       # 2026-11-30: the steps of ONE shard fit the cap (the shards are separate jobs)
            self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in self.steps_of(k)) + 1, self.job['timeout-minutes'])

    def test_the_browser_tests_run_and_none_may_be_skipped(self):
        tests = self.run_of('Browser tests')['run']
        self.assertIn('tests/test_section_library.py', tests)
        self.assertIn('tests/test_site_content_engine.py', tests)
        self.assertIn('tests/test_library_cookie_banner.py', tests)        # DECISIONS 14 b
        self.assertIn('tests/test_library_site_menu.py', tests)            # PR-5: the menu drawer in Chromium
        self.assertIn('tests/test_visual_qa.py', tests)                    # float_overlap's real-script tests (no skip allowed)
        self.assertIn('--junitxml=browser.xml', tests)
        guard = self.run_of('No test may be skipped')
        self.assertEqual(guard['if'], 'always() && matrix.shard == 1')       # on the shard that runs the tests
        self.assertEqual(self.run_of('Browser tests')['if'], 'matrix.shard == 1')
        # 2026-11-30: 208 s of its 240 on main with 4 vCPU; a 2-vCPU runner takes about twice that (#620 was cut at 4 minutes)
        self.assertGreaterEqual(self.run_of('Browser tests')['timeout-minutes'], 10)
        self.assertIn("sys.exit(1 if skipped or failed or not cases else 0)", guard['run'])

    def nc_runs(self, k):
        """[(spec, NC_SHARD, NC_SCOPE)] the negative-control steps of shard k run, in order."""
        out = []
        for step in self.steps_of(k):
            if not step.get('name', '').startswith('Negative controls (browser'):
                continue
            self.assertEqual(step['env']['NC_ENV'], 'browser')
            self.assertEqual(step['env']['NC_COSTS'], 'scripts/nc_browser_costs.json')
            for line in step['run'].splitlines():
                m = re.search(r'run_negative_controls\.py (\w+)', line)
                if m:
                    shard = step['env'].get('NC_SHARD') or (re.search(r'NC_SHARD=(\S+)', line) or [None, None])[1]
                    scope = (re.search(r'NC_SCOPE=(\w+)', line) or [None, None])[1]
                    out.append((m.group(1), shard, scope))
        return out

    def test_the_browser_only_controls_run_here(self):
        # 2026-11-30: four shards share the steps; every spec runs on exactly one shard, section_library in three parts
        self.assertEqual(self.shards(), [1, 2, 3, 4])
        self.assertFalse(self.job['strategy']['fail-fast'])
        self.assertEqual(set(self.job['strategy']), {'fail-fast', 'matrix'})
        self.assertEqual(set(self.job['strategy']['matrix']), {'shard'})           # no exclude, no include
        ran = sorted((x for k in self.shards() for x in self.nc_runs(k)), key=str)
        self.assertEqual(ran, sorted([
            ('section_library', '1/3', None), ('section_library', '2/3', None), ('section_library', '3/3', None),
            ('section_library_render', None, 'declared'),   # #1003: the render check's NC26 and NC27, on the shard with room
            ('design_critic_scroll', None, 'declared'),     # 2026-12-30: the critic's capture and claim controls (DS1-DS3)
            ('design_critic_scroll_pages', None, 'declared'),   # ... and those of sites of pages (DS9-11, DS16, DS20)
            ('library_cookie_banner', None, None),
            ('site_menu_drawer', None, 'declared'),        # PR-5 (2026-12-04): the menu drawer's 13 controls, all in Chromium
            ('typography_126_129', None, 'declared'),      # bundle 2 (warehouse 126): its 4 browser controls
            ('repair_converge_offscreen', None, 'declared'),   # #541: visual_qa's viewport and widening tests need Chromium
            ('hero_overlay_stacking', None, 'declared'),
            ('font_load_deterministic', None, 'declared'),
            ('site_crew_design', None, 'declared'),     # #737: GC-49..GC-51 mutate the browser check of the crew's page
            ('site_google_art', None, 'declared'),      # site art 5: the repair round places the item pictures again (SF1)
            ('float_overlap', None, 'declared')], key=str))     # 2026-12-13: FO1-FO10, FO15-FO20, FO23-FO26 and FO30-FO36 drive the floating-element scan in Chromium
        for k in self.shards():
            self.assertTrue(self.nc_runs(k), f'shard {k} runs no control')
            for step in self.steps_of(k):
                if step.get('name', '').startswith('Negative controls (browser'):
                    self.assertEqual(step['env']['NC_JOBS'], '2')               # free ports: the steps keep their 2 workers
                    self.assertNotIn('NC_JOBS=1 NC_SCOPE', step['run'])
                    if step['run'].count('run_negative_controls.py') > 1:      # one failing spec fails the step
                        self.assertIn('exit $(( ', step['run'])
        for step in self.steps:
            if step.get('name', '').startswith('Negative controls (browser'):
                self.assertEqual(step['if'].split(' && ')[0], 'always()')       # a red test step does not hide the controls
        for k in (1, 2, 3, 4):      # measured: 410 to 480 s of work on 2 vCPU in the slowest; the step limits keep a margin of 1.5
            nc_limit = sum(s['timeout-minutes'] for s in self.steps_of(k) if s.get('name', '').startswith('Negative controls (browser'))
            self.assertGreaterEqual(nc_limit, {1: 9, 2: 10, 3: 10, 4: 12}[k])

    def test_a_control_only_a_browser_test_can_catch_runs_only_where_the_browser_is(self):
        spec = json.loads((ROOT / 'tests/negative_controls/section_library.json').read_text(encoding='utf-8'))
        for control in spec['controls']:
            needs_browser = set(control['expect_failed']) <= set(BROWSER_ONLY)
            with self.subTest(control=control['id']):
                # a control that only a browser test can catch runs only where the browser is
                self.assertEqual(control.get('envs') == ['browser'], needs_browser)

    def test_the_render_check_controls_stand_in_a_spec_of_their_own(self):
        # #1003: in section_library.json they moved the cut of its three parts, and shard 4 ran past its 14 minutes twice
        def ids(name):
            return [c['id'] for c in json.loads((ROOT / 'tests/negative_controls' / name).read_text(encoding='utf-8'))['controls']]
        self.assertEqual(ids('section_library_render.json'), ['NC26', 'NC27'])
        self.assertEqual(set(ids('section_library.json')) & {'NC26', 'NC27'}, set())
        render = json.loads((ROOT / 'tests/negative_controls/section_library_render.json').read_text(encoding='utf-8'))
        for control in render['controls']:
            self.assertEqual(control['envs'], ['browser'])
            self.assertLessEqual(set(control['expect_failed']), set(BROWSER_ONLY))


if __name__ == '__main__':
    unittest.main()
