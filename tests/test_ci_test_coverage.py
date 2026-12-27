"""Warehouse 112 (owner 2026-11-16): no test file falls outside CI. Runs in ci-fast (test_ci_*). The real repository is
checked as it is (test_the_repository_is_covered), and a copy of it shows the check catches a new PostgreSQL file that no
job runs -- the exact way tests/test_company_loss_failed_build_pg.py went unrun (#404)."""
from __future__ import annotations

import importlib.util
import re
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PW_NAME = 'sync_' + 'playwright'   # split: this file itself must not read as a browser test
DB_VAR = 'M4D2_' + 'DATABASE_URL'   # split: this file itself must not read as needing PostgreSQL
spec = importlib.util.spec_from_file_location('ci_test_coverage', ROOT / 'scripts' / 'ci_test_coverage.py')
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def copy():
    tmp = Path(tempfile.mkdtemp())
    (tmp / '.github' / 'workflows').mkdir(parents=True)
    for src in (ROOT / '.github' / 'workflows').glob('*.yml'):   # every workflow: the browser rule reads them all
        shutil.copy(src, tmp / '.github' / 'workflows' / src.name)
    shutil.copytree(ROOT / 'tests', tmp / 'tests', ignore=shutil.ignore_patterns('__pycache__'))
    return tmp


class TheRepositoryIsCovered(unittest.TestCase):
    def test_the_repository_is_covered(self):
        self.assertEqual(C.problems(), [])


class TheCheckCatches(unittest.TestCase):
    def setUp(self):
        self.root = copy()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_new_postgres_file_no_job_runs_fails(self):
        (self.root / 'tests' / 'test_new_ledger_pg.py').write_text('import unittest\n')
        self.assertEqual(len(C.problems(self.root)), 1)
        self.assertIn('tests/test_new_ledger_pg.py needs PostgreSQL', C.problems(self.root)[0])

    def test_a_file_that_reads_the_database_variable_counts_too(self):
        (self.root / 'tests' / 'test_new_thing.py').write_text("import os\nURL = os.getenv('" + DB_VAR + "')\n")
        self.assertIn('tests/test_new_thing.py needs PostgreSQL', ' '.join(C.problems(self.root)))

    def test_a_named_gap_with_a_reason_is_accepted_and_without_one_raises(self):
        (self.root / 'tests' / 'test_new_ledger_pg.py').write_text('import unittest\n')
        nyr = self.root / 'tests' / 'pg_not_yet_run.txt'
        kept = nyr.read_text()                       # the repository's own waivers stay; the new line is added
        nyr.write_text(kept + 'tests/test_new_ledger_pg.py  # needs a fixture table not in the migrations yet\n')
        self.assertEqual(C.problems(self.root), [])
        nyr.write_text(kept + 'tests/test_new_ledger_pg.py\n')
        with self.assertRaises(ValueError):
            C.problems(self.root)

    def test_the_general_job_must_collect_everything(self):
        wf = self.root / '.github' / 'workflows' / 'v24-ci.yml'
        wf.write_text(wf.read_text().replace(C.GENERAL_RUN, 'python -m pytest -q tests/test_auth.py'))
        self.assertIn('general coverage is unknown', ' '.join(C.problems(self.root)))

    def test_a_shard_that_does_not_run_leaves_files_unrun(self):
        wf = self.root / '.github' / 'workflows' / 'v24-ci.yml'
        wf.write_text(wf.read_text().replace('matrix: {shard: [1, 2, 3, 4, 5, 6]}', 'matrix: {shard: [1, 2, 3, 4]}'))
        self.assertIn('tests-shard no longer has the matrix', ' '.join(C.problems(self.root)))

    def test_a_commented_matrix_above_a_real_one_with_a_shard_less_does_not_count(self):
        # A comment that spells the right matrix must not satisfy the check while the real value lost a shard.
        wf = self.root / '.github' / 'workflows' / 'v24-ci.yml'
        text = wf.read_text().replace('matrix: {shard: [1, 2, 3, 4, 5, 6]}\n    steps:', '# matrix: {shard: [1, 2, 3, 4, 5, 6]}\n      matrix: {shard: [1, 2, 3, 4]}\n    steps:', 1)
        self.assertIn('# matrix: {shard: [1, 2, 3, 4, 5, 6]}', text)
        wf.write_text(text)
        self.assertIn('tests-shard no longer has the matrix', ' '.join(C.problems(self.root)))

    def test_an_exclude_or_include_in_the_matrix_fails_closed(self):
        # `exclude: [{shard: 4}]` leaves `shard: [1, 2, 3, 4, 5]` in place while shard 4 never runs.
        for extra in ('exclude: [{shard: 4}]', 'include: [{shard: 6}]'):
            with self.subTest(extra=extra):
                wf = self.root / '.github' / 'workflows' / 'v24-ci.yml'
                wf.write_text(wf.read_text().replace('matrix: {shard: [1, 2, 3, 4, 5, 6]}', 'matrix: {shard: [1, 2, 3, 4, 5, 6], %s}' % extra, 1))
                self.assertIn('tests-shard no longer has the matrix', ' '.join(C.problems(self.root)))


class TheBrowserRule(unittest.TestCase):
    """#909 review (2026-12-22): a browser test file or a spec with a browser control that no workflow runs fails."""
    def setUp(self):
        self.root = copy()
        self.nyr = self.root / 'tests' / 'browser_not_yet_run.txt'

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_new_browser_test_file_no_workflow_runs_fails(self):
        (self.root / 'tests' / 'test_new_thing_browser.py').write_text('import unittest\n')
        found = C.browser_problems(self.root)
        self.assertEqual(len(found), 1)
        self.assertIn('tests/test_new_thing_browser.py needs a browser', found[0])

    def test_a_file_that_imports_playwright_counts_too(self):
        (self.root / 'tests' / 'test_new_thing.py').write_text('from playwright.sync_api import ' + PW_NAME + '\n')
        self.assertIn('tests/test_new_thing.py needs a browser', ' '.join(C.browser_problems(self.root)))

    def test_a_new_spec_with_a_browser_control_no_workflow_runs_fails(self):
        (self.root / 'tests' / 'negative_controls' / 'brand_new_spec.json').write_text(
            '{"controls": [{"id": "X1", "envs": ["browser"]}]}')
        found = C.browser_problems(self.root)
        self.assertEqual(len(found), 1)
        self.assertIn('brand_new_spec.json has a browser control', found[0])

    def test_a_spec_without_a_browser_control_is_not_asked_for(self):
        (self.root / 'tests' / 'negative_controls' / 'brand_new_spec.json').write_text('{"controls": [{"id": "X1"}]}')
        self.assertEqual(C.browser_problems(self.root), [])

    def test_a_spec_that_does_not_parse_fails_closed(self):
        (self.root / 'tests' / 'negative_controls' / 'brand_new_spec.json').write_text('{not json')
        self.assertEqual(len(C.browser_problems(self.root)), 1)

    def test_a_spec_named_only_inside_a_longer_word_does_not_count(self):
        # a spec name that is only the start or the end of a longer word is not the spec (the old bug: game_hero_preview
        # was found inside test_game_hero_preview_browser). game_free_poses is wired as a bare word on one line.
        wf = self.root / '.github' / 'workflows' / 'browser-python.yml'
        original = wf.read_text()
        for longer in ('xgame_free_poses', 'game_free_posesx'):
            text = re.sub(r'(?<![\w/])game_free_poses(?![\w.])', longer, original)
            self.assertNotEqual(text, original)
            wf.write_text(text)
            self.assertIn('game_free_poses.json has a browser control', ' '.join(C.browser_problems(self.root)), longer)

    def test_the_general_problems_list_carries_the_browser_rule(self):
        (self.root / 'tests' / 'test_new_thing_browser.py').write_text('import unittest\n')
        self.assertIn('test_new_thing_browser.py needs a browser', ' '.join(C.problems(self.root)))

    def test_a_prefix_the_runner_selects_by_covers_the_spec(self):
        # run_negative_controls.py reads every argument as a file-name prefix: `click_flow` runs click_flow_port_squatter.json
        # (main run 51257373011 ran it: 4/4). A spec that only a prefix of its name selects is covered.
        (self.root / 'tests' / 'negative_controls' / 'click_flow_brand_new.json').write_text('{"controls": [{"id": "X1", "envs": ["browser"]}]}')
        self.assertEqual(C.browser_problems(self.root), [])
        wf = self.root / '.github' / 'workflows' / 'browser-python.yml'
        wf.write_text(wf.read_text().replace('NC_SCOPE=declared python scripts/run_negative_controls.py click_flow\n',
                                             'NC_SCOPE=declared python scripts/run_negative_controls.py click_flows\n'))
        found = ' '.join(C.browser_problems(self.root))
        self.assertIn('click_flow_brand_new.json has a browser control', found)      # an argument longer than the name is no prefix of it
        self.assertIn('click_flow_port_squatter.json has a browser control', found)

    def test_only_the_arguments_of_a_browser_step_of_the_runner_count_as_prefixes(self):
        wf = self.root / '.github' / 'workflows'
        for f in wf.glob('*.yml'):
            f.unlink()
        (wf / 'one.yml').write_text('''name: one
env:
  NC_ENV: pg
jobs:
  a:
    steps:
      - run: python -m playwright install --with-deps chromium
      - run: echo python scripts/run_negative_controls.py echoed_spec
      - env: {NC_ENV: browser}
        run: python scripts/run_negative_controls.py env_spec1 env_spec2  # commented_spec
      - run: NC_ENV=browser NC_SCOPE=declared python scripts/run_negative_controls.py inline_spec; a=$?
      - run: python scripts/run_negative_controls.py workflow_env_pg_spec
      - env: {NC_ENV: browser}
        if: false
        run: python scripts/run_negative_controls.py off_spec
      - env: {NC_ENV: browser}
        run: |
          python scripts/run_negative_controls.py \\
            continued_spec
          python scripts/run_negative_controls.py block_spec  # commented_block
          echo tests/test_in_echo_browser.py
          python -m pytest -q tests/test_real_browser.py tests/test_two.py tests/test_node_id.py::TheClass::test_one --ignore tests/test_ignored_a.py --ignore=tests/test_ignored_b.py --deselect tests/test_deselected.py
          if true; then echo python scripts/run_negative_controls.py then_echo_spec; fi
  off:
    if: false
    steps:
      - run: python -m playwright install chromium
      - env: {NC_ENV: browser}
        run: python scripts/run_negative_controls.py off_job_spec; python -m pytest tests/test_off_job.py
  no_chromium:
    steps:
      - env: {NC_ENV: browser}
        run: python scripts/run_negative_controls.py no_chromium_spec; python -m pytest tests/test_no_chromium.py
''')
        files, prefixes = C.browser_runs(self.root)
        self.assertEqual(prefixes, {'env_spec1', 'env_spec2', 'inline_spec', 'continued_spec', 'block_spec'})
        self.assertEqual(files, {'tests/test_real_browser.py', 'tests/test_two.py', 'tests/test_node_id.py'})

    def test_a_spec_only_an_echo_or_a_pg_step_names_is_not_run(self):
        wf = self.root / '.github' / 'workflows' / 'browser-python.yml'
        text = wf.read_text()
        old = 'run: python scripts/run_negative_controls.py game_free_hud game_free_controls_look game_free_hud_line game_free_rotate_zoom game_free_poses'
        self.assertEqual(text.count(old), 1)
        self.assertEqual(C.browser_problems(self.root), [])
        for new in ('run: echo ' + old[5:], 'run: NC_ENV=pg ' + old[5:]):
            wf.write_text(text.replace(old, new))
            found = ' '.join(C.browser_problems(self.root))
            self.assertIn('game_free_poses.json has a browser control', found, new)
            self.assertIn('game_free_hud.json has a browser control', found, new)

    def test_a_file_that_looks_for_a_chromium_the_way_the_browser_tests_do_needs_a_browser(self):
        # #929 review: test_game_runtime.py, test_browser_probe.py and test_g_apple_render.py say `import playwright` and look for
        # the OMNI chromium variable or the browser flag flag, not the sync API, and ran in no job for that reason
        for name, body in (('test_new_a.py', 'try:\n    import ' + 'playwright  # noqa: F401\nexcept ImportError:\n    pass\n'),
                           ('test_new_b.py', "HAVE_" + "BROWSER = False\n"),
                           ('test_new_c.py', "import os\nX = os.environ.get('OMNI_" + "CHROMIUM')\n")):
            (self.root / 'tests' / name).write_text(body)
            self.assertIn(f'tests/{name} needs a browser', ' '.join(C.browser_problems(self.root)), name)
        (self.root / 'tests' / 'test_new_d.py').write_text('"""mentions playwright and Chromium in words only"""\n')
        self.assertNotIn('test_new_d.py', ' '.join(C.browser_problems(self.root)))

    def test_a_workflow_that_only_comments_the_file_does_not_run_it(self):
        wf = self.root / '.github' / 'workflows' / 'browser-python.yml'
        text = wf.read_text().replace(' tests/test_game_free_poses_browser.py', '')
        self.assertNotEqual(text, wf.read_text())
        wf.write_text(text + '\n# tests/test_game_free_poses_browser.py is said here only\n')
        self.assertIn('test_game_free_poses_browser.py needs a browser', ' '.join(C.browser_problems(self.root)))

    def test_a_named_gap_with_a_reason_is_accepted_and_without_one_raises(self):
        (self.root / 'tests' / 'test_new_thing_browser.py').write_text('import unittest\n')
        kept = self.nyr.read_text()
        self.nyr.write_text(kept + 'tests/test_new_thing_browser.py  # waiting for the browser job to be split\n')
        self.assertEqual(C.browser_problems(self.root), [])
        self.nyr.write_text(kept + 'tests/test_new_thing_browser.py\n')
        with self.assertRaises(ValueError):
            C.browser_problems(self.root)

    def test_a_stale_entry_fails(self):
        self.nyr.write_text(self.nyr.read_text() + 'tests/test_game_free_poses_browser.py  # run in a part now\n')
        self.assertIn('is run by a workflow and listed as not yet run', ' '.join(C.browser_problems(self.root)))
        self.nyr.write_text(self.nyr.read_text() + 'tests/test_gone_browser.py  # deleted\n')
        self.assertIn('names tests/test_gone_browser.py, which does not exist', ' '.join(C.browser_problems(self.root)))


if __name__ == '__main__':
    unittest.main()
