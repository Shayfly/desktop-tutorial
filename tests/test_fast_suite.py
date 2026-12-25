"""The fast suite never runs a file that needs packages this container lacks or that touches the environment
(the owner, 2026-11-15 22:50). The list is measured (tests/fast_suite.txt); this test refuses a list that drifted."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEAVY = re.compile(r'fastapi|psycopg|boto3|botocore|TestClient')
ENV = re.compile(r'os\.environ|setenv|getenv|subprocess|patch\.dict\(\s*os')


def listed() -> list[str]:
    lines = (ROOT / 'tests' / 'fast_suite.txt').read_text(encoding='utf-8').splitlines()
    return [l.strip() for l in lines if l.strip() and not l.lstrip().startswith('#')]


class TheFastSuite(unittest.TestCase):
    def test_it_lists_existing_test_files_once(self):
        files = listed()
        self.assertGreater(len(files), 0)
        self.assertEqual(len(files), len(set(files)))
        for f in files:
            self.assertTrue((ROOT / f).is_file(), f)
            self.assertRegex(f, r'^tests/(\w+/)?test_\w+\.py$')

    def test_no_file_needs_fastapi_psycopg_or_boto(self):
        bad = [f for f in listed() if HEAVY.search((ROOT / f).read_text(encoding='utf-8'))]
        self.assertEqual(bad, [], 'these need packages absent here; they belong to the full suite')

    def test_no_file_touches_the_environment(self):
        bad = [f for f in listed() if ENV.search((ROOT / f).read_text(encoding='utf-8'))]
        self.assertEqual(bad, [])

    def test_the_list_is_re_measured_when_the_suite_changed_by_100_files(self):
        head = (ROOT / 'tests' / 'fast_suite.txt').read_text(encoding='utf-8')
        measured = int(re.search(r'since this date \((\d+) here\)', head).group(1))
        now = len(list((ROOT / 'tests').glob('test_*.py'))) + len(list((ROOT / 'tests').glob('*/test_*.py')))
        # both ways (the owner, 23:43): 150 files deleted leaves the list "valid" while it covers less
        self.assertLess(abs(now - measured), 100,
                        f'{now} test files, measured at {measured}: re-measure tests/fast_suite.txt')

    def test_it_never_lists_itself_out_of_the_full_suite(self):
        self.assertNotIn('tests/test_fast_suite.py', listed())   # its own patterns spell the forbidden words


class TheScriptRunsTheListAndNothingElse(unittest.TestCase):
    """scripts/test_fast.sh itself, in a small tree: pytest gets the tests folder once and scripts/fast_suite_plugin.py keeps the listed files."""

    def run_it(self, names, files):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            shutil.copytree(ROOT / 'scripts', root / 'scripts', ignore=lambda folder, found: [n for n in found if n not in ('test_fast.sh', 'fast_suite_plugin.py', 'test_fast_slowest.py')])
            (root / 'tests' / 'deep').mkdir(parents=True)
            (root / 'tests' / 'fast_suite.txt').write_text('# a comment\n' + '\n'.join(names) + '\n', encoding='utf-8')
            for name, body in files.items():
                (root / name).write_text(body, encoding='utf-8')
            done = subprocess.run(['bash', str(root / 'scripts' / 'test_fast.sh')], capture_output=True, text=True, timeout=60)
            return done.returncode, done.stdout + done.stderr

    OK = 'def test_ok():\n    pass\n'
    BROKEN = 'raise RuntimeError("this file is not in the list")\n'

    def test_only_the_listed_files_run_in_every_folder(self):
        rc, out = self.run_it(['tests/test_a.py', 'tests/deep/test_b.py'],
                              {'tests/test_a.py': self.OK, 'tests/deep/test_b.py': self.OK, 'tests/test_other.py': self.BROKEN, 'tests/deep/test_other_b.py': self.BROKEN})
        self.assertEqual(rc, 0, out)
        self.assertIn('2 passed', out)
        self.assertIn('2 files, exit 0', out)

    def test_a_listed_file_that_is_missing_fails_and_is_named(self):
        rc, out = self.run_it(['tests/test_a.py', 'tests/test_gone.py'], {'tests/test_a.py': self.OK})
        self.assertEqual(rc, 4, out)
        self.assertIn('tests/test_gone.py does not exist', out)

    def test_a_listed_file_that_pytest_does_not_collect_fails_and_is_named(self):
        rc, out = self.run_it(['tests/test_a.py', 'tests/helper.py'], {'tests/test_a.py': self.OK, 'tests/helper.py': self.OK})
        self.assertEqual(rc, 4, out)
        self.assertIn('tests/helper.py is listed and was not collected', out)

    def test_a_failing_test_still_fails_the_suite(self):
        rc, out = self.run_it(['tests/test_a.py'], {'tests/test_a.py': 'def test_no():\n    assert False\n'})
        self.assertEqual(rc, 1, out)

    def test_a_test_that_imports_a_module_only_scripts_has_fails_as_it_does_in_the_full_suite(self):
        rc, out = self.run_it(['tests/test_a.py'], {'tests/test_a.py': 'import test_fast_slowest\n' + self.OK})
        self.assertEqual(rc, 2, out)
        self.assertIn("No module named 'test_fast_slowest'", out)

    def test_the_folder_is_walked_once(self):
        script = (ROOT / 'scripts' / 'test_fast.sh').read_text(encoding='utf-8')
        self.assertRegex(script, r'pytest -q -p no:cacheprovider -p scripts\.fast_suite_plugin --junitxml="\$report" tests\n')
        self.assertIn('LIMIT_MS=${TEST_FAST_LIMIT_MS:-30000}', script, 'the budget stays 30 s')


if __name__ == '__main__':
    unittest.main()
