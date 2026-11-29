"""Warehouse 112 (owner 2026-11-16): no test file falls outside CI. Runs in ci-fast (test_ci_*). The real repository is
checked as it is (test_the_repository_is_covered), and a copy of it shows the check catches a new PostgreSQL file that no
job runs -- the exact way tests/test_company_loss_failed_build_pg.py went unrun (#404)."""
from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_VAR = 'M4D2_' + 'DATABASE_URL'   # split: this file itself must not read as needing PostgreSQL
spec = importlib.util.spec_from_file_location('ci_test_coverage', ROOT / 'scripts' / 'ci_test_coverage.py')
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def copy():
    tmp = Path(tempfile.mkdtemp())
    (tmp / '.github' / 'workflows').mkdir(parents=True)
    for src in (ROOT / '.github' / 'workflows').glob('*.yml'):    # every workflow: the browser jobs are checked too (warehouse 140)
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
        wf.write_text(wf.read_text().replace('matrix: {shard: [1, 2, 3, 4]}', 'matrix: {shard: [1, 2, 3]}'))
        self.assertIn('tests-shard no longer has the matrix', ' '.join(C.problems(self.root)))

    def test_a_commented_matrix_above_a_real_one_with_a_shard_less_does_not_count(self):
        # A comment that spells the right matrix must not satisfy the check while the real value lost a shard.
        wf = self.root / '.github' / 'workflows' / 'v24-ci.yml'
        text = wf.read_text().replace('matrix: {shard: [1, 2, 3, 4]}\n    steps:', '# matrix: {shard: [1, 2, 3, 4]}\n      matrix: {shard: [1, 2, 3]}\n    steps:', 1)
        self.assertIn('# matrix: {shard: [1, 2, 3, 4]}', text)
        wf.write_text(text)
        self.assertIn('tests-shard no longer has the matrix', ' '.join(C.problems(self.root)))

    def test_an_exclude_or_include_in_the_matrix_fails_closed(self):
        # `exclude: [{shard: 4}]` leaves `shard: [1, 2, 3, 4]` in place while shard 4 never runs.
        for extra in ('exclude: [{shard: 4}]', 'include: [{shard: 5}]'):
            with self.subTest(extra=extra):
                wf = self.root / '.github' / 'workflows' / 'v24-ci.yml'
                wf.write_text(wf.read_text().replace('matrix: {shard: [1, 2, 3, 4]}', 'matrix: {shard: [1, 2, 3, 4], %s}' % extra, 1))
                self.assertIn('tests-shard no longer has the matrix', ' '.join(C.problems(self.root)))


if __name__ == '__main__':
    unittest.main()


GATED = ("import os, unittest\nHAVE_BROWSER = bool(os.environ.get('OMNI_CHROMIUM'))\n\n"
         "@unittest.skipUnless(HAVE_BROWSER, 'needs Chromium')\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n")


class TheBrowserTestsRunSomewhere(unittest.TestCase):
    """Warehouse 140 (2026-11-29): tests/test_visual_qa.py skipped in v24-ci and was run by no browser job (it was named only
    in a comment). A test file that skips without Chromium must be run by a workflow that installs it, or be listed."""

    def setUp(self):
        self.root = copy()
        (self.root / 'tests' / 'test_new_visual.py').write_text(GATED)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_chromium_gated_file_no_browser_job_runs_fails(self):
        found = C.problems(self.root)
        self.assertEqual(len(found), 1, found)
        self.assertIn('tests/test_new_visual.py skips without Chromium', found[0])

    def test_naming_it_only_in_a_comment_does_not_run_it(self):
        wf = self.root / '.github' / 'workflows' / 'browser-python.yml'
        wf.write_text(wf.read_text(encoding='utf-8') + '\n          # tests/test_new_visual.py\n', encoding='utf-8')
        self.assertIn('tests/test_new_visual.py skips without Chromium', ' '.join(C.problems(self.root)))

    def test_a_pytest_line_of_a_browser_job_runs_it(self):
        wf = self.root / '.github' / 'workflows' / 'browser-python.yml'
        text = wf.read_text(encoding='utf-8').replace('--junitxml=visualqa.xml tests/test_visual_qa.py', '--junitxml=visualqa.xml tests/test_visual_qa.py tests/test_new_visual.py', 1)
        wf.write_text(text, encoding='utf-8')
        self.assertEqual(C.problems(self.root), [])

    def test_a_named_gap_with_a_reason_is_accepted(self):
        (self.root / 'tests' / 'browser_not_yet_run.txt').write_text(
            (ROOT / 'tests' / 'browser_not_yet_run.txt').read_text(encoding='utf-8')
            + 'tests/test_new_visual.py  # no job yet\n', encoding='utf-8')
        self.assertEqual(C.problems(self.root), [])

    def test_the_visual_qa_tests_are_run_by_a_browser_job_on_the_real_repository(self):
        self.assertIn('tests/test_visual_qa.py', C.browser_run_text(ROOT / '.github' / 'workflows'))
