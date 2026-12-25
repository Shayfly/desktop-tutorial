"""A game that is stopped while its pictures or clips are being made goes on with the code the model already wrote (game_free/kept_answer.py).

The worker's own job, the real engine, save points, picture and video providers and their journals; the model, Google's pictures and Google's videos are scripted
(no network, no money). Mutations: tests/negative_controls/game_kept_answer.json."""
import io
import json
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

    def build(self, *, first=NOBODY, repairs=(), video=True, dies=None, **kw):
        real, model = B.free_game_engine, P.Model([], repairs, first=first)

        def with_art(*a, **k):
            return real(*a, **{**k, 'art_plan': self.game.state('first', video=video).art_plan, 'picture_build_id': 'first'})
        with mock.patch.object(B, 'free_game_engine', with_art):
            if dies is None:
                try:
                    self.worker.job(model, P.OFF, **kw)
                except (B.GameArtFailed, C.CheckpointUnusable):          # recorded by the job, and raised on to the queue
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


def refuses(road, role_words):
    """Google answers, and says it drew nothing, for the pictures whose request holds these words."""
    cls = road.game.pictures.__class__
    real = cls.__call__

    def call(self, req, **kw):
        if role_words in json.loads(req.data)['contents'][0]['parts'][0]['text']:
            self.calls.append({'url': req.full_url, 'body': json.loads(req.data)})
            return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'text': 'no'}]}}]}).encode())
        return real(self, req, **kw)
    return mock.patch.object(cls, '__call__', call)


def test_a_picture_that_failed_is_asked_again_without_writing_the_game_again_and_only_once(road):
    words = SPRITES[-1]['look']
    with refuses(road, words):
        _, done = road.build(first=said(), record_at='spec')
        assert road.worker.outcome == 'failed' and 'written' in road.worker.saved[1], done.final.get('error_message')
        first = road.worker.saved
        _, done = road.build(resume=first, record_at='spec')         # the look is refused again: the answer is let go
        assert road.worker.outcome == 'failed' and 'written' not in road.worker.saved[1]
        second = road.worker.saved
    _, done = road.build(resume=first)                               # Google draws it this time
    assert road.worker.outcome == 'ready', done.final.get('error_message')
    _, done = road.build(resume=second, first=said())            # nothing was kept: the model writes the game
    assert road.worker.outcome == 'ready', done.final.get('error_message')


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


def test_a_kept_answer_whose_bytes_changed_is_not_used(road):
    with mock.patch.object(B, '_ensure_sprites', side_effect=P.WorkerLost()):
        store, record = road.build(first=said(), dies=True)
    other = 'build-checkpoints/another/written-1.json'
    store.put_bytes(other, store.get_bytes(record['written']['key']))
    for ref in ({'key': record['written']['key'], 'sha256': '0' * 64}, {**record['written'], 'key': other}):
        _, done = road.build(resume=(store, {**record, 'written': ref}))
        assert road.worker.outcome == 'failed' and 'written' in done.final['error_message'], done.final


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
