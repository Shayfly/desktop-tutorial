"""PR #647 CI (tests-shard 2, test_m4_acceptance W): tests/test_continuation_stop.py did `import test_output_continuation`, which
works only when another module has already put tests/ on sys.path. The regression run loads modules by name in forked
workers, so the module failed to import whenever it was the first in its worker ("No module named 'test_output_continuation'").
Run alone, by name, as that run does, it must import."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ImportsWhenLoadedByName(unittest.TestCase):
    def test_test_continuation_stop_loads_alone(self):
        proc = subprocess.run([sys.executable, 'scripts/timed_unittest.py', '--deadline', '100', 'tests.test_continuation_stop'],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertNotIn('Failed to import', proc.stdout + proc.stderr)


if __name__ == '__main__':
    unittest.main()
