"""The worker host gets OMNI_SITE_FULL_PAGE=owner unless WORKER_ENV says otherwise (docs/design/site-engine.md section 11 item 2).

The real infra/worker-host/write-env.sh runs on a copy in a temporary directory (as in test_write_env_dedicated_secrets.py).
"""
import unittest

from tests.test_write_env_dedicated_secrets import run, values


class SiteFullPageDefault(unittest.TestCase):
    def test_absent_becomes_owner_and_the_code_accepts_it(self):
        from omni_prod import site_content as SC
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_SITE_FULL_PAGE'), ['owner'])
        self.assertIn('owner', SC.FULL_PAGE_MODES)

    def test_off_is_kept(self):
        code, out, dotenv = run(overrides='OMNI_SITE_FULL_PAGE=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_SITE_FULL_PAGE'), ['off'])


if __name__ == '__main__':
    unittest.main()
