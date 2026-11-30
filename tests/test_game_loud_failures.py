"""Two reviewer nits on the 2D game output (PR #570), CLAUDE.md section 3 (no silent defaults, flag off = main).

(a) worker_tasks.game_engine_for: OMNI_GAME_ART=provider with no image provider configured RAISES; it used to fall back to
    procedural art without a word.
(b) discovery.requirements_text: the "Output type v1:" line for a game prompt is written only while OMNI_OUTPUT_GAME is
    not `off`; with the flag off the approved prompt is byte for byte what main wrote."""
import os
import sys
import types
import unittest
from unittest import mock

from omni_prod import discovery as d
from omni_prod.intake.families import OUTPUT_TYPE_PREFIX, classify_family
from tests.fake_modules import fake_modules
from tests.test_output_profile_router import GAME, SITE

KEYS = ('OMNI_OUTPUT_GAME', 'OMNI_GAME_ART', 'OMNI_GOOGLE_IMAGE_MODEL')


def env(**kw):
    base = {k: v for k, v in os.environ.items() if k not in KEYS and not k.startswith('OMNI_IMAGE')}
    base.update(kw)
    return mock.patch.dict(os.environ, base, clear=True)


def no_pool():
    """game_engine_for reads the pool from investor_app; the provider is built from env alone, so a pool-less stand-in module
    keeps this test independent of fastapi."""
    return fake_modules({'omni_prod.investor_app': types.SimpleNamespace(_v28_pool=None)})


class FakeJobs:
    def get_request(self, build_id):
        return {'user_id': 'usr_x', 'build_contract': {'output_family': 'game'}}


class ProviderArtWithNoProviderIsLoud(unittest.TestCase):
    def test_no_provider_configured_raises_instead_of_procedural_art(self):
        from omni_prod.worker_tasks import game_engine_for
        with env(OMNI_OUTPUT_GAME='all', OMNI_GAME_ART='provider'), no_pool():
            with self.assertRaisesRegex(RuntimeError, 'no image provider is configured'):
                game_engine_for(FakeJobs(), 'bld_1', object(), gateway=None)

    def test_a_bad_art_mode_still_raises(self):
        from omni_prod.worker_tasks import game_engine_for
        with env(OMNI_OUTPUT_GAME='all', OMNI_GAME_ART='bogus'):
            with self.assertRaises(ValueError):
                game_engine_for(FakeJobs(), 'bld_1', object(), gateway=None)


class TheOutputTypeLineFollowsTheFlag(unittest.TestCase):
    def block(self, prompt):
        brief = d.start(prompt, d.GUIDED)
        return d.requirements_text(brief)

    def test_game_prompt_flag_off_has_no_output_type_line(self):
        self.assertEqual(classify_family(GAME), 'game')
        for value in ({}, {'OMNI_OUTPUT_GAME': 'off'}):
            with self.subTest(value), env(**value):
                self.assertNotIn(OUTPUT_TYPE_PREFIX.strip(), self.block(GAME))

    def test_game_prompt_flag_on_has_the_line(self):
        for mode in ('owner', 'all'):
            with self.subTest(mode), env(OMNI_OUTPUT_GAME=mode):
                self.assertIn(OUTPUT_TYPE_PREFIX.strip(), self.block(GAME))

    def test_a_site_never_has_the_line(self):
        for mode in ('off', 'all'):
            with self.subTest(mode), env(OMNI_OUTPUT_GAME=mode):
                self.assertNotIn(OUTPUT_TYPE_PREFIX.strip(), self.block(SITE))

    def test_a_mistyped_flag_raises_for_a_game_prompt(self):
        with env(OMNI_OUTPUT_GAME='bogus'):
            with self.assertRaises(ValueError):
                self.block(GAME)


if __name__ == '__main__':
    unittest.main()
