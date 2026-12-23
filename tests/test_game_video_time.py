"""The video step inside the time and the stop of the build (release review of #905 at 8b78b6a2, V2 and V3). The real engine, the real BuildControl of the
owner's staged build, the real video provider, journal and make_clip against the local server of tests/test_google_video.py. Only the clock is simulated:
a model step, a check round and a wait for Google move it, so 90 minutes run in seconds. No Google call, no money. Mutations:
tests/negative_controls/game_free_motion.json."""
import concurrent.futures
import dataclasses
import threading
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
from tests.test_google_video import A as FRAME, Durable, desk, google  # noqa: F401 -- `google` is the fixture: the local server that answers as Google does

CHECKS_S = 180          # one round of checks in the simulation
PARALLEL = 3            # draw_videos' own default


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.patience = 20.0          # real seconds a wait is given, at the most, before the simulated time passes
        self.parked: dict = {}        # thread -> how often it slept waiting for Google, since the last wait began

    def park(self, seconds=0.0):
        """studio.sleep: this thread has read the provider at the present time and waits for it."""
        me = threading.get_ident()
        self.parked[me] = self.parked.get(me, 0) + 1
        time.sleep(0.002)

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    """The video step's clock: a wait that brings nothing back moves it by the time that was waited."""
    now, real = Clock(), concurrent.futures.wait

    def waiting(fs, timeout=None, return_when=concurrent.futures.ALL_COMPLETED):
        if timeout is None:
            return real(fs, timeout=None, return_when=return_when)
        # Time passes only when every working thread is waiting for Google (it has slept twice: one whole read at this time), never because the machine is slow.
        now.parked.clear()
        end = time.monotonic() + now.patience
        while True:
            done, late = real(fs, timeout=0.01, return_when=return_when)
            if done or time.monotonic() >= end or sum(1 for n in list(now.parked.values()) if n >= 2) >= min(PARALLEL, len(late)):
                break
        if not done:
            now.t += timeout
        return done, late
    monkeypatch.setattr(concurrent.futures, 'wait', waiting)
    monkeypatch.setattr(GM, 'time', SimpleNamespace(monotonic=now))
    return now


def studio_of(google, clock, journal):
    google.video = mp4_of(walking())
    return dataclasses.replace(desk(google, inner=journal), clock=clock, sleep=clock.park)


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


# ---- the review of the site video (#911), which uses the same make_clip: one deadline for the whole step, and no request after a Stop ------------------------
class Slow:
    """A response that trickles: every piece moves the clock. A whole `read` is the same pieces, one after the other."""

    def __init__(self, clock, pieces=2000, each=10.0):
        self.clock, self.left, self.each, self.headers = clock, pieces, each, {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read1(self, n=-1):
        if not self.left:
            return b''
        self.left -= 1
        self.clock.t += self.each
        return b'x'

    def read(self, n=-1):
        return b''.join(iter(self.read1, b''))


def seen_timeouts(studio, google, clock, *, slow_download=False):
    seen = []

    def urlopen(req, timeout=None):
        seen.append((req.get_method(), timeout))
        if slow_download and ':download' in req.full_url:
            return Slow(clock)
        return google.urlopen(req, timeout)
    studio.provider.urlopen = urlopen
    return seen


def one_clip(studio, **kw):
    return GV.make_clip(studio, role='punch', first_frame=(FRAME, 'image/png'), description='one fast punch', seconds=4, resolution='720p', shows_person=False, **kw)


def test_a_download_that_trickles_ends_at_the_deadline_and_the_paid_clip_is_read_back(google, clock):
    journal = Durable()
    studio = studio_of(google, clock, journal)
    said = []
    seen_timeouts(studio, google, clock, slow_download=True)
    start = clock.t
    with pytest.raises(GV.VideoError):
        one_clip(studio, wait_seconds=200, tick=lambda: said.append(clock.t))
    assert clock.t - start <= 200 + 60 and len(said) >= 3, (clock.t - start, len(said))          # the build hears the step is alive while the bytes come
    studio.provider.urlopen = google.urlopen
    assert one_clip(studio, wait_seconds=200).reused and len(google.paid()) == 1


def test_the_paid_request_and_every_read_take_no_longer_than_what_is_left_of_the_step(google, clock):
    studio = studio_of(google, clock, Durable())
    seen = seen_timeouts(studio, google, clock)
    one_clip(studio, wait_seconds=200)
    assert seen[0] == ('POST', 200) and all(t <= 200 for _m, t in seen), seen
    seen.clear()
    studio = studio_of(google, clock, Durable())
    seen = seen_timeouts(studio, google, clock)
    one_clip(studio, wait_seconds=10)
    assert seen[0] == ('POST', 120), seen          # never so short that the id of a paid clip is thrown away


def test_the_wait_for_the_file_ends_at_the_deadline(google, clock):
    studio = studio_of(google, clock, Durable())
    google.files = ['PROCESSING']
    studio.provider.sleep = lambda s: setattr(clock, 't', clock.t + s)
    start = clock.t
    with pytest.raises(GV.VideoError, match='nothing is paid again'):
        one_clip(studio, wait_seconds=40)
    assert clock.t - start <= 40 + GM.PROGRESS_EVERY_S and len(google.paid()) == 1, clock.t - start


RATE_LIMITED = (429, {'error': {'code': 429, 'message': 'quota'}}, [('Retry-After', '3')])


def test_stop_pressed_while_google_says_429_buys_no_clip_and_is_said_once(google, clock):
    journal = Durable()
    studio = studio_of(google, clock, journal)
    google.posts = [RATE_LIMITED] * 3
    jobs, lines = Jobs(), []
    jobs.add_event = lambda build_id, kind, message: lines.append(kind)
    control = BuildControl.owner_staged(jobs, 'b1', clock=clock)
    studio.provider.sleep = lambda s: setattr(jobs, 'stop', True)
    art = art_of(('pilot', 'hero'), stages=0)
    with pytest.raises(BuildCancelled):
        GM.draw_videos(studio, art, looks={}, backgrounds=[], parallel=1, stop=control.checkpoint, progress=control.progress)
    for _ in range(3):
        with pytest.raises(BuildCancelled):
            control.checkpoint()
    time.sleep(0.2)
    assert len(google.paid()) == 1 and lines.count('cancel') == 1, (len(google.paid()), lines)
    assert journal._rows == {}          # nothing was created at Google: no row, no money counted


def test_a_429_is_not_sent_again_when_the_video_time_is_used_up(google, clock):
    studio = studio_of(google, clock, Durable())
    google.posts = [RATE_LIMITED] * 3
    studio.provider.sleep = lambda s: setattr(clock, 't', clock.t + 5000)
    art = art_of(('pilot', 'hero'), stages=0)
    GM.draw_videos(studio, art, looks={}, backgrounds=[], parallel=1)
    time.sleep(0.2)
    assert len(google.paid()) == 1, len(google.paid())


def test_a_clip_the_step_left_behind_is_not_asked_about_again(google, clock):
    google.statuses, journal = list(HANGING), Durable()
    studio = studio_of(google, clock, journal)
    GM.draw_videos(studio, art_of(('pilot', 'hero'), stages=0), looks={}, backgrounds=[])
    time.sleep(0.2)
    before = len(google.seen)
    time.sleep(0.2)
    assert len(google.seen) == before, len(google.seen) - before


# ---- the delta review of 3af025ffa ------------------------------------------------------------------------------------------------
def test_a_stop_during_a_long_429_wait_ends_the_wait_and_nothing_is_sent(google, clock):
    journal = Durable()
    studio = studio_of(google, clock, journal)
    google.posts = [(429, {'error': {'code': 429, 'message': 'quota'}}, [('Retry-After', '40')])]
    jobs, slept = Jobs(), []
    control = BuildControl.owner_staged(jobs, 'b1', clock=clock)

    def sleeping(seconds):
        slept.append(seconds)
        jobs.stop = True
    studio.provider.sleep = sleeping
    with pytest.raises(BuildCancelled):
        GM.draw_videos(studio, art_of(('pilot', 'hero'), stages=0), looks={}, backgrounds=[], parallel=1, stop=control.checkpoint)
    time.sleep(0.2)
    assert slept == [5] and len(google.paid()) == 1 and journal._rows == {}, (slept, len(google.paid()))


def test_nothing_is_sent_when_the_stop_came_between_the_check_and_the_request(google, clock):
    studio, asked = studio_of(google, clock, Durable()), []
    with pytest.raises(GV.VideoError) as e:
        one_clip(studio, may_buy=lambda: asked.append(1) or ('the time is used up' if len(asked) > 1 else ''))
    assert e.value.code == 'held' and google.paid() == []


def test_a_paid_request_with_no_answer_when_the_time_ends_is_collected_by_a_later_round(google, clock):
    journal, answer_now = Durable(), threading.Event()
    studio = studio_of(google, clock, journal)

    def urlopen(req, timeout=None):
        if req.get_method() == 'POST':
            answer_now.wait(30)
        return google.urlopen(req, timeout)
    studio.provider.urlopen = urlopen
    art = art_of(('pilot', 'hero'), stages=0)
    clock.patience = 0.05                                             # the request hangs: no thread will ever wait for Google
    GM.draw_videos(studio, art, looks={}, backgrounds=[], parallel=1)
    GM.draw_videos(studio, art, looks={}, backgrounds=[], parallel=1)          # the next round, the answer still not there
    assert not art.video_done, art.video_done                                       # nothing is decided about a clip that may be paid
    answer_now.set()
    for _ in range(500):
        if any(row[0] if isinstance(row, tuple) else getattr(row, 'provider_task_id', None) for row in list(journal._rows.values())):
            break
        time.sleep(0.01)
    clock.patience = 20.0
    GM.draw_videos(studio, art, looks={}, backgrounds=[], parallel=1)
    assert len(google.paid()) == 1 and len(art.motions['pilot']) == 1, (len(google.paid()), art.motions, art.report['motions_failed'][:2])
