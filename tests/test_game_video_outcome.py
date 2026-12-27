"""What the video step gave is written down with its reason (evidence, technical line, live log), and a rate limit does not end a clip for good. No provider, no money."""
import types

import pytest

from omni_prod import game_lines as L
from omni_prod import game_motion as GM
from omni_prod.game_free import builder as B
from tests.test_game_moves import People, _quick, get_down_and_up
from tests.test_game_motion import use
from tests.test_game_moves import art_of


class Limited(People):
    """The walk of the pilot meets the rate limit `times` times."""

    def __init__(self, times):
        super().__init__()
        self.times, self._up = times, get_down_and_up()

    def __call__(self, studio, *, role, **kw):
        if role.endswith('pilot-walk') and self.times:
            self.times -= 1
            raise GM.ProviderError('rate_limited', 'too many requests')
        return super().__call__(studio, role=role, **kw)


def draw(monkeypatch, times):
    fake = Limited(times)
    monkeypatch.setattr(GM, 'make_motion', _quick)
    monkeypatch.setattr(GM, 'RATE_WAIT_S', 0.0)
    use(monkeypatch, fake)
    art = art_of(('pilot', 'hero'), stages=0)
    GM.draw_videos(types.SimpleNamespace(), art, looks={'pilot': 'a pilot'})
    return art, fake


def test_a_rate_limit_is_waited_out_and_the_walk_is_bought(monkeypatch):
    art, _ = draw(monkeypatch, times=2)
    assert 'walk' in art.motions['pilot'] and not art.report['motions_failed']


def test_a_walk_the_limit_never_let_through_is_asked_again_later_and_said(monkeypatch):
    art, _ = draw(monkeypatch, times=99)
    assert ('pilot', 'walk') not in art.video_done
    outcome = L.video_outcome(art)
    assert outcome['received'] == outcome['planned'] - 1
    assert outcome['failed'] == [{'clip': 'pilot walk', 'reason': 'rate_limited: too many requests'}] and not outcome['not_asked']          # it was asked: the limit refused it
    line = L.outcome_sentence(outcome)
    assert line.startswith('VIDEO OUTCOME:') and 'pilot walk: rate_limited' in line
    state = types.SimpleNamespace(art=art, backgrounds_asked=[], lang='he', video_said=None)
    said = []
    B._say_videos(state, lambda kind, message: said.append((kind, message)))
    B._say_videos(state, lambda kind, message: said.append((kind, message)))
    assert said == [('info', L.video_live_line(outcome, 'he'))]
    assert 'pilot walk: rate_limited' in B._art_warning(state)


def test_a_step_that_broke_says_so_for_every_clip_it_owed():
    art = art_of(('pilot', 'hero'), stages=0)
    art.report['video'] = {'genre': 'action', 'error': 'RuntimeError: boom'}
    outcome = L.video_outcome(art)
    assert outcome['received'] == 0 and {x['reason'] for x in outcome['not_asked']} == {'RuntimeError: boom'}


def test_a_game_that_asked_for_no_video_has_no_outcome():
    assert L.video_outcome(art_of(('pilot', 'hero'), stages=0)) is None and L.outcome_sentence(None) == ''


def test_a_limit_that_never_lifts_is_waited_for_once_for_the_whole_build(monkeypatch):
    calls, slept = [], []

    class Exhausted(People):
        def __call__(self, studio, *, role, **kw):
            calls.append(role)
            raise GM.ProviderError('rate_limited', 'too many requests')

    nap = GM.time.sleep          # time.sleep is the whole process's: only the waits on the limit are counted, other threads sleep as they did
    monkeypatch.setattr(GM.time, 'sleep', lambda s: slept.append(s) if s >= GM.RATE_WAIT_S else nap(s))
    monkeypatch.setattr(GM, 'RATE_BUDGET_S', 60.0)
    use(monkeypatch, Exhausted())
    art = art_of(('pilot', 'hero'), stages=0)
    art.report['characters'] = {'pilot': {'human': True, 'moves': []}}
    GM.draw_videos(types.SimpleNamespace(), art, looks={'pilot': 'a pilot'}, parallel=1)
    first = len(calls)
    assert sum(slept) <= 60 and first <= 5 and any(x['reason'].startswith('not asked: the rate limit did not lift') for x in art.report['motions_failed'])
    GM.draw_videos(types.SimpleNamespace(), art, looks={'pilot': 'a pilot'}, parallel=1)
    assert sum(slept) <= 60 and len(calls) - first == 1          # the next round asks once, finds the limit still there, and stops


def test_a_limit_that_lifts_every_time_never_stops_the_step(monkeypatch):
    class Minute(People):
        def __init__(self):
            super().__init__()
            self.refused, self._up = set(), get_down_and_up()

        def __call__(self, studio, *, role, **kw):
            if role not in self.refused:
                self.refused.add(role)
                raise GM.ProviderError('rate_limited', 'too many requests')
            return super().__call__(studio, role=role, **kw)

    monkeypatch.setattr(GM, 'make_motion', _quick)
    monkeypatch.setattr(GM.time, 'sleep', lambda s: None)
    monkeypatch.setattr(GM, 'RATE_BUDGET_S', 40.0)
    use(monkeypatch, Minute())
    art = art_of(('pilot', 'hero'), stages=0)
    art.report['characters'] = {'pilot': {'human': True, 'moves': []}}
    GM.draw_videos(types.SimpleNamespace(), art, looks={'pilot': 'a pilot'}, parallel=1)
    assert not art.report['motions_failed'] and len(art.motions['pilot']) == 11
    art.report['motions_failed'] = [{'role': 'pilot', 'motion': 'jump', 'reason': 'not asked: time', 'asked': False}]
    state = types.SimpleNamespace(art=art, backgrounds_asked=[])
    assert 'were refused or were not asked' in B._art_warning(state)          # the count includes what was never asked, and the sentence says so


def _art_with_the_allowance_spent():
    art = art_of(('pilot', 'hero'), stages=0)
    art.report['characters'] = {'pilot': {'human': True, 'moves': []}}
    art.video_rate_waited = GM.RATE_BUDGET_S
    return art


def _third_refused_once(monkeypatch, first_error=None):
    class Once(People):
        def __init__(self):
            super().__init__()
            self.n, self._up = 0, get_down_and_up()

        def __call__(self, studio, *, role, **kw):
            self.n += 1
            if self.n == 1 and first_error:
                raise GM.ProviderError(first_error, 'slow')
            if self.n == (3 if first_error is None else 3):
                raise GM.ProviderError('rate_limited', 'too many requests')
            return super().__call__(studio, role=role, **kw)

    monkeypatch.setattr(GM, 'make_motion', _quick)
    monkeypatch.setattr(GM, 'RATE_WAIT_S', 0.001)
    use(monkeypatch, Once())


def test_a_clip_that_goes_through_at_once_frees_the_bound(monkeypatch):
    _third_refused_once(monkeypatch)
    art = _art_with_the_allowance_spent()
    GM.draw_videos(types.SimpleNamespace(), art, looks={'pilot': 'a pilot'}, parallel=1)
    assert not art.report['motions_failed'] and 'rate_waited_s' not in art.report['video']


def test_a_clip_collected_after_a_timeout_does_not_free_the_bound(monkeypatch):
    _third_refused_once(monkeypatch, first_error='timeout')
    art = _art_with_the_allowance_spent()
    GM.draw_videos(types.SimpleNamespace(), art, looks={'pilot': 'a pilot'}, parallel=1)
    assert any(x['reason'].startswith('rate_limited') for x in art.report['motions_failed'])
