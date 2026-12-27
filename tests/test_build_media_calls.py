"""E13 part 3: every build records how long its pictures, clips and music took, and the report gives median, P95 and P99.
The provider code is the real one (Google's HTTP answers are a double); the build goes through the real worker function."""
from __future__ import annotations

import json
import pathlib
import runpy
import subprocess
import sys
import threading
from types import SimpleNamespace
from urllib import error

import pytest

from omni_prod import evidence_export, game_video as GV, media_timing as MT, metrics, worker_tasks as W
from omni_prod.capability_executor import CapabilityExecutor
from omni_prod.capability_planner import CapabilityPlan
from omni_prod.customer_views import strip_internal_economics
from omni_prod.model_policy import ModelPolicyViolation
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.provider_registry import ProviderRegistry
from omni_prod.providers.google_image import GoogleImageProvider
from omni_prod.providers.image_provider import ProviderRateLimited
from omni_prod.memory_adapters import MemoryArtifactStore
from tests.m5_worker_harness import ContractBuildHarness
from tests.test_game_art_google_transparent import _engine_for
from tests import test_google_music as music
from tests.test_google_image_direct import DurableTestJournal, ENV as IMAGE_ENV, REQ, transport
from tests.test_google_video import clip, desk, google, worker  # noqa: F401 -- `google` is a fixture
from tests.test_site_art import ON as SITE_ON, _gates

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'build_timing_report.py'


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def watched_run(*things):
    """(gateway, clock) of a run that watches `things`."""
    clock = Clock()
    gateway = SimpleNamespace(media_calls=MT.MediaCalls(clock))
    MT.watch(gateway, *things)
    return gateway, clock


def pictures(clock=None, seconds=0.0, fail=None, **transport_args):
    """The real picture provider; each request takes `seconds` on `clock`, then fails with `fail` when given."""
    send = transport([], **transport_args)

    def urlopen(req, **kw):
        if clock is not None:
            clock.now += seconds
        if fail is not None:
            raise fail
        return send(req, **kw)
    return GoogleImageProvider(IMAGE_ENV, journal=DurableTestJournal(), artifact_store=MemoryArtifactStore(), urlopen=urlopen, sleep=lambda s: None)


def http(code):
    return error.HTTPError('https://x', code, 'no', {}, None)


def run_picture(**kw):
    clock = Clock()
    provider, gateway = pictures(clock, 2.5, **kw), SimpleNamespace(media_calls=MT.MediaCalls(clock))
    MT.watch(gateway, provider)
    raised = None
    try:
        provider.submit(REQ, idempotency_key='k')
    except Exception as exc:
        raised = exc
    return MT.evidence(gateway)['kinds']['image'], raised


# ---- one picture ---------------------------------------------------------------------------------------------------------
def test_a_picture_is_timed_and_named():
    said, raised = run_picture()
    assert raised is None and (said['calls'], said['ok'], said['ms'], said['busy_ms'], said['open']) == (1, 1, 2500, 2500, 0)
    assert said['detail'] == [{'provider': 'gemini-image-gemini-nano-banana-2.1', 'start_ms': 0, 'accepted_ms': None, 'total_ms': 2500,
                               'reused': False, 'outcome': 'ok', 'error': None}]          # 'sent' stays inside


@pytest.mark.parametrize('kw, outcome', [({'fail': http(403)}, 'refused'), ({'fail': http(429)}, 'refused'), ({'fail': http(500)}, 'unknown'),
                                         ({'fail': TimeoutError()}, 'unknown')])
def test_a_failed_picture_is_recorded_and_its_error_reaches_the_build_unchanged(kw, outcome):
    said, raised = run_picture(**kw)
    plain = pictures(**kw)
    with pytest.raises(type(raised)) as unwatched:
        plain.submit(REQ, idempotency_key='k')
    assert str(unwatched.value) == str(raised)
    assert (said['calls'], said[outcome], said['ok']) == (1, 1, 0) and said['ms'] >= 2500


def test_a_picture_that_is_not_transparent_failed_and_the_spend_switch_sent_nothing():
    from omni_prod.providers.google_image import GoogleImageNotTransparent
    call = {'reused': False, 'accepted_ms': None, 'sent': True}
    assert MT._outcome(GoogleImageNotTransparent('x', image={}), call) == 'failed'
    assert MT._outcome(ModelPolicyViolation('off'), {**call, 'sent': False}) == 'not_sent'
    assert MT._outcome(ProviderRateLimited('429', retry_after_seconds=None), call) == 'refused'


# ---- one clip, one piece of music ----------------------------------------------------------------------------------------
def test_a_clip_is_timed_from_the_request_to_the_file_and_the_acceptance_apart(google):  # noqa: F811
    studio = desk(google)
    gateway, clock = watched_run(studio)
    real_submit, real_collect = studio.provider.submit, studio.provider.collect

    def submit(*a, **k):
        clock.now += 1
        return real_submit(*a, **k)

    def collect(*a, **k):
        clock.now += 40
        return real_collect(*a, **k)
    studio.provider.submit, studio.provider.collect = submit, collect
    clip(studio)
    clip(studio)                                        # the same role: received again, nothing is sent
    said = MT.evidence(gateway)['kinds']['video']
    assert len(google.paid()) == 1
    assert [(c['accepted_ms'], c['total_ms'], c['reused'], c['outcome']) for c in said['detail']] == [(1000, 41000, False, 'ok'), (None, 40000, True, 'ok')]
    assert (said['calls'], said['ok'], said['received_again']) == (2, 2, 1)


def test_a_clip_that_was_never_sent_is_apart_and_one_not_ready_is_said(google):  # noqa: F811
    studio = desk(google)
    gateway, _clock = watched_run(studio)
    with pytest.raises(GV.VideoError, match='held'):
        clip(studio, may_buy=lambda: 'no time')
    google.statuses = ['in_progress']
    with pytest.raises(GV.VideoError, match='timeout'):
        clip(studio, role='kick', wait=False)
    said = MT.evidence(gateway)['kinds']['video']
    assert (said['calls'], said['not_sent'], said['not_ready']) == (1, 1, 1)


@pytest.mark.parametrize('code, accepted, outcome', [
    ('refused', None, 'refused'), ('rate_limited', None, 'refused'), ('unknown_outcome', None, 'unknown'), ('failed', 5, 'failed'), ('unusable', 5, 'failed'),
    ('stopped', 5, 'not_ready'), ('timeout', 5, 'not_ready'), ('cap', None, 'not_sent'), ('consent', None, 'not_sent'), ('no_price', None, 'not_sent'), ('spend_disabled', None, 'not_sent'), ('input', None, 'not_sent'), ('held', 5, 'not_ready'), ('input', 5, 'failed'), ('new-code', None, 'failed')])
def test_every_name_of_a_clip_error_has_one_outcome(code, accepted, outcome):
    assert MT._outcome(GV.VideoError(code, 'x'), {'reused': False, 'accepted_ms': accepted, 'sent': accepted is not None}) == outcome


@pytest.fixture
def songs():
    server = music.Songs()
    yield server
    server.server.shutdown()
    server.server.server_close()


def test_a_piece_of_music_is_timed_as_its_own_kind(songs):
    band = music.band(songs)
    gateway, _clock = watched_run(band)
    GV.bought(band, music.requirement(prompt='calm piano, 90 BPM'), GV.music_prefix('b1') + 'play')
    assert len(songs.paid()) == 1
    said = MT.evidence(gateway)
    assert (list(said['kinds']), said['kinds']['music']['ok'], said['not_timed']) == (['music'], 1, [])


def test_a_clip_asked_and_refused_for_the_rate_and_then_stopped_is_refused_and_not_unsent(google):  # noqa: F811
    studio, stops = desk(google), iter(['', ''])
    gateway, _clock = watched_run(studio)
    google.posts = [(429, {'error': {'code': 429, 'message': 'quota'}})] * 9
    with pytest.raises(GV.VideoError, match='held'):
        clip(studio, may_buy=lambda: next(stops, 'the build was stopped'))
    said = MT.evidence(gateway)['kinds']['video']
    assert len(google.paid()) == 1 and (said['calls'], said['refused'], said['not_sent']) == (1, 1, 0)


def test_asking_for_a_clip_whose_earlier_request_has_no_known_end_sends_nothing(google):  # noqa: F811
    studio = desk(google)
    gateway, _clock = watched_run(studio)
    google.posts = [(500, {'error': {'code': 500, 'message': 'x'}})]
    for _ in range(3):
        with pytest.raises(GV.VideoError, match='unknown_outcome'):
            clip(studio)
    said = MT.evidence(gateway)['kinds']['video']
    assert len(google.paid()) == 1 and (said['calls'], said['unknown'], said['not_sent']) == (1, 1, 2)


def test_a_picture_whose_key_cannot_be_sent_was_not_sent():
    gateway = SimpleNamespace()
    provider = pictures()
    provider.env['GEMINI_API_KEY'] = 'bad\u05d0key'
    MT.watch(gateway, provider)
    with pytest.raises(Exception):
        provider.submit(REQ, idempotency_key='k')
    said = MT.evidence(gateway)['kinds']['image']
    assert (said['calls'], said['not_sent']) == (0, 1)


def test_a_stop_from_outside_is_recorded_too():
    said, gateway = None, SimpleNamespace(media_calls=MT.MediaCalls())
    provider = pictures(fail=KeyboardInterrupt())
    MT.watch(gateway, provider)
    with pytest.raises(KeyboardInterrupt):
        provider.submit(REQ, idempotency_key='k')
    said = MT.evidence(gateway)['kinds']['image']
    assert (said['open'], said['unknown']) == (0, 1)


# ---- the measurement harms nothing ---------------------------------------------------------------------------------------
class Broken(MT.MediaCalls):
    def begin(self, provider):
        raise RuntimeError('begin')


class BrokenEnd(MT.MediaCalls):
    def end(self, call, exc):
        raise RuntimeError('end')


@pytest.mark.parametrize('kind', [Broken, BrokenEnd])
def test_a_measurement_that_breaks_changes_no_call(google, kind):  # noqa: F811
    studio, picture = desk(google), pictures()
    MT.watch(SimpleNamespace(media_calls=kind()), studio, picture)
    assert clip(studio).seconds == 4.0 and picture.submit(REQ, idempotency_key='k').provider_task_id
    assert len(google.paid()) == 1


def test_a_provider_nobody_watches_is_not_timed_and_a_gateway_that_takes_nothing_is_no_error():
    assert pictures().submit(REQ, idempotency_key='k')
    MT.watch(object(), pictures())
    MT.watch(None, None)
    assert 'not_measured' in MT.evidence(None)


def test_no_text_of_the_request_or_the_error_is_kept(google):  # noqa: F811
    studio, picture = desk(google), pictures(fail=http(403))
    gateway, _clock = watched_run(studio, picture)
    google.posts = [(400, {'error': {'code': 400, 'message': 'SECRETWORD'}})]
    with pytest.raises(GV.VideoError, match='SECRETWORD'):
        clip(studio, description='a purple dragon')
    with pytest.raises(Exception):
        picture.submit(REQ, idempotency_key='k')
    said = MT.evidence(gateway)
    assert {k for row in said['kinds'].values() for c in row['detail'] for k in c} == {'provider', 'start_ms', 'accepted_ms', 'total_ms', 'reused', 'outcome', 'error'}
    assert not any(w in json.dumps(said) for w in ('SECRETWORD', 'purple', 'blue door', 'http', 'test-secret'))


# ---- the totals ----------------------------------------------------------------------------------------------------------
def test_calls_side_by_side_count_once_in_the_busy_time():
    assert [MT._busy(s) for s in ([], [(0, 10), (2, 5), (8, 20), (30, 31)], [(0, 5), (5, 6)])] == [0, 21, 6]


def test_a_call_still_open_is_said_and_its_time_is_not_zero():
    gateway, clock = watched_run()
    gateway.media_calls.begin(SimpleNamespace(name='x'))
    clock.now += 3
    said = MT.evidence(gateway)['kinds']['image']
    assert (said['open'], said['ms'], said['busy_ms'], said['detail'][0]['total_ms']) == (1, 0, 3000, None)


def test_the_detail_stops_where_the_exporter_cuts_a_list_and_the_totals_do_not():
    gateway, _clock = watched_run()
    for _ in range(70):
        gateway.media_calls.end(gateway.media_calls.begin(SimpleNamespace(name='x')), None)
    said = MT.evidence(gateway)['kinds']['image']
    assert (said['calls'], len(said['detail']), said['detail_left_out']) == (70, 60, 10)
    assert len(evidence_export._clean(said)['detail']) == 60


def test_two_threads_never_mix_their_calls():
    gateway, _clock = watched_run()
    calls, barrier = gateway.media_calls, threading.Barrier(2)

    def one(reused):
        provider = SimpleNamespace(name=str(reused), kind='video', media_calls=calls)
        call = calls.begin(provider)
        barrier.wait(5)
        MT.mark(provider, 'reused' if reused else 'accepted')
        calls.end(call, None)
    threads = [threading.Thread(target=one, args=(r,)) for r in (True, False)]
    [t.start() for t in threads]
    [t.join(5) for t in threads]
    assert {(c['provider'], c['reused']) for c in calls.calls} == {('True', True), ('False', False)}


# ---- the worker ----------------------------------------------------------------------------------------------------------
def build(provider, *, asks=None, after=None):
    """One build through the real worker function; its engine runs `asks` and then fails with `after` when given."""
    harness = ContractBuildHarness()
    decided = harness.platform.brain.decide.return_value
    decided.capabilities = CapabilityPlan((), ())
    ready = {'status': 'READY_FOR_BUILD', 'required_ready': True, 'requirements': []}
    stage = SimpleNamespace(prepare=lambda **kw: ready, finalize_native=lambda **kw: ready, executor=CapabilityExecutor(
        provider_registry=ProviderRegistry([provider]), repository=SimpleNamespace(), artifact_store=MemoryArtifactStore(), worker_id='w'))
    real = harness.engine.build

    def work(*a, **k):
        if asks is not None:
            asks()
        if after is not None:
            raise after
        return real(*a, **k)
    harness.engine.build = work
    try:
        harness.run(capability_stage=stage)
    except Exception as exc:
        if exc is not after:
            raise
    return harness.final


def test_the_workers_capability_pictures_reach_its_evidence_the_export_and_the_printed_report(tmp_path):
    provider = pictures()
    final = build(provider, asks=lambda: provider.submit(REQ, idempotency_key='k'))
    assert final['target'].value == 'ready' and final['evidence_json']['media_calls']['kinds']['image']['ok'] == 1
    row = ('bld_1', 'p', 'ready', 'READY', None, None, 0, None, 'c', 'f', 0, 0, json.dumps(final['evidence_json'], default=str), None)
    rows = iter([row])
    conn = SimpleNamespace(execute=lambda sql, params=None: SimpleNamespace(fetchone=lambda: next(rows, None), fetchall=lambda: []))
    (tmp_path / 'b.json').write_text(json.dumps(evidence_export.export(conn, 'bld_1', {})), encoding='utf-8')
    done = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert 'Pictures, clips and music, over 1 build(s), ready, failed and stopped together; left out: 0' in done.stdout
    assert 'Pictures: 1 requests, 1 received, 0 refused' in done.stdout and 'ONE REQUEST    median 0.0 s (n=1)' in done.stdout
    assert 'Music: no request recorded' in done.stdout


def test_a_failed_build_keeps_its_media_calls_and_the_customer_never_receives_them():
    provider = pictures()
    final = build(provider, asks=lambda: provider.submit(REQ, idempotency_key='k'), after=RuntimeError('boom'))
    assert final['target'].value == 'failed' and final['evidence_json']['media_calls']['kinds']['image']['calls'] == 1
    assert 'media_calls' not in strip_internal_economics(final['evidence_json'])


def with_gateway(monkeypatch, name, gateway):
    """The helpers of the other test files call the worker with no gateway: hand it this one."""
    real = getattr(W, name)

    def call(*args, **kw):
        if 'gateway' in kw:
            kw['gateway'] = gateway
        else:
            args = (*args[:3], gateway)
        return real(*args, **kw)
    monkeypatch.setattr(W, name, call)


def test_the_pictures_and_clips_of_a_free_game_write_to_the_builds_list(monkeypatch):
    gateway = SimpleNamespace()
    with_gateway(monkeypatch, 'game_engine_for', gateway)
    given = []
    monkeypatch.setattr('omni_prod.game_look_choice.closing', lambda provider, line: given.append(provider) or provider)
    plan = worker(monkeypatch, {'OMNI_GAME_VIDEO': 'owner', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'})['art_plan']
    assert isinstance(gateway.media_calls, MT.MediaCalls)
    assert plan.video.provider.media_calls is gateway.media_calls and given[0].media_calls is gateway.media_calls


def test_the_art_of_a_kit_game_writes_to_the_builds_list(monkeypatch):
    gateway = SimpleNamespace()
    with_gateway(monkeypatch, 'game_engine_for', gateway)
    assert _engine_for(OWNER_ACCOUNT_ID, 'owner').provider.media_calls is gateway.media_calls


def test_the_pictures_of_a_site_write_to_the_builds_list(monkeypatch):
    gateway = SimpleNamespace(complete_json=lambda **kw: {})
    with_gateway(monkeypatch, 'install_build_gates', gateway)
    monkeypatch.setattr('omni_prod.providers.image_provider.build_image_provider', lambda env, **kw: pictures())
    _engine, calls = _gates('build-1', OWNER_ACCOUNT_ID, SITE_ON, monkeypatch)
    assert calls[0]['provider_factory']().media_calls is gateway.media_calls


def test_a_factorys_provider_is_watched_and_an_untimed_provider_is_named():
    gateway, _clock = watched_run()
    timed = MT.watched(gateway, lambda env, **kw: pictures())({}, journal=None)
    assert timed.media_calls is gateway.media_calls and MT.evidence(gateway)['not_timed'] == []
    MT.watched(gateway, lambda: SimpleNamespace(name='replicate'))()
    assert MT.evidence(gateway)['not_timed'] == ['replicate']
    assert MT.watched(gateway, lambda: None)() is None


# ---- the report ----------------------------------------------------------------------------------------------------------
def export(build_id, times=(1000,), *, partial=False, media=None, not_timed=(), status='ready', **changed):
    row = {'calls': len(times), 'ms': sum(times), 'busy_ms': max(times, default=0), 'ok': len(times), 'refused': 0, 'failed': 0, 'not_ready': 0, 'unknown': 0,
           'open': 0, 'received_again': 0, 'not_sent': 0, 'detail_left_out': 0, 'detail': [{'total_ms': t, 'outcome': 'ok', 'reused': False} for t in times], **changed}
    return {'build': {'id': build_id, 'status': status}, 'media_calls': {'version': 1, 'kinds': {'image': row}, 'not_timed': list(not_timed)} if media is None else media,
            'stage_timing': {'version': 1, 'partial': partial, 'queue_wait_ms': 1, 'run_ms': 5, 'stages': [{'stage': 'GENERATING', 'ms': 5}]}}


def test_the_percentiles_are_over_calls_and_over_builds():
    said = metrics.timing_report([export(f'b{i}', (i, i + 100)) for i in range(1, 21)])['media']['kinds']['image']
    assert said['call_ms'] == {'n': 40, 'median': 60.5, 'p95': 118, 'p99': None, 'slower': 0, 'left_out': 0}
    assert said['busy_ms_of_a_build'] == {'n': 20, 'median': 110.5, 'p95': 119, 'p99': None, 'left_out': 0}


def test_a_received_again_or_failed_call_is_not_a_time_of_a_new_call():
    rows = [{'total_ms': 1, 'outcome': 'ok', 'reused': True}, {'total_ms': 2, 'outcome': 'refused', 'reused': False}, {'total_ms': 700, 'outcome': 'ok', 'reused': False}]
    said = metrics.timing_report([export('a', detail=rows)])['media']['kinds']['image']['call_ms']
    assert (said['n'], said['median'], said['left_out']) == (1, 700, 0)


def test_what_is_left_out_is_counted():
    said = metrics.timing_report([export('a'), export('old', media='NOT_RECORDED'), export('again', partial=True), export('bad', ms=-1),
                                  export('open', open=1), export('rep', not_timed=['replicate'])])['media']
    assert (said['builds'], said['left_out'], said['with_untimed_provider']) == (3, 3, 1)
    assert (said['kinds']['image']['busy_ms_of_a_build']['n'], said['kinds']['image']['busy_ms_of_a_build']['left_out']) == (2, 1)


def test_a_clip_slower_than_the_wait_is_said_beside_the_percentiles():
    rows = [{'total_ms': 60000, 'outcome': 'ok', 'reused': False}, {'total_ms': 800000, 'outcome': 'not_ready', 'reused': False}, {'total_ms': 9, 'outcome': 'ok', 'reused': True}]
    said = metrics.timing_report([export('a', detail=rows)])['media']['kinds']['image']['call_ms']
    assert (said['n'], said['slower'], said['left_out']) == (1, 1, 1)


def test_the_printed_line_says_each_number_under_its_own_name():
    lines = runpy.run_path(str(SCRIPT))['media_lines']
    one = export('a', calls=36, ok=1, received_again=2, refused=3, failed=4, not_ready=5, unknown=6, open=7, not_sent=8, not_timed=['replicate'],
                 detail=[{'total_ms': 5, 'outcome': 'not_ready', 'reused': False}])
    one['media_calls']['kinds']['video'] = one['media_calls']['kinds']['image']
    said = '\n'.join(lines(metrics.timing_report([one])['media']))
    assert ('Clips: 36 requests, 1 received (2 by asking again for one already paid for), 3 refused, 4 failed, 5 not ready while the build waited, 6 where it is not known '
            'whether it was made or charged, 7 still running when the build ended; 8 more stopped before anything was sent') in said
    pictures_line = next(line for line in said.splitlines() if line.startswith('Pictures: 36'))
    assert 'asking again' not in pictures_line and 'before anything was sent' not in pictures_line
    assert 'a picture that a limit stopped before its request is not counted here' in said and 'Music: no request recorded' in said
    assert '1 of these build(s) also had a provider whose calls are not timed' in said
    assert '1 request(s) took longer than the build waited' in said and 'ready, failed and stopped together' in said
    assert 'at least one request of the kind was running, whatever became of it' in said


def test_a_caller_that_did_not_read_the_media_calls_gets_no_figure_of_them():
    bare = export('a')
    del bare['media_calls']
    assert 'media' not in metrics.timing_report([bare])
