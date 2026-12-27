"""The owner's button from a phone (2026-12-23): `what = strike-fall` of the google-video-sample workflow asks the hero's strike and the rival's fall at 16:9 as the game asks them
(game_motion.motion_prompt, the first frame set on the green by game_motion._on_green) and cuts them with the game's own cutter. Only the Google endpoints are doubles
(tests/test_google_video.Google); the script, the prompt and the cutter are the real ones."""
import io
import json
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from PIL import Image

from tests import test_game_motion as TM
from tests import test_google_video as TG
from tests.test_google_video import google, sample, sample_env  # noqa: F401 -- the fixture and the helpers of the first sample


def png(im):
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def figure_clip():
    return TM.mp4_of([TM.frame(box=(100, 60, 156, 200), extra=lambda d, i=i: d.rectangle((150, 70 + (i % 6) * 6, 170, 80 + (i % 6) * 6), fill=(220, 120, 40))) for i in range(30)])


@pytest.fixture
def strike_env(tmp_path, monkeypatch):
    monkeypatch.setattr(TG, 'A', png(TM.frame(box=(100, 40, 156, 200))))          # Google's drawing: a figure on the flat green
    S, env = sample_env(tmp_path, GOOGLE_VIDEO_SAMPLE_WHAT='strike-fall')
    return S, env, tmp_path


def test_the_strike_and_the_fall_are_asked_as_the_game_asks_and_cut_by_the_games_cutter(google, strike_env):
    S, env, tmp = strike_env
    google.video = figure_clip()
    assert sample(S, env, google) == 0
    report = json.loads((tmp / 'out/sample.json').read_text(encoding='utf-8'))
    assert report['what'] == 'strike-fall' and [f['name'] for f in report['files']] == ['hero', 'rival', 'hero-strike', 'rival-fall']
    assert [(c['role'], c['motion']) for c in report['cuts']] == [('hero-strike', 'strike-a'), ('rival-fall', 'fall')] and all('strip' in c and c['frames'] >= 4 for c in report['cuts']), report['cuts']
    assert all((tmp / 'out' / c['strip']).read_bytes()[:4] == b'RIFF' for c in report['cuts'])
    assert report['planned_usd'] == report['spent_quoted_usd'] == str(2 * Decimal('0.0336') + 2 * (Decimal('0.07') * 3 + Decimal('0.05'))) == '0.5872'
    assert len(google.paid()) == 2 and [p[2]['response_format']['aspect_ratio'] for p in google.paid()] == ['16:9'] * 2
    assert [sum(i['type'] == 'image' for i in p[2]['input']) for p in google.paid()] == [1, 1]          # a strike and a fall do not return to the first picture
    text = [json.dumps(p[2]) for p in google.paid()]
    assert 'attacks with a fast strike' in text[0] and 'ONLY this character is in the picture' in text[0] and 'falls' in text[1].lower()
    import base64
    firsts = [Image.open(io.BytesIO(base64.b64decode(next(i for i in p[2]['input'] if i['type'] == 'image')['data']))) for p in google.paid()]
    assert [im.size for im in firsts] == [(1280, 720)] * 2 and all(im.getpixel((0, 0)) == (0, 255, 0) for im in firsts)          # the game's first picture: the figure cut out, on the green, with a margin
    page = (tmp / 'out/index.html').read_text(encoding='utf-8')
    assert page.count('<canvas data-strip=') == 2 and '<video src="hero-strike.mp4"' in page and 'REFUSED' not in page


def test_a_clip_the_cutter_refuses_is_shown_with_its_reason_and_is_not_a_failure_of_the_sample(google, strike_env):
    S, env, tmp = strike_env
    google.video = TG.OK                       # not a figure on the green
    assert sample(S, env, google) == 0
    report = json.loads((tmp / 'out/sample.json').read_text(encoding='utf-8'))
    assert len(report['cuts']) == 2 and all(c['refused'] for c in report['cuts']) and report['failed'] == []
    page = (tmp / 'out/index.html').read_text(encoding='utf-8')
    assert page.count('<b>REFUSED:</b>') == 2 and '<canvas' not in page.split('<script>')[0]


def test_a_drawing_that_cannot_be_set_on_the_green_asks_no_clip(google, tmp_path, monkeypatch):
    monkeypatch.setattr(TG, 'A', png(Image.new('RGB', (64, 64), (200, 30, 30))))          # no green anywhere
    S, env = sample_env(tmp_path, GOOGLE_VIDEO_SAMPLE_WHAT='strike-fall')
    assert sample(S, env, google) == 1
    report = json.loads((tmp_path / 'out/sample.json').read_text(encoding='utf-8'))
    assert len(google.paid()) == 0 and [f['name'] for f in report['failed']] == ['hero-strike', 'rival-fall'] and all('not asked' in f['reason'] for f in report['failed'])


@pytest.mark.parametrize('over,why', [({'GOOGLE_VIDEO_SAMPLE_WHAT': 'everything'}, 'what must be one of'), ({'GOOGLE_VIDEO_SAMPLE_CONFIRM': 'yes'}, 'confirmation text'),
                                      ({'GOOGLE_VIDEO_SAMPLE_LOOK': 'cartoon'}, 'look must be one of')])
def test_the_new_choice_keeps_every_refusal_before_any_call(google, tmp_path, over, why):
    S, env = sample_env(tmp_path, **{'GOOGLE_VIDEO_SAMPLE_WHAT': 'strike-fall', **over})
    with pytest.raises(SystemExit, match=why):
        sample(S, env, google)
    assert google.seen == []


def test_the_default_is_the_sample_as_before(google, tmp_path):
    S, env = sample_env(tmp_path)
    env.pop('GOOGLE_VIDEO_SAMPLE_WHAT', None)
    assert sample(S, env, google) == 0 and len(google.paid()) == 6


def test_the_workflow_offers_the_choice_to_both_steps():
    text = (Path(__file__).resolve().parents[1] / '.github/workflows/google-video-sample.yml').read_text(encoding='utf-8')
    inputs = yaml.safe_load(text)[True]['workflow_dispatch']['inputs']
    assert (inputs['what']['type'], inputs['what']['default'], inputs['what']['options'], inputs['what']['required']) == ('choice', 'sample', ['sample', 'strike-fall'], True)
    assert text.count('GOOGLE_VIDEO_SAMPLE_WHAT: ${{ inputs.what }}') == 2 and 'requirements-video.txt' in text and text.index('requirements-video.txt') < text.index('--check')
