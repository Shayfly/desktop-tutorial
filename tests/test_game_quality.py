"""The design contract of a game (omni_prod/game_kit/quality.py), its switch and its place in the builder. No browser, no model.

Owner order 2026-12-12 ("we do not make generic results"); the audit is docs/work/game-quality-audit.md. Mutations:
tests/negative_controls/game_quality.json. The evidence a sample game fails the contract is in the third test class: the
platformer the kit ships has a pink player on a sky-blue background at 1.1:1.
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from omni_prod.game_kit import InvalidGame, build_html, validate
from omni_prod.game_kit import builder as B
from omni_prod.game_kit import quality as Q

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {k: json.loads((ROOT / f'omni_prod/game_kit/samples/{k}.json').read_text(encoding='utf-8'))
           for k in ('platformer', 'shooter', 'match', 'runner')}
THEME = 'a night market on a Tel Aviv roof, neon, wet stone'

# Three platformer levels that get harder: more enemies and spikes and a gap in the ground by the end.
_L1 = ['................................', '................................', '...........ooo..................',
       '..........#####.................', '................................', '..P..o........o.........o....F.',
       '################################', '################################']
_L2 = ['................................', '..........ooo...................', '.........#####.....ooo..........',
       '...................#####........', '..............E...............F.', '.P..o..........^^...............',
       '#############..#########.#######', '#############..#########.#######']
_L3 = ['................................', '.......ooo..........ooo.........', '......#####........#####........',
       '..............E.........E.......', '..........^^........^^...E....F.', '.P.o.....E.......o..............',
       '######...####..#####..##########', '######...####..#####..##########']


def _fit(rows):                       # every row exactly 32 tiles wide, whatever was typed
    return [r.ljust(32, r[-1])[:32] for r in rows]


_L1, _L2, _L3 = _fit(_L1), _fit(_L2), _fit(_L3)


def good(kind):
    d = copy.deepcopy(SAMPLES[kind])
    d['palette'] = {'bg': '#14213d', 'player': '#fca311', 'enemy': '#e63946', 'item': '#ffd166', 'ground': '#2a9d8f', 'text': '#ffffff'}
    d['texts'] = {'start': 'אספו את הפנסים והגיעו לדגל. חצים או A ו-D לזוז, רווח לקפוץ.', 'win': 'הגעתם לגג!', 'lose': 'נפלתם מהגג', 'score': 'נקודות'}
    if kind == 'platformer':
        d['levels'] = [{'rows': _L1}, {'rows': _L2}, {'rows': _L3}]
    elif kind == 'shooter':
        d['levels'] = [{'waves': [{'count': 4, 'speed': 1}, {'count': 5, 'speed': 2}, {'count': 6, 'speed': 2},
                                   {'count': 7, 'speed': 3}, {'count': 8, 'speed': 4}]}]
    elif kind == 'runner':
        d['levels'][0].update(length_s=45, obstacle_rate=5)
    elif kind == 'match':
        d['levels'][0].update(cols=7, rows=7, colors=5)
    return d


def findings(d, theme=THEME):
    return Q.design_findings(d, theme)


class TheContractPassesAGoodGameOfEveryKind(unittest.TestCase):
    def test_each_kind_has_a_game_with_no_findings(self):
        for kind in ('platformer', 'shooter', 'match', 'runner'):
            d = good(kind)
            B.builder_validate(d)                      # it is a game the builder takes, not only one the contract likes
            self.assertEqual(findings(d), [], kind)


class TheContractRefusesWhatMakesAGameGeneric(unittest.TestCase):
    def assertFinds(self, d, needle, theme=THEME):
        got = findings(d, theme)
        self.assertTrue(any(needle in f for f in got), f'{needle!r} not found in {got}')

    def test_a_flat_platformer_levels_are_refused(self):
        d = good('platformer')
        d['levels'] = d['levels'][:1]
        self.assertFinds(d, 'at least 3 levels')

    def test_a_platformer_that_does_not_get_harder_is_refused(self):
        d = good('platformer')
        d['levels'] = [{'rows': _L3}, {'rows': _L2}, {'rows': _L1}]       # the same levels, hardest first
        self.assertFinds(d, 'the last level must be harder than the first')

    def test_repeated_platformer_levels_are_refused(self):
        d = good('platformer')
        d['levels'][1] = copy.deepcopy(d['levels'][0])
        self.assertFinds(d, 'the same drawing')

    def test_a_corridor_with_nothing_to_collect_or_overcome_is_refused(self):
        d = good('platformer')
        d['levels'][1] = {'rows': ['................', '................', '................', '................', '.P............F.', '################']}
        self.assertFinds(d, 'levels[1] has 0 coins')
        self.assertFinds(d, 'levels[1] has platforms at 0 height')
        self.assertFinds(d, 'levels[1] has no enemy, no spike and no gap')

    def test_a_calm_first_level_is_fine(self):
        d = good('platformer')
        self.assertEqual(Q.hazards(Q.platformer_level_facts(d['levels'][0]['rows'])), 0)
        self.assertEqual(findings(d), [])

    def test_a_shooter_that_never_speeds_up_is_refused(self):
        d = good('shooter')
        d['levels'][0]['waves'] = [{'count': 5, 'speed': 2}] * 5
        self.assertFinds(d, 'different speed')
        self.assertFinds(d, 'not faster than the first')

    def test_a_short_runner_and_a_near_empty_road_are_refused(self):
        d = good('runner')
        d['levels'][0].update(length_s=15, obstacle_rate=1)
        self.assertFinds(d, 'the run is 15 s')
        self.assertFinds(d, 'near-empty road')

    def test_a_match_board_solved_by_luck_is_refused(self):
        d = good('match')
        d['levels'][0].update(colors=3, cols=5, rows=5)
        self.assertFinds(d, '3 colours')
        self.assertFinds(d, '5x5')

    def test_text_that_cannot_be_read_on_the_hud_is_refused(self):
        d = good('runner')
        d['palette']['bg'], d['palette']['text'] = '#f4f1de', '#ffffff'
        self.assertFinds(d, 'palette.text')

    def test_a_player_that_vanishes_into_the_background_is_refused(self):
        d = good('runner')
        d['palette']['player'] = d['palette']['bg']
        self.assertFinds(d, 'palette.player')

    def test_a_player_the_colour_of_the_enemy_is_refused(self):
        d = good('runner')
        d['palette']['enemy'] = '#fca312'
        self.assertFinds(d, 'nearly the same colour')

    def test_hebrew_texts_in_english_are_refused(self):
        d = good('runner')
        d['texts']['start'] = 'Jump over the boxes and collect every coin you can'
        self.assertFinds(d, 'texts.start has no \'he\' letters')

    def test_a_hebrew_text_with_english_words_is_refused_but_key_names_are_fine(self):
        d = good('runner')
        d['texts']['start'] = 'לחצו Space או WASD כדי לקפוץ מעל המכשולים'
        self.assertEqual([f for f in findings(d) if 'texts.' in f], [])
        d['texts']['start'] = 'לחצו jump כדי לקפוץ מעל המכשולים'
        self.assertFinds(d, 'mixes in words of another language')

    def test_a_start_text_that_teaches_nothing_is_refused(self):
        d = good('runner')
        d['texts']['start'] = 'שחקו'
        self.assertFinds(d, 'texts.start is too short')

    def test_the_same_win_and_lose_text_is_refused(self):
        d = good('runner')
        d['texts']['lose'] = d['texts']['win']
        self.assertFinds(d, 'texts.win and texts.lose are the same')

    def test_a_missing_art_theme_is_refused(self):
        self.assertFinds(good('runner'), 'art_theme is 4 characters', theme='game')


class TheShippedSamplesFailItAndTheEvidenceIsHere(unittest.TestCase):
    """Measured 2026-12-12: the kit's own platformer sample has a pink player (#ff6b6b) on a sky-blue background (#5aa9e6) at
    1.1:1, and its runner an enemy at 1.5:1 on its orange. Both are what the contract exists to stop."""
    def test_the_platformer_sample_player_is_nearly_invisible_on_its_background(self):
        got = findings(SAMPLES['platformer'], THEME)
        self.assertTrue(any('palette.player #ff6b6b against palette.bg #5aa9e6 has contrast 1.1:1' in f for f in got), got)

    def test_the_runner_sample_enemy_is_hard_to_see_on_its_background(self):
        got = findings(SAMPLES['runner'], THEME)
        self.assertTrue(any('palette.enemy #e76f51 against palette.bg #f4a261 has contrast 1.5:1' in f for f in got), got)


class TheSwitch(unittest.TestCase):
    def test_off_is_the_default_and_owner_is_the_owner_only(self):
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        self.assertEqual(Q.quality_mode({}), 'off')
        self.assertFalse(Q.quality_enabled(OWNER_ACCOUNT_ID, {}))
        self.assertTrue(Q.quality_enabled(OWNER_ACCOUNT_ID, {'OMNI_GAME_QUALITY': 'owner'}))
        self.assertFalse(Q.quality_enabled('usr_somebody_else', {'OMNI_GAME_QUALITY': 'owner'}))
        self.assertFalse(Q.quality_enabled(None, {'OMNI_GAME_QUALITY': 'owner'}))

    def test_any_other_value_raises(self):
        for bad in ('all', 'on', 'true', 'ownr'):
            with self.assertRaises(ValueError):
                Q.quality_mode({'OMNI_GAME_QUALITY': bad})


class _Gateway:
    def __init__(self, *answers):
        self.answers, self.systems, self.users = list(answers), [], []

    def complete_json(self, **kw):
        self.systems.append(kw['system'])
        self.users.append(kw['user'])
        return self.answers[min(len(self.systems), len(self.answers)) - 1]


def answer(d, theme=THEME):
    return {'definition': d, 'art_theme': theme}


class TheBuilder(unittest.TestCase):
    def test_with_the_contract_off_the_builder_is_what_it_was(self):
        weak = copy.deepcopy(SAMPLES['platformer'])
        gw = _Gateway(answer(weak, 'x'))
        state = B.GameState(build_id='b1')
        defn, theme = B._definition_from_model(gw, state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 1, 'one call: a weak but valid game is not sent back with the contract off')
        self.assertEqual(gw.systems[0], B._SYSTEM)
        self.assertIs(defn, weak)
        self.assertFalse(state.quality)
        files = B._files(*(lambda full, images, report: (full, images, report))(*B.ART.attach(defn)))
        self.assertNotIn(B.DESIGN_FILE, files)
        self.assertNotIn('"polish"', files[B.PAGE_FILE])

    def test_with_the_contract_on_a_weak_game_is_sent_back_once_with_the_findings(self):
        gw = _Gateway(answer(SAMPLES['platformer'], 'x'), answer(good('platformer')))
        state = B.GameState(build_id='b2', quality=True)
        defn, theme = B._definition_from_model(gw, state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 2)
        self.assertTrue(all(s.endswith(Q.DESIGN_BRIEF) for s in gw.systems))
        self.assertIn('palette.player #ff6b6b', gw.users[1])
        self.assertIn('at least 3 levels', gw.users[1])
        self.assertEqual(defn['levels'], good('platformer')['levels'])
        self.assertEqual(state.design_open, [])
        self.assertTrue(state.design_found)

    def test_a_game_still_weak_after_the_one_corrective_call_is_taken_and_the_findings_are_kept(self):
        gw = _Gateway(answer(SAMPLES['platformer'], 'x'), answer(SAMPLES['platformer'], 'x'))
        state = B.GameState(build_id='b3', quality=True)
        with self.assertLogs('omni_prod.game_kit.builder', level='WARNING') as log:
            defn, _ = B._definition_from_model(gw, state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 2, 'one corrective call, never a loop')
        self.assertTrue(state.design_open)
        self.assertIn('GAME_DESIGN_OPEN', log.output[0])
        patch = B._patch(state, defn, 'x')
        files = {f.path: f.content for f in patch}
        design = json.loads(files[B.DESIGN_FILE])
        self.assertEqual(design['still_open_in_the_game'], state.design_open)
        self.assertTrue(design['found_in_first_answer'])

    def test_a_schema_problem_still_fails_out_loud_with_the_contract_on(self):
        bad = copy.deepcopy(SAMPLES['runner'])
        bad['levels'][0]['length_s'] = 5000
        gw = _Gateway(answer(bad), answer(bad))
        with self.assertRaises(ValueError) as e:
            B._definition_from_model(gw, B.GameState(build_id='b4', quality=True), {'customer_request': 'a game'})
        self.assertIn('invalid game definition twice', str(e.exception))

    def test_the_page_of_a_contract_game_carries_polish_and_the_probe_accepts_the_definition(self):
        state = B.GameState(build_id='b5', quality=True)
        patch = B._patch(state, good('runner'), THEME)
        files = {f.path: f.content for f in patch}
        self.assertIs(json.loads(files[B.DEFINITION_FILE])['polish'], True)
        self.assertIn('"polish": true', files[B.PAGE_FILE])
        B.builder_validate(json.loads(files[B.DEFINITION_FILE]))
        report = B.GameProbeExecutor(probe=lambda page, defn, files=None: {'ok': True, 'findings': [], 'measures': {}}).execute(
            repository={p: c for p, c in files.items()}, spec=None)
        self.assertNotIn('definition is missing or invalid', report.failures[0].message if report.failures else '')


class TheCorrectiveAnswerNeverCostsAValidGame(unittest.TestCase):
    """Review of #728, S1: the first answer was valid and only weak; the corrective answer broke the schema and the build failed."""

    def test_a_schema_invalid_corrective_answer_keeps_the_valid_first_answer_and_its_findings(self):
        first = copy.deepcopy(SAMPLES['platformer'])
        broken = copy.deepcopy(first)
        broken['time_limit_s'] = 99999
        gw = _Gateway(answer(first, 'x'), answer(broken, 'x'))
        state = B.GameState(build_id='b6', quality=True)
        with self.assertLogs('omni_prod.game_kit.builder', level='WARNING') as log:
            defn, theme = B._definition_from_model(gw, state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 2, 'still ONE corrective call')
        self.assertIs(defn, first)
        self.assertEqual(theme, 'x')
        self.assertTrue(state.design_open)
        self.assertEqual(state.design_open, state.design_found)
        self.assertTrue(any('GAME_DESIGN_KEPT_FIRST' in line for line in log.output))

    def test_a_first_answer_that_is_not_valid_still_raises_when_the_second_is_not_either(self):
        bad = copy.deepcopy(SAMPLES['runner'])
        bad['levels'][0]['length_s'] = 5000
        with self.assertRaises(ValueError) as e:
            B._definition_from_model(_Gateway(answer(bad), answer(bad)), B.GameState(build_id='b7', quality=True), {'customer_request': 'a game'})
        self.assertIn('invalid game definition twice', str(e.exception))


class TheContractAndTheDesignCrew(unittest.TestCase):
    """Review of #728, S2 and N1: the customer's brief owns the palette; the crew and the contract must not give contradictory orders."""

    def setUp(self):
        from omni_prod.site_content import crew_game as CG
        from tests.test_site_crew_game import ANCHOR, PALETTE, definition, game_brief
        self.anchor = ANCHOR
        self.palette = {**PALETTE, 'bg': '#f4f1de', 'text': '#ffffff'}      # the brief's own colours: white text on a pale bg (2.2:1)
        self.brief = game_brief(palette=self.palette)
        self.crew = CG.GameCrew(self.brief)
        self.definition = definition
        self.state = B.GameState(build_id='b8', quality=True)
        self.state.crew = self.crew

    def good_for_the_brief(self):
        return self.definition(palette=dict(self.palette))

    def test_the_brief_palette_is_a_known_contract_finding(self):
        self.assertTrue(Q.palette_findings(self.good_for_the_brief()))
        self.assertEqual(self.crew.check(self.good_for_the_brief(), self.anchor), [])

    def test_an_answer_that_obeys_the_crew_is_taken_with_no_corrective_call_and_the_colour_findings_stay_open(self):
        gw = _Gateway(answer(self.good_for_the_brief(), self.anchor))
        with self.assertLogs('omni_prod.game_kit.builder', level='WARNING'):
            defn, _ = B._definition_from_model(gw, self.state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 1, 'the contract must not send back the brief\'s own colours')
        self.assertEqual(defn['palette'], self.palette)
        self.assertTrue(any(f.startswith('palette.text') for f in self.state.design_open))
        self.assertEqual(self.state.design_found, [])

    def test_an_answer_that_disobeys_the_crew_is_sent_back_with_the_crew_problems_and_no_colour_finding(self):
        drift = answer(self.definition(palette={**self.palette, 'bg': '#14213d', 'text': '#222222'}), self.anchor)
        gw = _Gateway(drift, answer(self.good_for_the_brief(), self.anchor))
        with self.assertLogs('omni_prod.game_kit.builder', level='WARNING'):
            defn, _ = B._definition_from_model(gw, self.state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 2)
        told = json.loads(gw.users[1])['problems']
        self.assertTrue(any(p.startswith('palette.bg') and '#f4f1de' in p for p in told), told)
        self.assertFalse(any('contrast' in p for p in told), told)
        self.assertEqual(defn['palette'], self.palette)

    def test_a_crew_drift_and_a_design_finding_go_in_the_same_single_corrective_call(self):
        weak = self.definition(palette=dict(self.palette), texts={'start': 'Go', 'win': 'Go', 'lose': 'Go', 'score': 'x'})
        drift = answer({**weak, 'sound': not self.crew.contract['sound']}, self.anchor)
        fixed = answer(self.good_for_the_brief(), self.anchor)
        gw = _Gateway(drift, fixed)
        with self.assertLogs('omni_prod.game_kit.builder', level='WARNING'):
            B._definition_from_model(gw, self.state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 2, 'one corrective call')
        told = json.loads(gw.users[1])['problems']
        self.assertTrue(any(p.startswith('sound is') for p in told), told)
        self.assertTrue(any('start' in p for p in told if not p.startswith('sound')), told)
        self.assertTrue(self.state.design_found, 'the findings were computed although the crew check failed')

    def test_with_the_contract_off_a_crew_build_is_what_it_was(self):
        state = B.GameState(build_id='b9')
        state.crew = self.crew
        gw = _Gateway(answer(self.good_for_the_brief(), self.anchor))
        B._definition_from_model(gw, state, {'customer_request': 'a game'})
        self.assertEqual(len(gw.systems), 1)
        self.assertEqual(gw.systems[0], B._SYSTEM)
        self.assertEqual(state.design_open, [])


class TheWorkerSwitchesTheContractOn(unittest.TestCase):
    """Review of #728, N2: worker_tasks.game_engine_for passes quality_enabled(user) to game_engine. Lost, the flag does nothing."""

    def quality_for(self, user_id, flag='owner'):
        import os
        from unittest import mock
        from omni_prod import worker_tasks
        seen = {}

        def fake_game_engine(gateway, **kw):
            seen.update(kw)
            return 'engine'
        jobs = mock.Mock()
        jobs.get_request.return_value = {'user_id': user_id, 'build_contract': {'output_family': 'game'}}
        env = {'OMNI_OUTPUT_GAME': 'all', 'OMNI_GAME_QUALITY': flag, 'OMNI_GAME_ART': 'procedural'}
        with mock.patch.dict(os.environ, env), mock.patch('omni_prod.game_kit.builder.game_engine', fake_game_engine), \
                mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', lambda: None):
            self.assertEqual(worker_tasks.game_engine_for(jobs, 'bld_q', engine=object(), gateway=None), 'engine')
        return seen['quality']

    def test_the_owner_gets_the_contract_and_another_account_does_not(self):
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        self.assertIs(self.quality_for(OWNER_ACCOUNT_ID), True)
        self.assertIs(self.quality_for('usr_someone_else'), False)
        self.assertIs(self.quality_for(OWNER_ACCOUNT_ID, flag='off'), False)


class ThePolishKey(unittest.TestCase):
    def v2(self, **extra):
        d = good('runner')
        d['schema'] = '148ai.game/2'
        d.update(extra)
        return d

    def test_polish_true_is_a_valid_version_2_key(self):
        validate(self.v2(polish=True))

    def test_polish_false_or_anything_else_is_refused(self):
        for bad in (False, 1, 'yes', None):
            with self.assertRaises(InvalidGame, msg=repr(bad)):
                validate(self.v2(polish=bad))

    def test_polish_in_a_version_1_definition_is_an_unknown_key(self):
        d = good('runner')
        d['polish'] = True
        with self.assertRaises(InvalidGame) as e:
            validate(d)
        self.assertIn("unknown key 'polish'", str(e.exception))

    def test_a_polish_page_differs_from_a_plain_page_only_by_the_definition(self):
        plain, pol = self.v2(), self.v2(polish=True)
        a, b = build_html(plain), build_html(pol)
        self.assertEqual(a.split('<script>')[1], b.split('<script>')[1], 'the runtime is the same bytes with and without polish')
        self.assertNotEqual(a, b)


if __name__ == '__main__':
    unittest.main()
