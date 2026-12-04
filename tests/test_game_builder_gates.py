"""Review of #653 (game plan G6): the builder's own gates, which need no browser.

 - the rider kind (schema 148ai.game/3) is played and proven by the probe but is not open to the builder until G4b;
 - the probe's result in the build log is never cut silently (N3: it was cut at 3000 characters).
Mutations: tests/negative_controls/game_kit_solver.json (NC9, NC10).
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from omni_prod.game_kit import InvalidGame
from omni_prod.game_kit import builder as B

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {k: json.loads((ROOT / f'omni_prod/game_kit/samples/{k}.json').read_text(encoding='utf-8'))
           for k in ('runner', 'platformer', 'rider', 'shooter')}


class _Gateway:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def complete_json(self, **_kw):
        self.calls += 1
        return self.answer


class TheBuilderDoesNotTakeTheRiderKindYet(unittest.TestCase):
    def test_a_version_3_definition_from_the_model_is_refused_twice_and_the_build_fails_out_loud(self):
        gw = _Gateway({'definition': SAMPLES['rider'], 'art_theme': 'hills'})
        with self.assertRaises(ValueError) as e:
            B._definition_from_model(gw, B.GameState(build_id='b1'), {'customer_request': 'a bike game'})
        self.assertEqual(gw.calls, 2, 'one call and one corrective call, as for any invalid definition')
        self.assertIn('the builder does not take schema 148ai.game/3', str(e.exception))
        self.assertIn('G4b', str(e.exception))

    def test_the_corrective_call_names_the_problem_and_a_version_1_answer_is_taken(self):
        seen = []

        class Gw:
            def complete_json(self, **kw):
                seen.append(kw['user'])
                return {'definition': SAMPLES['rider'] if len(seen) == 1 else SAMPLES['runner'], 'art_theme': 'sand'}
        defn, _theme = B._definition_from_model(Gw(), B.GameState(build_id='b2'), {'customer_request': 'a game'})
        self.assertEqual(defn['kind'], 'runner')
        self.assertIn('does not take schema 148ai.game/3', seen[1])

    def test_a_rider_game_json_in_a_repository_fails_the_probe_step_before_any_browser(self):
        repo = {B.DEFINITION_FILE: json.dumps(SAMPLES['rider']), B.PAGE_FILE: '<html></html>'}

        def must_not_run(*a, **k):
            raise AssertionError('the probe must not be reached')
        report = B.GameProbeExecutor(probe=must_not_run).execute(repository=repo, spec=None)
        self.assertFalse(report.passed)
        self.assertIn('the builder does not take schema 148ai.game/3', report.failures[0].message)

    def test_the_four_kinds_of_version_1_are_still_valid_for_the_builder(self):
        self.assertIs(B.builder_validate(SAMPLES['runner']), SAMPLES['runner'])
        self.assertEqual(B.builder_validate(SAMPLES['platformer'])['kind'], 'platformer')

    def test_the_gate_only_refuses_what_the_builder_does_not_take(self):
        with self.assertRaises(InvalidGame) as e:
            B.builder_validate(dict(SAMPLES['runner'], kind='rider'))
        self.assertIn('rider kind', ' '.join(e.exception.problems))


def _wide_platformer(levels):
    """The sample platformer's level tiled to 180 columns (start in the first copy, flag in the last), `levels` of them."""
    rows = SAMPLES['platformer']['levels'][0]['rows']
    wide = [r.replace('F', '.') + r.replace('P', '.').replace('F', '.') + r.replace('P', '.') for r in rows]
    return dict(SAMPLES['platformer'], levels=[{'rows': wide}] * levels, time_limit_s=300)


class TheBuilderAsksForWhatTheSolverCanProve(unittest.TestCase):
    """Review of #653 (S2): measured in Chromium, a platformer costs about 2,400 solver steps a column (442,000 for 180 columns)
    and a shooter about 8,400 an enemy; the solver has 45 s, and it cannot prove a wave of fast enemies at all. The schema allows
    10 levels of 200 columns and speed 10; the builder's door does not."""

    def test_three_levels_of_180_columns_are_taken(self):
        d = _wide_platformer(3)
        self.assertEqual(sum(len(lv['rows'][0]) for lv in d['levels']), 540)
        self.assertIs(B.builder_validate(d), d)

    def test_four_levels_of_180_columns_are_refused_with_the_limit_named(self):
        d = _wide_platformer(4)
        from omni_prod.game_kit import validate
        validate(d)                                   # the engine's schema takes it: the limit is the builder's
        with self.assertRaises(InvalidGame) as e:
            B.builder_validate(d)
        self.assertIn('720 columns wide together; at most 600', ' '.join(e.exception.problems))

    def shooter(self, waves):
        return dict(SAMPLES['shooter'], levels=[{'waves': waves}], time_limit_s=300)

    def test_a_shooter_of_the_measured_size_and_speed_is_taken(self):
        d = self.shooter([{'count': 15, 'speed': 4}] * 10)
        self.assertIs(B.builder_validate(d), d)

    def test_fast_waves_and_too_many_enemies_are_refused_each_with_its_limit(self):
        from omni_prod.game_kit import validate
        fast = self.shooter([{'count': 20, 'speed': 8}])
        many = self.shooter([{'count': 30, 'speed': 2}] * 20)
        for d in (fast, many):
            validate(d)
        with self.assertRaises(InvalidGame) as e:
            B.builder_validate(fast)
        self.assertEqual(e.exception.problems, ['a wave has speed 8; at most 6 so that the game can be proven winnable'])
        with self.assertRaises(InvalidGame) as e:
            B.builder_validate(many)
        self.assertIn('the waves hold 600 enemies together; at most 200', ' '.join(e.exception.problems))

    def test_the_model_is_told_the_limits_in_the_prompt_and_in_the_corrective_call(self):
        self.assertIn('at most 600 columns', B._SYSTEM)
        self.assertIn('at most 200 enemies', B._SYSTEM)
        self.assertIn('"speed": 1-6', B._SYSTEM)
        seen = []

        class Gw:
            def complete_json(self, **kw):
                seen.append(kw['user'])
                return {'definition': _wide_platformer(4) if len(seen) == 1 else _wide_platformer(3), 'art_theme': 'x'}
        defn, _ = B._definition_from_model(Gw(), B.GameState(build_id='b3'), {'customer_request': 'a long game'})
        self.assertEqual(len(defn['levels']), 3)
        self.assertIn('at most 600', seen[1])


def _level(n):
    return {'level': n, 'won_by_solver': True, 'steps': 12000 + n, 'idle_end': 'lost', 'idle_wins': False, 'loss_reachable': True,
            'furthest': {'x': 2300 + n, 'of_x': 2400}, 'inputs': 2000, 'won_at': {'time_s': 35.5, 'lives': 3}}


def _measures(levels):
    solver = {'levels': [_level(n) for n in range(levels)], 'of_levels': levels, 'steps': 120000, 'budget_steps': 400000,
              'replay': 'won', 'wall_ms': 30000}
    return {'computer': {'solver': solver, 'colours': 20, 'fps': 60, 'score': 90, 'end': 'won'},
            'phone': {'colours': 20, 'fps': 60, 'score': 90, 'end': 'won'}}


class TheProbeResultIsNeverCutSilently(unittest.TestCase):
    def test_a_report_under_the_bound_is_whole(self):
        m = _measures(2)
        text = B._evidence('game_probe', m)
        self.assertEqual(json.loads(text), {'game_probe': m})

    def test_a_report_of_ten_levels_is_whole(self):
        m = _measures(10)
        m['computer']['solver']['levels'][3]['furthest'] = {'x': 1, 'of_x': 2, 'why': 'w' * 700}
        self.assertGreater(len(json.dumps({'game_probe': m})), 3000, 'the old cut at 3000 characters would have lost levels here')
        self.assertEqual(json.loads(B._evidence('game_probe', m)), {'game_probe': m})

    def test_a_solver_report_over_the_bound_keeps_every_level_and_says_it_was_summarised(self):
        from unittest import mock
        m = _measures(10)
        with mock.patch.object(B, 'EVIDENCE_CHARS', 2000):
            text = B._evidence('game_probe', m)
            self.assertLessEqual(len(text), 2000)
        out = json.loads(text)['game_probe']
        self.assertEqual([lv['level'] for lv in out['computer']['solver']['levels']], list(range(10)))
        self.assertEqual(out['truncated']['what'], 'solver levels summarised')
        self.assertGreater(out['truncated']['full_chars'], 2000)

    def test_a_report_that_cannot_be_summarised_enough_is_cut_with_a_notice_and_still_parses(self):
        m = _measures(10)
        m['computer']['notes'] = 'x' * 20000
        text = B._evidence('game_probe', m)
        out = json.loads(text)
        self.assertTrue(out['truncated'])
        self.assertGreater(out['full_chars'], B.EVIDENCE_CHARS)
        self.assertLessEqual(len(text), B.EVIDENCE_CHARS)

    def test_findings_keep_their_shape_and_a_long_list_says_it_was_cut(self):
        few = [{'kind': 'slow', 'where': 'computer', 'message': 'm'}]
        self.assertEqual(json.loads(B._evidence(None, few)), few)
        many = [{'kind': 'page_error', 'where': 'computer', 'message': 'e' * 300}] * 40
        out = json.loads(B._evidence(None, many))
        self.assertTrue(out['truncated'])
        self.assertEqual(out['full_chars'], len(json.dumps(many, ensure_ascii=False)))


if __name__ == '__main__':
    unittest.main()
