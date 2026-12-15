"""The worker host carries the build-rescue flag (PR #755, bld_590d9bc2): write-env.sh writes OMNI_BUILD_RESCUE=owner unless
WORKER_ENV sets it, the worker's compose entry passes it on with the code default (off) when the host has none, and the value
written is one the real pricing.build_rescue accepts, for the owner's account alone. The real infra/worker-host/write-env.sh
runs on a copy (tests/test_write_env_dedicated_secrets.run), as in tests/test_game_worker_host.py and
tests/test_turn_on_upgrades.py. Mutations: negative_controls/build_rescue_worker_host.json."""
import os
import re
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.test_write_env_dedicated_secrets import run, values

ROOT = Path(__file__).resolve().parents[1]
FLAG = 'OMNI_BUILD_RESCUE'


class TheWorkerHostCarriesTheRescueFlag(unittest.TestCase):
    def compose_worker_env(self):
        return yaml.safe_load((ROOT / 'infra/worker-host/docker-compose.yml').read_text(encoding='utf-8'))['services']['worker']['environment']

    def test_write_env_defaults_the_rescue_flag_to_owner(self):
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, FLAG), ['owner'])

    def test_an_explicit_value_from_the_operator_is_kept(self):
        code, out, dotenv = run(OMNI_BUILD_RESCUE='off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, FLAG), ['off'])
        code, out, dotenv = run(overrides='OMNI_BUILD_RESCUE=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, FLAG), ['off'])

    def test_the_worker_service_passes_the_flag_and_defaults_to_off(self):
        self.assertEqual(self.compose_worker_env()[FLAG], '${OMNI_BUILD_RESCUE:-off}')   # unset on the host = the code default

    def test_the_value_the_worker_ends_up_with_is_owner(self):
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        host = {k: v for k, v in (line.split('=', 1) for line in dotenv.splitlines() if '=' in line and not line.startswith('#'))}
        m = re.fullmatch(r'\$\{([A-Z0-9_]+):-(.*)\}', str(self.compose_worker_env()[FLAG]))
        self.assertIsNotNone(m)
        self.assertEqual(host.get(m.group(1)) or m.group(2), 'owner')

    def test_the_written_value_turns_the_rescue_on_for_the_owner_account_alone(self):
        """CLAUDE.md section 6: only the owner's account, never another; an unknown value raises (no silent default)."""
        from omni_prod import pricing
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        (written,) = values(dotenv, FLAG)
        with mock.patch.dict(os.environ, {FLAG: written}):
            self.assertTrue(pricing.build_rescue(pricing.OWNER_ACCOUNT_ID))
            for other in ('usr_someone_else', 'usr_0000000000000000', None, ''):
                self.assertFalse(pricing.build_rescue(other), other)
        with mock.patch.dict(os.environ, {FLAG: 'off'}):
            self.assertFalse(pricing.build_rescue(pricing.OWNER_ACCOUNT_ID))
        for bad in ('all', 'on', 'true', 'owners'):
            with mock.patch.dict(os.environ, {FLAG: bad}), self.assertRaises(ValueError, msg=bad):
                pricing.build_rescue(pricing.OWNER_ACCOUNT_ID)


if __name__ == '__main__':
    unittest.main()
