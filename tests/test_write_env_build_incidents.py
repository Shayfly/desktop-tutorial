"""Owner decision 2026-11-29: build incidents are recorded only in our own system.

The real infra/worker-host/write-env.sh runs on a copy in a temporary directory (as in
test_write_env_dedicated_secrets.py). When WORKER_ENV does not set OMNI_BUILD_INCIDENTS the worker host gets
`record`; an explicit value is kept, and the code default in build_incidents.py (unset = off) is not touched.
"""
import unittest

from tests.test_write_env_dedicated_secrets import run, values


class BuildIncidentsDefault(unittest.TestCase):
    def test_absent_value_becomes_record(self):
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_BUILD_INCIDENTS'), ['record'])

    def test_explicit_value_is_kept(self):
        code, out, dotenv = run(OMNI_BUILD_INCIDENTS='off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_BUILD_INCIDENTS'), ['off'])

    def test_override_value_is_kept(self):
        code, out, dotenv = run(overrides='OMNI_BUILD_INCIDENTS=issue')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_BUILD_INCIDENTS'), ['issue'])

    def test_code_default_is_still_off(self):
        from omni_prod.build_incidents import config_from_env
        self.assertEqual(config_from_env({}).mode, 'off')


if __name__ == '__main__':
    unittest.main()
