"""The listening sample of Sonilo's sounds and music through Venice (scripts/venice_sound_sample.py): what it may spend, and what the owner gets."""
import io
import json
import pathlib
from collections import Counter
from decimal import Decimal
from urllib import error

import pytest
import yaml

from scripts import venice_sound_sample as S

KEY = 'venice-test-key-123'


class Answer(io.BytesIO):
    def __init__(self, data, kind='application/json'):
        super().__init__(data)
        self.status, self.headers = 200, {'Content-Type': kind}


class Venice:
    """Stands for the network only: answers as docs.venice.ai describes (read 2026-12-27)."""
    def __init__(self, price='0.02', refuse=(), lost=(), never=(), audio=b'ID3 sound'):
        self.price, self.refuse, self.lost, self.never, self.audio = price, refuse, lost, never, audio
        self.seen, self.bodies, self.asked = Counter(), [], Counter()

    def urlopen(self, req, timeout):
        assert req.full_url.startswith('https://api.venice.ai/api/v1/audio/') and req.headers['Authorization'] == f'Bearer {KEY}'
        step, body = req.full_url.rsplit('/', 1)[1], json.loads(req.data)
        self.seen[step] += 1
        if step == 'quote':
            assert set(body) == {'model', 'duration_seconds'}
            return Answer(json.dumps({'quote': self.price}).encode())
        if step == 'queue':
            self.bodies.append(body)
            name = next(n for n, p in S.PIECES.items() if p[3] == body['prompt'])
            if name in self.lost:
                raise TimeoutError('no answer')
            if name in self.refuse:
                raise error.HTTPError(req.full_url, 400, 'bad', {}, io.BytesIO(f'{{"error":"no {KEY}\\n::error::x"}}'.encode()))
            return Answer(json.dumps({'queue_id': name, 'status': 'QUEUED'}).encode())
        self.asked[body['queue_id']] += 1
        if body['queue_id'] in self.never or self.asked[body['queue_id']] == 1:
            return Answer(b'{"status":"PROCESSING"}')
        return Answer(self.audio, 'audio/mpeg')


def runs(*steps):
    """GitHub's answer: one earlier run for each conclusion of its paid step."""
    def urlopen(req, timeout):
        if '/jobs' in req.full_url:
            i = int(req.full_url.split('/runs/')[1].split('/')[0])
            return Answer(json.dumps({'jobs': [{'conclusion': 'failure', 'steps': [{'name': S.PAID_STEP, 'conclusion': steps[i]}]}]}).encode())
        return Answer(json.dumps({'workflow_runs': [{'id': i, 'status': 'completed'} for i in range(len(steps))]}).encode())
    return urlopen


def sample(venice, tmp_path, github=runs(), check=False, out=lambda s: None, clock=lambda: 0, **over):
    env = {S.KEY: KEY, 'VENICE_SOUND_SAMPLE_CONFIRM': S.CONFIRM, 'VENICE_SOUND_SAMPLE_DIR': str(tmp_path), 'GITHUB_TOKEN': 't', 'GITHUB_RUN_ID': '99',
           'GITHUB_REPOSITORY': 'o/r', **over}
    return S.run(env, urlopen=venice.urlopen, sleep=lambda s: None, clock=clock, out=out, github=github, check=check)


def test_only_the_model_sold_for_commercial_use_is_asked():
    assert {p[1] for p in S.PIECES.values()} == {'sonilo-v1-1-sound-effects', 'sonilo-v1-1-music'}


def test_every_piece_is_made_bought_once_and_on_the_page(tmp_path):
    venice = Venice()
    assert sample(venice, tmp_path) == 0
    assert venice.seen['queue'] == len(S.PIECES) and len({b['prompt'] for b in venice.bodies}) == len(S.PIECES)
    report, page = json.loads((tmp_path / 'sample.json').read_text('utf-8')), (tmp_path / 'index.html').read_text('utf-8')
    assert Decimal(report['sent_quoted_usd']) == Decimal('0.02') * len(S.PIECES) and not report['failed']
    assert page.count('data:audio/mpeg;base64,') == len(S.PIECES) and all(p[0] in page for p in S.PIECES.values())


def test_over_the_cap_nothing_is_bought(tmp_path):
    venice = Venice(price='0.10')
    with pytest.raises(SystemExit, match='over the 1 USD cap'):
        sample(venice, tmp_path)
    assert venice.seen['queue'] == 0


@pytest.mark.parametrize('price', ['0', '-1', 'NaN', 'free'])
def test_without_a_real_price_nothing_is_bought(tmp_path, price):
    venice = Venice(price=price)
    with pytest.raises(SystemExit, match='no price'):
        sample(venice, tmp_path)
    assert venice.seen['queue'] == 0


def test_a_lost_or_refused_request_is_never_sent_again_and_is_said(tmp_path):
    venice, said = Venice(lost=('punch',), refuse=('coin',)), []
    assert sample(venice, tmp_path, out=said.append) == 1
    assert venice.seen['queue'] == len(S.PIECES)
    report = json.loads((tmp_path / 'sample.json').read_text('utf-8'))
    assert {f['name'] for f in report['failed']} == {'punch', 'coin'} and len(report['files']) == len(S.PIECES) - 2
    assert Decimal(report['sent_quoted_usd']) == Decimal('0.02') * len(S.PIECES)          # what may have been paid for is counted
    everything = '\n'.join(said) + (tmp_path / 'sample.json').read_text('utf-8') + (tmp_path / 'index.html').read_text('utf-8')
    assert KEY not in everything and not any('\n' in line for line in said)


def test_the_waiting_ends_and_names_what_did_not_come(tmp_path):
    ticks = iter(range(0, 100_000, 100))
    assert sample(Venice(never=('music-boss',)), tmp_path, clock=lambda: next(ticks)) == 1
    failed = json.loads((tmp_path / 'sample.json').read_text('utf-8'))['failed']
    assert [f['name'] for f in failed] == ['music-boss'] and 'may have been paid for' in failed[0]['reason']


@pytest.mark.parametrize('over', [{'VENICE_SOUND_SAMPLE_CONFIRM': 'yes'}, {'GITHUB_RUN_ATTEMPT': '2'}, {S.KEY: ' '}])
def test_a_refused_start_asks_venice_nothing(tmp_path, over):
    venice = Venice()
    with pytest.raises(SystemExit, match='REFUSED'):
        sample(venice, tmp_path, **over)
    assert not venice.seen


def test_a_second_run_needs_its_own_text_and_a_refused_one_does_not_count(tmp_path):
    venice = Venice()
    with pytest.raises(SystemExit, match='already ran once'):
        sample(venice, tmp_path, github=runs('failure'))
    assert not venice.seen
    assert sample(venice, tmp_path, github=runs('skipped'), check=True) == 0
    assert sample(venice, tmp_path, github=runs('success'), check=True, VENICE_SOUND_SAMPLE_ANOTHER_RUN='PAY AGAIN') == 0
    assert venice.seen['queue'] == 0


def test_the_workflow_starts_by_hand_on_main_and_checks_before_it_pays():
    flow = yaml.safe_load((pathlib.Path(__file__).parents[1] / '.github/workflows' / S.WORKFLOW).read_text('utf-8'))
    assert list(flow[True]) == ['workflow_dispatch']
    job = flow['jobs']['sample']
    assert job['if'] == "github.ref == 'refs/heads/main'"
    commands = [(s['name'], s['run']) for s in job['steps'] if 'run' in s]
    assert [c[1] for c in commands] == ['python scripts/venice_sound_sample.py --check', 'python scripts/venice_sound_sample.py'] and commands[1][0] == S.PAID_STEP
