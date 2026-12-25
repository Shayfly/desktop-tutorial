"""A continued build that only delivers a finished game takes the clips the first build paid for and never received (game_free/collect_videos.py). REAL here: free_game_engine and its
finished save point, the builder, the video provider, the budget journal and make_clip against the local server of tests/test_google_video.py. DOUBLED: the model's answer, the browser's
play and the cutting of a clip (tests/test_continue_game_video.py). No Google call, no money. Mutations: tests/negative_controls/crash_resume.json (COLLECT-VIDEO-*)."""
import base64

import pytest

from omni_prod import game_motion as GM
from omni_prod.autonomous_core import ResumePoint
from omni_prod.build_control import BuildCancelled, BuildControl, BuildDeadline, ControlledExecutor
from omni_prod.game_free import builder as B
from omni_prod.game_free import collect_videos as C
from omni_prod.page_locale import install as page_locale
from omni_prod.provider_contracts import ProviderTaskState
from omni_prod.providers import google_video as V
from omni_prod.verification_group import VerificationGroup
from tests.test_continue_game_video import CLIPS, failures, game, google, pending, videos  # noqa: F401 -- `game` and `google` are fixtures
from tests.test_continue_game_video import STAGES
from tests.test_game_free_limits import _FilesTestThreshold
from tests.test_game_free_playtest_review import FakeJournal
from tests.test_game_free_sprites import Gateway, answer

LATE = (':pilot-walk', ':stage-0-loop')
REQUEST = 'a space courier game'


class Play:
    """The browser's play. `refuses`: a page with this text in it fails."""

    def __init__(self):
        self.pages, self.refuses, self.raises, self.shots = [], None, None, {}

    def __call__(self, page, files=None, play=False):
        self.pages.append(page)
        if self.raises:
            raise self.raises
        bad = [{'kind': 'page_error', 'where': 'phone', 'message': 'the walk does not play'}] if self.refuses and self.refuses in page else []
        return {'ok': not bad, 'findings': bad, 'measures': {'computer': {'bot': {'status': 'won'}}, 'phone': {}, **({'playtest': {'status': 'done', 'info': [], 'shots': dict(self.shots)}} if play else {})}}


class Chain:
    """One chain of builds: `first` ends finished with two clips not back; `second` continues it."""

    def __init__(self, game, *, late=LATE, held=None):
        self.game, self.points, self.shots = game, [], {}
        with pytest.MonkeyPatch.context() as mp:
            pending(mp, *late)
            ask = GM.make_clip
            mp.setattr(GM, 'make_clip', lambda studio, *, role, **kw: ask(studio, role=role, **{**kw, 'may_buy': lambda: 'no time is left'} if role == held else kw))
            engine, _play = self.engine('first')
            engine.checkpoint_hook = lambda stage, payload: self.points.append((stage, payload))
            self.first = engine.build(REQUEST)
        assert self.first.status == 'ready' and self.points[-1][0] == 'finished', self.first.report
        self.paid = game.paid()

    def engine(self, build):
        state, play = self.game.state(build), Play()
        threshold = _FilesTestThreshold()
        engine = B.free_game_engine(Gateway([{**answer(), 'backgrounds': STAGES}]), build_id=build, picture_build_id='first', probe=play, owner=True, nightly=False, art_plan=state.art_plan,
                                    verification=lambda attach: VerificationGroup(threshold, [attach(threshold)]))
        page_locale(engine, REQUEST)          # the worker's own changes to every page, in the version that is stored
        engine.time_left = lambda: 5000
        engine.out_of_time = lambda: False
        return engine, play

    def second(self, *, late=(), change=None, before=None, **kw):
        point = self.points[-1][1]
        repo = {**point['repository'], **(change or {})}
        self.now, self.play = self.engine('second')
        self.play.shots = self.shots
        if before:
            before(self.now, self.play)
        self.delivered = self.now.build(REQUEST, resume=ResumePoint('finished', point['spec'], point['loop']['rounds'] if 'rounds' in point['loop'] else 0, repo, point['loop']))
        assert self.play.pages == [], 'a finished version is not played again by the engine'
        self.game_before = dict(vars(self.now.game_state))
        with pytest.MonkeyPatch.context() as mp:
            if late:
                pending(mp, *late)
            result = C.run(self.now, self.delivered, **{'resumed_stage': 'finished', 'continues': True, **kw})
        self.said = C.evidence(self.now).get('game_paid_videos')
        assert self.game.paid() == self.paid and self.now.repairer.gateway.calls == [], 'nothing is bought and no model is asked'
        return result

    def kept(self, result, status):
        assert result is self.delivered and self.said['status'] == status and self.said['result'] == 'unchanged', self.said
        assert vars(self.now.game_state) == self.game_before


@pytest.fixture
def chain(game):
    return Chain(game)


def test_the_paid_clips_are_received_and_the_checked_version_with_them_is_delivered(chain):
    assert len(videos(chain.first.repository)) == CLIPS - 2
    result = chain.second()
    assert (chain.said['status'], chain.said['result'], len(chain.said['received'])) == ('collected', 'replaced', 2), chain.said
    assert result.status == 'ready' and result.report.passed and len(videos(result.repository)) == CLIPS
    assert len(chain.play.pages) == 1 and chain.play.pages[0] == result.repository[B.PAGE_FILE]          # the version that ships is the one that was played, once
    changed = {p for p in result.repository if result.repository[p] != chain.first.repository.get(p)}
    assert changed == {*chain.said['received'], B.PAGE_FILE, B.NOTES_FILE, B.ART_FILE}
    assert failures(chain.now.game_state) == []


def test_a_failed_check_brings_back_the_version_that_was_checked(chain):
    def refuse(engine, play):
        play.refuses = 'pilot-walk'
        engine.executor._stages[0].last_behavior = kept[0]
    kept = [{'status': 'PASS', 'summary': 'the version that was checked'}]
    chain.kept(chain.second(before=refuse), 'rejected')
    assert 'the walk does not play' in chain.said['reason'] and chain.now.executor._stages[0].last_behavior is kept[0]


def test_a_failed_check_is_in_the_evidence_and_not_in_the_live_log(chain):
    """The line of a failed check says that it is being repaired. Nothing is repaired here."""
    log = []

    def controlled(engine, play):
        play.refuses = 'pilot-walk'
        control = BuildControl(None, 'second')
        control.log = lambda kind, message: log.append((kind, message))
        control.new_work = control.checkpoint = control.flush_attempts = lambda: None
        engine.executor = ControlledExecutor(engine.executor, control)
    chain.kept(chain.second(before=controlled), 'rejected')
    assert 'the walk does not play' in chain.said['reason'] and [x for x in log if x[0] == 'check'] == []
    assert not chain.now.executor.execute(repository={**chain.delivered.repository, B.PAGE_FILE: 'pilot-walk'}, spec=chain.delivered.spec).passed
    assert [x[0] for x in log] == ['check'] and log[0][1].endswith('מתקן.'), 'every other check still says what failed'


def test_a_defect_of_the_check_or_its_deadline_does_not_take_the_finished_game(chain):
    for exc in (RuntimeError('the browser died'), BuildDeadline('over')):
        def broken(engine, play, exc=exc):
            inner = engine.executor.execute
            engine.executor.execute = lambda **kw: (_ for _ in ()).throw(exc) if kw else inner()
        chain.kept(chain.second(before=broken), 'failed')


def test_the_owners_stop_is_not_swallowed(chain):
    def stop(engine, _play):
        engine.repairer.gateway.stop_check = lambda: (_ for _ in ()).throw(BuildCancelled('stopped by its owner'))
    with pytest.raises(BuildCancelled):
        chain.second(before=stop)


def test_clips_that_are_still_not_ready_end_the_collection_at_its_limit(chain, monkeypatch):
    """Google is really asked and waited for (nothing here says "do not wait"), and it never finishes."""
    monkeypatch.setattr(C, 'COLLECT_SECONDS', 1.5)
    real, polls = V.GoogleVideoProvider.poll, []

    def poll(self, handle):
        polls.append(handle.idempotency_key)
        return ProviderTaskState('RUNNING') if handle.idempotency_key.endswith(LATE) else real(self, handle)
    monkeypatch.setattr(V.GoogleVideoProvider, 'poll', poll)
    chain.kept(chain.second(), 'nothing_received')
    assert len({k for k in polls if k.endswith(LATE)}) == 2 and chain.play.pages == []
    assert 1 <= chain.said['seconds'] < 5, chain.said


def test_the_limit_is_two_minutes():
    assert C.COLLECT_SECONDS == 120


def test_one_clip_that_came_is_used_without_the_other(chain, monkeypatch):
    monkeypatch.setattr(C, 'COLLECT_SECONDS', 4)
    result = chain.second(late=LATE[:1])
    assert chain.said['status'] == 'collected' and len(videos(result.repository)) == CLIPS - 1
    assert [x[GM.OPEN] for x in failures(chain.now.game_state)] == [True]


def test_a_clip_that_was_never_bought_is_not_bought_now(game):
    chain = Chain(game, late=(), held='pilot-walk')
    assert len(videos(chain.first.repository)) == CLIPS - 1 == chain.paid
    chain.kept(chain.second(), 'nothing_received')
    assert chain.now.repairer.gateway.calls == []


def test_a_stored_version_the_builder_does_not_write_is_delivered_as_it_is(chain):
    page = chain.first.repository[B.PAGE_FILE]
    chain.kept(chain.second(change={B.PAGE_FILE: page + '<!-- written by other code -->'}), 'not_used')
    assert chain.play.pages == []


def test_it_does_not_start_without_the_time_for_its_check(chain):
    def short(engine, _play):
        engine.time_left = lambda: C.COLLECT_SECONDS + C.MIN_SECONDS_FOR_CHAIN - 1
    chain.kept(chain.second(before=short), 'not_run')


def test_a_recovered_or_plan_governed_build_delivers_what_it_has(chain):
    from omni_prod.agent_os.recorder import PlanAdmittedExecutor
    chain.kept(chain.second(recovered=True), 'not_run')

    def governed(engine, _play):
        engine.executor = PlanAdmittedExecutor(engine.executor, None)
    chain.kept(chain.second(before=governed), 'not_run')
    assert 'plan' in chain.said['reason']


def test_only_a_continued_build_that_delivers_a_finished_game_is_asked(chain):
    for kw in ({'continues': False}, {'resumed_stage': 'round'}, {'resumed_stage': None}):
        assert chain.second(**kw) is chain.delivered and chain.said is None, kw


def test_the_paid_picture_review_does_not_run_on_this_check(chain, monkeypatch):
    for name in ('OMNI_GAME_PLAYTEST', 'OMNI_GAME_PLAYTEST_REVIEW'):
        monkeypatch.setenv(name, 'owner')
    seen = []
    chain.shots = {name: base64.b64encode(b'\xff\xd8\xff' + name.encode()).decode() for name in B.P.PLAYTEST_SHOTS}
    monkeypatch.setattr('omni_prod.game_free.playtest_review.PlaytestReviewer.review', lambda self, shots: seen.append(shots) or {})

    def journal(engine, _play):
        engine.executor._stages[0].review_journal = FakeJournal()
        chain.gate = engine.executor._stages[0].review_gateway
    chain.second(before=journal)
    assert chain.said['status'] == 'collected' and seen == []
    assert chain.gate is not None and chain.now.executor._stages[0].review_gateway is chain.gate
