"""With the Venice trial on, the moving backgrounds are Google's and the characters stay with Venice, under ONE cap of 3 USD for all video (the owner
2026-12-27). The real providers, client, budget journal and video step; only the two HTTP exchanges are faked (one `urlopen`). No live call, no spend.
What this cannot prove: that either live service answers the same way, what Google bills, or that its loop really closes."""
import base64
import functools
import json
import threading
from decimal import Decimal
from email.message import Message
from io import BytesIO
from urllib import error

import pytest
from PIL import Image

from omni_prod import game_lines as GL
from omni_prod import game_motion as GM
from omni_prod import game_video as GV
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers import venice_video as VV
from omni_prod.providers.google_video import GoogleVideoProvider
from omni_prod.providers.image_provider import continued_journal
from tests.test_game_free_art import Durable, png
from tests.test_game_motion import mp4_of, walking
from tests.test_venice_video import ENV as VENICE_ENV
from tests.test_venice_video import Answer, Art, Venice, crowd

GOOGLE = 'https://generativelanguage.googleapis.com/v1beta/interactions'
ENV = {**VENICE_ENV, 'GEMINI_API_KEY': 'test-only-google-key'}
HEAD = ['hero-walk', 'hero-run', 'hero-strike-a', 'hero-strike-b', 'hero-idle']


@functools.lru_cache(maxsize=None)
def closed_loop() -> bytes:
    """A real MP4 whose last frame meets its first, so the real loop check passes."""
    return mp4_of([Image.new('RGB', (640, 360), (30, 60, 200))] * 24)


class Both(Venice):
    """Venice as in test_venice_video, and Google's documented endpoints beside it. `google`: scripted answers of POST /interactions before the
    normal one: (status, body). `order`: every paid request of both, in the order it was sent."""

    def __init__(self, price='0.15'):
        super().__init__(price)
        self.google, self.posts, self.order, self.loop = [], [], [], closed_loop()
        self.lock = threading.Lock()

    def urlopen(self, req, timeout=None):
        if not req.full_url.startswith(GOOGLE):
            if req.full_url.endswith('/video/queue'):
                with self.lock:
                    self.order.append('venice')
            return super().urlopen(req, timeout)
        if req.get_method() == 'POST':
            with self.lock:
                self.posts.append(json.loads(req.data))
                self.order.append('google')
                scripted = self.google.pop(0) if self.google else None
                number = len(self.posts)
            if scripted:
                status, data = scripted
                if isinstance(status, BaseException):
                    raise status
                raise error.HTTPError('u', status, 'no', Message(), BytesIO(json.dumps(data).encode()))
            return self.say(200, {'id': f'int-{number}', 'status': 'in_progress'})
        video = {'type': 'video', 'mime_type': 'video/mp4', 'data': base64.b64encode(self.loop).decode()}
        return self.say(200, {'id': req.full_url.rsplit('/', 1)[1], 'status': 'completed', 'steps': [{'type': 'model_output', 'content': [video]}]})


@pytest.fixture(autouse=True)
def scarce(monkeypatch):
    """A scarce budget for the tests of the ORDER the money buys in (the cap of 2026-12-27: 3 USD, 20 clips). The cap of today is held at its edge in
    test_venice_video.test_ten_dollars_of_video_is_the_edge_of_a_build."""
    monkeypatch.setattr(VV.VeniceVideoProvider, 'trial_limits', (20, Decimal('3.00')))


def desk(both, *, inner=None, store=None, env=ENV, build='b1'):
    journal = GV.budget_journal(inner if inner is not None else Durable(), build_id=build, env=env, picture_cap=40)
    return GV.open_studio(build, env=env, journal=journal, artifact_store=store if store is not None else MemoryArtifactStore(), urlopen=both.urlopen,
                          sleep=lambda s: None, account_id='usr_GCWlMxENgr9vpwph')


def no_figure(*a, **k):
    raise GM.VideoError('the fixture is no figure on green')


def step(art, studio, monkeypatch, *, backgrounds=('flags move',), cut=False, **kw):
    """The real video step. The fixture's clip is no figure on green, so cutting a character fails: what is checked is what was asked, paid and said."""
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
    if not cut:          # the characters' cut is not what is tested here, and it is slow; the loop's own check of the file is real
        monkeypatch.setattr(GM, 'make_motion', no_figure)
    GM.draw_videos(studio, art, looks={'hero': 'a fighter'}, shows_person=kw.pop('shows_person', False), chars_limit=50_000_000,
                   backgrounds=list(backgrounds), **{'parallel': 1, **kw})
    return art.report['video']


def asked(monkeypatch):
    roles = []
    real = GV.make_clip
    monkeypatch.setattr(GM, 'make_clip', lambda studio, *, role, **kw: (roles.append(role), real(studio, role=role, **kw))[1])
    return roles


def loop_clip(studio, stage=0):
    return GV.make_clip(studio.loops, role=f'stage-{stage}-loop', first_frame=(png('blue'), 'image/png'), last_frame=(png('blue'), 'image/png'),
                        description='flags move', seconds=8, shows_person=False)


def walk_clip(studio, role):
    return GV.make_clip(studio, role=role, first_frame=(png('green'), 'image/png'), description='walks', seconds=5, shows_person=False)


def two_stages():
    art = crowd()
    art.stages = ['s.png', 's.png']
    return art


def test_the_backgrounds_get_googles_provider_on_the_same_journal_at_googles_own_resolution():
    studio = desk(Both())
    assert type(studio.provider) is VV.VeniceVideoProvider and type(studio.loops.provider) is GoogleVideoProvider
    assert studio.loops.provider.journal is studio.provider.journal and studio.loops.build_id == studio.build_id and studio.loops.library is None
    assert studio.loops.resolution == '720p' and studio.loops_off == ''
    assert desk(Both(), env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '360p'}).loops.resolution == '360p'
    assert desk(Both(), env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '480p'}).loops.resolution == '720p'          # the trial's own size
    google = desk(Both(), env={**ENV, 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'})
    assert google.loops is None and google.loops_off == '' and google.provider.journal.video_limits is None


@pytest.mark.parametrize('resolution,loop_usd', [('360p', '0.2356'), ('720p', '0.61')])
def test_the_main_characters_then_one_background_then_the_rest_under_three_dollars(resolution, loop_usd, monkeypatch):
    both, art, roles = Both(), two_stages(), asked(monkeypatch)
    studio = desk(both, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': resolution})
    rep = step(art, studio, monkeypatch, backgrounds=['flags move', 'water flows'])
    assert roles[:8] == HEAD + ['e1-walk', 'stage-0-loop', 'hero-hit']          # the two main characters, the first background, then the rest
    assert roles.count('stage-0-loop') == 1 and 'stage-1-loop' not in roles          # the second loop comes after every character clip, and the money is used up
    motions = len(both.queued())
    assert len(both.posts) == 1 and motions == int((Decimal('3.00') - Decimal(loop_usd)) // Decimal('0.15'))
    assert Decimal(rep['build_spent_usd']) == Decimal('0.15') * motions + Decimal(loop_usd) <= Decimal('3.00')
    assert both.posts[0]['response_format'] == {'type': 'video', 'duration': '8s', 'resolution': resolution, 'aspect_ratio': '16:9', 'delivery': 'uri'}
    assert [p['type'] for p in both.posts[0]['input']] == ['image', 'image', 'text']          # the loop keeps its end frame
    assert all('end_image_url' not in q for q in both.queued())
    assert art.live == {0: 'assets/148ai-live-0.mp4'} and rep['clips'] == motions + 1
    assert art.report['live'][0]['provider'] == 'google_video' and art.report['live'][0]['clip_id'] == 'int-1'
    assert rep['trial']['backgrounds'] == {'provider': 'google_video', 'model': 'gemini-omni-1.2-flash', 'resolution': resolution, 'price_verified': False}
    left = {x.get('stage'): x['reason'] for x in rep['not_asked'] if 'stage' in x}
    assert list(left) == [1] and '3.00 USD for all video' in left[1]


def test_a_loop_the_money_cannot_pay_keeps_nothing_from_the_characters(monkeypatch):
    """1.20 USD left: the six clips of the two main characters leave 0.30, the loop of 0.61 is not asked, and the characters' clips after it are."""
    both, inner, store = Both(price='0.30'), Durable(), MemoryArtifactStore()
    studio = desk(both, inner=inner, store=store)
    for n in range(6):
        walk_clip(studio, f'old-{n}')
    both.price = '0.15'
    rep = step(Art(), desk(both, inner=inner, store=store), monkeypatch)
    assert not both.posts and len(both.queued()) == 14 and Decimal(rep['build_spent_usd']) == Decimal('3.00')
    assert [x for x in rep['not_asked'] if 'stage' in x][0]['reason'].startswith(GM.VIDEO_CAP)


def test_the_one_cap_is_checked_before_each_request_of_either_provider():
    both, inner, store = Both(), Durable(), MemoryArtifactStore()
    studio = desk(both, inner=inner, store=store)
    for n in range(17):
        walk_clip(studio, f'c{n}')
    with pytest.raises(GV.VideoError) as exc:
        loop_clip(desk(both, inner=inner, store=store))          # 2.55 + 0.61
    assert exc.value.code == 'cap' and '3.00 USD' in exc.value.reason and not both.posts
    both, inner, store = Both(), Durable(), MemoryArtifactStore()
    for n in range(4):
        loop_clip(desk(both, inner=inner, store=store), stage=n)          # 2.44
    for n in range(3):
        walk_clip(desk(both, inner=inner, store=store), f'c{n}')          # 2.89
    with pytest.raises(GV.VideoError) as exc:
        walk_clip(desk(both, inner=inner, store=store), 'c3')
    assert exc.value.code == 'cap' and len(both.queued()) == 3 and len(both.posts) == 4


def test_parallel_workers_of_both_providers_cannot_pass_the_cap():
    both, inner, store = Both(), Durable(), MemoryArtifactStore()
    codes, go = [], threading.Barrier(24)

    def one(n):
        studio = desk(both, inner=inner, store=store)          # its own worker: only the durable journal is shared
        go.wait()
        try:
            loop_clip(studio, stage=n) if n % 3 == 0 else walk_clip(studio, f'c{n}')
        except GV.VideoError as exc:
            codes.append(exc.code)
    threads = [threading.Thread(target=one, args=(n,)) for n in range(24)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    spent = desk(both, inner=inner, store=store).provider.journal.spent_usd()
    assert spent <= Decimal('3.00') and set(codes) == {'cap'}
    assert spent == Decimal('0.61') * len(both.posts) + Decimal('0.15') * len(both.queued())


@pytest.mark.parametrize('answer', [(TimeoutError('slow'), None), (500, {'error': {'message': 'boom'}})])
def test_an_unknown_outcome_at_google_stays_in_the_cap_and_is_not_sent_again_also_by_a_continuing_build(answer):
    both, inner, store = Both(), Durable(), MemoryArtifactStore()
    both.google = [answer]
    for build in ('b1', 'b2'):
        rows = continued_journal(inner, build_id=build, picture_build_id='b1', prefixes=('b1:game-art:',))
        journal = GV.budget_journal(rows, build_id='b1', env=ENV, picture_cap=40)
        studio = GV.open_studio('b1', env=ENV, journal=journal, artifact_store=store, urlopen=both.urlopen, sleep=lambda s: None)
        with pytest.raises(GV.VideoError) as exc:
            loop_clip(studio)
        assert exc.value.code == 'unknown_outcome'
        assert studio.provider.journal.spent_usd() == Decimal('0.61') and studio.provider.journal.video_left() == (19, Decimal('2.39'))
    assert len(both.posts) == 1


def test_a_later_round_and_a_continued_build_buy_nothing_twice(monkeypatch):
    both, inner, store = Both(), Durable(), MemoryArtifactStore()
    step(Art(), desk(both, inner=inner, store=store), monkeypatch)
    bought = (len(both.queued()), len(both.posts))
    again = Art()
    rep = step(again, desk(both, inner=inner, store=store), monkeypatch)
    assert bought[1] == 1 and (len(both.queued()), len(both.posts)) == bought
    assert again.live == {0: 'assets/148ai-live-0.mp4'} and Decimal(rep['build_spent_usd']) == Decimal('0.15') * bought[0] + Decimal('0.61')


def motions_bought(art, both):
    return len(both.queued()), sorted(x['reason'][:6] for x in art.report['motions_failed'])


@pytest.mark.parametrize('case', ['refused', 'quota', 'unknown', 'no_key', 'bad_key'])
def test_googles_failure_keeps_the_still_background_and_every_character_clip_and_says_so(case, monkeypatch):
    monkeypatch.setattr(GM, 'RATE_WAIT_S', 0.01)
    monkeypatch.setattr(GM, 'RATE_BUDGET_S', 0.0)          # a limit of one provider that leaked into the other would show at once
    healthy, fine = Both(), Art()
    step(fine, desk(healthy), monkeypatch)
    both, art, env = Both(), Art(), ENV
    if case == 'refused':
        both.google = [(403, {'error': {'message': 'blocked'}})]
    elif case == 'quota':
        both.google = [(429, {'error': {'message': 'quota'}})] * 20
    elif case == 'unknown':
        both.google = [(TimeoutError('slow'), None)]
    elif case == 'no_key':
        env = {k: v for k, v in ENV.items() if k != 'GEMINI_API_KEY'}
    else:
        env = {**ENV, 'GEMINI_API_KEY': 'a key with spaces'}
    rep = step(art, desk(both, env=env), monkeypatch)
    assert motions_bought(art, both) == motions_bought(fine, healthy) and len(both.queued()) == 12
    assert art.live == {} and art.stages == ['s.png']          # the still picture stays
    outcome = GL.video_outcome(art, ['flags move'])
    said = [x for x in outcome['failed'] + outcome['not_asked'] if x['clip'] == 'stage 0']
    want = {'refused': 'refused:', 'quota': 'rate_limited:', 'unknown': 'unknown_outcome:', 'no_key': 'GEMINI_API_KEY', 'bad_key': 'GEMINI_API_KEY'}[case]
    assert len(said) == 1 and want in said[0]['reason'], said
    assert GL.LINES['en']['one_still'] in GL.videos(Living(art), 'en', ['flags move'])
    if case.endswith('_key'):
        assert not both.posts and rep['backgrounds_not_asked']['stages'] == [0]


class Living:
    """The art with one motion in the game, so the line counts the still background on its own (not "no videos at all")."""

    def __init__(self, art):
        self.__dict__.update(art.__dict__)
        self.motions = {'hero': {'walk': {}}}


@pytest.mark.parametrize('case', ['refused', 'quota', 'down', 'no_key'])
def test_venices_failure_keeps_the_moving_background_and_gives_no_character_to_google(case, monkeypatch):
    both, art, env = Both(), Art(), ENV
    if case == 'refused':
        both.queue = [(402, {'error': 'no credit'})] * 30
    elif case == 'quota':
        both.queue = [(429, {'error': 'slow down'})] * 30
    elif case == 'down':
        both.queue = [(OSError('down'), None)] * 30
    else:
        env = {k: v for k, v in ENV.items() if k != 'VENICE_API_KEY1'}
    rep = step(art, desk(both, env=env), monkeypatch)
    assert art.live == {0: 'assets/148ai-live-0.mp4'} and len(both.posts) == 1 and not art.motions
    assert art.report['motions_failed'] and len(art.report['motions_failed']) + len(rep.get('not_asked', [])) == 12
    if case == 'no_key':
        assert not both.seen and all('VENICE_API_KEY1' in x['reason'] for x in art.report['motions_failed'])
        assert Decimal(rep['build_spent_usd']) == Decimal('0.61')


def test_a_venice_key_that_went_missing_leaves_a_paid_clip_open():
    both, inner, store = Both(), Durable(), MemoryArtifactStore()
    both.retrieve = [(200, {'status': 'PROCESSING'})]
    studio = desk(both, inner=inner, store=store)
    with pytest.raises(GV.VideoError):
        GV.make_clip(studio, role='walk', first_frame=(png('green'), 'image/png'), description='walks', seconds=5, shows_person=False, wait=False)
    keyless = desk(both, inner=inner, store=store, env={k: v for k, v in ENV.items() if k != 'VENICE_API_KEY1'})
    with pytest.raises(GV.VideoError) as exc:
        walk_clip(keyless, 'walk')
    assert exc.value.code == 'timeout' and 'VENICE_API_KEY1' in exc.value.reason and len(both.queued()) == 1
    assert keyless.provider.journal.spent_usd() == Decimal('0.15')


@pytest.mark.parametrize('marked', ['stage_from_photo', 'every_picture_shows_a_person'])
def test_a_background_is_never_sent_with_the_person_of_a_photo(marked, monkeypatch):
    both, art = Both(), Art()
    if marked == 'stage_from_photo':
        art.report['images'] = [{'role': 'stage-1', 'from_photo': True}]
        step(art, desk(both), monkeypatch, consent='agreed on screen: drawing and video clips')
        assert 'person of the photo' in art.report['live_failed'][0]['reason']
    else:
        step(art, desk(both), monkeypatch, shows_person=True, consent='agreed on screen: drawing and video clips')
    assert not both.posts and not art.live and both.queued()


def test_the_evidence_names_the_provider_of_every_clip(monkeypatch):
    both, art = Both(), Art()
    both.retrieve = []
    walk = mp4_of(walking())
    real = both.urlopen
    both.urlopen = lambda req, timeout=None: Answer(200, walk, 'video/mp4') if req.full_url.endswith('/video/retrieve') else real(req, timeout)
    step(art, desk(both), monkeypatch, cut=True)
    assert art.report['motions'] and {x['provider'] for x in art.report['motions']} == {'venice_video'}
    assert [x['provider'] for x in art.report['live']] == ['google_video']


def test_the_first_loop_waits_for_the_two_main_characters_and_the_others_for_all():
    job = lambda role, motion: ('motion', role, 'hero' if role == 'hero' else 'enemy', motion)          # noqa: E731
    jobs = [job('hero', m) for m in VV.TRIAL_MOTIONS] + [job(r, 'walk') for r in ('e1', 'e2', 'e3')] + [job(r, 'run') for r in ('e1', 'e2')] + [job('hero', 'hit')]
    loops = [('live', n, 'stage', 'x') for n in (1, 2, 3)]
    got, last = GM._with_loops(jobs, loops, 'hero', VV.TRIAL_MOTIONS, 1)
    assert [(j[1], j[3]) if j[0] == 'motion' else j[1] for j in got] == (
        [('hero', m) for m in VV.TRIAL_MOTIONS] + [('e1', 'walk'), ('e1', 'run'), 1, ('e2', 'walk'), ('e3', 'walk'), ('e2', 'run'), ('hero', 'hit'), 2, 3])
    assert last == set(loops[1:])


def test_a_second_background_is_bought_after_every_character_clip_also_the_ones_bought_last(monkeypatch):
    """At 360p the money pays for everything of a two-character game: the standing of the enemy is a "later" clip and still comes before the second loop."""
    both, art, roles = Both(), Art(), asked(monkeypatch)
    art.stages = ['s.png', 's.png']
    rep = step(art, desk(both, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '360p'}), monkeypatch, backgrounds=['flags move', 'water flows'])
    assert 'not_asked' not in rep and len(both.posts) == 2 and roles[-2:] == ['enemy-idle', 'stage-1-loop'], roles


def moving_twice(both, monkeypatch, *, env=None):
    """Two moving stages at Google's 360p, the price at which the plan has money for one loop and leaves the second to the characters' clips."""
    art = two_stages()
    env = {**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '360p', **(env or {})}
    studio = desk(both, env=env)
    rep = step(art, studio, monkeypatch, backgrounds=['flags move', 'water flows'])
    return art, studio, rep


def cap_named(rep):
    return [x for x in rep.get('not_asked', []) if x['reason'].startswith(GM.VIDEO_CAP)] + [rep['not_asked_reason'] for _ in [0] if 'video cap' in rep.get('not_asked_reason', '')]


def test_venice_refusing_every_character_leaves_the_money_for_every_background(monkeypatch):
    both = Both()
    both.queue = [(402, {'error': 'no credit'})] * 60
    art, _studio, rep = moving_twice(both, monkeypatch)
    assert art.live == {0: 'assets/148ai-live-0.mp4', 1: 'assets/148ai-live-1.mp4'} and len(both.posts) == 2
    assert not [x for x in rep.get('not_asked', []) if 'stage' in x] and not cap_named(rep), rep.get('not_asked_reason')
    assert rep['not_asked'] and all(x['reason'] == GM.NOT_REACHED for x in rep['not_asked'])          # what stays unasked says why, truly
    assert Decimal(rep['build_spent_usd']) < Decimal('3.00') and rep['trial']['backgrounds']['price_verified'] is False


def test_a_missing_venice_key_takes_no_money_of_the_plan_and_both_backgrounds_move(monkeypatch, caplog):
    from types import SimpleNamespace

    from omni_prod.game_free import builder as B
    both = Both()
    keyless = {k: v for k, v in ENV.items() if k != 'VENICE_API_KEY1'}
    art = two_stages()
    studio = desk(both, env={**keyless, 'OMNI_GAME_VIDEO_RESOLUTION': '360p'})
    with caplog.at_level('WARNING', logger='omni.game_motion'):
        rep = step(art, studio, monkeypatch, backgrounds=['flags move', 'water flows'])
        rep = step(art, studio, monkeypatch, backgrounds=['flags move', 'water flows'])          # a second round of the same build
    assert art.live == {0: 'assets/148ai-live-0.mp4', 1: 'assets/148ai-live-1.mp4'} and len(both.posts) == 2 and not both.seen
    assert 'not_asked' not in rep and 'blocked' not in rep
    errors = [r.getMessage() for r in caplog.records if r.levelname == 'ERROR']
    assert errors == ['game video: no character video: VENICE_API_KEY1 is missing'], errors
    failed = art.report['motions_failed']
    assert failed and {x['reason'] for x in failed} == {GM.NO_VENICE_KEY} and not any('no_price' in x['reason'] for x in failed)
    state = SimpleNamespace(art=art, backgrounds_asked=['a', 'b'], code='')
    assert B._art_warning(state).startswith('no character video: VENICE_API_KEY1 is missing.')
    for lang, first in (('en', 'no character video: VENICE_API_KEY1 is missing.'), ('he', 'אין סרטוני דמויות'), ('ar', 'لا مقاطع فيديو للشخصيات')):
        said = []
        B._say_videos(SimpleNamespace(art=art, backgrounds_asked=['a', 'b'], lang=lang), lambda level, line: said.append(line))
        assert len(said) == 1 and said[0].startswith(first), said


def test_the_pictures_money_counts_a_background_still_to_come_at_googles_price():
    from omni_prod import game_layers as LY
    from omni_prod import game_roster as R
    studio = desk(Both())
    report = {'live_failed': [{'stage': 0, GM.OPEN: True}]}
    left = R.money_left(studio, LY.KEPT_PICTURES)
    loop = R.clip_usd(studio.loops, LY.CLIP_SECONDS[1])
    assert loop and LY._pictures_affordable(None, studio, report) == int((left - loop) // studio.provider.journal.picture_usd)


def test_with_clips_from_the_library_the_missing_key_costs_only_the_new_ones():
    from types import SimpleNamespace

    from omni_prod.game_free import builder as B
    art = Art()
    art.report['video'] = {'character_key_missing': True}
    art.motions = {'hero': {'walk': {}}}
    assert B._art_warning(SimpleNamespace(art=art, backgrounds_asked=[], code='')).startswith('no new character video: VENICE_API_KEY1 is missing.')
    said = []
    B._say_videos(SimpleNamespace(art=art, backgrounds_asked=[], lang='en'), lambda level, line: said.append(line))
    assert said and said[0].startswith('no new character video:'), said


def refusing(both, *numbers):
    """Venice refuses (HTTP 422, nothing charged) the video requests with these numbers, counted from 1 in the order they are sent."""
    real, sent = both.urlopen, []

    def urlopen(req, timeout=None):
        if req.full_url.endswith('/video/queue'):
            sent.append(req)
            if len(sent) in numbers:
                raise error.HTTPError('u', 422, 'no', Message(), BytesIO(b'{"error": "refused"}'))
        return real(req, timeout)

    both.urlopen = urlopen
    return sent


def planned_calls(monkeypatch):
    """(character clips, loops, not asked) of two moving stages at 360p when nothing is refused."""
    both = Both()
    sent = refusing(both)
    _art, _studio, rep = moving_twice(both, monkeypatch)
    return len(sent), len(both.posts), len(rep['not_asked'])


def test_money_freed_by_a_few_refusals_goes_to_the_characters_before_a_second_background_once(monkeypatch):
    clips, loops, left = planned_calls(monkeypatch)
    assert loops == 1 and left > 3
    both = Both()
    sent = refusing(both, 1, 2, 3, clips + 1, clips + 2, clips + 3)          # also the three asked late are refused: they are not offered a second time
    art, studio, rep = moving_twice(both, monkeypatch)
    assert len(sent) == clips + 3 and len(both.posts) == 1 and art.live == {0: 'assets/148ai-live-0.mp4'}
    assert len(rep['not_asked']) == left - 3 and [x for x in rep['not_asked'] if x.get('stage') == 1]
    assert Decimal(rep['build_spent_usd']) <= Decimal('3.00') and studio.provider.journal.video_left()[0] >= 0


def test_the_clips_asked_late_stay_under_the_clip_limit(monkeypatch):
    both = Both()
    sent = refusing(both, 1, 2, 3)
    art, studio = two_stages(), desk(both, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '360p'})
    studio.provider.journal.limit_video(17, '3.00')
    step(art, studio, monkeypatch, backgrounds=['flags move', 'water flows'])
    clips_left, usd_left = studio.provider.journal.video_left()
    assert clips_left == 0 and usd_left > Decimal('0.15') and len(sent) == 16 + 3
    assert not [x for x in art.report['motions_failed'] if x['reason'].startswith('cap:')]


def unreadable_after_the_plan(studio):
    """The journal answers the plan's read of what the cap still allows, and no later one."""
    real, reads = studio.provider.journal.video_left, []

    def video_left():
        reads.append(1)
        if len(reads) > 1:
            raise OSError('the database is away')
        return real()

    studio.provider.journal.video_left = video_left


def test_a_journal_that_cannot_be_read_after_the_clips_buys_nothing_and_says_so_in_the_log(monkeypatch, caplog):
    both = Both()
    both.queue = [(402, {'error': 'no credit'})] * 60
    art, studio = two_stages(), desk(both, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '360p'})
    unreadable_after_the_plan(studio)
    with caplog.at_level('ERROR', logger='omni.game_motion'):
        rep = step(art, studio, monkeypatch, backgrounds=['flags move', 'water flows'])
    assert len(both.posts) == 1 and [x for x in rep['not_asked'] if x.get('stage') == 1 and x['reason'].startswith(GM.VIDEO_CAP)]
    assert any('could not be read' in r.getMessage() for r in caplog.records)


def test_an_unreadable_journal_does_not_hide_the_owners_stop(monkeypatch):
    class Stop(Exception):
        pass

    both = Both()
    art, studio = two_stages(), desk(both, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '360p'})
    unreadable_after_the_plan(studio)

    def stop():
        if len(both.queued()) > 2:
            raise Stop()

    with pytest.raises(Stop):
        step(art, studio, monkeypatch, backgrounds=['flags move', 'water flows'], stop=stop)


def test_the_ready_message_names_the_missing_key_when_characters_have_no_motion(monkeypatch):
    both = Both()
    art, _studio, _rep = moving_twice(both, monkeypatch, env={'VENICE_API_KEY1': ''})
    for lang, said in (('he', 'אין סרטוני דמויות: חסר VENICE_API_KEY1.'), ('en', 'no character video: VENICE_API_KEY1 is missing.'), ('ar', 'لا مقاطع فيديو للشخصيات: VENICE_API_KEY1 مفقود.')):
        assert GL.customer_lines(art, lang=lang, backgrounds=['a', 'b'])[0] == said
    healthy, _s, _r = moving_twice(Both(), monkeypatch)
    assert not [x for x in GL.customer_lines(healthy, lang='he', backgrounds=['a', 'b']) if 'VENICE' in x]
