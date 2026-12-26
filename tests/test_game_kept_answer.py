"""A game that is stopped while its pictures or clips are being made goes on with the code the model already wrote (game_free/kept_answer.py).

The worker's own job, the real engine, save points, picture and video providers and their journals; the model, Google's pictures and Google's videos are scripted
(no network, no money). Mutations: tests/negative_controls/game_kept_answer.json."""
import base64
import hashlib
import io
import json
import urllib.error
from threading import Event, Lock
from types import SimpleNamespace
from unittest import mock

import pytest

from omni_prod import build_checkpoint as C
from omni_prod.game_free import builder as B, kept_answer as K
from tests import test_continue_game_video as TV
from tests import test_game_free_picture_returns as P
from tests.test_continue_game_video import CLIPS, game, videos  # noqa: F401  -- a fixture
from tests.test_game_free_sprites import GAME, SPRITES, Transport, answer
from tests.test_google_video import google  # noqa: F401  -- a fixture

NOBODY = AssertionError('the game was already written and paid for')


class Road:
    """Builds of one game: every build reads and writes the same store, journal and Google."""

    def __init__(self, game):
        self.game, self.worker = game, P.TheWorkerDied()

    def build(self, *, first=NOBODY, repairs=(), video=True, dies=None, build='first', breaks=(), **kw):
        real, model = B.free_game_engine, P.Model([], repairs, first=first)

        def with_art(*a, **k):
            return real(*a, **{**k, 'art_plan': self.game.state(build, video=video).art_plan, 'picture_build_id': 'first'})
        with mock.patch.object(B, 'free_game_engine', with_art):
            if dies is None:
                try:
                    self.worker.job(model, P.OFF, **kw)
                except (B.GameArtFailed, B.GameCodeRejected, *breaks):          # recorded by the job, and raised on to the queue
                    self.worker.outcome = 'failed'
                return model, self.worker.h
            with pytest.raises(P.WorkerLost):
                self.worker.job(model, P.OFF, record_at='spec', **kw)
        return self.worker.saved

    @property
    def pictures(self):
        return len(self.game.pictures.calls)

    def files(self, done):
        return done.workspace.commit.call_args.kwargs['repository']


@pytest.fixture
def road(game):  # noqa: F811
    return Road(game)


def said():
    return {**answer(), 'backgrounds': TV.STAGES}


def test_stopped_between_the_code_and_the_pictures_nothing_is_written_or_bought_again(road):
    with mock.patch.object(B, '_ensure_sprites', side_effect=P.WorkerLost()):
        saved = road.build(first=said(), dies=True)
    assert saved[1]['stage'] == 'spec' and saved[1]['written']['key'].startswith('build-checkpoints/bld_src/written-')
    before = road.pictures
    _, done = road.build(resume=saved)
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    files = road.files(done)
    assert files['game.js'].strip() == GAME.strip()
    assert road.pictures == before + len(SPRITES) and road.game.paid() == CLIPS == len(videos(files))


def test_stopped_after_the_clips_every_picture_and_clip_is_taken_over(road):
    real = B._ensure_videos

    def lost(*a, **kw):
        real(*a, **kw)
        raise P.WorkerLost()
    with mock.patch.object(B, '_ensure_videos', lost):
        saved = road.build(first=said(), dies=True)
    before = road.pictures, road.game.paid(), road.game.priced()
    assert before[1] == CLIPS
    _, done = road.build(resume=saved)
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    assert (road.pictures, road.game.paid(), road.game.priced()) == before
    assert len(videos(road.files(done))) == CLIPS


def test_stopped_in_the_middle_of_the_clips_only_the_missing_ones_are_bought(road):
    from omni_prod import game_motion as GM
    real, turn, made, two = GM.make_clip, Lock(), [], Event()

    def some(studio, **kw):                      # the clips are asked in parallel: two come back, and only then is the worker lost
        with turn:
            mine = len(made) < 2
            made.append(1)
        if mine:
            clip = real(studio, **kw)
            with turn:
                back.append(1)
                if len(back) == 2:
                    two.set()
            return clip
        assert two.wait(60)
        raise P.WorkerLost()
    back = []
    with mock.patch.object(GM, 'make_clip', some):
        saved = road.build(first=said(), dies=True)
    assert road.game.paid() == 2 < CLIPS
    _, done = road.build(resume=saved)
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    assert road.game.paid() == CLIPS == len(road.game.priced()) == len(videos(road.files(done)))


def pictures_do(road, words, do):
    """What Google's side does with the pictures whose request holds these words; the others are drawn."""
    cls = road.game.pictures.__class__
    real = cls.__call__

    def call(self, req, **kw):
        if words in json.loads(req.data)['contents'][0]['parts'][0]['text']:
            self.calls.append({'url': req.full_url, 'body': json.loads(req.data)})
            return do()
        return real(self, req, **kw)
    return mock.patch.object(cls, '__call__', call)


def drew_nothing():
    return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'text': 'no'}]}}]}).encode())


def lost():
    raise P.WorkerLost()


def outage():
    raise ConnectionResetError('the line is down')


def _opaque_png():
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', (64, 64), (200, 30, 30)).save(out, 'PNG')
    return out.getvalue()


OPAQUE = _opaque_png()
LOOK = SPRITES[-1]['look']


def written(saved):
    """The kept answer of a save point, None when it has only the plan."""
    ref = saved[1].get('written')
    return json.loads(saved[0].get_bytes(ref['key'])) if ref else None


def test_the_answer_and_the_written_game_are_two_points_in_order_and_each_is_continued_from_its_own(road):
    """#990 continues a game from its saved code, this file from its kept answer. A build stopped during the clips has only the answer; the build that continues it saves the finished
    game once, as 'code', without the answer beside it; and a build that continues from there writes nothing and buys nothing."""
    with mock.patch.object(B, '_ensure_videos', side_effect=P.WorkerLost()):
        stopped = road.build(first=said(), dies=True)
    assert stopped[1]['stage'] == 'spec' and written(stopped)['answer']['code'] == GAME
    real, stages = C.CheckpointWriter.record, []

    def record(self, stage, payload):
        got = real(self, stage, payload)
        if self.build_id == 'bld_1':                                 # the build's own writer, not the copy this harness keeps
            stages.append((stage, 'written' in got))
        return got
    with mock.patch.object(C.CheckpointWriter, 'record', record):
        _, done = road.build(resume=stopped, build='second', record_at='code')
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    assert stages[:2] == [('spec', True), ('code', False)] and [s for s, _ in stages].count('code') == 1, stages
    code, before = road.worker.saved, (road.pictures, road.game.paid())
    assert code[1]['stage'] == 'code' and 'written' not in code[1]
    _, again = road.build(resume=code, build='third')
    assert road.worker.outcome == 'ready', again.final.get('error_message')
    assert (road.pictures, road.game.paid()) == before
    assert road.files(again)['game.js'] == road.files(done)['game.js'] and len(videos(road.files(again))) == CLIPS


def test_a_worker_lost_inside_a_picture_request_loses_neither_the_code_nor_the_next_try(road):
    """The request may have been paid for, so the janitor's run of the same build must not send it again and stops. Google refused nothing: the answer stays, and the
    customer's next try asks for that one picture under a new key and buys nothing else twice."""
    with pictures_do(road, LOOK, lost):
        saved = road.build(first=said(), dies=True, source='bld_1')      # the same build id, as the janitor's run has
    before = road.pictures
    _, done = road.build(resume=saved, epoch=1, record_at='spec')
    assert road.worker.outcome == 'failed' and 'AmbiguousSubmission' in done.final['error_message'], done.final
    kept = written(road.worker.saved)
    assert kept['answer']['code'] == GAME and (kept['failed'], kept['stops']) == ({}, 0)
    assert road.pictures <= before + len(SPRITES) - 1                # only pictures the lost worker had not asked yet
    asked = road.pictures
    _, done = road.build(resume=road.worker.saved, build='second')
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    assert road.pictures == asked + 1 and road.game.paid() == CLIPS == len(videos(road.files(done)))


def test_a_picture_that_failed_is_asked_again_with_the_same_code_and_after_two_refusals_the_answer_goes(road):
    with pictures_do(road, LOOK, drew_nothing):
        _, done = road.build(first=said(), record_at='spec')
        first = road.worker.saved
        assert road.worker.outcome == 'failed' and written(first)['failed'] == {SPRITES[-1]['role']: 1}, done.final
        road.build(resume=first, build='second', record_at='spec')
        assert road.worker.outcome == 'failed' and written(road.worker.saved) is None
        second = road.worker.saved
    _, done = road.build(resume=first, build='third')                # had Google drawn it on the second try: the same game, no model call
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    _, done = road.build(resume=second, build='fourth', first=said())
    assert road.worker.outcome == 'ready', done.final.get('error_message')


def database():
    """The harness has no database: here one that takes the save points, except those of the written game (stages 'code' and 'round')."""
    def write(pool, build_id, epoch, record):
        if record['stage'] != 'spec':
            raise OSError(5, 'the save failed')
        return record
    return mock.patch.object(C, 'write_record', write)


def refused_with(code, body=b'{}'):
    def do():
        raise urllib.error.HTTPError('https://google.invalid', code, 'refused', {}, io.BytesIO(body))
    return do


BAD_KEY = b'{"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}'


def switched_off():
    from omni_prod.model_policy import SPEND_DISABLED, ModelPolicyViolation
    raise ModelPolicyViolation(SPEND_DISABLED)


@pytest.mark.parametrize('do', [outage, refused_with(503), refused_with(403), refused_with(404), refused_with(400, BAD_KEY), switched_off],
                         ids=['line-down', '503', '403', '404', 'bad-key', 'spending-off'])
def test_what_says_nothing_about_the_game_never_costs_the_code(road, monkeypatch, do):
    from omni_prod import game_studio_art as GA
    monkeypatch.setattr(GA, 'UNKNOWN_PAUSE_S', 0)
    with pictures_do(road, LOOK, do):
        for n in range(K.MAX_STOPS + 1):
            _, done = road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec')
            assert road.worker.outcome == 'failed' and 'game_written_anew' not in done.final['evidence_json']
            kept = written(road.worker.saved)
            assert (kept['failed'], kept['stops']) == ({}, 0)
    _, done = road.build(resume=road.worker.saved, build='last')
    assert road.worker.outcome == 'ready', done.final.get('error_message')


def test_a_refusal_we_do_not_know_is_bounded_and_the_customer_is_told(road):
    """A 400 that is not about the key may be what was asked: the code is kept for four more tries, not for ever."""
    with database(), pictures_do(road, LOOK, refused_with(400)):
        for n in range(K.MAX_STOPS):
            _, done = road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec')
            assert ('game_written_anew' in done.final['evidence_json']) == (n == K.MAX_STOPS - 1), n
    assert written(road.worker.saved) is None


@pytest.mark.parametrize('broken', ['key', 'transparent-model', '402'])
def test_a_setting_or_a_bill_of_ours_never_costs_the_code(road, broken):
    """The real refusals of the provider: the key and the model are taken away between the stages and the characters."""
    from omni_prod.providers.google_image import GoogleImageProvider as G
    real = G._generate

    def generate(self, prompt, ratio, *, transparent=False, reference=None):
        if transparent and broken == 'key':
            self.env = {**self.env, 'GEMINI_API_KEY': ''}
        if transparent and broken == 'transparent-model':
            self.transparent_model = ''
        return real(self, prompt, ratio, transparent=transparent, reference=reference)
    words = {'key': 'GEMINI_API_KEY is', 'transparent-model': 'TRANSPARENT_MODEL is not set', '402': 'HTTP 402'}[broken]
    with mock.patch.object(G, '_generate', generate), pictures_do(road, LOOK, refused_with(402)):
        for n in range(2):
            _, done = road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec')
            kept = written(road.worker.saved)
            assert words in done.final['error_message'] and (kept['failed'], kept['stops']) == ({}, 0), done.final['error_message']


def two_pictures():
    part = {'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(OPAQUE).decode()}}
    return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [part, part]}}]}).encode())


def test_a_picture_that_always_comes_back_unusable_is_bounded(road):
    """It is asked, and may be charged, on every try."""
    with database(), pictures_do(road, LOOK, two_pictures):
        for n in range(K.MAX_STOPS):
            _, done = road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec')
            assert 'Google returned' in done.final['error_message'] and ('game_written_anew' in done.final['evidence_json']) == (n == K.MAX_STOPS - 1), n
    assert written(road.worker.saved) is None


def test_a_cap_that_an_outage_filled_does_not_cost_the_code(road, monkeypatch):
    """The reviewer's probe: every try leaves up to two requests of each picture in the journal of the chain, so an outage fills the 40 by itself."""
    from omni_prod import game_studio_art as GA
    monkeypatch.setattr(GA, 'UNKNOWN_PAUSE_S', 0)
    said_why = []
    monkeypatch.setattr(GA, 'MAX_IMAGES', 12)
    with mock.patch('omni_prod.providers.image_provider.SubmissionCapReached.__init__', lambda self, *a: said_why.append(a[0]) or RuntimeError.__init__(self, *a)):
        with pictures_do(road, 'transparent', outage):
            for n in range(K.MAX_STOPS + 2):
                _, done = road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec')
                kept = written(road.worker.saved)
                assert road.worker.outcome == 'failed' and (kept['failed'], kept['stops']) == ({}, 0), (n, done.final['error_message'])
    assert said_why                                                  # the journal's own cap was reached, by requests that drew nothing


def test_a_full_money_cap_does_not_have_the_code_written_again_for_nothing(road):
    """The cap is of the whole chain: a game written anew is refused by the same one, so letting the code go only pays for it again."""
    from decimal import Decimal
    from omni_prod import game_studio_art as GA
    from omni_prod.providers.image_provider import BuildBudgetJournal
    room = BuildBudgetJournal._room

    def tight(self, keys, usd, what):
        self.cap_usd = Decimal('0.20')                               # the stages and a few of the characters
        return room(self, keys, usd, what)
    with mock.patch.object(BuildBudgetJournal, '_room', tight), mock.patch.object(GA, 'build_cap', lambda provider: Decimal('9')):
        for n in range(4):
            _, done = road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec')
            assert 'USD cap of this build' in done.final['error_message'] and written(road.worker.saved)['stops'] == 0
            paid = road.pictures if not n else paid
            assert road.pictures == paid and 'game_written_anew' not in done.final['evidence_json']


def real_outages():
    import socket
    import ssl
    import http.client
    import psycopg
    import psycopg_pool
    from botocore.exceptions import ClientError, EndpointConnectionError
    return [psycopg.errors.AdminShutdown('x'), psycopg_pool.PoolTimeout('x'), psycopg.errors.ConnectionTimeout('x'), psycopg.InterfaceError('x'),
            EndpointConnectionError(endpoint_url='https://store.invalid'), ClientError({'Error': {'Code': 'SlowDown'}}, 'PutObject'), http.client.RemoteDisconnected('x'),
            BrokenPipeError(32, 'x'), socket.gaierror(-2, 'x'), ssl.SSLError(1, 'x'), urllib.error.URLError('x'), OSError(28, 'no space left')]


def test_an_outage_is_known_by_what_it_is_and_not_by_its_name():
    import psycopg
    from PIL import UnidentifiedImageError
    from omni_prod.game_studio_art import ArtError
    from omni_prod.outside_fault import outside
    for error in real_outages():
        wrapped = ArtError('x (after one retry')
        wrapped.__cause__ = error
        assert outside(error) and outside(wrapped), repr(error)
    for ours in (psycopg.DataError('x'), UnidentifiedImageError('x'), FileNotFoundError(2, 'x'), RuntimeError('x'), ValueError('x'), None):
        assert not outside(ours), repr(ours)


@pytest.mark.parametrize('where', ['run_sprites', 'the-end'])
def test_a_database_or_a_storage_that_is_down_never_costs_the_code(road, where):
    from omni_prod import game_studio_art as GA
    for n, error in enumerate(real_outages()):
        with mock.patch.object(*((GA, 'run_sprites') if where == 'run_sprites' else (B, '_patch')), side_effect=error):
            road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec', breaks=(type(error),))
        kept = written(road.worker.saved)
        assert road.worker.outcome == 'failed' and (kept['failed'], kept['stops']) == ({}, 0), repr(error)


def test_the_customer_is_not_told_when_the_answer_could_not_be_dropped(road):
    """The write that drops it failed: the next try is given the same game."""
    with mock.patch.object(B, '_ensure_sprites', side_effect=P.WorkerLost()):
        saved = road.build(first=said(), dies=True)
    store, record = saved
    old = json.loads(store.get_bytes(record['written']['key']))
    old['failed'] = {'error ValueError': 1}
    raw = json.dumps(old, sort_keys=True).encode()
    store.put_bytes(record['written']['key'], raw)
    record['written']['sha256'] = hashlib.sha256(raw).hexdigest()
    for works in (False, True):

        def write(pool, build_id, epoch, new):
            if 'written' not in new and not works:
                raise OSError(5, 'the database is down')
            return new
        with mock.patch.object(C, 'write_record', write), mock.patch.object(B, '_patch', side_effect=ValueError('x')):
            _, done = road.build(resume=saved, breaks=(ValueError,))
        assert road.worker.outcome == 'failed' and ('game_written_anew' in done.final['evidence_json']) is works


def test_an_outage_of_our_own_in_the_picture_step_is_not_counted(road):
    from omni_prod import game_studio_art as GA
    with mock.patch.object(GA, 'run_sprites', side_effect=TimeoutError('db pool timeout')):
        road.build(first=said(), record_at='spec')
        road.build(resume=road.worker.saved, build='second', record_at='spec')
    kept = written(road.worker.saved)
    assert road.worker.outcome == 'failed' and (kept['failed'], kept['stops']) == ({}, 0)


def failing_checks(road, count, stop_reason='max_repair_rounds'):
    """Builds whose checks do not pass and whose 'code' save point was not stored (the harness hands the writer no database)."""
    from omni_prod.autonomous_core import AutonomousProductEngine as Engine, AutonomousResult
    real = Engine._build

    def failed(self, prompt, resume=None):
        done = real(self, prompt, resume)
        return AutonomousResult('failed', done.spec, done.repository, done.repair_rounds, done.report, stop_reason, ())
    with database(), mock.patch.object(Engine, '_build', failed):
        for n in range(count):
            _, done = road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec')
            assert road.worker.outcome == 'failed'
    return done


def test_checks_that_never_pass_are_counted_and_the_customer_is_told(road):
    done = failing_checks(road, K.MAX_STOPS - 1)
    assert written(road.worker.saved)['stops'] == K.MAX_STOPS - 1 and 'game_written_anew' not in done.final['evidence_json']
    road.worker.saved = None
    done = failing_checks(road, K.MAX_STOPS)
    assert written(road.worker.saved) is None and done.final['evidence_json']['game_written_anew'] is True


def test_a_build_that_ended_without_a_verdict_on_the_game_is_not_counted(road):
    failing_checks(road, 1, stop_reason='time_budget')
    assert written(road.worker.saved)['stops'] == 0


@pytest.mark.parametrize('lang', ['he', 'en', 'ar'])
def test_the_customer_reads_that_the_next_try_writes_the_game_anew(lang):
    from omni_prod.build_announcement import TEXT, message_for
    said_ = message_for(build_id='b', error_code='worker_exception', billing='released', lang=lang, resume_available=True, resume_from_build_id='a', written_anew=True)
    assert TEXT[lang]['written_anew'] in said_['content'] and TEXT[lang]['retry_saved'] not in said_['content'] and TEXT[lang]['refunded'] in said_['content']
    assert TEXT[lang]['written_anew'] not in message_for(build_id='b', error_code='worker_exception', billing='released', lang=lang, resume_available=True)['content']


def test_code_with_half_a_character_that_the_checker_refuses_twice_is_stored_as_text_and_repaired(road):
    broken = {**said(), 'code': HALF}
    calls, call = [], P.Model.complete_json

    def model(self, **kw):
        kw['user'].encode()
        calls.append(1)
        out = call(self, **kw)
        return broken if len(calls) <= 2 else out
    stored = []
    real = B._lenient

    def lenient(data, state):
        stored.append(data['code'])
        return real(data, state)
    with mock.patch.object(P.Model, 'complete_json', model), mock.patch.object(B, '_lenient', lenient):
        road.build(first=said(), repairs=(said(),))
    assert stored and all(c.encode('utf-8') for c in stored)


def test_the_failures_of_one_answer_are_not_counted_on_the_next(road):
    with pictures_do(road, LOOK, drew_nothing):
        road.build(first=said(), record_at='spec')
        saved, real, seen = road.worker.saved, B.check_code, []

        def stricter(code, limit):
            seen.append(1)
            return ['a new rule'] if len(seen) == 1 else real(code, limit)
        with mock.patch.object(B, 'check_code', stricter):           # the kept answer is refused, the model writes another one
            road.build(resume=saved, build='second', first=said(), record_at='spec')
    assert written(road.worker.saved)['failed'] == {SPRITES[-1]['role']: 1} and written(road.worker.saved)['stops'] == 1


def opaque():
    return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(OPAQUE).decode()}}]}}]}).encode())


def test_a_picture_without_the_transparent_background_counts_against_the_picture(road, monkeypatch):
    from omni_prod import game_studio_art as GA
    monkeypatch.setattr(GA, 'UNKNOWN_PAUSE_S', 0)
    with pictures_do(road, LOOK, opaque):
        road.build(first=said(), record_at='spec')
    kept = written(road.worker.saved)
    assert (kept['failed'], kept['stops']) == ({SPRITES[-1]['role']: 1}, 1)


def test_a_picture_that_does_not_fit_our_own_limit_counts_against_the_picture(road):
    from omni_prod import game_studio_art as GA
    real = GA._fit_png
    with mock.patch.object(GA, '_fit_png', lambda data, label, **kw: real(data, label, **({**kw, 'max_bytes': 10} if label == SPRITES[-1]['role'] else kw))):
        road.build(first=said(), record_at='spec')
    kept = written(road.worker.saved)
    assert (kept['failed'], kept['stops']) == ({SPRITES[-1]['role']: 1}, 1)


def test_the_last_reason_decides_not_the_one_of_the_first_try(road, monkeypatch):
    from omni_prod import game_studio_art as GA
    monkeypatch.setattr(GA, 'UNKNOWN_PAUSE_S', 0)
    tries = [drew_nothing]
    with pictures_do(road, LOOK, lambda: (tries.pop() if tries else refused_with(400))()):
        _, done = road.build(first=said(), record_at='spec')
    assert 'HTTP 400' in done.final['error_message'] and 'the first try: Google returned no image' in done.final['error_message']
    kept = written(road.worker.saved)
    assert (kept['failed'], kept['stops']) == ({}, 1)


@pytest.mark.parametrize('error, tries', [(ValueError, 2), (RuntimeError, K.MAX_STOPS)], ids=['of-the-text', 'any-other'])
def test_an_answer_that_breaks_every_build_after_its_pictures_is_let_go(road, error, tries):
    with mock.patch.object(B, '_patch', side_effect=error('broken after the pictures')):
        for n in range(tries):
            if n:
                assert written(road.worker.saved)['stops'] == n
            road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec', breaks=(error,))
            assert road.worker.outcome == 'failed'
    assert written(road.worker.saved) is None
    _, done = road.build(resume=road.worker.saved, build='last', first=said())
    assert road.worker.outcome == 'ready', done.final.get('error_message')


def test_the_owners_stop_and_the_time_limit_are_not_counted(road):
    from omni_prod.build_control import BuildCancelled, BuildDeadline
    for n, error in enumerate([BuildCancelled('stop'), BuildDeadline('time')] * 3):
        with mock.patch.object(B, '_patch', side_effect=error):
            road.build(first=NOBODY if n else said(), resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec', breaks=(BuildCancelled, BuildDeadline))
        kept = written(road.worker.saved)
        assert (kept['failed'], kept['stops']) == ({}, 0), error


HALF = GAME.replace("title: 't'", "title: 't\ud83d'", 1)


def test_half_a_character_goes_back_to_the_model_and_is_never_kept(road):
    assert HALF != GAME and any('line 1: half of a character' in p for p in B.check_code(HALF)) and B.check_code(HALF.replace('\ud83d', '\U0001f600')) == []
    asked, call = [], P.Model.complete_json

    def model(self, **kw):
        kw['user'].encode()                                          # what is sent can be sent
        asked.append(json.loads(kw['user']))
        out = call(self, **kw)
        return {**out, 'code': HALF} if len(asked) == 1 else out
    with mock.patch.object(P.Model, 'complete_json', model):
        _, done = road.build(first=said(), record_at='spec')
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    assert 'half of a character' in asked[1]['problems'][0] and written(road.worker.saved)['answer']['code'] == GAME


def test_an_older_answer_with_half_a_character_does_not_hold_the_customer(road):
    """The reviewer's probe: the checker of the day let it through, so every build that took it ended in an error of the text."""
    real = B.check_code
    with mock.patch.object(B, 'check_code', lambda code, limit: real(code.replace('\ud83d', ''), limit)):
        for n in range(2):
            road.build(first=NOBODY if n else {**said(), 'code': HALF}, resume=road.worker.saved if n else None, build=f'try-{n}', record_at='spec', breaks=(ValueError,))
            assert road.worker.outcome == 'failed'
        assert written(road.worker.saved) is None


def _broken(field):
    out = json.loads(json.dumps(said()))
    if field == 'look':
        out['sprites'][-1]['look'] += '\ud83d'
    elif field == 'backgrounds':
        out['backgrounds'][0] += '\ud83d'
    else:
        out[field] += '\ud83d'
    return out


@pytest.mark.parametrize('field', ['title', 'design_notes', 'backgrounds', 'look'])
def test_half_a_character_outside_the_code_costs_nothing(road, field):
    """It broke the build after every picture and clip was bought. A fresh answer and one that was already stored take the same road."""
    with mock.patch.object(B, '_ensure_sprites', side_effect=P.WorkerLost()):
        saved = road.build(first=_broken(field), dies=True)
    assert '\\ud83d' in json.dumps(written(saved)['answer'])
    _, done = road.build(resume=saved)
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    assert len(videos(road.files(done))) == CLIPS and all(f.encode() is not None for f in road.files(done).values())


def test_an_error_after_the_finished_game_was_stored_does_not_put_the_older_point_over_it(road):
    from omni_prod.autonomous_core import AutonomousProductEngine as Engine
    stored = []

    def write(pool, build_id, epoch, record):                        # as the database answers: with the record it holds now
        stored.append((record['stage'], 'written' in record))
        return record
    with mock.patch.object(B, '_ensure_sprites', side_effect=P.WorkerLost()):
        saved = road.build(first=said(), dies=True)                  # only a build that continues has a database in this harness
    with mock.patch.object(C, 'write_record', write), mock.patch.object(Engine, '_observed_failures', side_effect=KeyError('after the game')):
        road.build(resume=saved, breaks=(KeyError,))
    assert road.worker.outcome == 'failed' and stored == [('spec', True), ('code', False)]


def test_the_queues_own_time_limit_is_not_counted(road, monkeypatch):
    from omni_prod import verification_verdict as V

    class QueueTimeout(Exception):
        pass
    monkeypatch.setattr(V, 'queue_timeouts', lambda: (QueueTimeout,))
    with mock.patch.object(B, '_patch', side_effect=QueueTimeout('time')):
        road.build(first=said(), record_at='spec', breaks=(QueueTimeout,))
    kept = written(road.worker.saved)
    assert (kept['failed'], kept['stops']) == ({}, 0)


def test_an_error_while_counting_does_not_hide_the_error_of_the_build(road):
    with mock.patch.object(B, '_patch', side_effect=RuntimeError('the real one')), mock.patch.object(K, 'count_end', side_effect=KeyError('counting')):
        _, done = road.build(first=said(), breaks=(RuntimeError,))
    assert 'the real one' in done.final['error_message']


def test_what_is_counted_is_the_answer_that_was_kept_and_once_in_a_build():
    """The repairer answered since: the next try is still given the kept answer, not the newer one."""
    saves, inner = [], SimpleNamespace(complete_json=lambda **kw: {'code': kw['say']})
    gateway = K.AnswerGateway(inner, SimpleNamespace(rejection=None, fight_said=False, fight_denied=False, build_id='b'))
    writer = SimpleNamespace(gateway=gateway, state=gateway._state, save_point=saves.append, later_point=lambda: False)
    gateway.complete_json(say='kept')
    K.keep(writer, 'plan')
    gateway.complete_json(say='newer')
    K.count_end(writer, ValueError('x'))
    K.count_end(writer, ValueError('x'))
    assert len(saves) == 2 and saves[1]['written']['answer'] == {'code': 'kept'} and saves[1]['written']['stops'] == 1


def test_an_answer_the_checker_refused_is_never_kept(road):
    with mock.patch.object(B, 'check_code', lambda code, limit: ['never good enough']):
        road.build(first=said(), repairs=(said(), said(), said()), record_at='spec')
    assert road.worker.saved is None or written(road.worker.saved) is None


def test_a_kept_answer_that_todays_checker_refuses_goes_back_to_the_model_with_what_is_wrong(road):
    with mock.patch.object(B, '_ensure_sprites', side_effect=P.WorkerLost()):
        saved = road.build(first=said(), dies=True)
    real, seen = B.check_code, []

    def stricter(code, limit):
        seen.append(1)
        return ['a new rule'] if len(seen) == 1 else real(code, limit)
    asked, call = [], P.Model.complete_json

    def model(self, **kw):
        asked.append(json.loads(kw['user']))
        return call(self, **kw)
    with mock.patch.object(B, 'check_code', stricter), mock.patch.object(P.Model, 'complete_json', model):
        _, done = road.build(resume=saved, first=said())
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    asked = [a for a in asked if 'pictures' not in a]                 # the other call is the reviewer's look at the finished game
    assert [a.get('problems') for a in asked] == [['a new rule']] and asked[0]['refused_answer']['code'] == GAME


def test_a_kept_answer_that_cannot_be_read_is_said_and_the_plan_still_serves(road):
    """Its bytes changed, it is another build's, the storage did not answer, or another version wrote it: the model writes the game again and the build is not stopped."""
    with mock.patch.object(B, '_ensure_sprites', side_effect=P.WorkerLost()):
        store, record = road.build(first=said(), dies=True)
    ref, other, newer = record['written'], 'build-checkpoints/another/written-1.json', 'build-checkpoints/bld_src/written-2.json'
    store.put_bytes(other, store.get_bytes(ref['key']))
    data = json.dumps({**json.loads(store.get_bytes(ref['key'])), 'version': 99}).encode()
    store.put_bytes(newer, data)
    for bad, said_in_evidence in (({**ref, 'sha256': '0' * 64}, True), ({**ref, 'key': other}, True), ({**ref, 'key': 'build-checkpoints/bld_src/none.json'}, True),
                                  ({'key': newer, 'sha256': C.sha256_hex(data)}, False)):
        _, done = road.build(resume=(store, {**record, 'written': bad}), first={**said(), 'title': 'Written again'})
        assert road.worker.outcome == 'ready', done.final.get('error_message')
        assert 'Written again' in road.files(done)['index.html']
        evidence = json.dumps(done.final['evidence_json'], default=str)
        assert ("written_unusable" in evidence) is said_in_evidence and 'could not be read' not in evidence        # the detail is for the log only


def test_a_game_with_no_generated_art_keeps_no_answer():
    generator = B.free_game_engine(P.Model(), build_id='b', probe=P.Play(), owner=True, nightly=False).generator
    assert not hasattr(generator, 'save_point')


def test_what_the_first_build_settled_about_a_fighting_game_is_kept_with_the_answer(google, monkeypatch):  # noqa: F811
    """The words look like a fighting game and the model said twice that it is another game: the second answer holds only together with the first."""
    from tests import test_continue_game_roster as TR
    from tests.test_game_free_sprites import Gateway
    TR.worst_cut(monkeypatch, strip=TR.png('WEBP'), loop_mp4=TR.OK)
    fight, kept = TR.Fight(google), []
    other = {**answer(), 'fighting_game': TR.NOT_A_FIGHT}

    def writer(build, *answers):
        state = fight.state(build)
        engine = SimpleNamespace(game_state=state, generator=B.FreeGenerator(Gateway(list(answers)), state), _checkpoint=lambda stage, payload: kept.append((stage, payload)))
        K.install(engine)
        return state, engine.generator
    first, generator = writer('first', other, other)
    files = {f.path: f.content for f in generator.generate(None)}
    assert first.fight_choice['basis'] == 'model-twice' and [s for s, _ in kept] == ['spec']
    before = fight.bought()
    second, generator = writer('second')                             # no answers: a call to the model fails
    assert generator.continue_with(json.loads(json.dumps(kept[0][1]['written'])))
    again = {f.path: f.content for f in generator.generate(None)}
    assert second.fight_choice == first.fight_choice and fight.bought() == before and videos(again) == videos(files) and again['game.js'] == files['game.js']
