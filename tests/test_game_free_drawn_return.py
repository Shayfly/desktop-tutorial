"""A world or a character that a game with Google's pictures still draws with code goes back to the developer once (OMNI_GAME_DRAWN_RETURN, game_free/drawn_return.py). No browser, no live call.
Mutations: tests/negative_controls/game_free_drawn_return.json.

REAL here: free_game_engine, the engine's loop, the repairer, the checker, the probe's step, the picture reviewer's return road. DOUBLED: the model, the browser's play, and the measure
(what it sees in a real browser is tests/test_game_free_drawn_browser.py)."""
import dataclasses
import json
import os
import re
import unittest
from unittest import mock

from omni_prod import game_studio_art as GA
from omni_prod.build_control import BuildCancelled
from omni_prod.game_free import builder as B, drawn as D, drawn_return as DR, flag as F, picture_returns as X
from omni_prod.verification_group import VerificationGroup
from tests.test_game_free_picture_returns import Model, Play, Threshold, V1, V2
from tests.test_game_free_art import png

ON = {'OMNI_GAME_DRAWN_RETURN': 'owner'}
WORLD = {'share': 0.31, 'x0': 0, 'x1': 1, 'y0': 0.69, 'y1': 1, 'looks': 90}
MAN = {'count': 1, 'shapes': 12, 'tall': 0.2, 'library': False, 'looks': 90}


def seen(world=None, character=None, scenery=(), **more):
    return {**more, 'status': 'measured', 'looks': 90, 'world': world, 'character': character, 'scenery': list(scenery), 'pieces': 0}


CLEAN = seen()


class Case(unittest.TestCase):
    def build(self, measures, repairs=(V2,), *, env=ON, owner=True, nightly=False, art=True, stages=1, sprites=('man',), rounds=2, left=5000, play=None, used=0, **run):
        self.model, self.play, threshold = Model(repairs=repairs), play or Play(), Threshold()
        at, on = [f'assets/148ai-stage-{n + 1}.png' for n in range(stages)], {r: f'assets/148ai-sprite-{r}.png' for r in sprites}
        pictures = GA.ArtResult(files={p: (png(), 'image/png') for p in (*at, *on.values())}, stages=at, sprites=on, decided=set(sprites)) if art else None
        plan = GA.ArtPlan(provider=mock.Mock(model='m', journal=None), translate=None) if art else None
        with mock.patch.dict(os.environ, env):
            engine = B.free_game_engine(self.model, build_id='bld_d', probe=self.play, max_repair_rounds=rounds, owner=owner, nightly=nightly, art_plan=plan,
                                        verification=lambda attach: VerificationGroup(threshold, [attach(threshold)]))
            self.stage = engine.executor._stages[0]
            engine.game_state.art = pictures
            engine.time_left, engine.out_of_time = (lambda: left), (lambda: False)
            self.measured = []
            drawn = getattr(engine, 'game_drawn_return', None)
            answers = list(measures)

            def measure(directory):
                self.measured.append(directory)
                out = answers.pop(0)
                if isinstance(out, BaseException):
                    raise out
                return out
            if drawn is not None:
                drawn.measure = measure
            with mock.patch.object(GA, 'run_sprites'):
                passed = engine.build('a football game')
            self.assertEqual(passed.status, 'ready')
            if used:
                passed = dataclasses.replace(passed, repair_rounds=used)
            self.passed, self.engine = passed, engine
            if run.get('last_answer'):          # the engine kept another version than the developer's last answer
                engine.game_state.code = run['last_answer']
            result = X.run(engine, passed, resumed_stage=run.get('resumed'), recovered=run.get('recovered', False))
        self.ev = X.evidence(engine).get('game_drawn_return')
        self.lines = (self.stage.last_behavior or {}).get('customer_lines') or []
        return result

    def ships(self, result, version, status):
        self.assertEqual(result.status, 'ready')
        self.assertIn(f'// version {version}', result.repository['game.js'])
        self.assertIn(f'// version {version}', self.engine.game_state.code)
        self.assertEqual(self.ev['status'], status, self.ev)
        self.assertFalse(self.engine.game_state.picture_return)


class TheFlag(Case):
    def test_off_by_default_owner_only_and_a_bad_value_raises(self):
        self.assertFalse(F.drawn_return_enabled(True, {}))
        self.assertFalse(F.drawn_return_enabled(False, ON))
        self.assertTrue(F.drawn_return_enabled(True, ON))
        with self.assertRaises(ValueError):
            F.drawn_return_enabled(True, {'OMNI_GAME_DRAWN_RETURN': 'all'})

    def test_without_the_flag_nothing_is_measured_and_the_same_result_comes_back(self):
        for kw in ({'env': {}}, {'owner': False}, {'nightly': True}, {'art': False}):
            with self.subTest(kw):
                result = self.build([], **kw)
                self.assertIs(result, self.passed)
                self.assertIsNone(self.ev)
                self.assertEqual((self.measured, self.model.repair_calls), ([], []))

    def test_the_worker_host_does_not_turn_it_on(self):
        with open('infra/worker-host/write-env.sh', encoding='utf-8') as f:
            self.assertNotIn('OMNI_GAME_DRAWN_RETURN', f.read())


class OneRepair(Case):
    def test_a_world_in_code_goes_back_once_with_the_picture_to_use(self):
        result = self.build([seen(WORLD), CLEAN])
        self.ships(result, 2, 'repaired')
        self.assertEqual(result.repair_rounds, self.passed.repair_rounds + 1)
        told = self.model.repair_calls[0]['findings']
        self.assertEqual([f['id'] for f in told], ['GAME-DRAWN'])
        for words in ('a floor, a pitch, a road', '31% of the screen', 'g.stage(i)', 'Name no new sprite.'):
            self.assertIn(words, told[0]['message'])
        self.assertEqual((len(self.model.repair_calls), len(self.measured), self.lines), (1, 2, []))

    def test_a_character_of_shapes_is_told_which_pictures_the_game_has(self):
        self.ships(self.build([seen(character=MAN), CLEAN], sprites=('keeper', 'striker')), 2, 'repaired')
        self.assertIn('(keeper, striker)', self.model.repair_calls[0]['findings'][0]['message'])

    def test_the_developer_is_handed_the_version_that_ships_not_its_last_answer(self):
        result = self.build([seen(WORLD), CLEAN], last_answer='// thrown away by the engine')
        self.assertEqual(self.model.repair_calls[0]['current_code'], self.passed.repository['game.js'])
        self.ships(result, 2, 'repaired')
        self.ships(self.build([seen(WORLD), seen(WORLD)], last_answer='// thrown away by the engine'), 1, 'revision_rejected')

    def test_the_longest_message_reaches_the_developer_whole(self):
        roles = tuple(f'a-very-long-role-name-{n:02}' for n in range(20))
        self.build([seen(dict(WORLD, y0=0, x1=.65), dict(MAN, library=True), ('sky', 'hills', 'tree', 'cloud', 'block')), CLEAN], sprites=roles)
        for f in self.model.repair_calls[0]['findings']:
            self.assertTrue(f['message'].endswith('Name no new sprite.'), f['message'][-80:])

    def test_still_there_after_the_repair_is_delivered_as_it_was_and_said(self):
        result = self.build([seen(WORLD), seen(WORLD)])
        self.ships(result, 1, 'revision_rejected')
        self.assertEqual(len(self.model.repair_calls), 1)
        self.assertEqual(self.ev['still_drawn'], ['world'])
        self.assertEqual(self.lines, ['A part of the world of the game (a background, an arena or a pitch) is still drawn by code and is not a picture.'])

    def test_one_of_two_repaired_is_taken_and_the_other_is_said(self):
        self.ships(self.build([seen(WORLD, MAN), seen(None, MAN)]), 2, 'partly_repaired')
        self.assertEqual(self.lines, ['A character of the game is still drawn by code and is not a picture.'])
        self.assertEqual(len(self.model.repair_calls), 1)

    def test_a_repair_that_adds_something_drawn_or_cannot_be_measured_is_not_taken(self):
        for after in (seen(None, MAN), {'status': 'NOT_RUN', 'reason': 'no browser'}):
            with self.subTest(after):
                self.ships(self.build([seen(WORLD), after]), 1, 'revision_rejected')

    def test_a_repair_that_breaks_the_game_is_not_taken(self):
        self.ships(self.build([seen(WORLD)], play=Play(fails=(2,))), 1, 'revision_rejected')
        self.assertEqual(len(self.lines), 1)


class NothingToAsk(Case):
    def test_a_clean_game_is_the_same_object(self):
        result = self.build([CLEAN])
        self.assertIs(result, self.passed)
        self.assertEqual((self.ev['status'], self.model.repair_calls, self.lines), ('passed', [], []))

    def test_one_shape_that_may_be_a_character_is_said_not_repaired_and_not_called_clean(self):
        """The case the owner complains about most, a character as one path: the measure sees a shape and cannot say what it is."""
        for off, word in ((False, 'path'), (True, 'drawing made off the screen')):
            with self.subTest(off=off):
                self.assertIs(self.build([seen(single={'tall': 0.3, 'off_screen': off, 'looks': 90})]), self.passed)
                self.assertEqual((self.ev['status'], self.model.repair_calls, self.lines), ('not_sure', [], []))
                self.assertIn('cannot tell what it is', self.ev['reason'])
                self.assertIn(f'30% of the screen\'s height is drawn with code as one {word}: it may be a character', self.ev['looks'][0]['not_sure'][0])

    def test_a_repair_that_leaves_one_such_shape_is_not_said_to_be_clean(self):
        self.build([seen(WORLD), seen(single={'tall': 0.3, 'off_screen': False, 'looks': 90})])
        self.assertEqual(self.ev['status'], 'repaired_not_sure')

    def test_no_repair_is_paid_for_without_a_picture_a_round_or_time(self):
        for kw in ({'stages': 0}, {'used': 2}, {'left': 900}):
            with self.subTest(kw):
                self.assertIs(self.build([seen(WORLD)], **kw), self.passed)
                self.assertEqual((self.ev['status'], self.model.repair_calls, self.ev['still_drawn']), ('stopped', [], ['world']))
                self.assertEqual(len(self.lines), 1)

    def test_a_play_that_was_not_measured_or_broke_never_touches_the_game(self):
        for first in ({'status': 'NOT_RUN', 'reason': 'only 2 moments'}, RuntimeError('the browser died')):
            with self.subTest(first):
                self.assertIs(self.build([first]), self.passed)
                self.assertEqual((self.ev['status'], self.lines), ('stopped', []))

    def test_the_owners_stop_goes_up(self):
        with self.assertRaises(BuildCancelled):
            self.build([BuildCancelled('stop')])

    def test_a_build_that_continues_or_was_lost_once_starts_none(self):
        for kw in ({'resumed': 'finished'}, {'recovered': True}):
            with self.subTest(kw):
                self.assertIs(self.build([], **kw), self.passed)
                self.assertEqual(self.ev['status'], 'not_run')


class TheSandbox(Case):
    def test_the_script_runs_in_the_sandbox_with_the_page_and_its_pictures_only(self):
        self.build([CLEAN])
        calls = []

        class Box:
            def _run(self, files, argv, name, profile=None):
                calls.append((files, argv, name))
                return {'returncode': 0, 'stdout': 'noise\n' + D.RESULT + json.dumps(seen(WORLD)) + '\n'}
        stage = self.engine.game_drawn_return
        self.stage._sandbox = Box()
        self.assertEqual(stage._play(dict(self.passed.repository))['world'], WORLD)
        files, argv, _ = calls[0]
        self.assertEqual({p.split('/')[0] for p in files}, {'index.html', 'assets', '.omni'})
        script = files[argv[1]]
        compile(script, 'drawn', 'exec')
        self.assertIsNone(re.search(r'(?m)^from \.', script))

    def test_a_sandbox_without_a_result_is_not_measured(self):
        self.assertIsNone(D.parse('OMNI_FREE_GAME_DRAWN {"cut'))
        self.assertIsNone(D.parse(''))


if __name__ == '__main__':
    unittest.main()
