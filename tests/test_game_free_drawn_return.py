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
from omni_prod.browser_probe import BROWSER_PROFILE
from omni_prod.build_control import BuildCancelled
from omni_prod.game_free import builder as B, drawn as D, drawn_return as DR, flag as F, picture_returns as X
from omni_prod.verification_group import VerificationGroup
from tests.sandbox_double import RealPolicySandbox, printed
from tests.test_game_free_picture_returns import Model, Play, Threshold, V1, V2
from tests.test_game_free_art import png

ON = {'OMNI_GAME_DRAWN_RETURN': 'owner'}
WORLD = {'share': 0.31, 'x0': 0, 'x1': 1, 'y0': 0.69, 'y1': 1, 'sure': True, 'looks': 90}
MAN = {'count': 1, 'shapes': 12, 'tall': 0.2, 'library': False, 'sure': True, 'looks': 90}


def seen(world=None, character=None, scenery=(), **more):
    return {**more, 'status': 'measured', 'looks': 90, 'world': world, 'character': character, 'scenery': list(scenery), 'pieces': 0}


CLEAN = seen()


class Case(unittest.TestCase):
    def build(self, measures, repairs=(V2,), *, env=ON, owner=True, nightly=False, art=True, stages=1, sprites=('man',), rounds=2, left=5000, play=None, used=0, **run):
        self.model, self.play, threshold = Model(repairs=repairs, first=run.get('first', V1)), play or Play(), Threshold()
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
                with open(os.path.join(directory, 'index.html'), encoding='utf-8') as f:
                    self.measured.append(int(re.search(r'// version (\d)', f.read())[1]))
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

    def test_the_worker_host_turns_it_on_for_the_owner_only(self):
        """The owner 2026-12-27 ("תפעיל את הכל"): the real write-env.sh on a copy writes `owner`, and that value installs it for no other account."""
        from tests.test_write_env_dedicated_secrets import run, values
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_GAME_DRAWN_RETURN'), ['owner'])
        env = {'OMNI_GAME_DRAWN_RETURN': 'owner'}
        self.assertEqual((F.drawn_return_enabled(True, env), F.drawn_return_enabled(False, env)), (True, False))


class OneRepair(Case):
    def test_a_world_in_code_goes_back_once_with_the_picture_to_use(self):
        result = self.build([seen(WORLD), CLEAN])
        self.ships(result, 2, 'repaired')
        self.assertEqual(result.repair_rounds, self.passed.repair_rounds + 1)
        told = self.model.repair_calls[0]['findings']
        self.assertEqual([f['id'] for f in told], ['GAME-DRAWN'])
        for words in ('(i is 0 to 0)', 'a floor, a pitch, a road', '31% of the screen', 'g.stage(i)', 'Name no new sprite.'):
            self.assertIn(words, told[0]['message'])
        self.assertEqual((len(self.model.repair_calls), self.measured, self.lines), (1, [1, 2], []))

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


    def test_a_character_that_became_one_shape_is_not_repaired(self):
        one = {'tall': 0.3, 'off_screen': False, 'looks': 90}
        self.ships(self.build([seen(character=MAN), seen(single=one)]), 1, 'revision_rejected')
        self.assertEqual(self.lines, ['A character of the game is still drawn by code and is not a picture.'])
        self.ships(self.build([seen(WORLD, MAN), seen(single=one)]), 2, 'partly_repaired')          # the world is a picture now: that is a gain, and the character is said
        self.assertEqual((self.ev['still_drawn'], len(self.lines)), (['character'], 1))
        self.ships(self.build([seen(character=MAN, single=one), seen(single=one)]), 2, 'repaired_not_sure')          # the shape was there before the repair

    def test_a_world_that_only_became_smaller_is_not_repaired(self):
        self.ships(self.build([seen(WORLD), seen(dict(WORLD, share=0.14, y0=0.8, sure=False))]), 1, 'revision_rejected')
        self.assertEqual(self.ev['still_drawn'], ['world'])

    def test_a_good_repair_is_taken_when_something_else_nobody_can_name_was_there_all_along(self):
        sword, dialog = dict(MAN, count=1, shapes=5, sure=False), dict(WORLD, share=0.23, x0=0.05, x1=0.95, y0=0, y1=0.26, sure=False)
        self.ships(self.build([seen(character=dict(MAN, count=2)), seen(character=sword)]), 2, 'repaired_not_sure')
        self.ships(self.build([seen(WORLD), seen(dialog)]), 2, 'repaired_not_sure')
        self.assertEqual((self.ev['still_drawn'], self.lines), ([], []))
        self.ships(self.build([seen(character=MAN), seen(character=sword)]), 1, 'revision_rejected')          # as many as before: it is the same one

    def test_a_crowded_screen_refuses_no_repair(self):
        crowd = dict(MAN, count=6, shapes=5, sure=False)
        self.ships(self.build([seen(character=dict(MAN, count=6)), seen(character=crowd)]), 2, 'repaired_not_sure')
        self.assertEqual(len(self.ev['returns']), 1)
        self.ships(self.build([seen(character=dict(MAN, count=6)), seen(single={'tall': 0.3, 'off_screen': False, 'looks': 90})]), 2, 'repaired_not_sure')

    def test_a_floor_cut_to_a_strip_is_taken_and_the_customer_is_told(self):
        floor = dict(WORLD, share=0.30, x0=0, x1=1, y0=0.7, y1=1)
        strip = dict(floor, share=0.12, y0=0.88, sure=False)
        self.ships(self.build([seen(floor), seen(strip)]), 2, 'partly_repaired')
        self.assertEqual((self.ev['still_drawn'], len(self.lines)), (['world'], 1))
        self.ships(self.build([seen(floor), seen(dict(strip, bar=True))]), 2, 'repaired_not_sure')          # a bar of buttons that was under the floor
        self.assertEqual((self.ev['still_drawn'], self.lines), ([], []))

    def test_a_fighter_beside_the_hero_is_recorded_and_nothing_is_sent_back(self):
        beside = {'looks': 80, 'seconds': 40.0, 'shapes': 6, 'tall': 0.3, 'moves': True, 'moved': {'screen': 0.4, 'world': 0.4, 'hero': 2.1}}
        self.ships(self.build([seen(character=dict(MAN, sure=False), beside=beside, never_drawn=['foe'])]), 1, 'not_sure')
        (row,) = self.ev['looks'][0]['would_return']
        self.assertEqual((row['roles'], row['seconds'], row['looks'], row['sent_back']), (['foe'], 40.0, 80, False))
        self.assertEqual((self.ev['returns'], self.lines), ([], []))

    def test_a_new_world_is_never_taken_for_one_that_was_hidden(self):
        first = V1.replace('// version 1', 'function old(c) { c.fillRect(0, 0, 9, 9); }\n// version 1')
        self.ships(self.build([seen(character=MAN), seen(WORLD)], first=first), 1, 'revision_rejected')

    def test_a_character_that_the_ground_of_code_hid_is_no_new_drawing(self):
        first = V1.replace('// version 1', 'function old(c) { c.fillRect(0, 0, 9, 9); }\n// version 1')
        self.ships(self.build([seen(WORLD), seen(None, MAN)], first=first), 2, 'partly_repaired')
        self.assertEqual((self.ev['returns'][0]['uncovered'], self.lines), (['character'], ['A character of the game is still drawn by code and is not a picture.']))


class WhatShips(Case):
    """The picture reviewer comes after this stage and may replace the version it measured."""

    def shipped(self, measures, **run):
        self.build(measures[:1], [], **run)
        self.stage.last_behavior = dict(self.stage.last_behavior, customer_lines=[])
        drawn = self.engine.game_drawn_return
        drawn.measure = mock.Mock(side_effect=measures[1:])
        other = dict(self.passed.repository, **{'index.html': self.passed.repository['index.html'] + '<!-- 3 -->'})
        drawn.say(other)
        return X.evidence(self.engine)['game_drawn_return'], self.stage.last_behavior['customer_lines']

    def test_what_is_said_is_about_the_version_that_ships(self):
        ev, lines = self.shipped([CLEAN, seen(WORLD)])
        self.assertEqual((ev['still_drawn'], ev['shipped_look'], len(lines)), (['world'], 'measured', 1))
        ev, lines = self.shipped([seen(WORLD), CLEAN], stages=0)
        self.assertEqual((ev['still_drawn'], lines), ([], []))
        ev, lines = self.shipped([seen(WORLD), {'status': 'NOT_RUN', 'reason': 'no browser'}], stages=0)
        self.assertEqual((ev['still_drawn'], lines), ([], []))
        self.assertIn('was not measured', ev['shipped_look'])

    def test_a_character_that_became_one_shape_is_still_said_of_the_version_that_ships(self):
        one = {'tall': 0.3, 'off_screen': False, 'looks': 90}
        ev, lines = self.shipped([seen(character=MAN), seen(single=one)], sprites=())
        self.assertEqual((ev['still_drawn'], len(lines)), (['character'], 1))

    def test_a_look_that_breaks_never_stops_a_finished_game_and_the_owners_stop_goes_up(self):
        self.build([CLEAN])
        drawn, other = self.engine.game_drawn_return, dataclasses.replace(self.passed, repository=dict(self.passed.repository, **{'index.html': 'x'}))
        drawn.clock = mock.Mock(side_effect=RuntimeError('no clock'))
        DR.say(self.engine, other)
        self.assertEqual((X.evidence(self.engine)['game_drawn_return']['status'], drawn.kinds), ('failed', []))
        drawn.clock = mock.Mock(side_effect=BuildCancelled('stop'))
        with self.assertRaises(BuildCancelled):
            DR.say(self.engine, other)

    def test_both_stages_are_in_the_evidence(self):
        self.build([CLEAN])
        X.install(self.engine, gateway=self.model, stage=self.stage)
        self.assertEqual(set(X.evidence(self.engine)), {'game_picture_returns', 'game_drawn_return'})


class NothingToAsk(Case):
    def test_what_the_measure_cannot_name_is_never_sent_back(self):
        for first, words in ((seen(dict(WORLD, sure=False)), 'a board, a panel or an effect'), (seen(character=dict(MAN, sure=False)), 'an object, a button or an effect'), (seen(scenery=['block']), 'pieces of a puzzle')):
            with self.subTest(words):
                self.assertIs(self.build([first]), self.passed)
                self.assertEqual((self.ev['status'], self.model.repair_calls, self.lines, self.ev['still_drawn']), ('not_sure', [], [], []))
                self.assertIn(words, self.ev['looks'][0]['not_sure'][0]['note'])

    def test_no_look_is_started_when_the_build_has_no_time_for_it(self):
        self.assertIs(self.build([], left=299), self.passed)
        self.assertEqual((self.ev['status'], self.measured), ('stopped', []))
        self.assertIn('299 s left', self.ev['reason'])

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
                self.assertIn(f'30% of the screen\'s height is drawn with code as one {word}: it may be a character', self.ev['looks'][0]['not_sure'][0]['note'])

    def test_a_repair_that_leaves_one_such_shape_is_not_said_to_be_clean(self):
        self.build([seen(WORLD), seen(single={'tall': 0.3, 'off_screen': False, 'looks': 90})])
        self.assertEqual(self.ev['status'], 'repaired_not_sure')

    def test_no_repair_is_paid_for_without_a_picture_a_round_or_time(self):
        for kw in ({'stages': 0}, {'used': 2}, {'left': 900}, {'sprites': (), 'seen': seen(None, MAN), 'still': 'character'}):
            with self.subTest(kw):
                first, still = kw.pop('seen', seen(WORLD)), kw.pop('still', 'world')
                self.assertIs(self.build([first], **kw), self.passed)
                self.assertEqual((self.ev['status'], self.model.repair_calls, self.ev['still_drawn']), ('stopped', [], [still]))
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
        box = RealPolicySandbox(printed('noise\n' + D.RESULT + json.dumps(seen(WORLD)) + '\n'))
        stage = self.engine.game_drawn_return
        self.stage._sandbox = box
        self.assertEqual(stage._play(dict(self.passed.repository))['world'], WORLD)
        (sent,) = box.requests
        files, argv, profile = sent['repository'], sent['argv'], sent['profile']
        self.assertEqual(profile, BROWSER_PROFILE)
        self.assertEqual({p.split('/')[0] for p in files}, {'index.html', 'assets', '.omni'})
        script = files[argv[1]]
        compile(script, 'drawn', 'exec')
        self.assertIsNone(re.search(r'(?m)^from \.', script))

    def test_a_sandbox_without_a_result_is_not_measured(self):
        self.assertIsNone(D.parse('OMNI_FREE_GAME_DRAWN {"cut'))
        self.assertIsNone(D.parse(''))


if __name__ == '__main__':
    unittest.main()
