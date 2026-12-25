"""A walking character the game moves with code of its own, and not with Studio.actor, is noticed: the kit counts it (physics.js watch), the probe says it as information (probe._outside_kit), and
the return stage asks for one repair (picture_returns.kit_finding), after which the better version ships. It never refuses a game. The browser half: tests/test_game_free_sheets_browser.py.
Mutations: tests/negative_controls/game_kit_check.json."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from omni_prod.game_free import picture_returns as X
from omni_prod.game_free import probe as P
from tests.test_game_actor import node
from tests.test_game_free_picture_returns import BALLS, CLEAN, REQUEST, V2, V3, Case, FACING, Model, Play, finding, look
from omni_prod.build_control import BuildDeadline

# the real watch over a drawSprite that draws nothing: `at(role, x, y)` is one drawing, `next(n)` goes n steps on
WATCH = """const g = world(M); g.status = 'playing'; g.steps = 0; g.drawSprite = () => true; const movers = window.StudioPhysics.watch(g), at = (r, x, y) => g.drawSprite(null, r, x, y || 0, 100), next = n => { g.steps += n || 1; }; """
LINE = 'character_outside_kit: hero (moved in 40 drawings, 40 of them drawn standing): the game moves them with code of its own'
MEASURED = {'computer': {'kit_info': [LINE]}}


class TheKitCountsWhoMoves(unittest.TestCase):
    def test_a_figure_moved_by_the_game_is_counted_and_one_moved_by_an_actor_is_not(self):
        r = node(WATCH + """const a = A(g, 'hero', { x: 0, y: 0, tall: 200 }); let x = 0; for (let i = 0; i < 60; i++) { next(); a.go(1); a.update(DT); a.draw(null, 200, {}, () => {}); x += 3; at('foe', x); } out.r = movers();""")['r']
        self.assertEqual(r['hero']['game'], 0, r)
        self.assertGreater(r['hero']['actor'], 40, r)
        self.assertEqual((r['foe']['actor'], r['foe']['game'], r['foe']['slides']), (0, 59, 59), r)

    def test_walking_frames_are_not_a_slide(self):
        r = node(WATCH + """let x = 0; for (let i = 0; i < 20; i++) { next(); x += 3; at('foe@walk@foe', x); at('hero-walk-a', 900 + x); } out.r = movers();""")['r']
        self.assertEqual([(r[k]['game'], r[k]['slides']) for k in ('foe', 'hero')], [(19, 0), (19, 0)], r)

    def test_a_breath_a_new_place_two_who_stand_and_a_new_play_are_not_movement(self):
        r = node(WATCH + """for (let i = 0; i < 40; i++) { next(); at('breath', 100, i % 2 * 0.2); at('jump', i % 2 ? 900 : 100); at('pair', 100); at('pair', 600); } g.steps = 0; at('pair', 400); next(); at('pair', 400);
          g.status = 'title'; for (let i = 0; i < 20; i++) { next(); at('shown', i * 3); } out.r = movers();""")['r']
        self.assertEqual({k: v['game'] for k, v in r.items()}, {'breath': 0, 'jump': 0, 'pair': 0})

    def test_a_role_may_be_called_anything(self):
        r = node(WATCH + "for (let i = 0; i < 10; i++) { next(); at('constructor', i * 3); } out.n = movers().constructor.game;")
        self.assertEqual(r['n'], 9)

    def test_steps_that_were_not_drawn_do_not_make_him_fast(self):
        r = node(WATCH + """for (let i = 0; i < 10; i++) { next(30); at('foe', i * 90); } out.r = movers();""")['r']
        self.assertEqual(r['foe']['game'], 9, r)


class TheProbeSaysIt(unittest.TestCase):
    ROLES = {r: {'kind': k, 'sheets': []} for r, k in (('hero', 'hero'), ('foe', 'enemy'), ('ball', 'collectible'), ('car', 'hero'), ('still', 'enemy'))}
    MOTIONS = {'hero': {'walk': {}}, 'foe': {'walk': {}}, 'ball': {'walk': {}}, 'still': {'walk': {}}}

    def said(self, **movers):
        return P._outside_kit({k: dict(zip(('actor', 'game', 'slides'), v)) for k, v in movers.items()}, self.ROLES, self.MOTIONS)

    def test_only_a_walking_character_the_game_moves_itself(self):
        line = self.said(hero=(0, 40, 12), foe=(50, 0, 0), ball=(0, 90, 90), car=(0, 90, 90), still=(0, 2, 2))
        self.assertTrue(line.startswith('character_outside_kit: hero (moved in 40 drawings, 12 of them drawn standing):'), line)
        for other in ('foe', 'ball', 'car', 'still'):
            self.assertNotIn(other, line)

    def test_nothing_is_said_of_a_game_built_on_the_kit(self):
        self.assertEqual(self.said(hero=(50, 6, 6)), '')
        self.assertEqual(P._outside_kit({}, {}, {}), '')

    def test_a_sheet_of_a_walk_is_a_walk(self):
        self.assertIn('hero', P._outside_kit({'hero': {'actor': 0, 'game': 9, 'slides': 9}}, {'hero': {'kind': 'hero', 'sheets': ['walk']}}, {}))


class OneRepairIsAskedForAndNothingIsBlocked(Case):
    def test_the_repair_that_moves_him_with_the_kit_ships(self):
        model = Model([CLEAN, CLEAN], [V2])
        self.ships(self.build(model, Play({1: MEASURED})), 2, 'repaired')
        self.assertEqual((len(model.reviews), len(model.repair_calls)), (2, 1), 'one look at each version: a count needs no second look')
        said = model.repair_calls[0]['findings'][0]['message']
        self.assertIn('Studio.actor', said)
        self.assertIn('hero (moved in 40 drawings', said)
        self.assertTrue(said.endswith('stays as it is.'), 'nothing of the message is cut off')

    def test_a_game_on_the_kit_is_asked_for_nothing(self):
        model = Model([CLEAN])
        self.ships(self.build(model), 1, 'passed')
        self.assertEqual(model.repair_calls, [])

    def test_a_repair_that_changed_nothing_or_broke_the_game_leaves_the_version_that_passed(self):
        self.ships(self.build(Model([CLEAN, CLEAN], [V2]), Play({1: MEASURED, 2: MEASURED})), 1, 'revision_rejected')
        self.ships(self.build(Model([CLEAN], [V2]), Play({1: MEASURED}, fails=(2,))), 1, 'revision_rejected')
        self.ships(self.build(Model([CLEAN], [BuildDeadline('time')]), Play({1: MEASURED})), 1, 'failed')

    def test_what_was_seen_in_the_pictures_goes_first_and_alone(self):
        model = Model([look(FACING), look(FACING), CLEAN, CLEAN], [V2, V3])
        self.ships(self.build(model, Play({1: MEASURED, 2: MEASURED})), 3, 'repaired')
        kinds = [[f['kind'] for f in r['findings']] for r in self.ev['returns']]
        self.assertEqual(kinds, [['wrong_facing'], [X.KIT]])

    def test_a_ship_a_car_or_a_bird_is_not_taught_to_walk(self):
        for request in ('a space shooter with a ship and aliens', 'a car race', ''):
            self.assertEqual(X.kit_finding(MEASURED, request), [], request)
        for request in ('a football game', 'משחק כדורגל', 'a fighting game where I choose my fighter'):
            self.assertEqual(len(X.kit_finding(MEASURED, request)), 1, request)

    def test_a_picture_repair_is_kept_when_he_was_off_the_kit_before_it_too(self):
        """The fourth review of 2026-12-25: one screen more on which the count crossed its line threw a good repair away."""
        both = {**MEASURED, 'phone': {'kit_info': [LINE]}}
        self.assertEqual(X.advice(both) - X.advice(MEASURED), X.Counter())
        other = {'computer': {'kit_info': [LINE.replace('hero (', 'foe (moved in 9 drawings, 9 of them drawn standing), hero (')]}}
        self.assertEqual(dict(X.advice(other) - X.advice(MEASURED)), {('play', X.KIT + ' foe'): 1})
        self.ships(self.build(Model([look(FACING), look(FACING), CLEAN, CLEAN], [V2, V3]), Play({1: MEASURED, 2: both})), 3, 'repaired')

    def test_in_a_game_of_ships_the_count_throws_no_repair_away(self):
        """The fifth review of 2026-12-25: one alien more that moved often enough cost a good repair of a picture."""
        said = {}
        for name, request in (('ships', 'a space shooter with a ship and aliens'), ('people', REQUEST)):
            stage = SimpleNamespace(state=SimpleNamespace(request=request), last_probe={'measures': MEASURED})
            said[name] = X.PictureReturns(None, stage)._not_a_gain({'files': {}}, {'files': {}}, {}, [], [])
        self.assertEqual(said['ships'], '')
        self.assertIn(X.KIT, said['people'])

    def test_a_picture_repair_that_takes_him_off_the_kit_is_not_a_gain(self):
        self.ships(self.build(Model([look(BALLS), look(BALLS), CLEAN], [V2]), Play({2: MEASURED})), 1, 'revision_rejected')
        self.assertIn(X.KIT, self.ev['returns'][0]['rejected'])

    def test_the_reviewer_cannot_say_it(self):
        self.assertNotIn(X.KIT, X.KINDS)
        self.assertEqual(X.returnable(look(finding(X.KIT)), MEASURED), [])


if __name__ == '__main__':
    unittest.main()
