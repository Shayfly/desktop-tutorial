"""#617 CI (tests-shard 3, job 141812390508): test_site_publish failed to import `site_publish_fixture` in the one-process
W run. The module only worked when another test module had put tests/ on sys.path first -- an order dependence that a
new test file moved (nothing in it touches sys.path). Real path: the same runner W uses (scripts/timed_unittest.py),
this module alone in a fresh process."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AloneInAFreshProcess(unittest.TestCase):
    def test_test_site_publish_imports_its_fixture_when_run_alone(self):
        done = subprocess.run([sys.executable, 'scripts/timed_unittest.py', '--deadline', '100', 'tests.test_site_publish'],
                              cwd=ROOT, capture_output=True, text=True, timeout=110)
        self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-800:])
        self.assertNotIn('ModuleNotFoundError', done.stdout + done.stderr)


if __name__ == '__main__':
    unittest.main()
