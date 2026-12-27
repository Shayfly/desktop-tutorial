"""The Venice video trial (the owner 2026-12-27: MiniMax through Venice, one character on green). The real provider, client,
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
    return GV.open_studio('b1', env=env, journal=journal, artifact_store=store if store is not None else MemoryArtifactStore(), urlopen=venice.urlopen, sleep=lambda s: None)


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
    for n in range(3):
        clip(desk(v, inner=inner, store=store), role=f'c{n}')
    got = failed(desk(v, inner=inner, store=store), role='c3')
    assert got.code == 'cap' and '1.00 USD' in got.reason and len(v.queued()) == 3
    v, inner, store = Venice(price='0.01'), Durable(), MemoryArtifactStore()
    for n in range(VV.TRIAL_MAX_CLIPS):
        clip(desk(v, inner=inner, store=store), role=f'c{n}')
    got = failed(desk(v, inner=inner, store=store), role='one-more')
    assert got.code == 'cap' and '5 video clips' in got.reason and len(v.queued()) == 5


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


def test_the_default_stays_google_and_an_unknown_name_raises():
    from omni_prod.providers.google_video import GoogleVideoProvider
    google = {'GEMINI_API_KEY': 'k', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'}
    studio = desk(Venice(), env=google)
    assert type(studio.provider) is GoogleVideoProvider and studio.provider.journal.video_limits is None
    with pytest.raises(M.MediaProviderNotConfigured, match='venice-video'):
        desk(Venice(), env={**google, 'OMNI_MEDIA_PROVIDER_VIDEO': 'venice-video'})


def sprite():
    from PIL import Image, ImageDraw
    im = Image.new('RGBA', (300, 500), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((80, 40, 220, 480), fill=(180, 40, 40, 255))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


class Art:
    def __init__(self):
        self.sprites = {'hero': 'h.png', 'enemy': 'e.png'}
        self.files = {'h.png': (sprite(), 'image/png'), 'e.png': (sprite(), 'image/png'), 's.png': (png('blue'), 'image/png')}
        self.stages, self.hero, self.photo_path, self.look, self.english, self.roster = ['s.png'], None, None, None, 'a fight', None
        self.report = {'roles': [{'role': 'enemy', 'kind': 'enemy'}, {'role': 'hero', 'kind': 'hero'}]}
        self.motions, self.live, self.video_done, self.video_seconds, self.video_rate_waited = {}, {}, set(), 0.0, 0.0


@pytest.mark.parametrize('genre', ['action', 'fight'])
def test_the_video_step_asks_one_character_his_five_motions_and_no_stage_loop(genre, monkeypatch):
    """The clip of the fixture is no figure on green, so its cutting fails: what is checked is what was asked and paid."""
    v, art = Venice(), Art()
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
    monkeypatch.setattr(GM, '_ffmpeg', lambda: 'ffmpeg')
    GM.draw_videos(desk(v), art, looks={'hero': 'a fighter'}, genre=genre, backgrounds=['flags move'], shows_person=False, chars_limit=50_000_000)
    prompts = [q['prompt'] for q in v.queued()]
    assert len(prompts) == 5 and all(len(p) <= VV.MAX_PROMPT_CHARS for p in prompts)
    assert len(set(prompts)) == 5
    for said in ('runs fast in place',) + (('walks in place', 'punch', 'kicks', 'stands and breathes') if genre == 'action' else ()):          # a fight keeps its genre's own words
        assert sum(said in p for p in prompts) == 1, said
    assert all('end_image_url' not in q for q in v.queued())
    rep = art.report['video']
    assert rep['trial']['character'] == 'hero' and rep['trial']['max_usd'] == '1.00' and rep['seconds_character'] == 5
    assert rep['quoted_usd'] == '0.75' and rep['clips'] == 5 and rep['build_spent_usd'] == '0.75'
    assert {x['role'] for x in art.report['motions_failed']} == {'hero'} and not art.report['live_failed']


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
