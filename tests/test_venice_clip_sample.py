"""The trial of several actions in one Venice clip (scripts/venice_clip_actions_sample.py and its workflow): what it may spend, that a clip is bought
once, and what the owner gets. The network is a stand-in; the clips are drawn (tests/clip_actions_synth.py). No provider is called, no money.
Mutations: tests/negative_controls/venice_clip_actions.json."""
import base64
import io
import json
import pathlib
from decimal import Decimal
from email.message import Message
from functools import lru_cache
from urllib import error

import clip_actions_synth as S
import pytest
import yaml

from scripts import venice_clip_actions_sample as V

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


class Venice:
    def __init__(self, *, price_per_second='0.03', quote=None, queue=None):
        self.price, self.quote, self.queue = Decimal(price_per_second), quote or {}, queue or {}
        self.asked, self.bodies, self.reads = [], [], {}

    def urlopen(self, req, timeout):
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
            return said(200, {'queue_id': name})
        name = body['queue_id']
        self.reads[name] = self.reads.get(name, 0) + 1
        if self.reads[name] == 1:
            return said(200, {'status': 'PROCESSING'})
        return Answer(clip(name), 'video/mp4')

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


def refused(tmp_path, **kw):
    venice, google = kw.pop('venice', None) or Venice(), Google()
    with pytest.raises(SystemExit) as exc:
        run(tmp_path, venice=venice, google=google, **kw)
    assert venice.queued() == [] and google.asked == [] and not (tmp_path / 'out').exists()
    return str(exc.value), venice


def test_the_list_price_of_both_plans_is_0_90_and_with_the_picture_and_the_check_it_is_under_the_ceiling():
    video = sum((V.VV.USD_PER_SECOND * V.CLIPS[n]['seconds'] for n in V.PLANS['both']), Decimal('0'))
    assert video == Decimal('0.90') and V.CAP_USD == Decimal('1.00') and video + Decimal('0.0504') + V.look_usd() <= V.CAP_USD
    assert all(len(V.prompt_of(n)) <= V.MAX_PROMPT for n in V.CLIPS)
    for c in V.CLIPS.values():          # the shot list covers the whole clip with no gap
        assert c['shots'][0][0] == 0 and c['shots'][-1][1] == c['seconds'] and all(a[1] == b[0] for a, b in zip(c['shots'], c['shots'][1:]))


def test_over_the_ceiling_nothing_at_all_is_bought_not_even_the_picture(tmp_path):
    said_, venice = refused(tmp_path, venice=Venice(price_per_second='0.0318'), env={'VENICE_CLIPS_PLANS': 'both'})
    assert 'over the 1.00 USD cap' in said_ and venice.asked == ['quote'] * 4


def test_a_refused_quote_of_the_15_seconds_is_said_and_costs_nothing(tmp_path):
    said_, venice = refused(tmp_path, venice=Venice(quote={'15s': (400, {'error': f'duration 15s is not supported {KEY}'})}), env={'VENICE_CLIPS_PLANS': 'both'})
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
    assert report['clips']['B2']['error'] and report['clips']['B2']['file'] is None and report['sent_quoted_usd'] == '0.5004'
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
    assert report['planned_usd'] == report['sent_quoted_usd'] == '0.5004'
    page = (out / 'index.html').read_text(encoding='utf-8')
    assert 'אגרוף' in page and 'ריצה' in page and page.count('<video') == 12 and 'data:video/mp4;base64,' in page and 'src="B1' not in page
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
    assert Decimal(report['sent_quoted_usd']) == Decimal('0.5004') + V.look_usd()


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


def k_is_flag(name):
    return name.endswith('_IS_SET')
