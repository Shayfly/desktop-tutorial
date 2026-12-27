"""A game that continues keeps Google's videos (after #905): the real builder, video provider, budget journal and make_clip against the local server of
tests/test_google_video.py. No Google call, no money. Mutations: tests/negative_controls/crash_resume.json (CONTINUE-VIDEO-*)."""
import functools
import json
from decimal import Decimal

import pytest

from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod import game_video as GV
from omni_prod.game_free import builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers import google_video as V
from omni_prod.provider_contracts import ProviderTaskState
from omni_prod.providers.image_provider import ContinuedJournal, continued_journal
from tests.test_game_free_sprites import ENV as PICTURE_ENV, Gateway, Transport, answer
from tests.test_game_motion import mp4_of, walking
from tests.test_google_video import A, ENV as VIDEO_ENV, OK, Durable, google, worker  # noqa: F401 -- `google` is the fixture: the local server that answers as Google does

ENV = {**PICTURE_ENV, **VIDEO_ENV}
STAGES = ['a flag waves', None, 'steam rises']
CUTS: dict = {}        # each motion is really cut once in this file: every clip of the local server is the same walk
CLIPS = 7 + 2          # the motions of the one hero, and the two stages where something moves


class Game:
    """One chain of builds: the first is `first`, and each `build` is asked over the same rows and the same storage, as the worker wires it (game_engine_for)."""

    def __init__(self, google):
        self.google, self.rows, self.store, self.pictures = google, Durable(), MemoryArtifactStore(), Transport()
        google.video = mp4_of(walking())

    def state(self, build, *, video=True):
        from omni_prod.providers.image_provider import build_image_provider
        rows = continued_journal(self.rows, build_id=build, picture_build_id='first', prefixes=(GA.art_prefix('first'),))
        journal = GV.budget_journal(rows, build_id='first', env=ENV, picture_cap=GA.MAX_IMAGES)
        studio = GV.open_studio('first', env=ENV, journal=journal, artifact_store=self.store, urlopen=self.google.urlopen, sleep=lambda s: None)
        plan = GA.ArtPlan(build_image_provider(ENV, journal=journal, artifact_store=self.store, urlopen=self.pictures),
                          lambda x: x, video=studio if video else None)
        state = B.FreeState(build_id=build, picture_build_id='first', art_plan=plan, owner=True)
        state.request = 'a space courier game'
        return state

    def make(self, state):
        said = {**answer(), 'backgrounds': STAGES}
        return {f.path: f.content for f in B.FreeGenerator(Gateway([said]), state).generate(None)}

    def repair(self, state, files):
        repairer = B.FreeRepairer(Gateway([answer()]), state)
        repairer.restore(files)
        assert repairer.can_repair()
        return {f.path: f.content for f in repairer.repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])}

    def paid(self):
        return len(self.google.paid())

    def priced(self):
        return [k for k in self.rows.keys_with_prefix('first:') if '|usd=' in k]


def videos(files):
    return {p for p in files if '148ai-motion' in p or '148ai-live' in p}


@pytest.fixture
def game(google, monkeypatch):
    cut = GM.make_motion
    monkeypatch.setattr(GM, 'make_motion', lambda data, *, role, motion, **kw: CUTS[motion] if motion in CUTS else CUTS.setdefault(motion, cut(data, role=role, motion=motion, **kw)))
    monkeypatch.setattr(GM, 'make_live_background', lambda mp4, *, stage: GM.LiveBackground(OK, A, 4.0, 0.0, {'stage': stage}))          # the loop check has its own tests; every clip of the server is a walk
    return Game(google)


def test_a_game_read_back_has_its_clips_and_writes_the_same_files(game):
    first = game.state('first')
    files = game.make(first)
    assert game.paid() == CLIPS == len(videos(files))
    again = game.state('second')
    B.restore_state(again, files)
    assert B._files(again) == files
    assert (again.art.motions, again.art.live, again.art.video_done, again.backgrounds) == (first.art.motions, first.art.live, first.art.video_done, first.backgrounds)
    assert again.art.report['video'] == first.art.report['video'] and len(again.art.report['motions']) == 7


def test_a_build_that_continues_buys_no_clip_it_has(game):
    first, second = game.state('first'), game.state('second')
    files = game.make(first)
    rows = game.rows.keys_with_prefix('first:')
    fixed = game.repair(second, files)
    assert game.paid() == CLIPS and videos(fixed) == videos(files)
    assert game.rows.keys_with_prefix('first:') == rows
    for said in ('clips', 'quoted_usd', 'build_spent_usd'):          # nor collects and counts one a second time
        assert second.art.report['video'][said] == first.art.report['video'][said], said


def test_a_continued_build_from_the_plan_collects_what_was_paid_for(game):
    files = game.make(game.state('first'))
    assert videos(game.make(game.state('second'))) == videos(files)
    assert game.paid() == CLIPS


def pending(monkeypatch, *late):
    """Google has the request of these clips and has not finished them; every other clip is ready at the first look."""
    real_clip, real_poll = GM.make_clip, V.GoogleVideoProvider.poll
    monkeypatch.setattr(GM, 'make_clip', lambda studio, **kw: real_clip(studio, **{**kw, 'wait': False}))
    monkeypatch.setattr(V.GoogleVideoProvider, 'poll', lambda self, handle: ProviderTaskState('RUNNING') if handle.idempotency_key.endswith(late) else real_poll(self, handle))


def failures(state):
    return state.art.report['motions_failed'] + state.art.report['live_failed']


def test_a_clip_that_was_paid_for_and_not_answered_is_collected_and_never_sent_again(game):
    first = game.state('first')
    with pytest.MonkeyPatch.context() as mp:
        pending(mp, ':pilot-walk', ':stage-0-loop')
        files = game.make(first)
    assert len(failures(first)) == 2 and all(x[GM.OPEN] and x['asked'] for x in failures(first)), failures(first)
    assert game.paid() == CLIPS and len(videos(files)) == CLIPS - 2
    second = game.state('second')
    fixed = game.repair(second, files)
    assert game.paid() == CLIPS == len(videos(fixed)) == len(game.priced())
    assert failures(second) == []
    assert Decimal(second.art.report['video']['quoted_usd']) == sum(Decimal(k.split('|usd=')[1]) for k in game.priced())


def test_a_request_with_no_known_outcome_is_not_sent_again_by_a_build_that_continues(game):
    game.google.posts = [(200, {'status': 'in_progress'}, ())]          # Google took one request and gave no id for it
    first = game.state('first')
    files = game.make(first)
    assert len(failures(first)) == 1 and failures(first)[0][GM.OPEN], failures(first)
    second = game.state('second')
    fixed = game.repair(second, files)
    assert game.paid() == CLIPS and videos(fixed) == videos(files) and len(game.priced()) == CLIPS
    assert 'not sent again' in failures(second)[0]['reason']


def test_a_clip_that_was_held_cost_nothing_and_is_bought_once_by_the_build_that_continues(game):
    first = game.state('first')
    with pytest.MonkeyPatch.context() as mp:
        real = GM.make_clip

        def held(studio, *, role, **kw):
            return real(studio, role=role, **{**kw, 'may_buy': lambda: 'no time is left'} if role == 'pilot-walk' else kw)
        mp.setattr(GM, 'make_clip', held)
        files = game.make(first)
    only = failures(first)
    assert len(only) == 1 and only[0]['asked'] is False and only[0][GM.OPEN], only
    assert game.paid() == CLIPS - 1 == len(game.priced())
    video = first.art.report['video']
    spent = Decimal(video['build_spent_usd'])
    assert video['clips'] == CLIPS - 1 and Decimal(video['quoted_usd']) == sum(Decimal(k.split('|usd=')[1]) for k in game.priced()) < spent
    second = game.state('second')
    assert len(videos(game.repair(second, files))) == CLIPS == game.paid()
    assert 'a space courier game' in json.dumps(game.google.paid()[-1][2])          # asked for in the words of this game, which are made again
    assert failures(second) == [] and Decimal(second.art.report['video']['build_spent_usd']) > spent


def test_a_clip_that_was_refused_for_good_is_not_asked_again(game, monkeypatch):
    real = GM.make_motion

    def refusing(data, *, role, motion, **kw):
        if motion == 'walk':
            raise GM.VideoError('it does not move')
        return real(data, role=role, motion=motion, **kw)
    monkeypatch.setattr(GM, 'make_motion', refusing)
    first = game.state('first')
    files = game.make(first)
    assert len(failures(first)) == 1 and GM.OPEN not in failures(first)[0]
    monkeypatch.setattr(GM, 'make_motion', real)
    second = game.state('second')
    assert videos(game.repair(second, files)) == videos(files) and game.paid() == CLIPS
    assert failures(second) == failures(first)


def test_a_game_made_without_video_is_given_none(game):
    files = game.make(game.state('first', video=False))
    assert 'backgrounds' not in json.loads(files[B.NOTES_FILE])
    second = game.state('second')
    fixed = game.repair(second, files)
    assert game.paid() == 0 and not videos(fixed) and second.art_plan.video is None
    assert second.video_off_by_version and 'made without video' in B._art_warning(second)          # and the build says so


def test_a_priced_row_keeps_its_key_whatever_prefixes_a_continued_build_wraps():
    """`|usd=<amount>` ends the key and is read back as money: a mark after it cannot be read, and a second row would buy the clip again."""
    for prefixes in ((GA.art_prefix('first'),), (GA.art_prefix('first'), GV.video_prefix('first'))):
        rows = Durable()
        GV.budget_journal(rows, build_id='first', env=ENV, picture_cap=40).begin_priced('first:game-video:punch', provider='g', usd='0.5')
        journal = GV.budget_journal(ContinuedJournal(rows, build_id='second', prefixes=prefixes), build_id='first', env=ENV, picture_cap=40)
        assert (journal.spent_usd(), journal.priced_at('first:game-video:punch')) == (Decimal('0.5'), Decimal('0.5'))
        assert journal.begin_priced('first:game-video:punch', provider='g', usd='0.7').preexisting
        assert journal.find('first:game-video:punch') is not None
        journal.begin('first:game-free-art:hero', provider='g')          # a picture is admitted against the same money
        assert {k for k in rows.keys_with_prefix('first:') if '|usd=' in k} == {'first:game-video:punch|usd=0.5'}


def test_a_character_the_first_build_paid_for_keeps_its_place_when_the_plan_is_full(game, monkeypatch):
    game.make(game.state('first', video=False))
    asked = len(game.pictures.calls)
    monkeypatch.setattr(GA, 'MAX_IMAGES', asked)
    second = game.state('second', video=False)
    game.make(second)
    assert (len(game.pictures.calls), second.dropped, sorted(second.art.sprites)) == (asked, [], ['pilot', 'rock'])


def test_the_worker_asks_for_the_clips_of_the_first_build(monkeypatch):
    from omni_prod import worker_tasks as W
    monkeypatch.setattr(W, 'game_engine_for', functools.partial(W.game_engine_for, picture_build_id='first'))
    plan = worker(monkeypatch, {'OMNI_GAME_VIDEO': 'owner', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'})['art_plan']
    journal = plan.video.provider.journal
    assert (plan.video.build_id, journal.prefix, journal.video_prefix) == ('first', 'first:', GV.video_prefix('first'))
    assert isinstance(journal.inner, ContinuedJournal) and journal.inner.asker == 'b1'


def test_a_game_with_no_generated_art_is_continued_without_video_and_says_so(game):
    files = dict(game.make(game.state('first', video=False)))
    notes = json.loads(files[B.NOTES_FILE])
    notes.pop('generated_art', None)
    files[B.NOTES_FILE] = json.dumps(notes)
    second = game.state('second')
    B.restore_state(second, files)
    assert second.art is None and second.video_off_by_version
