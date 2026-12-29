"""Google video for games (the owner 2026-12-22). The real provider, journal, registry, worker branch and sample script talk over real HTTP to a
local server that answers as Google's own sources say (the notebook Get_started_Omni.ipynb, google-genai 3.12.0). No live call, no spend.
What this cannot prove: that the live service answers the same way."""
import base64
import http.server
import io
import json
import re
import struct
import threading
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib import request

import pytest
import yaml

from omni_prod import game_studio_art as GA
from omni_prod import game_video as GV
from omni_prod.intelligence import media_providers as M
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers import google_video as V
from omni_prod.providers.venice_video import VeniceVideoProvider
from omni_prod.providers.image_provider import BuildBudgetJournal, CappedJournal, SubmissionCapReached
from tests.test_game_free_art import GAME, OWNER, Durable, png, worker_engine
from tests.test_media_provider_layer import assert_media_contract
from tests.test_write_env_dedicated_secrets import run as write_env, values as written

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / 'fixtures' / 'hero_video'
OK, SOUND = (FIXTURES / 'ok.mp4').read_bytes(), (FIXTURES / 'audio_first.mp4').read_bytes()       # 1280x720 4.0 s; 320x240 4.0 s with sound
GOOGLE = 'https://generativelanguage.googleapis.com/'
KEY = 'test-secret-key'
ENV = {'GEMINI_API_KEY': KEY, 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video',
       'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336',
       'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/gemini-api/docs/pricing'}
A, B, C = png('red'), png('blue'), png('green')


class Google:
    """The documented endpoints. `posts` = scripted answers of POST /interactions before the normal one: (code, body, headers)."""

    def __init__(self):
        self.seen, self.posts, self.statuses, self.video = [], [], [], OK
        self.files, self.inline, self.redirect, self.uri, self.download_codes, self.steps = ['ACTIVE'], False, None, None, [], None
        self.cut = None         # the connection closes after this many bytes of the file, with the full Content-Length stated
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body, headers=(), cut=None):
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw[:cut])

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.seen.append(('POST', self.path, body, self.headers.get('x-goog-api-key')))
                if self.path.endswith(':generateContent'):
                    return self.send(200, {'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(A).decode()}}]}}]})
                if outer.posts:
                    return self.send(*outer.posts.pop(0))
                self.send(200, {'id': f'int-{len(outer.paid())}', 'status': 'in_progress'})

            def do_GET(self):
                outer.seen.append(('GET', self.path, None, self.headers.get('x-goog-api-key')))
                if self.path.startswith('/v1beta/interactions/'):
                    status = outer.statuses.pop(0) if outer.statuses else 'completed'
                    if isinstance(status, int):
                        return self.send(status, {'error': {'code': status, 'message': 'busy'}})
                    part = ({'type': 'video', 'mime_type': 'video/mp4', 'data': base64.b64encode(outer.video).decode()} if outer.inline else
                            {'type': 'video', 'mime_type': 'video/mp4', 'uri': outer.uri or GOOGLE + 'v1beta/files/clip-1:download?alt=media'})
                    steps = [{'type': 'thought', 'content': []}, {'type': 'model_output', 'content': [part]}] if outer.steps is None else outer.steps
                    return self.send(200, {'id': self.path.rpartition('/')[2], 'status': status, 'steps': steps if status == 'completed' else [],
                                           'errors': [{'message': 'the clip was blocked'}] if status == 'failed' else [], 'usage': {'total_output_tokens': 7}})
                if self.path == '/v1beta/files/clip-1':
                    return self.send(200, {'state': outer.files.pop(0) if len(outer.files) > 1 else outer.files[0]})
                if self.path == '/v1beta/files/clip-1:download?alt=media':
                    if outer.redirect:
                        return self.send(302, b'', [('Location', outer.redirect)])
                    return self.send(outer.download_codes.pop(0) if outer.download_codes else 200, outer.video, cut=outer.cut)
                if self.path in ('/moved/clip.mp4', '/download/v1beta/files/clip-1?alt=media'):
                    return self.send(200, outer.video)
                self.send(404, {'error': {'code': 404, 'message': 'no such path'}})
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()

    def paid(self):
        return [s for s in self.seen if s[0] == 'POST' and s[1] == '/v1beta/interactions']

    def urlopen(self, req, timeout=None):
        """Only the host is changed on the way out; the redirect rule is the provider's own."""
        base = f'http://127.0.0.1:{self.server.server_port}/'
        outer = self

        class ToLocal(request.HTTPSHandler):
            def https_open(self, r):
                outer.seen.append(('HOST', r.host, None, r.get_header('X-goog-api-key')))
                local = request.Request(base + r.full_url.split('/', 3)[3], data=r.data, headers=dict(r.header_items()), method=r.get_method())
                local.timeout = 10
                return request.HTTPHandler.http_open(plain, local)
        plain = request.HTTPHandler()
        opener = request.build_opener(request.ProxyHandler({}), ToLocal(), V._GoogleRedirect())
        plain.parent = opener
        return opener.open(req, timeout=10)


@pytest.fixture
def google():
    g = Google()
    yield g
    g.server.shutdown()
    g.server.server_close()


def desk(google, *, inner=None, store=None, build='b1', cap=GV.MAX_BUILD_USD, env=ENV, slept=None):
    """A build's studio, with the real budget journal over `inner` (kept between two desks = a new attempt of the same build)."""
    journal = GV.budget_journal(inner if inner is not None else Durable(), build_id=build, env=env, picture_cap=40, cap_usd=cap)
    return GV.open_studio(build, env=env, journal=journal, artifact_store=store if store is not None else MemoryArtifactStore(), urlopen=google.urlopen,
                          sleep=(slept.append if slept is not None else lambda s: None))


def clip(studio, role='punch', **kw):
    return GV.make_clip(studio, **{'role': role, 'first_frame': (A, 'image/png'), 'description': 'one fast punch', 'seconds': 4, 'resolution': '720p', 'shows_person': False, **kw})


# ---- what is sent and what comes back ---------------------------------------------------------------------------------------------
def test_one_clip_is_asked_as_google_documents_it_and_comes_back_whole(google):
    google.statuses = ['queued', 'in_progress', 'completed']
    google.files = ['PROCESSING', 'ACTIVE']
    c = clip(desk(google), last_frame=(B, 'image/png'), references=[(C, 'image/png')])
    (_, _, body, key), = google.paid()
    assert key == KEY and body['model'] == 'gemini-omni-1.2-flash' and body['background'] is True and body['store'] is True
    assert body['response_format'] == {'type': 'video', 'duration': '4s', 'resolution': '720p', 'aspect_ratio': '16:9', 'delivery': 'uri'}
    assert [base64.b64decode(p['data']) for p in body['input'][:-1]] == [A, B, C]
    text = body['input'][-1]['text']
    assert 'first image as the starting frame and the second image as the ending frame' in text and 'Image 3 is only a reference' in text and 'one fast punch' in text
    assert (c.data, c.seconds, c.width, c.height, c.audio) == (OK, 4.0, 1280, 720, False)
    assert (c.quoted_usd, c.price_verified, c.request_id, c.reused, c.problems) == (Decimal('0.33'), False, 'int-1', False, ())
    assert c.price_source.startswith('https://')


def test_the_default_is_720p_and_the_same_picture_twice_asks_for_a_loop(google):
    c = GV.make_clip(desk(google), role='sky', first_frame=(A, 'image/png'), last_frame=(A, 'image/png'), description='clouds drift', shows_person=False, seconds=10)
    body = google.paid()[0][2]
    assert body['response_format']['resolution'] == '720p' and 'seamless loop' in body['input'][-1]['text']
    assert c.quoted_usd == Decimal('0.75')                      # 10 x 0.07 + the 0.05 margin
    assert c.problems == ('10 seconds were asked and the file has 4.0',)      # said, never silent


def test_one_setting_raises_the_resolution_of_every_clip_and_an_unpriced_one_raises(google):
    studio = desk(google, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '1080p'})
    c = GV.make_clip(studio, role='sky', first_frame=(A, 'image/png'), description='clouds drift', shows_person=False, seconds=4, aspect_ratio='9:16')
    form = google.paid()[0][2]['response_format']
    assert (form['resolution'], form['aspect_ratio'], c.quoted_usd) == ('1080p', '9:16', Decimal('0.466'))
    assert c.problems == ('1080p was asked and the file is 1280x720', '9:16 was asked and the file is 1280x720')
    for bad in ('480p', 'high'):
        with pytest.raises(ValueError, match='OMNI_GAME_VIDEO_RESOLUTION'):
            GV.video_resolution({'OMNI_GAME_VIDEO_RESOLUTION': bad})


def test_the_host_asks_the_games_clips_in_360p_at_the_360p_price(monkeypatch, google):
    env = host_env(monkeypatch)
    assert GV.video_resolution(env) == '360p'
    c = GV.make_clip(desk(google, env={**ENV, 'OMNI_GAME_VIDEO_RESOLUTION': '360p'}), role='sky', first_frame=(A, 'image/png'), description='clouds drift', shows_person=False, seconds=3)
    assert google.paid()[0][2]['response_format']['resolution'] == '360p' and c.quoted_usd == Decimal('0.1196')


def test_a_whole_game_fits_under_the_cap():
    """The expected use (the coordinating session, 2026-12-22): 21 movements of 3 s, 5 backgrounds of 8 s and the most pictures a game may have."""
    video = V.PRICES[V.DEFAULT_RESOLUTION].usd_per_second * (21 * 3 + 5 * 8) + 26 * V.OVERHEAD_USD
    assert video == Decimal('8.51') and video + 40 * Decimal('0.0336') < GV.MAX_BUILD_USD


def test_the_clip_is_read_from_the_answer_itself_when_google_sends_it_inline(google):
    google.inline, google.video = True, SOUND
    c = clip(desk(google))
    assert c.data == SOUND and c.audio is True


def test_the_contract_of_every_media_provider_holds_for_the_real_one(google):
    studio = desk(google)
    picture = {'mime': 'image/png', 'data': base64.b64encode(A).decode()}
    assert_media_contract(studio.provider, 'video', key='b1:game-video:k1', constraints={'prompt': 'x', 'first_frame': picture, 'seconds': 3, 'shows_person': False})
    assert len(google.paid()) == 1


@pytest.mark.parametrize('bad', [{'seconds': 2}, {'seconds': 16}, {'seconds': 4.5}, {'seconds': 11, 'last_frame': (B, 'image/png')}, {'description': ' '},
                                 {'resolution': '8k'}, {'aspect_ratio': '1:1'}, {'first_frame': None}, {'first_frame': (b'x', 'image/png')},
                                 {'references': [(C, 'image/png')] * 7}, {'role': 'Bad Role'}, {'role': 'a|usd=0'}, {'shows_person': None}])
def test_a_request_outside_the_documented_limits_is_refused_before_any_call(google, bad):
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google), **bad)
    assert e.value.code == 'input' and google.seen == []


def test_a_real_person_is_sent_only_with_a_consent(google):
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google), shows_person=True)
    assert e.value.code == 'consent' and google.seen == []
    assert clip(desk(google), shows_person=True, consent='the owner agreed').data == OK


# ---- money ------------------------------------------------------------------------------------------------------------------------
def test_an_unknown_price_makes_no_request(google, monkeypatch):
    monkeypatch.delitem(V.PRICES, '360p')
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google), resolution='360p')
    assert e.value.code == 'no_price' and google.seen == []


def test_no_price_is_called_verified_while_it_was_not_read_at_google():
    assert set(V.PRICES) == {'360p', '720p', '1080p', '4k'}
    assert all(p.verified is False and p.source.startswith('https://') and p.read_at for p in V.PRICES.values())


@pytest.mark.parametrize('switch', [{'OMNI_ZERO_COST_MODE': '1'}, {'OMNI_ALLOW_EXTERNAL_FALLBACK': '0'}])
def test_the_kill_switches_stop_the_request(google, switch):
    inner = Durable()
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google, inner=inner, env={**ENV, **switch}))
    assert e.value.code == 'spend_disabled' and google.seen == [] and inner._rows == {}


def test_a_role_is_paid_once_across_repairs_and_attempts_even_with_another_description(google):
    inner, store = Durable(), MemoryArtifactStore()
    first = clip(desk(google, inner=inner, store=store))
    again = clip(desk(google, inner=inner, store=store), description='another text', first_frame=(B, 'image/png'))
    assert len(google.paid()) == 1 and again.data == first.data
    assert (again.reused, again.quoted_usd, again.request_id) == (True, first.quoted_usd, first.request_id)


def test_a_clip_that_was_not_ready_in_time_is_received_later_without_paying_again(google):
    inner, store = Durable(), MemoryArtifactStore()
    google.statuses = ['in_progress'] * 3
    slow = desk(google, inner=inner, store=store)
    ticks = iter([0, 1, 2, GV.WAIT_SECONDS + 1])
    with pytest.raises(GV.VideoError) as e:
        clip(GV.Studio(slow.provider, 'b1', sleep=lambda s: None, clock=lambda: next(ticks)))
    assert e.value.code == 'timeout'
    assert clip(desk(google, inner=inner, store=store)).data == OK and len(google.paid()) == 1


def test_a_status_that_cannot_be_read_is_asked_again_and_only_so_many_times(google):
    google.statuses = [503, 503, 'completed']
    assert clip(desk(google)).data == OK
    google.statuses = [503] * 50
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google), role='other')
    assert e.value.code == 'timeout' and len(google.statuses) == 50 - GV.STATUS_FAILURES


@pytest.mark.parametrize('answer', [(500, {'error': {'code': 500, 'message': 'internal'}}), (200, {'status': 'in_progress'}), (200, b'not json')])
def test_an_answer_that_does_not_say_whether_it_was_paid_is_never_sent_again(google, answer):
    inner, google.posts = Durable(), [answer]
    for _ in range(2):
        with pytest.raises(GV.VideoError) as e:
            clip(desk(google, inner=inner))
        assert e.value.code == 'unknown_outcome'
    assert len(google.paid()) == 1 and desk(google, inner=inner).provider.journal.spent_usd() == Decimal('0.33')       # it stays counted


def test_a_definite_refusal_is_not_counted_and_the_role_may_be_asked_again(google):
    inner, google.posts = Durable(), [(400, {'error': {'code': 400, 'message': 'the prompt was refused'}})]
    with pytest.raises(GV.VideoError, match='the prompt was refused') as e:
        clip(desk(google, inner=inner))
    assert e.value.code == 'refused' and inner._rows == {}
    assert clip(desk(google, inner=inner)).data == OK


def test_a_rate_limit_waits_as_told_and_then_goes_through(google):
    slept, google.posts = [], [(429, {'error': {'code': 429, 'message': 'quota'}}, [('Retry-After', '3')])]
    assert clip(desk(google, slept=slept)).data == OK
    assert slept[0] == 3.0 and len(google.paid()) == 2


def test_when_google_does_not_take_background_the_request_goes_once_without_it(google):
    google.posts = [(400, {'error': {'code': 400, 'message': 'Unknown name "background"'}})]
    assert clip(desk(google)).data == OK
    assert ['background' in p[2] for p in google.paid()] == [True, False]


def test_a_clip_google_ended_as_failed_closes_the_role(google):
    inner = Durable()
    for _ in range(2):
        google.statuses = ['failed']
        with pytest.raises(GV.VideoError, match='the clip was blocked') as e:
            clip(desk(google, inner=inner))
        assert e.value.code == 'failed'
    google.statuses = ['a-new-status']
    with pytest.raises(GV.VideoError, match='a-new-status'):
        clip(desk(google), role='other')
    assert len(google.paid()) == 2


# ---- the file ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('broken', ['bytes', 'cut', 'none', 'elsewhere', 'file_failed'])
def test_a_missing_or_broken_file_is_named_and_can_be_fetched_again_without_paying(google, broken):
    inner, store = Durable(), MemoryArtifactStore()
    if broken == 'bytes':
        google.video = b'<html>not a video</html>'
    elif broken == 'cut':
        google.video = OK[:200]
    elif broken == 'none':
        google.steps = [{'type': 'model_output', 'content': [{'type': 'text', 'text': 'no'}]}]
    elif broken == 'elsewhere':
        google.uri = 'https://evil.example/v1beta/files/clip-1:download?alt=media'
    else:
        google.files = ['FAILED']
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google, inner=inner, store=store))
    assert e.value.code == 'unusable' and not any(s[0] == 'HOST' and 'evil' in s[1] for s in google.seen)
    google.video, google.steps, google.uri, google.files = OK, None, None, ['ACTIVE']
    assert clip(desk(google, inner=inner, store=store)).data == OK and len(google.paid()) == 1


def test_a_connection_that_closed_early_is_not_a_clip_and_is_received_again_free(google):
    inner, store = Durable(), MemoryArtifactStore()
    google.cut = len(OK) // 4                           # ok.mp4 has its moov first: the quarter alone reads as a 4 second clip
    with pytest.raises(GV.VideoError, match=f'was cut: {len(OK) // 4} of {len(OK)} bytes') as e:
        clip(desk(google, inner=inner, store=store))
    assert e.value.code == 'unusable' and e.value.data == OK[:len(OK) // 4]
    google.cut = None
    c = clip(desk(google, inner=inner, store=store))
    assert c.data == OK and c.reused and len(google.paid()) == 1


@pytest.mark.parametrize('keep', [len(OK) // 4, 1068, len(OK) - 1], ids=['inside_mdat', 'before_mdat', 'one_byte'])
def test_a_file_that_ends_inside_its_pictures_is_never_the_result(google, keep):
    inner, store = Durable(), MemoryArtifactStore()
    google.video = OK[:keep]                            # the length stated is the length sent: only the file itself can tell
    with pytest.raises(GV.VideoError, match='cut short') as e:
        clip(desk(google, inner=inner, store=store))
    assert e.value.code == 'unusable' and e.value.data == OK[:keep]
    google.video = OK
    assert clip(desk(google, inner=inner, store=store)).data == OK and len(google.paid()) == 1


def test_a_whole_file_with_its_moov_last_is_still_read():
    assert V.probe_mp4(SOUND)['audio'] is True and V.probe_mp4(OK)['seconds'] == 4.0


def test_a_file_larger_than_asked_is_said(google):
    google.video = OK.replace(struct.pack('>II', 1280 << 16, 720 << 16), struct.pack('>II', 1920 << 16, 1080 << 16))      # the size its track states
    assert clip(desk(google)).problems == ('720p was asked and the file is 1920x1080',)


def test_the_key_stays_with_a_redirect_inside_the_api_host_only(google):
    google.redirect = GOOGLE + 'download/v1beta/files/clip-1?alt=media'
    assert clip(desk(google)).data == OK
    assert [s[3] for s in google.seen if s[0] == 'GET' and s[1].startswith('/download/')] == [KEY]
    for elsewhere in ('https://generativelanguage.googleapis.com:8443/x', 'https://eu-generativelanguage.googleapis.com/x', 'https://lh3.googleusercontent.com/x'):
        req = request.Request(GOOGLE + 'v1beta/files/clip-1:download?alt=media')
        req.add_unredirected_header('x-goog-api-key', KEY)
        assert V._GoogleRedirect().redirect_request(req, None, 302, '', {}, elsewhere).get_header('X-goog-api-key') is None
    with pytest.raises(V.GoogleVideoRefused, match='another host'):
        V._GoogleRedirect().redirect_request(req, None, 302, '', {}, 'http://generativelanguage.googleapis.com/x')


def test_who_is_in_the_picture_must_be_said(google):
    with pytest.raises(TypeError, match='shows_person'):
        GV.make_clip(desk(google), role='punch', first_frame=(A, 'image/png'), description='x', seconds=4)
    assert google.seen == []


def test_the_key_follows_no_redirect_to_another_host_and_a_foreign_host_is_refused(google):
    google.redirect = 'https://storage.googleapis.com/moved/clip.mp4'
    assert clip(desk(google)).data == OK
    assert [s[3] for s in google.seen if s[1] == 'storage.googleapis.com'] == [None]
    google.redirect = 'https://googleapis.com.evil.example/moved/clip.mp4'
    with pytest.raises(GV.VideoError, match='another host'):
        clip(desk(google), role='other')
    assert not any('evil' in s[1] for s in google.seen)


def test_the_key_is_in_no_error(google):
    google.posts = [(403, {'error': {'code': 403, 'message': f'API key {KEY} AIzaSyA1234567890abcdefghijklmnopqrstuvw is not allowed'}})]
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google))
    assert 'AIzaSyA1234567890' not in str(e.value) and KEY not in str(e.value) and '[KEY]' in str(e.value)
    google.posts = [(403, {'error': {'code': 403, 'message': 'x' * 230 + KEY}})]            # the cut to a length must not leave half a key
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google))
    assert KEY[:8] not in str(e.value)


# ---- one cap for pictures and video -----------------------------------------------------------------------------------------------
def test_pictures_and_video_share_one_cap_and_nothing_is_sent_over_it(google):
    inner = Durable()
    studio = desk(google, inner=inner, cap=Decimal('0.65'))
    clip(studio)                                                                            # 0.33
    journal = studio.provider.journal
    for i in range(9):
        journal.begin(f'{GA.art_prefix("b1")}p{i}', provider='gemini-image-x')              # 9 x 0.0336 = 0.3024: 0.6324 in all
    with pytest.raises(SubmissionCapReached, match='0.65 USD cap'):
        journal.begin(f'{GA.art_prefix("b1")}p9', provider='gemini-image-x')
    assert journal.begin(f'{GA.art_prefix("b1")}p3', provider='gemini-image-x').preexisting  # a picture already paid for is not refused
    with pytest.raises(GV.VideoError) as e:
        clip(desk(google, inner=inner, cap=Decimal('0.65')), role='kick')                   # a new attempt sees the same sum
    assert e.value.code == 'cap' and len(google.paid()) == 1
    assert journal.spent_usd() == Decimal('0.6324')


def test_the_budget_counts_the_hero_of_the_preview_and_keeps_the_picture_count():
    j = BuildBudgetJournal(Durable(), build_prefix='b:', picture_prefix='b:p:', picture_cap=2, picture_usd='0.2', video_prefix='b:v:', cap_usd='20', pictures_before=1)
    assert j.spent_usd() == Decimal('0.2')
    j.begin('b:p:1', provider='g'), j.begin('b:p:2', provider='g')
    with pytest.raises(SubmissionCapReached, match='2 pictures'):
        j.begin('b:p:3', provider='g')
    with pytest.raises(ValueError, match='begin_priced'):
        j.begin('b:v:1', provider='g')
    for usd in ('0', '-1', 'NaN'):
        with pytest.raises(ValueError):
            j.begin_priced('b:v:1', provider='g', usd=usd)


def test_the_cap_is_the_owners_twenty_dollars_and_an_unpriced_picture_counts_at_its_most():
    assert GV.MAX_BUILD_USD == Decimal('20')
    j = GV.budget_journal(Durable(), build_id='b', env={}, picture_cap=40)
    assert (j.cap_usd, j.picture_usd) == (Decimal('20'), GA.MAX_IMAGE_USD)
    assert GA.build_cap(SimpleNamespace(journal=j)) == Decimal('20') and GA.build_cap(SimpleNamespace(journal=Durable())) == GA.MAX_BUILD_USD


# ---- who gets it: the flag and the worker -----------------------------------------------------------------------------------------
def test_the_flag_has_two_values_and_only_the_owner_gets_it():
    assert GV.video_mode({}) == 'off' and GV.video_enabled(OWNER, {}) is False
    on = {'OMNI_GAME_VIDEO': 'owner'}
    assert GV.video_enabled(OWNER, on) is True and GV.video_enabled('usr_other', on) is False and GV.video_enabled(None, on) is False
    with pytest.raises(ValueError, match='OMNI_GAME_VIDEO'):
        GV.video_enabled('usr_other', {'OMNI_GAME_VIDEO': 'all'})


GAME = dict(GAME, economics_quote={'components': {'model_usd': '1.00'}})                    # here: an ordinary build, with its admission quote
NIGHTLY = dict(GAME, economics_quote={'components': {'model_usd': '1.00', 'nightly_selftest': True}})   # golden-rehearsal.yml's game kind


def worker(monkeypatch, env):
    """The real game branch of the worker (worker_engine); returns what the builder got."""
    from omni_prod import investor_app
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=MemoryArtifactStore()))), raising=False)
    for k, v in {'GEMINI_API_KEY': KEY, 'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner', **env}.items():
        monkeypatch.setenv(k, v)
    return worker_engine(monkeypatch, GAME, env, image_provider=SimpleNamespace(name='gemini-image-x'))[1]


def test_with_the_flag_off_the_build_is_mains(monkeypatch):
    """Off or unset: the journal is main's CappedJournal, the plan carries no video and its other fields are main's, and no video code is opened."""
    opened, journals = [], []
    monkeypatch.setattr(GV, 'open_studio', lambda *a, **k: opened.append(1))
    monkeypatch.setattr(GV, 'budget_journal', lambda *a, **k: opened.append(1))
    monkeypatch.setattr('omni_prod.providers.image_provider.CappedJournal', lambda *a, **k: journals.append(CappedJournal(*a, **k)) or journals[-1])
    for env in ({}, {'OMNI_GAME_VIDEO': 'off'}):
        plan = worker(monkeypatch, env)['art_plan']
        assert plan.video is None and opened == []
        assert (journals[-1].prefix, journals[-1].cap) == (GA.art_prefix('b1'), GA.MAX_IMAGES)
        assert {f for f in plan.__dataclass_fields__ if getattr(plan, f) is not None} == {'provider', 'translate'}
    assert GA.build_cap(SimpleNamespace(journal=journals[-1])) == GA.MAX_BUILD_USD == Decimal('1.50')


def test_with_the_flag_on_the_owners_build_gets_a_studio_under_the_one_cap(monkeypatch):
    plan = worker(monkeypatch, {'OMNI_GAME_VIDEO': 'owner', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'})['art_plan']
    journal = plan.video.provider.journal
    assert isinstance(plan.video.provider, V.GoogleVideoProvider) and plan.video.build_id == 'b1'
    assert isinstance(journal, BuildBudgetJournal) and (journal.cap_usd, journal.cap) == (Decimal('20'), GA.MAX_IMAGES)


def test_a_half_configured_video_stops_the_build_loudly(monkeypatch):
    with pytest.raises(M.MediaProviderNotConfigured, match='OMNI_MEDIA_PROVIDER_VIDEO'):
        worker(monkeypatch, {'OMNI_GAME_VIDEO': 'owner'})
    with pytest.raises(RuntimeError, match='needs OMNI_GAME_FREE_ART'):
        worker(monkeypatch, {'OMNI_GAME_VIDEO': 'owner', 'OMNI_GAME_FREE_ART': 'off'})
    with pytest.raises(ValueError, match='OMNI_GAME_VIDEO'):
        worker(monkeypatch, {'OMNI_GAME_VIDEO': 'on'})


def test_the_worker_host_writes_the_video_flag_and_its_provider_once_and_an_operator_value_wins():
    """The release of 2026-12-22/23 (the owner approved it): the real write-env.sh on a copy; compose does not override either name."""
    code, out, dotenv = write_env()
    assert code == 0, out
    assert written(dotenv, 'OMNI_GAME_VIDEO') == ['owner'] and written(dotenv, 'OMNI_MEDIA_PROVIDER_VIDEO') == ['venice_video']
    code, out, dotenv_google = write_env(overrides='OMNI_MEDIA_PROVIDER_VIDEO=google_video')          # the way back
    assert code == 0 and written(dotenv_google, 'OMNI_MEDIA_PROVIDER_VIDEO') == ['google_video'], out
    code, out, dotenv = write_env(overrides='OMNI_GAME_VIDEO=off')
    assert code == 0 and written(dotenv, 'OMNI_GAME_VIDEO') == ['off'], out
    compose = yaml.safe_load((ROOT / 'infra/worker-host/docker-compose.yml').read_text(encoding='utf-8'))['services']['worker']
    assert compose['env_file'] == '.env' and not {'OMNI_GAME_VIDEO', 'OMNI_MEDIA_PROVIDER_VIDEO'} & set(compose['environment'])


def host_env(monkeypatch):
    """Every name of the .env the real write-env.sh writes (with the GEMINI_API_KEY secret), as the worker container gets it."""
    code, out, dotenv = write_env({'GEMINI_API_KEY': KEY, 'VENICE_API_KEY1': KEY})
    assert code == 0, out
    env = dict(line.split('=', 1) for line in dotenv.splitlines() if '=' in line and not line.startswith('#'))
    from omni_prod import investor_app
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=MemoryArtifactStore()))), raising=False)
    for name in ('OMNI_GAME_VIDEO', 'OMNI_GAME_VIDEO_RESOLUTION', 'OMNI_MEDIA_PROVIDER_VIDEO'):
        monkeypatch.delenv(name, raising=False)
    return env


def test_with_what_the_host_writes_the_owners_game_gets_a_video_studio(monkeypatch):
    env = host_env(monkeypatch)
    plan = worker_engine(monkeypatch, GAME, env, image_provider=SimpleNamespace(name='gemini-image-x'))[1]['art_plan']
    assert type(plan.video.provider) is VeniceVideoProvider and plan.video.provider.journal.cap_usd == Decimal('20')          # not the Google class it inherits from
    assert plan.video.provider.journal.video_limits == (66, Decimal('10.00')) and plan.video.resolution == '480p'


@pytest.mark.parametrize('request_', [NIGHTLY, dict(GAME, economics_quote=None), dict(GAME, economics_quote={'components': {}}), dict(GAME, economics_quote='unreadable')],
                         ids=['nightly', 'no_quote', 'empty_quote', 'unreadable_quote'])
def test_the_nightly_self_test_buys_no_clip_on_the_owners_account(monkeypatch, request_):
    """The self-test runs a game on the owner's account every night, in the host's own environment: no studio, no video journal, no clip.
    A quote that is missing or cannot be read counts as nightly. Everything else is main's build."""
    env, opened, journals = host_env(monkeypatch), [], []
    monkeypatch.setattr(GV, 'open_studio', lambda *a, **k: opened.append('studio'))
    monkeypatch.setattr(GV, 'budget_journal', lambda *a, **k: opened.append('journal'))
    monkeypatch.setattr('omni_prod.providers.image_provider.CappedJournal', lambda *a, **k: journals.append(CappedJournal(*a, **k)) or journals[-1])
    assert GV.video_enabled(OWNER, env) is True                                                  # the flag IS on for this account
    plan = worker_engine(monkeypatch, request_, env, image_provider=SimpleNamespace(name='gemini-image-x'))[1]['art_plan']
    if request_ is NIGHTLY:                       # 2026-12-26: the self-test's own marker also means no drawn art: its quote prices none
        assert plan is None and opened == [] and journals == []
        return
    assert plan.video is None and opened == []
    assert (journals[-1].prefix, journals[-1].cap) == (GA.art_prefix('b1'), GA.MAX_IMAGES) and GA.build_cap(SimpleNamespace(journal=journals[-1])) == GA.MAX_BUILD_USD


def test_with_what_the_host_writes_no_other_account_and_no_site_build_gets_video(monkeypatch):
    env, opened = host_env(monkeypatch), []
    monkeypatch.setattr(GV, 'open_studio', lambda *a, **k: opened.append('studio'))
    monkeypatch.setattr(GV, 'budget_journal', lambda *a, **k: opened.append('journal'))
    other = dict(GAME, user_id='usr_someone_else')
    assert GV.video_enabled(other['user_id'], env) is False
    monkeypatch.setattr('omni_prod.game_free.flag.free_enabled', lambda *a, **k: True)          # the worst case: another account on the free studio
    plan = worker_engine(monkeypatch, other, env, image_provider=SimpleNamespace(name='gemini-image-x'))[1]['art_plan']
    assert plan is None and opened == []
    from omni_prod import worker_tasks as W                                                    # the owner's site build: the game branch is not entered at all
    engine, site = object(), {'user_id': OWNER, 'prompt': 'a site for a bakery', 'public_project_id': 'p1'}
    assert W.game_engine_for(SimpleNamespace(get_request=lambda _b: site), 'b1', engine, object()) is engine and opened == []
    # an addition to a built game (OMNI_GAME_CONTINUE) asks the same gate: pictures at most for another account, never the video studio
    from omni_prod.game_free import continue_game as CG
    monkeypatch.setattr(CG.GA, 'art_enabled', lambda *a, **k: True)
    monkeypatch.setattr(CG, 'journal_of', lambda *a, **k: SimpleNamespace())
    monkeypatch.setattr('omni_prod.providers.image_provider.build_image_provider', lambda *a, **k: SimpleNamespace(name='gemini-image-x'))
    def added(account):
        return CG.art_plans(object(), account_id=account, rows=dict, store=MemoryArtifactStore(), standing=lambda journal: set(), env=env)('b1', limit_usd=1)[0].video
    assert added('usr_someone_else') is None and opened == []
    added(OWNER)
    assert opened == ['studio'], 'the owner does get it: the line above compares something'
    # the one reader of OMNI_MEDIA_PROVIDER_VIDEO is open_studio; its callers are the worker's game branch and an addition to a game: no site path (OMNI_SITE_MOTION included) reaches it
    sources = {str(p.relative_to(ROOT)): p.read_text(encoding='utf-8') for p in (ROOT / 'omni_prod').rglob('*.py')}
    assert sorted(n for n, t in sources.items() if re.search(r'\bopen_studio\(', t)) == ['omni_prod/game_free/continue_game.py', 'omni_prod/game_video.py', 'omni_prod/worker_tasks.py']
    assert sorted(n for n, t in sources.items() if re.search(r"\bresolve\('video'", t)) == ['omni_prod/game_video.py']


# ---- the first sample -------------------------------------------------------------------------------------------------------------
def sample_env(tmp_path, **over):
    from scripts import google_video_sample as S
    return S, {**ENV, 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_TOKEN': 't', 'GITHUB_RUN_ID': '7', 'GOOGLE_VIDEO_SAMPLE_LOOK': 'realistic-3d', 'GOOGLE_VIDEO_SAMPLE_CONFIRM': S.CONFIRM, 'GOOGLE_VIDEO_SAMPLE_DIR': str(tmp_path / 'out'), **over}


def known_runs(*runs):
    """GitHub's answer to the question which runs of the sample exist; this run is 7."""
    def answer(req, timeout):
        found = [r for r in runs if f'/runs/{r["id"]}/jobs' in req.full_url]
        return io.BytesIO(json.dumps({'jobs': found[0]['jobs']} if found else {'workflow_runs': [{'id': 7}, *runs]}).encode())
    return answer


def one_run(paid_step, status='completed'):
    from scripts import google_video_sample as S
    steps = [{'name': 'Every refusal, before anything is paid', 'conclusion': 'failure'}] + ([{'name': S.PAID_STEP, 'conclusion': paid_step}] if paid_step else [])
    return {'id': 6, 'status': status, 'jobs': [{'conclusion': 'failure', 'steps': steps}]}


def sample(S, env, google, github=known_runs(), **kw):
    return S.run(env, urlopen=google.urlopen, sleep=lambda s: None, out=lambda s: None, github=github,
                 **{'keyed': lambda source, target: target.write_bytes(source.read_bytes()), **kw})


@pytest.mark.parametrize('look,title', [('realistic-3d', 'תלת-ממד ריאליסטי'), ('arcade-90s', 'ארקייד שנות ה-90')], ids=['3d', '90s'])
def test_the_sample_makes_two_fighters_and_a_street_in_the_chosen_look_under_three_dollars(google, tmp_path, look, title):
    S, env = sample_env(tmp_path, GOOGLE_VIDEO_SAMPLE_LOOK=look)
    assert sample(S, env, google) == 0
    report = json.loads((tmp_path / 'out/sample.json').read_text(encoding='utf-8'))
    moves = [x for m in ('hero-stand', 'hero-walk', 'hero-combo', 'rival-stand', 'rival-fall') for x in (m, f'{m}-no-green')]
    assert [f['name'] for f in report['files']] == ['hero', 'rival', 'street', *moves, 'street-loop']
    assert (report['look'], report['resolution'], report['video_price_verified']) == (look, '720p', False)
    assert all(f['took_seconds'] >= 0 and f['quoted_usd'] for f in report['files'] if 'request_id' in f)
    assert report['spent_quoted_usd'] == report['planned_usd'] == '2.0108' and S.CAP_USD == Decimal('3')          # 3 x 0.0336 + 23 s x 0.07 + 6 x 0.05
    assert len(google.paid()) == 6 and all((tmp_path / 'out' / f['file']).stat().st_size for f in report['files'])
    forms = [(p[2]['response_format']['duration'], p[2]['response_format']['aspect_ratio']) for p in google.paid()]
    assert forms == [('3s', '16:9')] * 5 + [('8s', '16:9')]
    frames = [sum(i['type'] == 'image' for i in p[2]['input']) for p in google.paid()]
    assert frames == [2, 2, 2, 2, 1, 2]                                                      # the fall does not return to the stance
    sent = [json.dumps(s[2]) for s in google.seen if s[0] == 'POST']                          # 3 drawings and 6 clips: each says its own look, never the other
    other = next(k for k in S.LOOKS if k != look)
    assert len(sent) == 9 and all(any(S.LOOKS[look][k] in p for k in ('style', 'keep')) and not any(S.LOOKS[other][k] in p for k in ('style', 'keep', 'person')) for p in sent)
    page = (tmp_path / 'out/index.html').read_text(encoding='utf-8')
    assert '<video src="hero-combo.mp4"' in page and title in page
    assert KEY not in ''.join(p.read_text(encoding='utf-8') for p in (tmp_path / 'out').glob('*.[jh]*') if p.suffix in ('.json', '.html'))


def test_the_sample_goes_on_after_a_failed_clip_never_asks_it_again_and_ends_red(google, tmp_path):
    S, env = sample_env(tmp_path)
    google.posts = [(500, {'error': {'code': 500, 'message': 'internal'}})]
    assert sample(S, env, google) == 1
    report = json.loads((tmp_path / 'out/sample.json').read_text(encoding='utf-8'))
    assert [f['name'] for f in report['failed']] == ['hero-stand'] and len(google.paid()) == 6 and report['spent_quoted_usd'] == '2.0108'


@pytest.mark.parametrize('over', [{'GOOGLE_VIDEO_SAMPLE_CONFIRM': 'yes'}, {'GITHUB_RUN_ATTEMPT': '2'}, {'GEMINI_API_KEY': ''}, {'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': ''},
                                  {'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.60'}, {'GITHUB_TOKEN': None},
                                  {'GOOGLE_VIDEO_SAMPLE_LOOK': 'arcade'}, {'GOOGLE_VIDEO_SAMPLE_LOOK': ''}, {'GOOGLE_VIDEO_SAMPLE_LOOK': None}])
def test_the_sample_refuses_before_any_call(google, tmp_path, over):
    S, env = sample_env(tmp_path, **over)
    env = {k: v for k, v in env.items() if v is not None}
    with pytest.raises(SystemExit, match='no call was made'):
        sample(S, env, google)
    assert google.seen == []


def test_the_texts_carry_what_the_first_sample_taught_and_name_no_game():
    from scripts import google_video_sample as S
    texts = {**{n: p for n, (_r, p) in S.PICTURES.items()}, **{c[0]: c[4] for c in S.CLIPS}}
    on_green = {n: t for n, t in texts.items() if not n.startswith('street')}
    assert len(on_green) == 7 and all(w in t for t in on_green.values() for w in ('no other person', 'no blood', 'no ground line', 'no shadow'))
    assert all('80 percent' in S.PICTURES[n][1] and 'wide empty margins' in S.PICTURES[n][1] for n in ('hero', 'rival'))
    assert 'less than half a second' in texts['hero-combo'] and 'never in slow motion' in texts['rival-fall']
    assert all('camera is locked' in c[4] for c in S.CLIPS)
    everything = ' '.join([*texts.values(), S.SEEN, S.LIGHT, S.UNLIT, *(t for look in S.LOOKS.values() for t in look.values())]).lower()
    assert not any(name in everything for name in ('tekken', 'street fighter', 'mortal kombat', 'king of fighters', 'namco', 'capcom', 'snk', 'ryu'))


@pytest.mark.parametrize('look', ['realistic-3d', 'arcade-90s'], ids=['3d', '90s'])
def test_no_text_about_a_fighter_reaches_the_street_and_the_violent_text_only_two_clips(google, tmp_path, look):
    """The requests as they were sent, not the constants: a fighter drawn into the empty street would spoil a paid run."""
    S, env = sample_env(tmp_path, GOOGLE_VIDEO_SAMPLE_LOOK=look)
    assert sample(S, env, google) == 0
    sent = [json.dumps(s[2]) for s in google.seen if s[0] == 'POST']
    hero, rival, street, *moves, loop = sent
    text = S.LOOKS[look]
    assert text['person'] in hero and text['person'] in rival and S.UNLIT in hero and S.UNLIT in rival
    for request in (street, loop):
        assert not any(t in request for t in (text['person'], S.UNLIT, S.FRAMED, S.ALONE, S.STILL, S.FAST))
        assert not any(w in request.lower() for w in ('fight', 'skin', 'muscle', 'hair', 'pose', 'silhouette', 'fists', 'the man', 'the character'))
    assert all(S.LIGHT in p and 'left' in p for p in (hero, rival, street)) and 'warm lamps on the left' in street
    if text['action']:
        assert [text['action'] in p for p in (*moves, loop)] == [False, False, True, False, True, False]
    assert not any('dramatic pose' in p for p in (moves[0], moves[1], moves[3], loop))


@pytest.mark.parametrize('typed,right', [('{} ', True), (' {}', True), ('\u00a0{}\n', True), ('{}.', False), ('x {}', False), ('', False)],
                         ids=['after', 'before', 'nbsp', 'dot', 'word', 'empty'])
def test_a_space_around_the_two_texts_does_not_matter_and_everything_else_does(google, tmp_path, typed, right):
    S, env = sample_env(tmp_path)
    earlier = known_runs(one_run('success'))
    for confirm, again in ((typed.format(S.CONFIRM), S.ANOTHER), (S.CONFIRM, typed.format(S.ANOTHER)), (S.CONFIRM.lower(), S.ANOTHER), (S.CONFIRM, S.ANOTHER.lower())):
        lower = S.CONFIRM.lower() == confirm or S.ANOTHER.lower() == again
        before = len(google.seen)
        env.update(GOOGLE_VIDEO_SAMPLE_CONFIRM=confirm, GOOGLE_VIDEO_SAMPLE_ANOTHER_RUN=again)
        if right and not lower:
            assert sample(S, env, google, github=earlier) == 0 and len(google.seen) > before
        else:
            with pytest.raises(SystemExit, match='REFUSED'):
                sample(S, env, google, github=earlier)
            assert len(google.seen) == before


def test_a_second_sample_needs_its_own_text(google, tmp_path):
    S, env = sample_env(tmp_path)
    for before in (one_run('failure'), one_run('success'), one_run('cancelled'), one_run(None), one_run('skipped', 'in_progress'), {**one_run('skipped'), 'jobs': []}):
        with pytest.raises(SystemExit, match='already ran once'):
            sample(S, env, google, github=known_runs(before))
    assert google.seen == []
    assert sample(S, {**env, 'GOOGLE_VIDEO_SAMPLE_ANOTHER_RUN': S.ANOTHER}, google, github=known_runs(one_run('success'))) == 0


def test_a_run_refused_before_the_paid_step_is_not_the_first_sample(google, tmp_path):
    S, env = sample_env(tmp_path)
    assert sample(S, env, google, github=known_runs(one_run('skipped')), check=True) == 0
    assert google.seen == [] and not (tmp_path / 'out').exists()                            # the check itself calls nobody
    assert sample(S, env, google, github=known_runs(one_run('skipped'))) == 0


def test_the_sample_receives_a_paid_clip_again_free_when_the_download_failed(google, tmp_path):
    S, env = sample_env(tmp_path)
    google.download_codes = [503] * (S.FREE_TRIES - 1)
    assert sample(S, env, google) == 0
    assert len(google.paid()) == 6 and (tmp_path / 'out/hero-stand.mp4').read_bytes() == OK


@pytest.mark.parametrize('came,file', [(OK[:30_000], 'unchecked.mp4'), (f'<html>{KEY}</html>'.encode(), 'unchecked.bin')], ids=['cut', 'html'])
def test_the_sample_keeps_the_bytes_and_the_id_of_a_clip_that_did_not_pass(google, tmp_path, came, file):
    S, env = sample_env(tmp_path)
    google.video = came
    assert sample(S, env, google) == 1
    report = json.loads((tmp_path / 'out/sample.json').read_text(encoding='utf-8'))
    kept = [f for f in report['files'] if f.get('checked') is False]
    assert len(google.paid()) == len(kept) == len(report['failed']) == 6 and report['spent_quoted_usd'] == '2.0108'
    assert [f['request_id'] for f in kept] == [f'int-{i}' for i in range(1, 7)] and all('DID NOT PASS' in f['note'] for f in kept)
    assert (tmp_path / 'out' / f'hero-stand-{file}').read_bytes() == came.replace(KEY.encode(), b'[KEY]')
    assert len([s for s in google.seen if s[0] == 'GET' and ':download' in s[1]]) == 6 * S.FREE_TRIES          # bounded


def test_the_sample_keeps_what_an_earlier_try_brought_when_the_last_one_brought_nothing(google, tmp_path):
    S, env = sample_env(tmp_path)
    google.cut, google.download_codes = 30_000, ([200] * (S.FREE_TRIES - 1) + [503]) * 6
    assert sample(S, env, google) == 1
    assert len(google.paid()) == 6 and google.download_codes == []
    assert all((tmp_path / 'out' / f'{role}-unchecked.mp4').read_bytes() == OK[:30_000] for role, *_ in S.CLIPS)


def test_a_key_saved_with_a_line_end_is_sent_clean_for_pictures_and_video(google, tmp_path):
    S, env = sample_env(tmp_path, GEMINI_API_KEY=KEY + '\n')
    assert sample(S, env, google) == 0
    assert {s[3] for s in google.seen} == {KEY}


@pytest.mark.parametrize('bad', ['AQ.first\nsecond', 'AQ.first second', 'AQ.first\u05d0second'], ids=['line_end', 'space', 'letter'])
def test_a_key_that_cannot_be_sent_is_refused_without_its_text(google, bad):
    from omni_prod.providers.google_image import GoogleImageRefused
    from omni_prod.providers.image_provider import build_image_provider
    env = {**ENV, 'GEMINI_API_KEY': bad}
    with pytest.raises(ValueError, match='cannot be sent') as video:
        desk(google, env=env)
    pictures = build_image_provider(env, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=google.urlopen)
    with pytest.raises(GoogleImageRefused, match='cannot be sent') as picture:
        pictures._generate('a door', '1:1')
    assert picture.value.definite and google.seen == []
    assert not any(part in str(e.value) for e in (video, picture) for part in ('first', 'second'))


def test_the_value_of_the_key_is_in_no_file_of_the_sample(google, tmp_path):
    secret = 'AQ.Ab8-this-shape-is-not-known-to-the-redaction-layer'
    S, env = sample_env(tmp_path, GEMINI_API_KEY=secret)

    def leaky(source, target):
        raise ValueError(f'went wrong with {secret}')
    assert sample(S, env, google, keyed=leaky) == 1
    texts = [(tmp_path / 'out' / n).read_text(encoding='utf-8') for n in ('sample.json', 'index.html')]
    assert all(secret not in t and '[KEY]' in t for t in texts)


def test_a_copy_without_green_that_failed_is_said_and_the_paid_clip_is_kept(google, tmp_path):
    S, env = sample_env(tmp_path)

    def broken(source, target):
        raise ValueError('the corner of the clip is not green')
    assert sample(S, env, google, keyed=broken) == 1
    report = json.loads((tmp_path / 'out/sample.json').read_text(encoding='utf-8'))
    assert len(report['failed']) == 5 and len(google.paid()) == 6 and (tmp_path / 'out/rival-fall.mp4').read_bytes() == OK


def test_the_sample_is_started_only_by_hand_on_main():
    text = (Path(__file__).resolve().parents[1] / '.github/workflows/google-video-sample.yml').read_text(encoding='utf-8')
    triggers = text.split('\non:\n')[1].split('\npermissions:')[0]
    assert triggers.strip().startswith('workflow_dispatch:') and not any(t in triggers for t in ('push', 'schedule', 'pull_request', 'workflow_run'))
    assert "if: github.ref == 'refs/heads/main'" in text
    assert text.count('secrets.') == 2 and "GEMINI_API_KEY_IS_SET: ${{ secrets.GEMINI_API_KEY != '' }}" in text       # the key itself: the paid step only
    from scripts import google_video_sample as S
    inputs = yaml.safe_load(text)[True]['workflow_dispatch']['inputs']
    look = inputs['look']
    assert all(i['required'] for i in inputs.values()) and S.CONFIRM in inputs['confirm']['description'] and S.ANOTHER in inputs['another_run']['description']
    assert (look['type'], look['default'], look['options']) == ('choice', 'realistic-3d', list(S.LOOKS)) and text.count('SAMPLE_LOOK: ${{ inputs.look }}') == 2
    assert f"- name: '{S.PAID_STEP}'" in text and text.index('--check') < text.index(S.PAID_STEP)
