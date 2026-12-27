"""CI performance (2026-12-21): the high-volume jobs that install the Python requirements restore pip's download cache.
Without it every one of about 38 jobs per pull request downloads the same wheels again (13 s a job, median, from the
30-day baseline in docs/ops/ci-performance-baseline.md). The cache is keyed by the hash of the two requirements files."""
import pathlib
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
INSTALL = 'pip install -r requirements-production.txt -r requirements-test.txt'
FILES = ('v24-ci.yml', 'v11-overlay-ci.yml', 'intake-budget-pg.yml')


class PipCacheTests(unittest.TestCase):
    def test_every_setup_python_before_the_requirements_install_restores_the_pip_cache(self):
        seen = 0
        for name in FILES:
            wf = yaml.safe_load((ROOT / '.github/workflows' / name).read_text(encoding='utf-8'))
            for job_id, job in wf['jobs'].items():
                setup = None
                for step in job.get('steps', []):
                    if str(step.get('uses', '')).startswith('actions/setup-python@'):
                        setup = step
                    if INSTALL in str(step.get('run', '')):
                        seen += 1
                        with self.subTest(workflow=name, job=job_id):
                            self.assertIsNotNone(setup, 'no setup-python step before the install')
                            w = setup.get('with', {})
                            self.assertEqual(w.get('cache'), 'pip')
                            paths = str(w.get('cache-dependency-path', '')).split()
                            self.assertEqual(sorted(paths), ['requirements-production.txt', 'requirements-test.txt'])
        # 2026-12-21: eight, not seven. #845 split v11's `validate` into `validate-checks` and `validate-shard`, and both install.
        self.assertEqual(seen, 8, 'the eight installs of the three workflows are all covered')


if __name__ == '__main__':
    unittest.main()
