"""The flags the owner turned on 2026-12-27 ("תחתום, תמזג, תפעיל את הכל"; "Venice ON with cap $3 per build for ALL video").

The real infra/worker-host/write-env.sh runs on a copy (tests/test_write_env_dedicated_secrets.run). Each new default is
written once, an operator's value wins, the written value is one the code accepts and it reaches the owner's account and no
other. The Venice video failures that could stop a build are held too. No live call, no spend.
"""
import unittest
from unittest import mock

import yaml

from tests.test_write_env_dedicated_secrets import HOST, run, values

DEFAULTS = {'OMNI_MEDIA_PROVIDER_VIDEO': 'venice_video', 'OMNI_BUSINESS_KIT': 'owner', 'OMNI_GAME_DRAWN_RETURN': 'owner',
            'OMNI_GAME_DEPTH': 'owner', 'OMNI_SITE_DESIGN_LANGUAGE': 'owner', 'OMNI_SKILL_CHECKS': 'report'}
OTHER_VALUE = {'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'}          # every other flag: off
OWNER, OTHER = 'usr_GCWlMxENgr9vpwph', 'usr_someone_else'
NO_KEY = 'title=video-provider::'


def written(**kw):
    code, out, dotenv = run(**kw)
    assert code == 0, out
    return out, dotenv


class TheDefaults(unittest.TestCase):
    def test_every_new_default_is_written_once(self):
        _out, dotenv = written()
        self.assertEqual({n: values(dotenv, n) for n in DEFAULTS}, {n: [v] for n, v in DEFAULTS.items()})

    def test_a_value_from_worker_env_or_from_the_overrides_wins(self):
        for name in DEFAULTS:
            own = OTHER_VALUE.get(name, 'off')
            with self.subTest(name=name, source='WORKER_ENV'):
                self.assertEqual(values(written(**{name: own})[1], name), [own])
            with self.subTest(name=name, source='WORKER_ENV_OVERRIDES'):
                self.assertEqual(values(written(overrides=f'{name}={own}')[1], name), [own])

    def test_compose_passes_them_to_the_worker_and_replaces_none(self):
        worker = yaml.safe_load((HOST / 'docker-compose.yml').read_text(encoding='utf-8'))['services']['worker']
        self.assertEqual(worker['env_file'], '.env')
        self.assertFalse(set(DEFAULTS) & set(worker['environment']))

    def test_each_written_value_reaches_the_owner_and_no_other_account(self):
        _out, dotenv = written()
        host = {n: values(dotenv, n)[0] for n in DEFAULTS}
        from omni_prod import business_kit, skill_checks
        from omni_prod.game_free import flag
        from omni_prod.site_content import crew_code_on, crew_on, design_language_mode
        with mock.patch.dict('os.environ', {**host, 'OMNI_SITE_CREW': 'owner', 'OMNI_SITE_CREW_CODE': 'owner'}):
            self.assertEqual((business_kit.enabled(OWNER), business_kit.enabled(OTHER), business_kit.enabled(None)), (True, False, False))
            self.assertEqual((skill_checks.mode(OWNER), skill_checks.mode(OTHER), skill_checks.mode(None)), ('report', 'off', 'off'))
            self.assertEqual((flag.drawn_return_enabled(True), flag.drawn_return_enabled(False)), (True, False))
            # the design language is read only where the crew is installed, and the crew is the owner's alone
            self.assertEqual(design_language_mode(), 'owner')
            self.assertEqual((crew_on(OWNER), crew_on(OTHER), crew_code_on(OWNER), crew_code_on(OTHER)), (True, False, True, False))
        # OMNI_GAME_DEPTH: its reader arrives with claude/game-depth-layers; its accepted values there are flag.MODES
        self.assertIn(host['OMNI_GAME_DEPTH'], flag.MODES)
        self.assertEqual(host['OMNI_GAME_DEPTH'], 'owner')

    def test_the_deploy_check_accepts_what_the_host_writes(self):
        _out, dotenv = written()
        from omni_prod import plan_flag_check
        with mock.patch.dict('os.environ', {'OMNI_BUSINESS_KIT': values(dotenv, 'OMNI_BUSINESS_KIT')[0]}), mock.patch('builtins.print') as said:
            self.assertEqual(plan_flag_check.main(), 0)
        self.assertIn("PASS OMNI_BUSINESS_KIT is owner: the owner's account only", said.call_args[0][0])


class VeniceCannotStopTheBuildSilently(unittest.TestCase):
    def test_a_host_without_the_venice_key_is_warned_at_the_deploy(self):
        self.assertIn(NO_KEY, written()[0])
        self.assertNotIn(NO_KEY, written(extra_env={'VENICE_API_KEY1': 'test-only-key'})[0])
        self.assertNotIn(NO_KEY, written(overrides='OMNI_MEDIA_PROVIDER_VIDEO=google_video')[0])
        self.assertNotIn(NO_KEY, written(overrides='OMNI_GAME_VIDEO=off')[0])

    def test_the_key_secret_reaches_the_env_file(self):
        _out, dotenv = written(extra_env={'VENICE_API_KEY1': 'test-only-key'})
        self.assertEqual(values(dotenv, 'VENICE_API_KEY1'), ['test-only-key'])


if __name__ == '__main__':
    unittest.main()
