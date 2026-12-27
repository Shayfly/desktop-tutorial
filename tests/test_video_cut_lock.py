"""E14 step 2 (docs/plans/E14_BUILD_CAPACITY_PLAN_HE.md): one game video is cut at a time on the whole server, not only in one process.

The processes here are real ones and the road is game_motion.draw_videos with the real ffmpeg cut; only Google is a stand-in (the
FakeVideo of tests/test_game_motion.py)."""
import errno
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
import yaml

from omni_prod import game_motion as GM
from omni_prod import video_cut_lock as L
from tests.test_game_motion import FakeVideo, art_of, use

ROOT = Path(__file__).resolve().parents[1]

# A build in a process of its own: every cut writes when it began and when it ended (CLOCK_MONOTONIC is one clock for all processes).
BUILD = """
import json, sys, time, pytest
from omni_prod import game_motion as GM
from tests.test_game_motion import FakeVideo, art_of, use
real, rows = GM.make_motion, []
def timed(*a, **k):
    began = time.monotonic()
    try:
        return real(*a, **k)
    finally:
        rows.append([began, time.monotonic()])
with pytest.MonkeyPatch.context() as m:
    use(m, FakeVideo())
    m.setattr(GM, 'make_motion', timed)
    m.setitem(GM.MOTIONS, 'hero', GM.MOTIONS['hero'][:3])          # three clips are enough, and each takes a second to cut
    art = art_of(('pilot', 'hero'), stages=0)
    print('ready', flush=True)
    sys.stdin.readline()
    began = time.monotonic()
    GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=3)
print(json.dumps({'began': began, 'cuts': rows, 'motions': len(art.motions['pilot'])}))
"""
# A build that holds the lock, with a child like the cut's ffmpeg, until it is killed.
HOLDER = """
import subprocess, time
from omni_prod import video_cut_lock as L
with L.cutting(until=time.monotonic() + 30):
    child = subprocess.Popen(['sleep', '60'])
    print(child.pid, flush=True)
    time.sleep(60)
"""


# A build with twenty clips ready to be cut, one straight after the other.
TURNS = """
import time
from omni_prod import video_cut_lock as L
for n in range(20):
    with L.cutting(until=time.monotonic() + 30):
        if n == 0:
            print('cutting', flush=True)
        time.sleep(0.2)
print(time.monotonic())
"""


def start(code):
    return subprocess.Popen([sys.executable, '-c', code], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


@pytest.fixture
def lock_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(L.ENV, str(tmp_path))
    return tmp_path


@pytest.fixture
def holder(lock_dir):
    p = start(HOLDER)
    p.child = int(p.stdout.readline())
    yield p
    for pid in (p.pid, p.child):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    p.communicate()


def test_two_builds_never_cut_at_once(lock_dir):
    builds = [start(BUILD) for _ in range(2)]
    try:
        assert [b.stdout.readline() for b in builds] == ['ready\n', 'ready\n']
        for b in builds:
            b.stdin.write('go\n')
            b.stdin.flush()
        done = [json.loads(b.communicate(timeout=60)[0].splitlines()[-1]) for b in builds]
    finally:
        for b in builds:
            b.kill()
    assert [d['motions'] for d in done] == [3, 3]
    cuts = sorted(done[0]['cuts'] + done[1]['cuts'])
    assert max(d['began'] for d in done) < cuts[0][1], 'both builds wanted to cut while the first clip was being cut'
    assert all(before[1] <= after[0] for before, after in zip(cuts, cuts[1:]))


def test_between_two_cuts_of_one_build_the_lock_is_free_for_longer_than_a_waiting_build_sleeps(lock_dir):
    with L.cutting(until=time.monotonic() + 5):
        pass
    freed = time.monotonic()
    with L.cutting(until=freed + 5):
        gap = time.monotonic() - freed
    assert gap >= 2 * L.POLL_S          # the test below cannot tell this alone: its waiter may also meet a gap by luck


def test_a_build_with_a_row_of_ready_clips_gives_way_to_one_that_waits(lock_dir):
    other = start(TURNS)
    try:
        assert other.stdout.readline() == 'cutting\n'
        with L.cutting(until=time.monotonic() + 10):
            assert other.poll() is None
            got = time.monotonic()
        last = float(other.communicate(timeout=30)[0].splitlines()[-1])
    finally:
        other.kill()
    assert got < last - 1, 'the turn came while the other build still had clips to cut'


def test_a_build_that_is_killed_leaves_the_lock_free_even_while_its_ffmpeg_still_runs(holder):
    with pytest.raises(L.CutLockBusy):
        with L.cutting(until=time.monotonic()):
            pass
    holder.kill()
    holder.wait(10)
    os.kill(holder.child, 0)                     # the child is alive, and it does not hold the lock
    with L.cutting(until=time.monotonic() + 5):
        pass


def test_a_clip_that_could_not_be_cut_in_time_is_open_not_lost_and_a_later_round_cuts_it(holder, monkeypatch):
    monkeypatch.setitem(GM.MOTIONS, 'hero', GM.MOTIONS['hero'][:2])
    art = art_of(('pilot', 'hero'), stages=0)
    use(monkeypatch, FakeVideo())
    monkeypatch.setattr(GM, 'PROGRESS_EVERY_S', 0.2)
    real = L.cutting          # the real lock, waited for less than the video step has: the clip itself says that it waited in vain. With one limit for both, whichever ended first reported it
    with monkeypatch.context() as short:
        short.setattr(L, 'cutting', lambda *, until, stopped: real(until=time.monotonic() + 0.3, stopped=stopped))
        GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=3, budget_s=60)
    failed = art.report['motions_failed']
    assert all('stays in the build journal' in f['reason'] for f in failed), failed
    assert not art.motions and len(failed) == len(GM.MOTIONS['hero']) and all(f[GM.OPEN] for f in failed), failed
    assert art.report['video']['quoted_usd'] == '0' and not art.video_done
    holder.kill()
    holder.wait(10)
    art.video_seconds = 0.0
    GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=3)
    assert len(art.motions['pilot']) == len(GM.MOTIONS['hero']) and art.report['motions_failed'] == []


def test_a_stopped_build_does_not_wait_for_the_lock(holder):
    began = time.monotonic()
    with pytest.raises(L.CutLockBusy, match='this build was stopped'):
        with L.cutting(until=began + 60, stopped=lambda: time.monotonic() > began + 0.3):
            pass
    assert time.monotonic() - began < 5


def test_without_a_lock_nothing_is_bought(monkeypatch, tmp_path):
    monkeypatch.setenv(L.ENV, str(tmp_path / 'not-mounted'))
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert p.calls == [] and 'not-mounted' in art.report['video']['blocked'] and L.ENV in art.report['video']['blocked']
    assert not (tmp_path / 'not-mounted').exists()          # a directory made here would be this container's own, a lock for nobody else


def test_a_lock_that_does_not_work_here_is_found_before_a_clip_is_bought(monkeypatch, lock_dir):
    def refused(fd, how):
        raise OSError(errno.ENOLCK, 'No locks available')
    monkeypatch.setattr(L.fcntl, 'flock', refused)
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert p.calls == [] and 'No locks available' in art.report['video']['blocked']


def test_a_step_that_ends_with_an_error_leaves_no_cut_waiting(holder, monkeypatch):
    use(monkeypatch, FakeVideo())
    monkeypatch.setattr(GM, 'PROGRESS_EVERY_S', 0.2)
    ticks = []

    def progress():
        ticks.append(1)
        if len(ticks) > 3:
            raise RuntimeError('the claim was lost')
    with pytest.raises(RuntimeError, match='the claim was lost'):
        GM.draw_videos('studio', art_of(('pilot', 'hero'), stages=0), looks={}, backgrounds=[], parallel=3, progress=progress)
    end = time.monotonic() + 10
    while any(t.name.startswith('game-video') for t in threading.enumerate()):
        assert time.monotonic() < end, 'a cut still waits for the lock'
        time.sleep(0.05)


def test_a_test_run_does_not_share_its_lock_with_another_run_on_the_machine():
    assert os.environ[L.ENV] and not os.environ[L.ENV].startswith(os.path.join(tempfile.gettempdir(), 'omni-video-cut'))


def test_every_service_that_builds_mounts_the_same_lock():
    compose = yaml.safe_load((ROOT / 'infra/worker-host/docker-compose.yml').read_text(encoding='utf-8'))
    builders = []
    for name, service in compose['services'].items():
        env = service.get('environment') or {}
        if service.get('command') == ['python', '-m', 'omni_prod.worker'] and 'omni-builds' in env.get('OMNI_WORKER_QUEUES', 'omni-builds'):
            builders.append(name)
            assert f"video-cut-lock:{env[L.ENV]}" in service['volumes'], name
    assert 'worker' in builders and 'video-cut-lock' in compose['volumes']
