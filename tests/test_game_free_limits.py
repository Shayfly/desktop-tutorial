"""The free game studio's limits (2026-12-17, the owner's football game bld "ליגת הכוכבים": refused twice, 63,057 characters, and five 'Studio.' lines).
No browser, no model call. Mutations: tests/negative_controls/game_free_limits.json.

Part 2: the size. 60,000 is a heuristic, the repair round is told the real numbers, a refusal after the corrective call is a repair round of the engine
(not an exception out of it), and what is left after the rounds is model_game_rejected. The owner's account alone has 120,000 characters and a larger answer.
Part 1: the handles. The prompt taught Studio.counter, the guard refused it. The one list is guard.ALLOWED_HANDLES; the prompt and the kit's exports must agree with it."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from omni_prod.game_free import builder as B
from omni_prod.game_free import guard as G
from omni_prod.game_free import prompt as PR
from omni_prod.game_free.assemble import build_page
from omni_prod.game_free.guard import ALLOWED_HANDLES, MAX_CODE_CHARS, OWNER_MAX_CODE_CHARS, PROMPT_TARGET_CHARS, check_code

ROOT = Path(__file__).resolve().parents[1]
KIT = (ROOT / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8')
MINIMAL = "Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, draw: function (g, c) {} });"


class TheHandles(unittest.TestCase):
    def test_every_handle_the_prompt_teaches_is_allowed_by_the_guard(self):
        taught = set(re.findall(r'\bStudio\.([A-Za-z]+)', PR.SYSTEM))
        self.assertIn('counter', taught)            # the handle that was refused: the test must see it
        self.assertEqual(sorted(taught - set(ALLOWED_HANDLES)), [], 'the prompt teaches a handle the guard refuses')

    def test_every_handle_the_kit_exports_is_allowed_by_the_guard(self):
        block = KIT[KIT.index('window.Studio = {'):]
        block = block[:block.index('};')]
        exported = set(re.findall(r'\b([A-Za-z]+)\s*:', block))
        self.assertIn('counter', exported)
        self.assertEqual(sorted(exported - set(ALLOWED_HANDLES)), [], 'the kit exports a handle the guard refuses')
        self.assertEqual(sorted(set(ALLOWED_HANDLES) - exported), [], 'the guard allows a handle the kit does not have')

    def test_a_game_that_counts_stages_with_the_kits_counter_is_accepted(self):
        self.assertEqual(check_code(MINIMAL + "\nvar label = Studio.counter(2, 3);"), [])

    def test_a_handle_the_game_may_not_use_is_named_in_the_finding(self):
        found = check_code(MINIMAL + "\nvar x = Studio.internals(1);")
        self.assertEqual(len(found), 1)
        self.assertIn("'Studio.internals'", found[0])
        self.assertIn('Studio.counter', found[0])      # the allowed ones are listed, so the model knows what to write
        self.assertIn('line 2', found[0])

    def test_the_kits_own_save_handle_is_still_refused(self):
        self.assertTrue(check_code(MINIMAL + "\nvar s = StudioSave;"))
        self.assertTrue(check_code(MINIMAL + "\nvar s = Studio.save;"))


def _code(n: int) -> str:
    """A game of exactly n characters."""
    pad = n - len(MINIMAL) - 4
    return MINIMAL + '\n// ' + 'x' * pad


class _Gateway:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def complete_json(self, **kw):
        self.calls.append(kw)
        return self.answers[min(len(self.calls), len(self.answers)) - 1]


def _answer(code, lang='en'):
    return {'title': 't', 'lang': lang, 'design_notes': 'n', 'code': code}


def _probe(page, files=None):
    return {'ok': True, 'findings': [], 'measures': {}}


def _state(**kw):
    s = B.FreeState(build_id='b', **kw)
    s.request = 'a football game'
    return s


class TheSizeLimit(unittest.TestCase):
    def test_the_ceiling_is_exact_and_the_default_is_unchanged(self):
        self.assertEqual(len(_code(60_000)), 60_000)
        self.assertEqual(check_code(_code(MAX_CODE_CHARS)), [])
        self.assertTrue(any('at most 60,000' in p for p in check_code(_code(MAX_CODE_CHARS + 1))))
        self.assertEqual(check_code(_code(OWNER_MAX_CODE_CHARS), OWNER_MAX_CODE_CHARS), [])
        self.assertTrue(any('at most 120,000' in p for p in check_code(_code(OWNER_MAX_CODE_CHARS + 1), OWNER_MAX_CODE_CHARS)))

    def test_the_prompt_and_the_repair_share_one_target_under_both_ceilings(self):
        self.assertIn(f'{PROMPT_TARGET_CHARS:,} characters', PR.SYSTEM)
        self.assertNotIn('55,000', PR.SYSTEM)
        self.assertLess(PROMPT_TARGET_CHARS, MAX_CODE_CHARS)
        self.assertLess(MAX_CODE_CHARS, OWNER_MAX_CODE_CHARS)

    def test_only_the_owners_account_gets_the_larger_limits(self):
        self.assertEqual(B.limits_for(False), (60_000, 16_000))
        self.assertEqual(B.limits_for(True), (120_000, 40_000))
        self.assertFalse(B.FreeState(build_id='b').owner)

    def test_a_customers_game_over_60000_is_refused_and_the_owners_is_not(self):
        code = _code(70_000)
        other = _Gateway(_answer(code))
        with self.assertRaisesRegex(ValueError, 'refused twice'):
            B.FreeGenerator(other, _state()).generate(None)
        self.assertEqual([c['max_tokens'] for c in other.calls], [16_000, 16_000])
        mine = _Gateway(_answer(code))
        files = {f.path: f.content for f in B.FreeGenerator(mine, _state(owner=True)).generate(None)}
        self.assertEqual(len(mine.calls), 1)
        self.assertEqual([c['max_tokens'] for c in mine.calls], [40_000])
        self.assertEqual(files['game.js'], code)
        self.assertEqual(files['index.html'], build_page(code, title='t', lang='en', max_chars=OWNER_MAX_CODE_CHARS))

    def test_the_corrective_call_is_told_the_real_size_the_target_and_how_much_to_remove(self):
        gw = _Gateway(_answer(_code(64_058)), _answer(_code(50_000)))
        B.FreeGenerator(gw, _state()).generate(None)
        told = json.loads(gw.calls[1]['user'])['instruction']
        self.assertIn('64,058 characters', told)
        self.assertIn('more than 60,000', told)
        self.assertIn('about 45,000 characters or fewer', told)
        self.assertIn('at least 19,058 characters', told)
        self.assertIn('do not split it, shorten it', told)

    def test_a_game_that_fits_is_told_nothing_about_size(self):
        self.assertEqual(B.shorten_note(_code(59_999), 60_000), '')


class TheRefusedRounds(unittest.TestCase):
    def engine(self, gateway, owner=False):
        eng = B.free_game_engine(gateway, build_id='b', probe=_probe, max_repair_rounds=3, owner=owner)
        eng.game_state.request = 'a football game'
        return eng

    def test_code_refused_twice_goes_to_the_engines_repair_round_and_is_repaired(self):
        gw = _Gateway(_answer(_code(64_000)), _answer(_code(63_000)), _answer(_code(52_000)))
        result = self.engine(gw).build('a football game')
        self.assertEqual(result.status, 'ready')
        self.assertEqual(len(gw.calls), 3)
        round_two = json.loads(gw.calls[2]['user'])
        self.assertEqual(round_two['current_code'], _code(63_000))                  # the repair round gets the refused code
        self.assertIn('your game code is 63,000 characters', round_two['instruction'])
        self.assertIn('the game code is 63,000 characters; at most 60,000', round_two['findings'][0]['message'])

    def test_the_refused_code_is_never_served_or_played(self):
        s = B.FreeState(build_id='b', rejected_rounds=3)
        s.request = 'x'
        gw = _Gateway(_answer(_code(64_000)))
        files = {f.path: f.content for f in B.FreeGenerator(gw, s).generate(None)}
        self.assertEqual(files['index.html'], B.UNCHECKED_PAGE)
        self.assertNotIn('xxxx', files['index.html'])
        played = []
        report = B.FreeProbeExecutor(lambda page, files=None: played.append(page) or _probe(page)).execute(repository=files, spec=None)
        self.assertFalse(report.passed)
        self.assertEqual(played, [])
        self.assertIn('64,000 characters', report.failures[0].message)

    def test_after_the_rounds_it_raises_game_code_rejected_and_the_worker_names_it(self):
        gw = _Gateway(*[_answer(_code(65_000 - i * 10)) for i in range(12)])
        with self.assertRaises(B.GameCodeRejected) as caught:
            self.engine(gw).build('a football game')
        self.assertEqual(len(gw.calls), 8)                                            # four answers (the first and three repairs), two calls each: bounded
        self.assertIn('4 refused answer(s) in a row', str(caught.exception))
        from omni_prod.worker_tasks import failure_code
        self.assertEqual(failure_code(caught.exception), 'model_game_rejected')
        self.assertEqual(failure_code(ValueError('some other bug')), 'worker_exception')

    def test_an_answer_with_no_code_cannot_be_repaired_and_stops_at_once(self):
        gw = _Gateway({'title': 't', 'lang': 'en', 'code': 5})
        with self.assertRaises(B.GameCodeRejected):
            self.engine(gw).build('a football game')
        self.assertEqual(len(gw.calls), 2)

    def test_a_good_answer_after_a_refused_one_resets_the_count(self):
        s = B.FreeState(build_id='b', rejected_rounds=3)
        gw = _Gateway(_answer(_code(64_000)), _answer(_code(64_000)), _answer(_code(50_000)))
        B._model(gw, s, {})
        self.assertEqual((s.rejections, bool(s.rejection)), (1, True))
        B._model(gw, s, {})
        self.assertEqual((s.rejections, s.rejection), (0, None))

    def test_the_owners_70000_character_game_builds_through_the_whole_engine_and_a_customers_does_not_pass_unrepaired(self):
        mine = _Gateway(_answer(_code(70_000)))
        result = self.engine(mine, owner=True).build('a football game')
        self.assertEqual((result.status, len(mine.calls)), ('ready', 1))
        self.assertEqual(result.repository['game.js'], _code(70_000))
        other = _Gateway(_answer(_code(70_000)), _answer(_code(69_000)), _answer(_code(69_000)))
        self.assertNotEqual(self.engine(other).build('a football game').status, 'ready')

    def test_the_owners_engine_is_marked_and_a_customers_is_not(self):
        self.assertTrue(self.engine(_Gateway(_answer(_code(1000))), owner=True).game_state.owner)
        self.assertFalse(self.engine(_Gateway(_answer(_code(1000)))).game_state.owner)


class TheWorkersOwnerChoice(unittest.TestCase):
    def engine(self, user):
        from tests.test_game_free import TheWorkersChoice
        return TheWorkersChoice('engine').engine(user, OMNI_GAME_FREE='owner')

    def test_the_workers_free_engine_is_the_owners_only_for_his_account(self):
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        self.assertTrue(self.engine(OWNER_ACCOUNT_ID).game_state.owner)
