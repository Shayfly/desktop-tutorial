"""Phone play (OMNI_GAME_PHONE_PLAY, the owner 2026-12-23): the flag, what the page and the model's input carry with it, and the size of the hero that goes back at most twice.
What a phone shows is in tests/test_game_phone_play_browser.py. Mutations: tests/negative_controls/game_phone_play.json."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from omni_prod.game_free import assemble as A
from omni_prod.game_free import builder as B
from omni_prod.game_free import probe as P
from omni_prod.game_free.flag import phone_play_enabled, phone_play_mode

CODE = ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'lr' }, init(g) { g.state.p = { x: 1, y: 1 }; g.track(g.state.p); }, "
        "update(g, dt, input) {}, draw(g, c) {} });")
FLAG = 'OMNI_GAME_PHONE_PLAY'


class Gateway:
    def __init__(self):
        self.asked = []

    def complete_json(self, *, system, user, max_tokens):
        self.asked.append((system, json.loads(user)))
        return {'title': 'Game', 'lang': 'en', 'design_notes': 'n', 'code': CODE}


def environ(value):
    return mock.patch.dict(os.environ, {FLAG: value} if value is not None else {}, clear=False)


def state(owner=True):
    s = B.FreeState(build_id='b1', owner=owner)
    s.request = 'a fighting game'
    return s


class TheFlag(unittest.TestCase):
    def test_off_is_the_default_and_only_the_owner_gets_it(self):
        self.assertEqual(phone_play_mode({}), 'off')
        self.assertEqual([phone_play_enabled(o, {FLAG: v}) for v in ('off', 'owner') for o in (True, False)], [False, False, True, False])

    def test_an_unknown_value_raises_before_anything_is_paid_for(self):
        with self.assertRaises(ValueError):
            phone_play_mode({FLAG: 'yes'})
        with environ('yes'), self.assertRaises(ValueError):
            B.free_game_engine(None, build_id='b1', owner=True)


class ThePageAndTheModel(unittest.TestCase):
    def test_the_page_says_so_only_with_the_flag_and_only_for_the_owner(self):
        for value, owner, want in ((None, True, False), ('off', True, False), ('owner', False, False), ('owner', True, True)):
            with environ(value):
                if value is None:
                    os.environ.pop(FLAG, None)
                s = state(owner)
                s.code, s.title = CODE, 'Game'
                page = B._files(s)[B.PAGE_FILE]
            self.assertEqual(A.PHONE_BLOCK in page, want, (value, owner))
            self.assertEqual('window.__phone = true' in page.replace(A.STUDIO, ''), want)
            self.assertEqual(page.replace(A.PHONE_BLOCK, ''), A.build_page(CODE, title='Game', lang='he'), 'nothing else of the page differs')

    def test_the_model_reads_the_rules_only_with_the_flag(self):
        for value, want in (('off', False), ('owner', True)):
            gateway = Gateway()
            with environ(value):
                B._model(gateway, state(), {'x': 1})
            system, user = gateway.asked[0]
            self.assertEqual('phone_play' in user, want)
            self.assertEqual(system, B.SYSTEM, 'the system prompt is the same for every build')
            self.assertEqual({k: v for k, v in user.items() if k != 'phone_play'}, {'x': 1})

    def test_a_page_of_the_other_flag_value_is_not_the_page_that_is_played(self):
        s = state()
        s.code, s.title, s.lang = CODE, 'Game', 'en'
        with environ('off'):
            files = B._files(s)
        executor = B.FreeProbeExecutor(lambda page, **k: self.fail('it must not be played'), None)
        executor.state = s
        with environ('owner'):
            report = executor.execute(repository=files, spec=None)
        self.assertFalse(report.passed)
        self.assertIn(FLAG, report.failures[0].message)


def finding(kind, where='phone_sideways'):
    return {'kind': kind, 'where': where, 'message': 'm'}


class TheSizeOfTheHero(unittest.TestCase):
    def reports(self, kinds, times):
        executor = B.FreeProbeExecutor(None, None)
        executor.state = state()
        out = []
        for _ in range(times):
            out.append(executor._report({'ok': False, 'findings': [finding(k) for k in kinds], 'measures': {'phone_sideways': {}}}))
        return executor, out

    def test_it_goes_back_once_and_then_the_game_is_delivered_with_a_warning(self):
        executor, out = self.reports(['hero_too_small'], 3)
        self.assertEqual([r.passed for r in out], [False, True, True])
        self.assertIn('hero_too_small', executor.last_probe['measures']['phone_sideways']['layout_warnings'][0])

    def test_a_dead_direction_is_refused_every_time(self):
        _, out = self.reports(['direction_dead', 'hero_too_small'], 5)
        self.assertEqual([r.passed for r in out], [False] * 5)
        self.assertEqual(len(out[-1].failures), 1, 'the size is a warning by then, the dead direction is not')

    def test_it_never_uses_the_last_rounds_of_a_build(self):
        for rounds, want in ((1, 'ready'), (2, 'ready'), (6, 'ready')):
            with self.subTest(rounds=rounds), environ('owner'):
                seen = iter([['page_error'], ['controls_dead']][:rounds] + [['hero_too_small']] * 3)      # the size is first seen on the last play of the build

                def probe(page, **k):
                    kinds = next(seen)
                    return {'ok': not kinds, 'findings': [finding(x) for x in kinds], 'measures': {'phone_sideways': {}}}
                gateway = Gateway()
                gateway.complete_json = lambda **k: {'title': 'Game', 'lang': 'en', 'design_notes': 'n', 'code': CODE.replace('x: 1', f'x: {next(numbers)}')}
                numbers = iter(range(2, 99))
                if rounds == 6:
                    seen = iter([['page_error'], ['controls_dead'], ['blank_canvas'], ['page_error', 'blank_canvas'], ['hero_too_small'], ['hero_too_small']])
                result = B.free_game_engine(gateway, build_id='b1', owner=True, probe=probe, max_repair_rounds=rounds).build('a platformer game')
                self.assertEqual(result.status, want, result.stop_reason)

    def test_every_new_finding_has_words_for_the_customer(self):
        for kind in ('direction_dead', *P.SIZE_KINDS):
            self.assertRegex(P.CUSTOMER[kind], '[א-ת]')


if __name__ == '__main__':
    unittest.main()
