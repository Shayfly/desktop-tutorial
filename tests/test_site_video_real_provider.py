"""The site's clip step on the REAL video path (review of #911, B2): game_video.make_clip, the Google provider and its journal are the product's own; only Google
answers from a local server (tests/test_google_video.py) and the clock is a simulated one that the polls move. A clip that never comes back must leave the
site with its picture inside the time the build has left, a stop must end the wait and buy nothing more, and a clip Google was asked for stays paid."""
from __future__ import annotations

import dataclasses
from decimal import Decimal
from types import SimpleNamespace

import pytest

from omni_prod import site_video as SV
from tests.test_google_video import ENV, Google, desk
from tests.test_site_video import hero_png, spend

pytestmark = pytest.mark.filterwarnings('ignore')


@pytest.fixture
def google():
    g = Google()
    yield g
    g.server.shutdown()
    g.server.server_close()


class Time:
    """A clock that only the studio's sleep moves."""

    def __init__(self):
        self.now, self.slept = 1000.0, 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.slept += seconds


def run(google, *, left=None, checkpoint=None, ratios=None):
    t = Time()
    studio = dataclasses.replace(desk(google, env=ENV), clock=t.clock, sleep=t.sleep)
    google.statuses = ['in_progress'] * 100000                       # Google never finishes
    extra = {}
    if left is not None:
        extra['time_left'] = lambda: left
    if checkpoint is not None:
        extra['build_checkpoint'] = checkpoint
    core = SimpleNamespace(site_route=SimpleNamespace(route='section_library'), **extra)
    sp = spend()
    files = SV.install(core, hero=(hero_png(), 'image/png', 1280, 720), spend=sp, studio_factory=lambda planner_usd: studio, build_id='b1',
                       planner_usd=Decimal('0'), env=ENV, clock=t.clock)
    return core, files, sp, t


def test_a_clip_that_never_comes_back_ends_inside_what_the_build_has_left(google):
    core, files, sp, t = run(google, left=SV.BUILD_RESERVE_SECONDS + 100)
    assert files == {} and len(google.paid()) == 1, 'the 9:16 clip is not asked after the 16:9 one failed'
    assert t.slept <= 100 + 15, f'the wait took {t.slept} simulated seconds of the 100 the build could spare'
    assert core.site_video['failed'] and core.site_video['clips'] == []
    assert sp['quoted'] > Decimal('0.0336'), 'a request that was sent stays counted as money'


def test_the_fixed_wait_is_the_limit_when_the_build_has_plenty_of_time(google):
    core, files, sp, t = run(google, left=10 ** 6)
    assert files == {} and len(google.paid()) == 1 and SV.TOTAL_WAIT_SECONDS - 15 <= t.slept <= SV.TOTAL_WAIT_SECONDS + 15, t.slept


def test_a_stop_during_the_wait_ends_it_and_buys_nothing_more(google):
    polls = []

    def checkpoint():
        if len([s for s in google.seen if s[0] == 'GET']) >= 2:
            polls.append(1)
            raise RuntimeError('stopped by the owner')
    core, files, sp, t = run(google, checkpoint=checkpoint)
    assert files == {} and len(google.paid()) == 1 and t.slept < 60 and polls, (t.slept, len(google.paid()))
    assert 'stopped' in str(core.site_video['failed']).lower()


def test_a_stop_before_anything_is_sent_asks_google_for_nothing(google):
    def checkpoint():
        raise RuntimeError('stopped by the owner')
    core, files, sp, t = run(google, checkpoint=checkpoint)
    assert files == {} and google.paid() == [] and sp['quoted'] == Decimal('0.0336')
