"""The Venice video trial (the owner 2026-12-27: MiniMax through Venice, characters on green, up to 3 USD a build). The real provider, client,
journal, registry and video step; only the HTTP exchange is faked (`urlopen`). No live call, no spend.
What this cannot prove: that the live service answers the same way, or that the green stays clean."""
import io
import json
from decimal import Decimal
from email.message import Message
from pathlib import Path
from urllib import error

import pytest

from omni_prod import game_motion as GM
from omni_prod import game_video as GV
from omni_prod.intelligence import media_providers as M
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers import venice_video as VV
from tests.test_game_free_art import Durable, png

OK = (Path(__file__).parent / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes()
KEY = 'test-only-venice-key'
ENV = {'VENICE_API_KEY1': KEY, 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_MEDIA_PROVIDER_VIDEO': 'venice_video',
       'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336'}
API = 'https://api.venice.ai/api/v1'


class Answer(io.BytesIO):
    def __init__(self, status, body, kind):
        super().__init__(body)
        self.status, self.headers = status, {'Content-Type': kind}


class Venice:
    """The documented endpoints at the HTTP boundary. `queue` / `retrieve`: scripted answers before the normal one; an exception is raised."""

    def __init__(self, price='0.15'):
        self.price, self.queue, self.retrieve, self.seen = price, [], [], []

    def urlopen(self, req, timeout=None):
        body = json.loads(req.data) if req.data else None
        self.seen.append((req.get_method(), req.full_url, body, req.get_header('Authorization')))
        if req.full_url == API + '/video/quote':
            return self.say(200, {'quote': float(self.price)})
        if req.full_url == API + '/video/queue':
            return self.say(*self.queue.pop(0)) if self.queue else self.say(200, {'model': VV.MODEL, 'queue_id': f'q-{len(self.queued())}'})
        if req.full_url == API + '/video/retrieve':
            return self.say(*self.retrieve.pop(0)) if self.retrieve else Answer(200, OK, 'video/mp4')
        if req.full_url == 'https://dl.example/clip.mp4':
            return Answer(200, OK, 'video/mp4')
        raise AssertionError(req.full_url)

    def say(self, status, data):
        if isinstance(status, BaseException):
            raise status
        raw = json.dumps(data).encode()
        if status >= 400:
            raise error.HTTPError('u', status, 'no', Message(), io.BytesIO(raw))
        return Answer(status, raw, 'application/json')

    def queued(self):
        return [s[2] for s in self.seen if s[1] == API + '/video/queue']

    def quoted(self):
        return [s[2] for s in self.seen if s[1] == API + '/video/quote']


def desk(venice, *, inner=None, store=None, env=ENV):
    journal = GV.budget_journal(inner if inner is not None else Durable(), build_id='b1', env=env, picture_cap=40)
    return GV.open_studio('b1', env=env, journal=journal, artifact_store=store if store is not None else MemoryArtifactStore(), urlopen=venice.urlopen, sleep=lambda s: None, account_id='usr_GCWlMxENgr9vpwph')


@pytest.fixture(autouse=True)
def scarce(monkeypatch):
    """A scarce budget for the tests of the ORDER the money buys in (the cap of 2026-12-27: 3 USD, 20 clips). The cap of today is held at its edge in
    test_venice_video.test_ten_dollars_of_video_is_the_edge_of_a_build."""
    monkeypatch.setattr(VV.VeniceVideoProvider, 'trial_limits', (20, Decimal('3.00')))


def clip(studio, role='walk', **kw):
    return GV.make_clip(studio, **{'role': role, 'first_frame': (png('green'), 'image/png'), 'description': 'walks in place', 'seconds': 5, 'shows_person': False, **kw})


def failed(studio, **kw):
    with pytest.raises(GV.VideoError) as exc:
        clip(studio, **kw)
    return exc.value


def test_one_clip_is_quoted_first_queued_once_at_480p_5s_and_reused_without_a_second_payment():
    v, inner, store = Venice(), Durable(), MemoryArtifactStore()
    got = clip(desk(v, inner=inner, store=store))
    assert [s[1] for s in v.seen][-2:] == [API + '/video/queue', API + '/video/retrieve'] and v.seen[0][1] == API + '/video/quote'
    assert v.quoted()[0] == {'model': 'minimax-h3-max-turbo-image-to-video', 'duration': '5s', 'resolution': '480P'}
    sent = v.queued()[0]
    assert (sent['model'], sent['duration'], sent['resolution']) == ('minimax-h3-max-turbo-image-to-video', '5s', '480P')
    assert sent['image_url'].startswith('data:image/png;base64,') and set(sent) == {'model', 'prompt', 'duration', 'resolution', 'image_url'}
    assert all(s[3] == 'Bearer ' + KEY for s in v.seen)
    assert got.data == OK and got.quoted_usd == Decimal('0.15') and got.request_id == 'q-1' and not got.reused and got.price_verified
    again = clip(desk(v, inner=inner, store=store))
    assert again.reused and len(v.queued()) == 1


@pytest.mark.parametrize('answer', [(TimeoutError('slow'), None), (500, {'error': 'boom'}), (503, {}), (200, {'model': 'm'})])
def test_a_queue_request_with_an_unknown_outcome_is_never_sent_again(answer):
    v, inner, store = Venice(), Durable(), MemoryArtifactStore()
    v.queue = [answer]
    assert failed(desk(v, inner=inner, store=store)).code == 'unknown_outcome'
    assert failed(desk(v, inner=inner, store=store)).code == 'unknown_outcome'
    assert len(v.queued()) == 1


@pytest.mark.parametrize('status', [400, 401, 402, 422, 429])
def test_a_rejected_queue_request_fails_loudly_is_not_repeated_and_counts_nothing(status):
    v, inner = Venice(), Durable()
    v.queue = [(status, {'error': f'no for {KEY}'})]
    studio = desk(v, inner=inner)
    got = failed(studio)
    assert got.code == 'refused' and f'HTTP {status}' in got.reason and KEY not in got.reason
    assert len(v.queued()) == 1 and studio.provider.journal.spent_usd() == 0


def test_the_dollar_cap_and_the_clip_cap_stop_before_the_queue_and_hold_across_attempts():
    v, inner, store = Venice(price='0.30'), Durable(), MemoryArtifactStore()
    for n in range(10):
        clip(desk(v, inner=inner, store=store), role=f'c{n}')
    got = failed(desk(v, inner=inner, store=store), role='c10')
    assert got.code == 'cap' and '3.00 USD' in got.reason and len(v.queued()) == 10
    v, inner, store = Venice(price='0.01'), Durable(), MemoryArtifactStore()
    for n in range(20):          # the scarce budget of this file
        clip(desk(v, inner=inner, store=store), role=f'c{n}')
    got = failed(desk(v, inner=inner, store=store), role='one-more')
    assert got.code == 'cap' and '20 video clips' in got.reason and len(v.queued()) == 20
    assert VV.TRIAL_MAX_CLIPS == 66 and VV.TRIAL_MAX_USD == Decimal('10.00')          # the count follows the money at the list price of 0.15


def test_ten_dollars_of_video_is_the_edge_of_a_build(monkeypatch):
    monkeypatch.setattr(VV.VeniceVideoProvider, 'trial_limits', (VV.TRIAL_MAX_CLIPS, VV.TRIAL_MAX_USD))          # the real cap, not the scarce one of this file
    v, inner, store = Venice(price='0.20'), Durable(), MemoryArtifactStore()
    for n in range(50):
        clip(desk(v, inner=inner, store=store), role=f'c{n}')          # exactly 10.00
    got = failed(desk(v, inner=inner, store=store), role='one-more')
    assert got.code == 'cap' and '10.00 USD' in got.reason and len(v.queued()) == 50
    v, inner, store = Venice(price='0.01'), Durable(), MemoryArtifactStore()
    for n in range(66):
        clip(desk(v, inner=inner, store=store), role=f'c{n}')
    got = failed(desk(v, inner=inner, store=store), role='one-more')
    assert got.code == 'cap' and '66 video clips' in got.reason and len(v.queued()) == 66


@pytest.mark.parametrize('roster,most', [(None, 20), (['hero'], 66)])
def test_a_phone_is_not_given_more_videos_than_it_holds(roster, most, monkeypatch):
    """Each MP4 is one <video> element, and a game without a roster loads all of them: past 20 motions the strip plays alone. No clip that was bought is lost."""
    monkeypatch.setattr(VV.VeniceVideoProvider, 'trial_limits', (VV.TRIAL_MAX_CLIPS, VV.TRIAL_MAX_USD))
    monkeypatch.setattr(GM, 'make_motion', lambda data, *, role, motion, **kw: GM.Motion(b'strip', 4, 64, 64, 10, True, 100, {'role': role, 'motion': motion}, clip=b'mp4', clip_box=(0, 0, 1, 1), clip_s=0.4))
    art = crowd()
    art.roster = roster
    art.report['characters'] = {f'e{n}': {'human': True, 'moves': []} for n in range(1, 6)}
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
    monkeypatch.setattr(GM, '_ffmpeg', lambda: 'ffmpeg')
    v = Venice()
    GM.draw_videos(desk(v), art, looks={}, shows_person=False, chars_limit=50_000_000, parallel=1, clips=True)
    motions = [m for by in art.motions.values() for m in by.values()]
    assert len(motions) == len(v.queued()) > 20
    assert sum('clip' in m for m in motions) == min(most, len(motions))


def test_no_price_means_nothing_is_queued():
    v = Venice(price='0')
    assert failed(desk(v)).code == 'no_price' and not v.queued()


def test_with_the_spend_switches_off_nothing_is_queued():
    v = Venice()
    assert failed(desk(v, env={**ENV, 'OMNI_ALLOW_EXTERNAL_FALLBACK': '0'})).code == 'spend_disabled' and not v.queued()


def test_the_retrieve_answers_processing_link_and_failure():
    v = Venice()
    v.retrieve = [(200, {'status': 'PROCESSING'}), (429, {}), (200, {'status': 'PROCESSING'})]
    assert clip(desk(v)).data == OK and len(v.queued()) == 1
    v = Venice()
    v.queue = [(200, {'queue_id': 'q-1', 'download_url': 'https://dl.example/clip.mp4'})]
    v.retrieve = [(200, {'status': 'COMPLETED'})]
    assert clip(desk(v)).data == OK and [s for s in v.seen if s[0] == 'GET'][0][3] is None          # the link gets no key
    v = Venice()
    v.retrieve = [(422, {'error': 'content', 'credits_refunded': True})]
    got = failed(desk(v))
    assert got.code == 'failed' and got.reason.startswith('Venice ended') and 'credits_refunded: True' in got.reason


class Delivery(Venice):
    """The download link answers what `link` says, in turn, then the clip as `kind`."""

    def __init__(self, *link, kind='binary/octet-stream'):
        super().__init__()
        self.link, self.kind = list(link), kind
        self.queue = [(200, {'queue_id': 'q-1', 'download_url': 'https://dl.example/clip.mp4'})]
        self.retrieve = [(200, {'status': 'COMPLETED'})] * 12

    def urlopen(self, req, timeout=None):
        if req.full_url != 'https://dl.example/clip.mp4':
            return super().urlopen(req, timeout)
        self.seen.append((req.get_method(), req.full_url, None, req.get_header('Authorization')))
        return self.say(*self.link.pop(0)) if self.link else Answer(200, OK, self.kind)

    def downloads(self):
        return sum(s[0] == 'GET' for s in self.seen)


@pytest.mark.parametrize('kind', ['binary/octet-stream', 'application/octet-stream', ''])
def test_a_paid_clip_delivered_under_another_type_is_taken_by_its_mp4_bytes(kind):
    v = Delivery(kind=kind)
    assert clip(desk(v)).data == OK and len(v.queued()) == 1 and v.downloads() == 1
    v = Venice()
    v.retrieve = [(200, {'status': 'COMPLETED'})] * 12
    v.queue = [(200, {'queue_id': 'q-1'})]
    assert failed(desk(v)).code == 'timeout' and len(v.queued()) == 1          # no file and no link at all: nothing is bought again


def test_a_download_link_that_fails_is_read_again_and_a_clip_that_stays_lost_is_said():
    v = Delivery((403, {}), (OSError('reset'), None))
    assert clip(desk(v)).data == OK and v.downloads() == 3 and len(v.queued()) == 1
    v = Delivery(*[(403, {})] * 12)
    got = failed(desk(v))
    assert got.code == 'timeout' and got.reason.startswith('sent, no file, may be charged: ') and len(v.queued()) == 1 and v.downloads() == GV.STATUS_FAILURES
    v = Delivery(*[(200, {'error': 'not a video'})] * 12)
    assert failed(desk(v)).reason.startswith('sent, no file, may be charged: ')


def test_the_default_stays_google_and_an_unknown_name_raises():
    from omni_prod.providers.google_video import GoogleVideoProvider
    google = {'GEMINI_API_KEY': 'k', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'}
    studio = desk(Venice(), env=google)
    assert type(studio.provider) is GoogleVideoProvider and studio.provider.journal.video_limits is None
    with pytest.raises(M.MediaProviderNotConfigured, match='venice-video'):
        desk(Venice(), env={**google, 'OMNI_MEDIA_PROVIDER_VIDEO': 'venice-video'})


def sprite(colour=(180, 40, 40, 255)):
    from PIL import Image, ImageDraw
    im = Image.new('RGBA', (300, 500), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((80, 40, 220, 480), fill=colour)
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


class Art:
    def __init__(self):
        self.sprites = {'hero': 'h.png', 'enemy': 'e.png'}
        self.files = {'h.png': (sprite(), 'image/png'), 'e.png': (sprite((40, 40, 180, 255)), 'image/png'), 's.png': (png('blue'), 'image/png')}
        self.stages, self.hero, self.photo_path, self.look, self.english, self.roster = ['s.png'], None, None, None, 'a fight', None
        self.report = {'roles': [{'role': 'enemy', 'kind': 'enemy'}, {'role': 'hero', 'kind': 'hero'}]}
        self.motions, self.live, self.video_done, self.video_seconds, self.video_rate_waited = {}, {}, set(), 0.0, 0.0


def step(v, art, monkeypatch, *, genre='action', studio=None, **kw):
    """The real video step; the clip of the fixture is no figure on green, so its cutting fails: what is checked is what was asked and paid."""
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
    monkeypatch.setattr(GM, '_ffmpeg', lambda: 'ffmpeg')
    GM.draw_videos(studio or desk(v), art, looks={'hero': 'a fighter'}, genre=genre, shows_person=False, chars_limit=50_000_000, **kw)
    return art.report['video']


@pytest.mark.parametrize('genre', ['action', 'fight'])
def test_the_video_step_asks_the_heros_motions_and_then_the_others_and_no_stage_loop(genre, monkeypatch):
    v, art = Venice(), Art()
    rep = step(v, art, monkeypatch, genre=genre, backgrounds=['flags move'])
    prompts = [q['prompt'] for q in v.queued()]
    wanted = len(GM.MV.wanted(art.report, 'enemy', 'enemy', genre)) + len(set(VV.TRIAL_MOTIONS) | set(GM.MV.wanted(art.report, 'hero', 'hero', genre)))
    assert len(prompts) == wanted and all(len(p) <= VV.MAX_PROMPT_CHARS for p in prompts)
    assert any('runs fast in place' in p for p in prompts)
    if genre == 'action':
        assert wanted == 12
        for said in ('runs fast in place', 'punch', 'kicks'):          # the trial's own words stay the hero's (a fight keeps its genre's)
            assert sum(said in p for p in prompts) == 1, said
    assert all('end_image_url' not in q for q in v.queued())
    assert rep['trial']['character'] == 'hero' and rep['trial']['max_usd'] == '3.00' and rep['trial']['max_clips'] == 20 and rep['seconds_character'] == 5
    assert rep['clips'] == wanted and Decimal(rep['build_spent_usd']) == Decimal('0.15') * wanted and 'not_asked' not in rep
    assert rep['backgrounds_not_asked']['stages'] == [0] and not art.report['live_failed']


def crowd():
    art = Art()
    for n in range(1, 6):
        role = f'e{n}'
        art.sprites[role] = f'{role}.png'
        art.files[f'{role}.png'] = (sprite((n * 40, 100, 30, 255)), 'image/png')
        art.report['roles'].append({'role': role, 'kind': 'enemy'})
    del art.sprites['enemy']
    return art


def test_the_money_buys_the_hero_first_then_walks_and_says_what_it_did_not_buy(monkeypatch):
    v, art, inner, store = Venice(), crowd(), Durable(), MemoryArtifactStore()
    asked = []
    monkeypatch.setattr(GM, 'make_clip', lambda studio, *, role, **kw: (asked.append(role), GV.make_clip(studio, role=role, **kw))[1])
    rep = step(v, art, monkeypatch, studio=desk(v, inner=inner, store=store), parallel=1)
    hero = ['walk', 'run', 'strike-a', 'strike-b', 'idle', 'hit', 'jump', 'win']
    assert asked == [f'hero-{m}' for m in hero] + [f'e{n}-walk' for n in range(1, 6)] + [f'e{n}-hit' for n in range(1, 6)] + ['e1-attack', 'e2-attack']
    assert len(v.queued()) == 20 and rep['build_spent_usd'] == '3.00'
    left = {(x['role'], x['motion']) for x in rep['not_asked']}
    assert left == {(f'e{n}', 'attack') for n in (3, 4, 5)} | {(f'e{n}', 'idle') for n in range(1, 6)}
    assert all('3.00 USD' in x['reason'] for x in rep['not_asked']) and rep['not_asked_reason'].startswith('8 clip(s) were not asked: the video cap')
    before = len(v.seen)          # a later round of the same build: the journal holds the money, nothing more is bought
    art.video_done = set()
    rep = step(v, art, monkeypatch, studio=desk(v, inner=inner, store=store))
    assert len(v.queued()) == 20 and not [s for s in v.seen[before:] if s[1] == API + '/video/quote'] and len(rep['not_asked']) == 8


def test_everybody_elses_walk_and_run_come_before_their_standing():
    job = lambda role, kind, motion: ('motion', role, kind, motion)          # noqa: E731
    jobs = [job('friend', 'npc', m) for m in ('idle', 'walk', 'run', 'hit')] + [job('hero', 'hero', 'idle')]
    got = GM._trial_order(jobs, 'hero', {'hero': 'hero'}, VV.TRIAL_MOTIONS, set())
    assert [(j[1], j[3]) for j in got] == [('hero', m) for m in VV.TRIAL_MOTIONS] + [('friend', m) for m in ('walk', 'run', 'idle', 'hit')]


def test_the_step_deadline_bounds_the_socket_and_an_unknown_resolution_raises():
    v, seen = Venice(), []
    real = v.urlopen
    v.urlopen = lambda req, timeout=None: (seen.append((req.full_url.rsplit('/', 1)[1], timeout)), real(req, timeout))[1]
    studio = desk(v)
    clip(studio, wait_seconds=70)
    assert dict(seen)['quote'] == 60 and dict(seen)['queue'] == 120 and 60 <= dict(seen)['retrieve'] <= 70
    for good in ('360p', '480p'):
        desk(v, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': good})
    with pytest.raises(ValueError, match='OMNI_GAME_VIDEO_RESOLUTION'):
        desk(v, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '999p'})


def test_everybodys_walk_and_run_come_before_the_heros_extra_moves():
    job = lambda role, kind, motion: ('motion', role, kind, motion)          # noqa: E731
    jobs = [job('hero', 'hero', m) for m in ('special', 'block', 'move-dive', 'hit', 'win')] + [job('friend', 'npc', m) for m in ('idle', 'walk', 'run')]
    got = [(j[1], j[3]) for j in GM._trial_order(jobs, 'hero', {'hero': 'hero'}, VV.TRIAL_MOTIONS, set())]
    assert got == [('hero', m) for m in (*VV.TRIAL_MOTIONS, 'hit', 'win')] + [('friend', 'walk'), ('friend', 'run')] + [('hero', m) for m in ('special', 'block', 'move-dive')] + [('friend', 'idle')]


def test_when_every_venice_call_fails_the_video_step_returns_and_the_still_pictures_stay(monkeypatch):
    """The owner 2026-12-27 turned Venice on for all video: an outage of Venice costs the clips, never the build."""
    class Down(Venice):
        def urlopen(self, req, timeout=None):
            self.seen.append((req.get_method(), req.full_url, None, None))
            raise OSError('down')

    v, art = Down(), Art()
    before = dict(art.files)
    rep = step(v, art, monkeypatch)
    failed_clips = art.report['motions_failed']
    assert v.seen and all(s[1] == API + '/video/quote' for s in v.seen)          # no price: nothing is ever queued
    assert failed_clips and all(x['reason'].startswith('no_price') for x in failed_clips)
    assert art.files == before and not art.motions and Decimal(rep.get('build_spent_usd') or '0') == 0
