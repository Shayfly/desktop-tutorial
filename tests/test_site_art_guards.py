"""The money guards of the site's pictures, each through the real worker (the World of test_site_art_plan): three unknown outcomes,
the time budget, a resume, a spend or a kept brief that cannot be read, and too few pictures. No network, no database, no paid call."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import os
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

from test_site_art_plan import H, SA, World, brief2, core_of, text_of  # noqa: E402

from omni_prod import build_announcement as BA  # noqa: E402

APP = Path(__file__).resolve().parents[1] / 'omni_prod' / 'assets' / 'app.js'


def one_at_a_time(**more):
    return mock.patch.dict(SA.EngineArt.__init__.__kwdefaults__, {'workers': 1, **more})


def failing_after(world, n, error):
    def fail(body):
        if len(world.transport.bodies) > n:
            raise error
    world.transport.fail = fail


class TheGuards(unittest.TestCase):
    def test_three_unknown_outcomes_in_a_row_stop_the_asking(self):
        world = World()
        failing_after(world, 2, TimeoutError('no answer'))          # the hero and the logo arrive; then silence
        with one_at_a_time():
            _, engine, _ = world.run(raises=SA.SiteArtTooFew)
        self.assertEqual(len(world.transport.bodies), 5)
        self.assertNotIn('generator', world.log)

    def test_no_picture_is_asked_once_the_time_budget_is_used(self):
        world = World()
        later = lambda: 1000.0 if len(world.transport.bodies) >= 2 else 0.0                # noqa: E731 -- past the 600 s budget
        with one_at_a_time(), mock.patch.dict(SA.install.__kwdefaults__, {'clock': later}):
            world.run(raises=SA.SiteArtTooFew)
        self.assertEqual(len(world.transport.bodies), 2)

    def test_a_resumed_build_asks_for_no_picture_even_a_missing_one(self):
        world = World()
        failing_after(world, 29, urllib.error.HTTPError('u', 400, 'refused', {}, io.BytesIO(b'{}')))   # one picture of thirty is missing
        with one_at_a_time():
            _, first, outcome = world.run()
        self.assertEqual(outcome, 'ready')
        asked = len(world.transport.bodies)
        world.transport.fail = lambda body: None
        checkpoint = H.spec_checkpoint(first, world.store, source='bld_1')
        world.run(resume_from=(world.store, checkpoint))
        self.assertEqual(len(world.transport.bodies), asked)

    def test_a_spend_that_cannot_be_read_asks_for_nothing(self):
        world = World()
        with mock.patch.object(SA, 'earlier_requests', side_effect=RuntimeError('the journal is down')):
            world.run(raises=SA.SiteArtHeroFailed)
        self.assertEqual(world.transport.bodies, [])

    def test_a_kept_brief_that_cannot_be_read_stops_before_a_second_plan(self):
        world = World()
        real = world.store.get_bytes

        def broken(key, *a, **kw):
            if SA.ENGINE_BRIEF_FILE in str(key):
                raise OSError('the store is down')
            return real(key, *a, **kw)
        with mock.patch.object(world.store, 'get_bytes', broken):
            world.run(raises=SA.SiteArtError)
        self.assertNotIn('director', world.log)
        self.assertEqual(world.transport.bodies, [])


class TooFewPictures(unittest.TestCase):
    def stopped(self):
        world = World()
        failing_after(world, 3, urllib.error.HTTPError('u', 400, 'refused', {}, io.BytesIO(b'{}')))
        with one_at_a_time():
            h, engine, _ = world.run(raises=SA.SiteArtTooFew)
        return world, h, engine

    def test_more_than_half_missing_stops_before_the_writer_and_says_what_was_bought(self):
        world, h, engine = self.stopped()
        self.assertNotIn('generator', world.log)
        report = core_of(engine).site_art
        self.assertEqual((report['planned'], report['delivered'], len(report['bought'])), (30, 3, 3))
        self.assertGreater(float(report['cost']['build_upper_bound_usd']), 0)
        said = BA.message_for(build_id='b', error_code='capability_gate_failed', billing='released', lang='he', resume_available=True,
                              keeps_pictures=True, bought=BA._bought({'site_art': json.loads(json.dumps(report, default=str))}))
        self.assertIn(f"נקנו תמונות: 3, בעלות של עד {report['cost']['build_upper_bound_usd']} דולר", said['content'])

    def test_trying_again_asks_only_for_the_missing_ones(self):
        world, _, _ = self.stopped()
        before = len(world.transport.bodies)
        world.transport.fail = lambda body: None
        world.run()
        self.assertEqual(len(world.transport.bodies) - before, 27)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_the_ready_screen_says_how_many_arrived(self):
        source = APP.read_text(encoding='utf-8')
        start = source.index('function pictureCountLines')
        body = source[start:source.index('\n}\n', start) + 2]
        script = ('const t = () => "{k}/{n}";\n' + body + '\nconsole.log(JSON.stringify([pictureCountLines({capabilities: {site_art: '
                  '{planned: 30, delivered: 28}}}), pictureCountLines({capabilities: {site_art: {planned: 30, delivered: 30}}}), '
                  'pictureCountLines({})]))')
        out = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [['28/30'], [], []])
        self.assertIn('pictureCountLines(b.evidence)', source)


if __name__ == '__main__':
    unittest.main()
