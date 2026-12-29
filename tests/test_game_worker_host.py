"""The worker host carries the game flag (follow-up of #570): write-env.sh writes OMNI_OUTPUT_GAME=owner unless WORKER_ENV sets it,
and (the owner 2026-12-14) OMNI_GAME_ART=owner: Google art for the owner's games only, every other account keeps the deterministic
art; the worker's compose entry passes both variables on and defaults to procedural when the host sets nothing.
Mutations: negative_controls/game_worker_host.json, negative_controls/game_art_google_transparent.json."""
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.test_write_env_dedicated_secrets import run, values

ROOT = Path(__file__).resolve().parents[1]


class TheWorkerHostCarriesTheFlag(unittest.TestCase):
    def compose_worker_env(self):
        return yaml.safe_load((ROOT / 'infra/worker-host/docker-compose.yml').read_text(encoding='utf-8'))['services']['worker']['environment']

    def test_write_env_defaults_the_game_flag_and_the_art_to_owner(self):
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_OUTPUT_GAME'), ['owner'])
        self.assertEqual(values(dotenv, 'OMNI_GAME_ART'), ['owner'])     # provider art for the owner's account only, never `provider`
        self.assertEqual(values(dotenv, 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL'), ['gemini-nano-banana-3'])
        self.assertEqual(values(dotenv, 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD'), ['0.0336'])

    def test_write_env_turns_the_free_game_studio_on_for_the_owner_only(self):
        # The owner 2026-12-15: OMNI_GAME_FREE=owner (never `all`: the code has none and raises on it); WORKER_ENV wins, `off` reverts.
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_FREE'), ['owner'])
        from omni_prod.game_free.flag import free_enabled
        env = {'OMNI_GAME_FREE': values(dotenv, 'OMNI_GAME_FREE')[0]}
        self.assertTrue(free_enabled('usr_GCWlMxENgr9vpwph', env))
        self.assertFalse(free_enabled('usr_someone_else', env))
        code, out, dotenv = run(overrides='OMNI_GAME_FREE=off')
        self.assertEqual(values(dotenv, 'OMNI_GAME_FREE'), ['off'])
        code, out, dotenv = run(OMNI_GAME_FREE='off')
        self.assertEqual(values(dotenv, 'OMNI_GAME_FREE'), ['off'])

    def test_write_env_turns_the_free_studio_art_on_for_the_owner_only(self):
        # The owner 2026-12-16: OMNI_GAME_FREE_ART=owner (the code default is off); WORKER_ENV wins, `off` reverts.
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_FREE_ART'), ['owner'])
        from omni_prod.game_studio_art import art_enabled
        env = {'OMNI_GAME_FREE_ART': values(dotenv, 'OMNI_GAME_FREE_ART')[0]}
        self.assertTrue(art_enabled('usr_GCWlMxENgr9vpwph', env))
        self.assertFalse(art_enabled('usr_someone_else', env))
        code, out, dotenv = run(overrides='OMNI_GAME_FREE_ART=off')
        self.assertEqual(values(dotenv, 'OMNI_GAME_FREE_ART'), ['off'])

    def test_write_env_turns_the_change_of_a_built_game_on_for_the_owner_only(self):
        # The owner 2026-12-22 ("אז תפרוס כל מה שאתה יכול שנוכל להתקדם"): OMNI_GAME_FREE_EDIT=owner; WORKER_ENV wins, `off` reverts; compose does not override it.
        from omni_prod.game_free.flag import edit_enabled
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_FREE_EDIT'), ['owner'])
        env = {'OMNI_GAME_FREE_EDIT': values(dotenv, 'OMNI_GAME_FREE_EDIT')[0]}
        self.assertTrue(edit_enabled('usr_GCWlMxENgr9vpwph', env))
        self.assertFalse(edit_enabled('usr_someone_else', env))
        code, out, dotenv = run(overrides='OMNI_GAME_FREE_EDIT=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_FREE_EDIT'), ['off'])
        self.assertNotIn('OMNI_GAME_FREE_EDIT', self.compose_worker_env())

    def test_write_env_turns_the_playtest_on_for_the_owner_only(self):
        # The owner 2026-12-22: OMNI_GAME_PLAYTEST=owner, after #895 (a pass that hangs cannot cost the build); WORKER_ENV wins, `off` reverts; compose does not override it.
        from omni_prod.game_free.flag import playtest_mode
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PLAYTEST'), ['owner'])
        self.assertEqual(playtest_mode({'OMNI_GAME_PLAYTEST': values(dotenv, 'OMNI_GAME_PLAYTEST')[0]}), 'owner')
        code, out, dotenv = run(overrides='OMNI_GAME_PLAYTEST=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PLAYTEST'), ['off'])
        self.assertNotIn('OMNI_GAME_PLAYTEST', self.compose_worker_env())

    def test_write_env_turns_the_animation_sheets_on_where_the_art_is_the_owners(self):
        # The owner 2026-12-22, after #896: OMNI_GAME_SHEETS=on; the sheets run only where the art runs, and the art is OMNI_GAME_FREE_ART=owner. WORKER_ENV wins, `off` reverts.
        from omni_prod.game_studio_art import art_enabled, sheets_mode
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_SHEETS'), ['on'])
        env = {'OMNI_GAME_SHEETS': values(dotenv, 'OMNI_GAME_SHEETS')[0], 'OMNI_GAME_FREE_ART': 'owner'}       # the art's own value has its own test above
        self.assertEqual(sheets_mode(env), 'on')
        self.assertEqual((art_enabled('usr_GCWlMxENgr9vpwph', env), art_enabled('usr_someone_else', env)), (True, False))
        code, out, dotenv = run(overrides='OMNI_GAME_SHEETS=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_SHEETS'), ['off'])
        self.assertNotIn('OMNI_GAME_SHEETS', self.compose_worker_env())

    def test_write_env_turns_the_picture_reviewer_on_for_the_owner_only(self):
        # The owner 2026-12-21 (0.30 USD a build) and 2026-12-22, after #900: OMNI_GAME_PLAYTEST_REVIEW=owner; it needs the playtest too. WORKER_ENV wins, `off` reverts.
        from omni_prod.game_free.flag import playtest_review_enabled
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PLAYTEST_REVIEW'), ['owner'])
        env = {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': values(dotenv, 'OMNI_GAME_PLAYTEST_REVIEW')[0]}       # the playtest's own value has its own test above
        self.assertEqual((playtest_review_enabled(True, env), playtest_review_enabled(False, env)), (True, False))
        code, out, dotenv = run(overrides='OMNI_GAME_PLAYTEST_REVIEW=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PLAYTEST_REVIEW'), ['off'])
        self.assertNotIn('OMNI_GAME_PLAYTEST_REVIEW', self.compose_worker_env())

    def test_write_env_turns_the_reviewers_returns_on_for_the_owner_only(self):
        # The owner 2026-12-23, after #914: OMNI_GAME_PLAYTEST_RETURNS=owner; it needs the playtest and the reviewer too. WORKER_ENV wins, `off` reverts.
        from omni_prod.game_free.flag import playtest_returns_enabled
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PLAYTEST_RETURNS'), ['owner'])
        env = {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner',       # the values of these two have their own tests above
               'OMNI_GAME_PLAYTEST_RETURNS': values(dotenv, 'OMNI_GAME_PLAYTEST_RETURNS')[0]}
        self.assertEqual((playtest_returns_enabled(True, env), playtest_returns_enabled(False, env)), (True, False))
        code, out, dotenv = run(overrides='OMNI_GAME_PLAYTEST_RETURNS=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PLAYTEST_RETURNS'), ['off'])
        self.assertNotIn('OMNI_GAME_PLAYTEST_RETURNS', self.compose_worker_env())

    def test_write_env_turns_the_brief_judge_on_for_the_owner_only(self):
        # The owner 2026-12-28: report only, his account only. WORKER_ENV wins, `off` reverts; compose does not override it.
        from omni_prod.brief_judge import enabled
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_BRIEF_JUDGE'), ['owner'])
        env = {'OMNI_BRIEF_JUDGE': values(dotenv, 'OMNI_BRIEF_JUDGE')[0]}
        self.assertEqual((enabled('usr_GCWlMxENgr9vpwph', env), enabled('usr_someone_else', env)), (True, False))
        code, out, dotenv = run(overrides='OMNI_BRIEF_JUDGE=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_BRIEF_JUDGE'), ['off'])
        self.assertNotIn('OMNI_BRIEF_JUDGE', self.compose_worker_env())

    def test_write_env_turns_phone_play_on_for_the_owner_only(self):
        # The owner 2026-12-23: a stick at the left, played sideways. WORKER_ENV wins, `off` reverts; compose does not override it.
        from omni_prod.game_free.flag import phone_play_enabled
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PHONE_PLAY'), ['owner'])
        env = {'OMNI_GAME_PHONE_PLAY': values(dotenv, 'OMNI_GAME_PHONE_PLAY')[0]}
        self.assertEqual((phone_play_enabled(True, env), phone_play_enabled(False, env)), (True, False))
        code, out, dotenv = run(overrides='OMNI_GAME_PHONE_PLAY=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_PHONE_PLAY'), ['off'])
        self.assertNotIn('OMNI_GAME_PHONE_PLAY', self.compose_worker_env())

    def test_write_env_turns_the_code_writers_tools_on_for_the_owner_only(self):
        # The owner 2026-12-23: OMNI_CODEGEN_TOOLS=owner (the code default is off); WORKER_ENV wins, `off` reverts; compose does not override it.
        from omni_prod.pricing import codegen_tools
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_CODEGEN_TOOLS'), ['owner'])
        with mock.patch.dict('os.environ', {'OMNI_CODEGEN_TOOLS': values(dotenv, 'OMNI_CODEGEN_TOOLS')[0]}):
            self.assertEqual((codegen_tools('usr_GCWlMxENgr9vpwph'), codegen_tools('usr_someone_else')), (True, False))
        code, out, dotenv = run(overrides='OMNI_CODEGEN_TOOLS=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_CODEGEN_TOOLS'), ['off'])
        self.assertNotIn('OMNI_CODEGEN_TOOLS', self.compose_worker_env())

    def test_write_env_turns_the_site_motion_pack_on_for_the_owner_only(self):
        # The owner 2026-12-22: OMNI_SITE_MOTION=owner (the code default is off); WORKER_ENV wins, `off` reverts; compose does not override it.
        from omni_prod.site_motion import site_motion_enabled
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_SITE_MOTION'), ['owner'])
        env = {'OMNI_SITE_MOTION': values(dotenv, 'OMNI_SITE_MOTION')[0]}
        self.assertTrue(site_motion_enabled('usr_GCWlMxENgr9vpwph', env))
        self.assertFalse(site_motion_enabled('usr_someone_else', env))
        code, out, dotenv = run(overrides='OMNI_SITE_MOTION=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_SITE_MOTION'), ['off'])
        self.assertNotIn('OMNI_SITE_MOTION', self.compose_worker_env())

    def test_write_env_turns_the_site_video_on_for_the_owner_only(self):
        # The owner 2026-12-23: OMNI_SITE_VIDEO=owner (the code default is off); WORKER_ENV wins, `off` reverts; the commercial-use declaration is not written here.
        from omni_prod.site_video import site_video_enabled
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_SITE_VIDEO'), ['owner'])
        self.assertEqual(values(dotenv, 'OMNI_MEDIA_PROVIDER_VIDEO'), ['google_video'], 'one line, written for the game video and used by the site video')
        self.assertEqual(values(dotenv, 'OMNI_GOOGLE_VIDEO_COMMERCIAL_USE'), [])
        env = {'OMNI_SITE_VIDEO': 'owner'}
        self.assertTrue(site_video_enabled('usr_GCWlMxENgr9vpwph', env))
        self.assertFalse(site_video_enabled('usr_someone_else', env))
        code, out, dotenv = run(overrides='OMNI_SITE_VIDEO=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_SITE_VIDEO'), ['off'])
        self.assertNotIn('OMNI_SITE_VIDEO', self.compose_worker_env())

    def test_write_env_turns_the_picture_reading_on_for_the_owner_only(self):
        # The owner 2026-12-19: OMNI_IMAGE_READING=on (the code default is off); WORKER_ENV wins, `off` reverts.
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_IMAGE_READING'), ['on'])
        import os
        from unittest import mock
        from omni_prod.image_reading import allowed
        with mock.patch.dict(os.environ, {'OMNI_IMAGE_READING': values(dotenv, 'OMNI_IMAGE_READING')[0]}):
            self.assertTrue(allowed('usr_GCWlMxENgr9vpwph'))
            self.assertFalse(allowed('usr_someone_else'))
        code, out, dotenv = run(overrides='OMNI_IMAGE_READING=off')
        self.assertEqual(values(dotenv, 'OMNI_IMAGE_READING'), ['off'])

    def test_write_env_carries_every_name_the_hero_preview_path_reads_on_the_worker(self):
        # The hero path (#805): the flags of the free studio and its art, and the Google image connector's own names; the key is a secret, not here.
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        # (the three flags have their own tests above; this one is the connector's names)
        for name, want in (('OMNI_GOOGLE_IMAGE_MODEL', 'gemini-nano-banana-2.1'), ('OMNI_GOOGLE_IMAGE_MAXIMUM_USD', '0.0336'),
                           ('OMNI_GOOGLE_IMAGE_PRICE_SOURCE', 'https://ai.google.dev/gemini-api/docs/pricing')):
            self.assertEqual(values(dotenv, name), [want], name)
        self.assertEqual(values(dotenv, 'GEMINI_API_KEY'), [])           # never defaulted: a secret

    def test_an_explicit_art_value_from_the_operator_is_kept(self):
        code, out, dotenv = run(overrides='OMNI_GAME_ART=procedural')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_ART'), ['procedural'])

    def test_an_explicit_value_from_the_operator_is_kept(self):
        code, out, dotenv = run(OMNI_OUTPUT_GAME='off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_OUTPUT_GAME'), ['off'])
        code, out, dotenv = run(overrides='OMNI_OUTPUT_GAME=all')
        self.assertEqual(values(dotenv, 'OMNI_OUTPUT_GAME'), ['all'])

    def test_the_worker_service_passes_both_variables_and_defaults_to_no_widening(self):
        worker = self.compose_worker_env()
        self.assertEqual(worker['OMNI_OUTPUT_GAME'], '${OMNI_OUTPUT_GAME:-off}')     # unset on the host = the code default
        self.assertEqual(worker['OMNI_GAME_ART'], '${OMNI_GAME_ART:-procedural}')    # never provider art by default

    def test_the_value_the_worker_ends_up_with_is_owner_and_owner(self):
        import re
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        host = {k: v for k, v in (line.split('=', 1) for line in dotenv.splitlines() if '=' in line and not line.startswith('#'))}
        resolved = {}
        for key in ('OMNI_OUTPUT_GAME', 'OMNI_GAME_ART'):
            m = re.fullmatch(r'\$\{([A-Z0-9_]+):-(.*)\}', str(self.compose_worker_env()[key]))
            resolved[key] = host.get(m.group(1)) or m.group(2)
        self.assertEqual(resolved, {'OMNI_OUTPUT_GAME': 'owner', 'OMNI_GAME_ART': 'owner'})


if __name__ == '__main__':
    unittest.main()
