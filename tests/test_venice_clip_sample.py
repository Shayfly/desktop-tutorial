"""The trial of several actions in one Venice clip (scripts/venice_clip_actions_sample.py and its workflow): what it may spend, that a clip is bought
once, and what the owner gets. The network is a stand-in; the clips are drawn (tests/clip_actions_synth.py). No provider is called, no money.
Mutations: tests/negative_controls/venice_clip_actions.json."""
import base64
import io
import json
import os
import pathlib
import sys
from decimal import Decimal
from email.message import Message
from functools import lru_cache
from urllib import error

import pytest
import yaml

sys.path.insert(0, os.path.dirname(__file__))

import clip_actions_synth as S  # noqa: E402

from scripts import venice_clip_actions_sample as V  # noqa: E402

KEY, GOOGLE_KEY = 'venice-test-key-123', 'google-test-key-456'
ENV = {'VENICE_CLIPS_CONFIRM': V.CONFIRM, 'VENICE_API_KEY1': KEY, 'GEMINI_API_KEY': GOOGLE_KEY, 'GITHUB_RUN_ID': '7', 'GITHUB_REPOSITORY': 'o/r',
       'GITHUB_TOKEN': 't', 'VENICE_CLIPS_PLANS': 'B'}
ROWS = {'A': S.PLAN_A, 'B1': lambda: S.poses(S.stance(.6), S.punch(), S.stance(.8), S.kick(1.5), S.stance(1.0)),
        'B2': lambda: S.poses(S.stance(.6), S.hit(), S.stance(.8), S.fall()), 'B3': lambda: S.poses(S.stance(.5), S.walk(2), S.run(2.5))}


@lru_cache(maxsize=None)
def clip(name):
    return S.mp4_of(S.draw(ROWS[name]()))


class Answer(io.BytesIO):
    def __init__(self, data, kind='application/json', status=200):
        super().__init__(data)
        self.status, self.headers = status, {'Content-Type': kind}


def said(status, data):
    raw = json.dumps(data).encode()
    if status >= 400:
        raise error.HTTPError('u', status, 'no', Message(), io.BytesIO(raw))
    return Answer(raw, status=status)


def link_of(name):
    return f'https://dl.example/{name}?signature=secret-link-9'


class Venice:
    def __init__(self, *, price_per_second='0.03', quote=None, queue=None, retrieve=None, links=None, pictures=None):
        self.price, self.quote, self.queue = Decimal(price_per_second), quote or {}, queue or {}
        self.retrieve, self.links, self.pictures = retrieve or {}, links or {}, pictures or {}
        self.asked, self.bodies, self.reads, self.downloads = [], [], {}, []

    def urlopen(self, req, timeout):
        if req.full_url.startswith('https://dl.example/'):
            assert not req.has_header('Authorization'), 'the key never goes to a download address'
            name = req.full_url.split('/')[3].split('?')[0]
            self.downloads.append(name)
            answer = self.links[name].pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return said(answer, {}) if answer != 200 else Answer(clip(name), 'application/octet-stream')
        assert req.full_url.startswith('https://api.venice.ai/api/v1/video/') and req.get_header('Authorization') == f'Bearer {KEY}'
        step, body = req.full_url.rsplit('/', 1)[1], json.loads(req.data)
        self.asked.append(step)
        if step == 'quote':
            assert set(body) == {'model', 'duration', 'resolution'}
            if body['duration'] in self.quote:
                return said(*self.quote[body['duration']])
            return said(200, {'quote': float(self.price * int(body['duration'][:-1]))})
        if step == 'queue':
            name = next(n for n in V.CLIPS if V.prompt_of(n) == body['prompt'])
            self.bodies.append((name, body))
            if name in self.queue:
                if isinstance(self.queue[name], BaseException):
                    raise self.queue[name]
                return said(*self.queue[name])
            return said(200, {'queue_id': name, **({'download_url': link_of(name)} if name in self.links else {})})
        name = body['queue_id']
        self.reads[name] = self.reads.get(name, 0) + 1
        if self.retrieve.get(name):
            answer = self.retrieve[name].pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer if isinstance(answer, Answer) else said(*answer)
        if self.reads[name] == 1:
            return said(200, {'status': 'PROCESSING'})
        if name in self.links:
            return said(200, {'status': 'COMPLETED'})
        return Answer(self.pictures.get(name) or clip(name), 'video/mp4')

    def queued(self):
        return [n for n, _b in self.bodies]


class Google:
    def __init__(self):
        self.asked = []

    def urlopen(self, req, timeout):
        self.asked.append(json.loads(req.data))
        buf = io.BytesIO()
        S.figure().resize((848, 480)).save(buf, format='PNG')
        return Answer(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(buf.getvalue()).decode()}}]}}]}).encode())


def earlier(*paid_conclusions):
    def urlopen(req, timeout):
        if '/jobs' in req.full_url:
            i = int(req.full_url.split('/runs/')[1].split('/')[0])
            return Answer(json.dumps({'jobs': [{'conclusion': 'failure', 'steps': [{'name': V.PAID_STEP, 'conclusion': paid_conclusions[i]}]}]}).encode())
        return Answer(json.dumps({'workflow_runs': [{'id': i, 'status': 'completed'} for i in range(len(paid_conclusions))]}).encode())
    return urlopen


def run(tmp_path, venice=None, google=None, env=None, **kw):
    venice, google, lines = venice or Venice(), google or Google(), []
    code = V.run({**ENV, 'VENICE_CLIPS_DIR': str(tmp_path / 'out'), **(env or {})}, urlopen=venice.urlopen, google_urlopen=google.urlopen,
                 github=kw.pop('github', earlier()), sleep=lambda s: None, out=lines.append, **kw)
    return code, venice, google, lines


def report_of(tmp_path):
    return json.loads((tmp_path / 'out' / 'sample.json').read_text(encoding='utf-8'))


def refused(tmp_path, **kw):
    venice, google = kw.pop('venice', None) or Venice(), Google()
    with pytest.raises(SystemExit) as exc:
        run(tmp_path, venice=venice, google=google, **kw)
    assert venice.queued() == [] and google.asked == [] and not (tmp_path / 'out').exists()
    return str(exc.value), venice


def test_the_list_price_of_both_plans_with_the_1k_picture_is_0_9336_and_the_check_keeps_it_under_the_ceiling():
    video = sum((V.VV.USD_PER_SECOND * V.CLIPS[n]['seconds'] for n in V.PLANS['both']), Decimal('0'))
    assert video == Decimal('0.90') and V.CAP_USD == Decimal('1.00') and video + Decimal('0.0336') == Decimal('0.9336') and video + Decimal('0.0336') + V.look_usd() <= V.CAP_USD
    assert all(len(V.prompt_of(n)) <= V.MAX_PROMPT for n in V.CLIPS)
    for n in V.CLIPS:
        assert 'these actions' in V.prompt_of(n) and 'shot' not in V.prompt_of(n) and 'anyone else' in V.prompt_of(n) and 'No blood' in V.prompt_of(n)
    for c in V.CLIPS.values():          # the list of actions covers the whole clip with no gap
        assert c['shots'][0][0] == 0 and c['shots'][-1][1] == c['seconds'] and all(a[1] == b[0] for a, b in zip(c['shots'], c['shots'][1:]))


def test_over_the_ceiling_nothing_at_all_is_bought_not_even_the_picture(tmp_path):
    said_, venice = refused(tmp_path, venice=Venice(price_per_second='0.0325'), env={'VENICE_CLIPS_PLANS': 'both'})
    assert 'over the 1.00 USD cap' in said_ and venice.asked == ['quote'] * 4


def test_a_refused_quote_of_the_15_seconds_is_said_and_costs_nothing(tmp_path):
    said_, venice = refused(tmp_path, venice=Venice(quote={'15s': (400, {'error': f'duration 15s is not supported {KEY}'})}), env={'VENICE_CLIPS_PLANS': 'A'})
    assert 'clip A (15 s): HTTP 400' in said_ and 'not supported' in said_ and 'plans=B' in said_ and 'Nothing was bought' in said_ and KEY not in said_


@pytest.mark.parametrize('env,words', [
    ({'VENICE_CLIPS_CONFIRM': 'yes'}, 'confirmation text'), ({'GITHUB_RUN_ATTEMPT': '2'}, 're-run'), ({'VENICE_API_KEY1': ''}, 'VENICE_API_KEY1 is not set'),
    ({'GEMINI_API_KEY': ''}, 'GEMINI_API_KEY is not set'), ({'VENICE_CLIPS_PLANS': 'C'}, 'plans must be'), ({'VENICE_CLIPS_LOOK': 'maybe'}, 'yes or no')])
def test_a_refusal_before_anything_is_asked(tmp_path, env, words):
    said_, venice = refused(tmp_path, env=env)
    assert words in said_ and venice.asked == []


def test_a_second_start_needs_its_own_text(tmp_path):
    said_, venice = refused(tmp_path, github=earlier('success'))
    assert 'already ran once' in said_ and venice.asked == []
    assert run(tmp_path, env={'VENICE_CLIPS_ANOTHER_RUN': V.ANOTHER, 'VENICE_CLIPS_PLANS': 'A'}, github=earlier('success'))[0] == 0


def test_the_check_step_asks_nothing(tmp_path):
    code, venice, google, _ = run(tmp_path, check=True)
    assert code == 0 and venice.asked == [] and google.asked == [] and not (tmp_path / 'out').exists()


@pytest.mark.parametrize('answer', [TimeoutError('no answer'), (500, {'error': 'boom'}), (200, {})])
def test_a_clip_whose_answer_is_lost_or_refused_is_never_sent_again_and_the_others_arrive(tmp_path, answer):
    code, venice, _google, lines = run(tmp_path, venice=Venice(queue={'B2': answer}))
    assert code == 1 and venice.queued() == ['B1', 'B2', 'B3'] and venice.asked.count('queue') == 3
    report = json.loads((tmp_path / 'out' / 'sample.json').read_text())
    assert report['clips']['B2']['error'] and report['clips']['B2']['file'] is None and report['sent_quoted_usd'] == '0.4836'
    assert (tmp_path / 'out' / 'B1.mp4').exists() and (tmp_path / 'out' / 'B3.mp4').exists() and any('B2' in line and '::error' in line for line in lines)


def test_the_three_short_clips_come_back_cut_into_named_motions_on_one_page(tmp_path):
    code, venice, google, lines = run(tmp_path)
    out = tmp_path / 'out'
    assert code == 0 and venice.queued() == ['B1', 'B2', 'B3'] and len(google.asked) == 1
    assert len({b['image_url'] for _n, b in venice.bodies}) == 1, 'the same character picture for every clip'
    assert venice.asked[:3] == ['quote'] * 3, 'every price before the first purchase'
    report = json.loads((out / 'sample.json').read_text())
    got = {n: [(s['name'], s['certain'], bool(s['strip']), bool(s['game_clip'])) for s in c['segments']] for n, c in report['clips'].items()}
    assert got == {'B1': [('punch', True, True, True), ('kick', True, True, True)], 'B2': [('hit', True, True, True), ('fall', True, True, True)],
                   'B3': [('walk', True, True, True), ('run', True, True, True)]}, report
    assert report['by_plan']['B'] == {'video_usd': '0.45', 'asked': 6, 'good': 6, 'usd_per_good_action': '0.075', 'today_usd_per_action': '0.15'}
    assert report['planned_usd'] == report['sent_quoted_usd'] == '0.4836'
    assert '2K' not in json.dumps(google.asked[0]), 'the worker\'s own 1K request'
    page = (out / 'index.html').read_text(encoding='utf-8')
    assert 'אגרוף' in page and 'ריצה' in page and page.count('<video') == 9 and 'data:video/mp4;base64,' in page and 'src="B1' not in page
    for f in out.iterdir():
        assert KEY.encode() not in f.read_bytes() and GOOGLE_KEY.encode() not in f.read_bytes()
    assert not any(KEY in line or GOOGLE_KEY in line for line in lines)


def test_the_name_check_marks_what_it_does_not_confirm_and_renames_nothing(tmp_path):
    seen = []

    def look(req, timeout):
        seen.append(json.loads(req.data))
        rows = [{'row': 1, 'action': 'kick'}, {'row': 2, 'action': 'kick'}]
        answer = Answer(json.dumps({'choices': [{'message': {'content': json.dumps({'rows': rows})}, 'finish_reason': 'stop'}]}).encode())
        answer.__dict__['getcode'] = lambda: 200
        return answer
    venice = Venice(queue={'B2': (400, {}), 'B3': (400, {})})
    run(tmp_path, venice=venice, env={'VENICE_CLIPS_LOOK': 'yes'}, look_urlopen=look)
    report = json.loads((tmp_path / 'out' / 'sample.json').read_text())
    punch, kick = report['clips']['B1']['segments']
    assert len(seen) == 1 and (punch['name'], punch['certain']) == ('punch', False) and (kick['name'], kick['certain']) == ('kick', True), report['look']
    assert Decimal(report['sent_quoted_usd']) == Decimal('0.4836') + V.look_usd()


def test_the_workflow_is_started_by_hand_on_main_and_gives_the_keys_to_the_paid_step_only():
    text = (pathlib.Path(__file__).resolve().parents[1] / '.github' / 'workflows' / V.WORKFLOW).read_text(encoding='utf-8')
    flow = yaml.safe_load(text)
    assert list(flow[True]) == ['workflow_dispatch'] and flow['permissions'] == {'contents': 'read', 'actions': 'read'}
    job = flow['jobs']['sample']
    assert job['if'] == "github.ref == 'refs/heads/main'" and flow[True]['workflow_dispatch']['inputs']['confirm']['required'] is True
    steps = job['steps']
    assert steps[0]['with'] == {'ref': 'main', 'persist-credentials': False}
    holding = [s.get('name') for s in steps if any(f'secrets.{k}' in str(v) and not k_is_flag(n) for n, v in (s.get('env') or {}).items() for k in (V.KEY, V.GOOGLE_KEY))]
    assert holding == [V.PAID_STEP] and text.count('secrets.') == 4
    upload = steps[-1]
    assert upload['if'] == 'always()' and upload['with']['retention-days'] == 90 and upload['with']['name'] == 'venice-clip-actions-sample'


def test_with_both_plans_no_price_for_15_seconds_buys_nothing_for_a_goes_on_with_b_and_says_it_on_the_page(tmp_path):
    venice = Venice(quote={'15s': (400, {'error': 'duration 15s is not supported'})})
    code, venice, _google, lines = run(tmp_path, venice=venice, env={'VENICE_CLIPS_PLANS': 'both'})
    assert code == 0 and venice.queued() == ['B1', 'B2', 'B3']
    report = report_of(tmp_path)
    assert list(report['clips']) == ['B1', 'B2', 'B3'] and list(report['by_plan']) == ['B'] and report['sent_quoted_usd'] == '0.4836'
    assert 'duration 15s is not supported' in report['skipped']['A'] and any('::warning' in line and 'plan A' in line for line in lines)
    assert 'תוכנית A (15 שניות) לא נקנתה' in (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')


def test_no_price_for_a_short_clip_buys_nothing_at_all(tmp_path):
    said_, _venice = refused(tmp_path, venice=Venice(quote={'5s': (200, {'quote': {'usd': 1}})}), env={'VENICE_CLIPS_PLANS': 'both'})
    assert 'clip B1 (5 s): HTTP 200, quote is dict' in said_ and 'Nothing was bought' in said_


def test_a_quote_with_no_quote_field_is_reported_by_its_fields(tmp_path):
    said_, _venice = refused(tmp_path, venice=Venice(quote={'5s': (200, {'price': 1})}))
    assert "HTTP 200, no quote field, the fields are ['price']" in said_


def odd(status=200, body=b'', kind='application/json'):
    return Answer(body, kind, status)


def test_a_paid_clip_is_asked_again_after_every_odd_answer_and_taken_under_any_content_type(tmp_path):
    venice = Venice(retrieve={'B1': [(408, {}), (200, {'status': 'QUEUED'}), odd(), odd(body=b'<html>', kind='text/html'), (500, {}), (401, {}), (403, {}),
                                     TimeoutError('slow'), odd(body=clip('B1'), kind='application/octet-stream')]},
                    links={'B2': [403, TimeoutError('no route'), ValueError(f'bad address {link_of("B2")}'), 200]})
    code, venice, _google, lines = run(tmp_path, venice=venice)
    assert code == 0, report_of(tmp_path)
    assert venice.reads['B1'] == 9 and venice.downloads == ['B2'] * 4 and venice.queued() == ['B1', 'B2', 'B3']
    for f in (tmp_path / 'out').iterdir():
        assert b'secret-link-9' not in f.read_bytes() and b'dl.example' not in f.read_bytes(), f.name
    assert not any('secret-link-9' in line for line in lines)


@pytest.mark.parametrize('answer,charged', [((404, {'error': f'gone, see {link_of("B1")}'}), True), ((422, {}), True),
                                            ((200, {'status': 'FAILED', 'credits_refunded': True, 'download_url': link_of('B1')}), False)])
def test_only_a_refund_or_400_404_422_gives_a_paid_clip_up_and_the_others_still_arrive(tmp_path, answer, charged):
    code, venice, _google, lines = run(tmp_path, venice=Venice(retrieve={'B1': [answer]}))
    report = report_of(tmp_path)
    assert code == 1 and venice.reads == {'B1': 1, 'B2': 2, 'B3': 2} and report['clips']['B2']['file'] and report['clips']['B3']['file']
    assert 'gave the clip up' in report['clips']['B1']['error'] and report['by_plan']['B']['video_usd'] == ('0.45' if charged else '0.30')
    assert not any('secret-link-9' in line for line in lines) and b'secret-link-9' not in (tmp_path / 'out' / 'sample.json').read_bytes()


def test_a_clip_that_never_comes_keeps_nothing_from_the_others_and_says_the_last_answer(tmp_path):
    now = [0.0]

    def sleep(seconds):
        now[0] += 100
    venice = Venice(links={'B1': [403] * 99})
    venice_urlopen, google, lines = venice.urlopen, Google(), []
    code = V.run({**ENV, 'VENICE_CLIPS_DIR': str(tmp_path / 'out')}, urlopen=venice_urlopen, google_urlopen=google.urlopen, github=earlier(), sleep=sleep,
                 clock=lambda: now[0], out=lines.append)
    report = report_of(tmp_path)
    assert code == 1 and report['clips']['B2']['file'] and 'the download gave HTTP 403' in report['clips']['B1']['error'] and len(venice.downloads) == 8


def test_a_link_that_is_not_https_loses_only_its_own_clip(tmp_path, monkeypatch):
    monkeypatch.setattr(V, 'WAIT_S', 0.05)
    venice = Venice(links={'B1': []})
    monkeypatch.setitem(globals(), 'link_of', lambda name: 'ftp://files.example/secret-link-9')
    code, _venice, _google, lines = run(tmp_path, venice=venice)
    report = report_of(tmp_path)
    assert code == 1 and report['clips']['B2']['file'] and report['clips']['B3']['file'] and 'VeniceError' in report['clips']['B1']['error']


def test_a_clip_refused_at_the_queue_costs_nothing_in_the_totals(tmp_path):
    run(tmp_path, venice=Venice(queue={'B2': (400, {})}))
    assert report_of(tmp_path)['by_plan']['B']['video_usd'] == '0.30'


def test_a_clip_in_which_no_movement_is_found_is_still_on_the_page(tmp_path):
    still = S.mp4_of(S.draw(S.stance(3)))
    code, _venice, _google, _lines = run(tmp_path, venice=Venice(pictures={n: still for n in V.PLANS['B']}))
    report, page = report_of(tmp_path), (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')
    assert code == 0 and all(c['found'] == 0 for c in report['clips'].values())
    assert page.count('<video') == 3 and page.count('data:video/mp4;base64,' + base64.b64encode(still).decode()) == 3


def test_each_whole_clip_is_on_the_page_once_and_does_not_start_by_itself(tmp_path):
    run(tmp_path)
    page = (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')
    for name in V.PLANS['B']:
        whole = 'data:video/mp4;base64,' + base64.b64encode((tmp_path / 'out' / f'{name}.mp4').read_bytes()).decode()
        assert page.count(whole) == 1 and f'<video src="{whole}" loop' in page


def test_every_wait_fits_in_the_paid_step_and_the_job_keeps_room_for_the_upload():
    job = yaml.safe_load((pathlib.Path(__file__).resolve().parents[1] / '.github' / 'workflows' / V.WORKFLOW).read_text(encoding='utf-8'))['jobs']['sample']
    paid = next(s for s in job['steps'] if s.get('name') == V.PAID_STEP)['timeout-minutes']
    clips = len(V.CLIPS)
    worst = clips * (V.QUOTE_TIMEOUT + V.QUEUE_TIMEOUT) + V.WAIT_S + 2 * V.READ_TIMEOUT          # the last status read and download may start just before the end
    assert worst / 60 + 6 <= paid, 'six minutes left for the picture and the cutting (estimate)'
    assert sum(s.get('timeout-minutes', 0) for s in job['steps']) + 5 <= job['timeout-minutes']


def k_is_flag(name):
    return name.endswith('_IS_SET')
