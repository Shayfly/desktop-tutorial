"""The video step inside the time and the stop of the build (release review of #905 at 8b78b6a2, V2 and V3). The real engine, the real BuildControl of the
owner's staged build, the real video provider, journal and make_clip against the local server of tests/test_google_video.py. Only the clock is simulated:
a model step, a check round and a wait for Google move it, so 90 minutes run in seconds. No Google call, no money. Mutations:
tests/negative_controls/game_free_motion.json."""
import concurrent.futures
import dataclasses
import time
from types import SimpleNamespace

import pytest

from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod import game_video as GV
from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
from omni_prod.build_control import BuildCancelled, BuildControl, install
from omni_prod.game_free import builder as B
from omni_prod.queueing import OWNER_BUILD_CEILING_SECONDS
from tests.test_game_free_limits import MINIMAL
from tests.test_game_free_sprites import SPRITES, Transport, answer, provider
from tests.test_game_motion import FakeVideo, art_of, mp4_of, walking
from tests.test_google_video import Durable, desk, google  # noqa: F401 -- `google` is the fixture: the local server that answers as Google does

CHECKS_S = 180          # one round of checks in the simulation


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.patience = 0.05          # real seconds a wait is given before the simulated time passes

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    """The video step's clock: a wait that brings nothing back moves it by the time that was waited."""
    now, real = Clock(), concurrent.futures.wait

    def waiting(fs, timeout=None, return_when=concurrent.futures.ALL_COMPLETED):
        done, late = real(fs, timeout=None if timeout is None else min(timeout, now.patience), return_when=return_when)
        if not done and timeout is not None:
            now.t += timeout
        return done, late
    monkeypatch.setattr(concurrent.futures, 'wait', waiting)
    monkeypatch.setattr(GM, 'time', SimpleNamespace(monotonic=now))
    return now


def studio_of(google, clock, journal):
    google.video = mp4_of(walking())
    return dataclasses.replace(desk(google, inner=journal), clock=clock, sleep=lambda s: time.sleep(0.002))


HANGING = ['in_progress'] * 10 ** 6


class Jobs:
    """The build's row: the stop flag and the live log."""

    def __init__(self):
        self.stop = False

    def checkpoint(self, build_id):
        return self.stop

    def add_event(self, *a):
        pass


class Model:
    """The routed gateway: before_call and time_left are set by build_control.install; every answer takes `seconds` and changes the code."""
    before_call = time_left = on_progress = on_build_stop = None

    def __init__(self, clock, seconds, during=lambda: None):
        self.clock, self.seconds, self.during, self.calls = clock, seconds, during, 0

    def complete_json(self, **kw):
        self.before_call('codegen')
        self.calls += 1
        self.clock.t += self.seconds
        if self.on_progress:
            self.on_progress()          # a real answer streams: every byte of it is progress
        self.during()
        return answer(code=MINIMAL + f'\n// version {self.calls}')


class AlwaysFails:
    def __init__(self, clock):
        self.clock, self.rounds = clock, 0

    def execute(self, *, repository, spec):
        self.clock.t += CHECKS_S
        self.rounds += 1
        said = f'check round {self.rounds} failed'
        return ExecutionReport(False, (AcceptanceFailure(f'A{self.rounds}', said, ''),), said, 0)


def owner_build(clock, model, studio, checks):
    """A free game as the worker builds it for the owner's staged build."""
    jobs = Jobs()
    plan = GA.ArtPlan(provider(Transport()), lambda x: x, video=studio)
    engine = B.free_game_engine(model, build_id='b1', verification=lambda attach: checks, art_plan=plan, max_repair_rounds=6)
    control = BuildControl.owner_staged(jobs, 'b1', clock=clock)
    install(engine, model, control)
    return engine, control, jobs


def bought(google):
    return [p[2]['input'] for p in google.paid()]


@pytest.mark.parametrize('minutes', [10, 15])
def test_a_provider_that_never_answers_leaves_the_build_inside_its_90_minutes_and_pays_once(google, clock, minutes):
    """The reviewer's table: every check fails and Google never finishes a clip. One video time for the whole build, not one per round."""
    google.statuses, journal = list(HANGING), Durable()
    studio, checks = studio_of(google, clock, journal), AlwaysFails(clock)
    model = Model(clock, minutes * 60)
    engine, control, _ = owner_build(clock, model, studio, checks)
    result = engine.build('a space courier game')                                    # no BuildDeadline: the game is delivered
    assert control.elapsed() < OWNER_BUILD_CEILING_SECONDS and model.calls >= 3 and checks.rounds >= 3, (control.elapsed(), model.calls)
    files = set(result.repository)
    assert {'game.js', 'index.html', 'assets/148ai-sprite-pilot.png'} <= files and not any('148ai-motion' in p for p in files)
    paid = bought(google)
    assert 0 < len(paid) <= 3 and all(paid.count(p) == 1 for p in paid), len(paid)          # the three in flight, once each: nothing was asked again
    art = engine.game_state.art
    assert art.video_seconds <= 1800 + GM.PROGRESS_EVERY_S


def test_an_ordinary_game_of_42_clips_is_bought_whole(monkeypatch, clock):
    """14 of 3-at-a-time, about 1,033 s: it fits the video time also after a 15 minute model step."""
    fake = FakeVideo()
    real = fake.__call__

    def takes(studio, *, may_buy=None, wait=True, **kw):
        assert may_buy() == ''
        clock.t += 1033 / 42
        return real(studio, **kw)
    monkeypatch.setattr(GM, 'make_clip', takes)
    clock.patience = 30          # here only the clips move the time: a cut is not a wait
    roles = [('pilot', 'hero'), ('rival', 'hero')] + [(f'bat{i}', 'enemy') for i in range(6)] + [('dragon', 'boss'), ('wyrm', 'boss')]
    art = art_of(*roles, stages=4)
    monkeypatch.setattr(GM, 'repository_limit', lambda: 10 ** 9)
    control = BuildControl.owner_staged(Jobs(), 'b1', clock=clock, used_seconds=900)
    GM.draw_videos('studio', art, looks={}, backgrounds=['flags'] * 4, parallel=1, time_left=control.room_for_optional_work, stop=control.checkpoint, progress=control.progress)
    assert art.report['video']['clips'] >= 42 and art.report['motions_failed'] == [] and art.report['live_failed'] == []


def test_a_later_round_collects_the_clips_that_landed_without_buying_or_waiting(google, clock):
    google.statuses, journal = list(HANGING), Durable()
    studio = studio_of(google, clock, journal)
    art = art_of(('pilot', 'hero'), stages=0)
    GM.draw_videos(studio, art, looks={}, backgrounds=[])
    asked = len(google.paid())
    assert asked == 3 and not art.motions and art.video_seconds >= 1800
    google.statuses, before, clock.patience = [], clock.t, 30                         # Google finished them meanwhile; a cut is not a wait
    GM.draw_videos(studio, art, looks={}, backgrounds=[])
    assert len(google.paid()) == asked and len(art.motions['pilot']) == 3             # collected, nothing new bought
    assert clock.t - before <= GM.COLLECT_S
    rest = [f for f in art.report['motions_failed']]
    assert len(rest) == 4 and all(f['asked'] is False and 'no new clip is bought' in f['reason'] for f in rest), rest


def test_with_little_time_left_no_new_clip_is_bought(google, clock):
    studio = studio_of(google, clock, Durable())
    art = art_of(('pilot', 'hero'), stages=0)
    control = BuildControl.owner_staged(Jobs(), 'b1', clock=clock, used_seconds=3600 - 60)
    GM.draw_videos(studio, art, looks={}, backgrounds=[], time_left=control.room_for_optional_work)
    assert google.paid() == [] and len(art.report['motions_failed']) == 7


# ---- V3: the owner's Stop ---------------------------------------------------------------------------------------------------------
def test_stop_pressed_before_the_video_step_buys_no_clip(google, clock):
    studio = studio_of(google, clock, Durable())
    jobs_box = []
    model = Model(clock, 60, during=lambda: setattr(jobs_box[0], 'stop', True))       # pressed while the model writes: the pictures follow, then the video step
    engine, _, jobs = owner_build(clock, model, studio, AlwaysFails(clock))
    jobs_box.append(jobs)
    with pytest.raises(BuildCancelled):
        engine.build('a space courier game')
    assert google.paid() == []


def test_stop_in_the_middle_of_the_video_step_ends_it_within_a_step_and_keeps_what_was_paid(google, clock, monkeypatch):
    google.statuses, journal = list(HANGING), Durable()
    studio = studio_of(google, clock, journal)
    art = art_of(('pilot', 'hero'), ('bat', 'enemy'), stages=2)
    jobs = Jobs()
    control = BuildControl.owner_staged(jobs, 'b1', clock=clock)
    pressed = []

    def progress():
        if len(google.paid()) == 3 and not pressed:          # three clips are in flight: the owner presses Stop
            jobs.stop = True
            pressed.append(clock.t)
    with pytest.raises(BuildCancelled):
        GM.draw_videos(studio, art, looks={}, backgrounds=['a flag waves'], stop=control.checkpoint, progress=progress)
    assert clock.t - pressed[0] <= GM.PROGRESS_EVERY_S
    time.sleep(0.2)                                          # the queued clips would have been asked by now
    assert len(google.paid()) == 3 and len(journal._rows) == 3, (len(google.paid()), journal._rows)
    assert art.report['video']['build_spent_usd'] != '0'
