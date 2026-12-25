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
        self.assertIn('about 51,000 characters or fewer', told)         # 85% of this account's ceiling
        self.assertIn('at least 13,058 characters', told)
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
        self.assertEqual(files['index.html'], B.unchecked_page(_code(64_000)))
        self.assertIn('<script type="text/plain" id="refused-game">', files['index.html'])          # the code is TEXT of an inert script
        self.assertEqual(files['index.html'].count('<script'), 1)
        self.assertEqual(B.unchecked_page(MINIMAL + '\n// </script><img src=x onerror=alert(1)>'), B.UNCHECKED_PAGE)      # a code that could end the element is not put in it
        played = []
        report = B.FreeProbeExecutor(lambda page, files=None: played.append(page) or _probe(page)).execute(repository=files, spec=None)
        self.assertFalse(report.passed)
        self.assertEqual(played, [])
        self.assertIn('64,000 characters', report.failures[0].message)

    def test_a_code_that_could_end_the_inert_script_never_goes_into_it_in_any_spelling(self):
        # review of #793 (S-2): a lowercase-only check let `// </SCRIPT><SCRIPT>window.__pwned=1</SCRIPT>` end the element and run in a browser
        for tail in ['</SCRIPT><SCRIPT>window.__pwned = 1</SCRIPT>', '</ScRiPt\t><img src=x onerror=alert(1)>', '</script/><img src=x onerror=alert(1)>',
                     '</ script><img src=x onerror=alert(1)>', '</script\n><img src=x onerror=alert(1)>', '<!-- <script>', '<!--']:
            with self.subTest(tail):
                code = MINIMAL + '\n// ' + tail
                self.assertEqual(B.unchecked_page(code), B.UNCHECKED_PAGE)
                self.assertNotIn('refused-game', B.unchecked_page(code))
        self.assertIn('refused-game', B.unchecked_page(MINIMAL + '\n// a < b and a > b and -->'))      # an ordinary comparison goes in as text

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

    def test_the_owner_is_told_to_cut_to_85_percent_of_his_ceiling_not_to_the_prompts_target(self):
        note = B.shorten_note(_code(121_000), 120_000)
        self.assertIn('about 102,000 characters or fewer', note)
        self.assertIn('at least 19,000 characters (15%)', note)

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


class _FilesTestThreshold:
    """The production chain's threshold, without a container: the sandbox's own step runs `python -m unittest test_game` over the repository's files, and a failure
    there ends the round before any stage of the group (verification_group.VerificationGroup.execute)."""

    def execute(self, *, repository, spec):
        import subprocess
        import sys
        import tempfile
        from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
        with tempfile.TemporaryDirectory() as d:
            for path, content in repository.items():
                if path in ('game.js', 'index.html', 'test_game.py'):
                    (Path(d) / path).write_text(content, encoding='utf-8')
            done = subprocess.run([sys.executable, '-m', 'unittest', 'test_game'], cwd=d, capture_output=True, text=True, timeout=60)
        if done.returncode == 0:
            return ExecutionReport(True, (), done.stderr[-300:], 1)
        return ExecutionReport(False, (AcceptanceFailure('A1', 'the game files agree: ' + done.stderr[-200:]),), done.stderr[-300:], 1)


class TheProductionChainSeam(unittest.TestCase):
    """Review of #793 (S-1): the first tests of the refused rounds ran the probe step alone; in production a threshold that runs the files test comes first, the
    refused game's page failed it, the group stopped there, and the checker's words never reached the repair. These run the real engine, the real VerificationGroup
    and the real FreeProbeExecutor over a threshold that really runs the repository's own test_game.py."""

    def engine(self, gateway):
        from omni_prod.verification_group import VerificationGroup
        threshold = _FilesTestThreshold()
        eng = B.free_game_engine(gateway, build_id='b', probe=_probe, max_repair_rounds=3, verification=lambda attach: VerificationGroup(threshold, [attach(threshold)]))
        eng.game_state.request = 'a football game'
        return eng

    def test_the_refused_games_files_pass_the_threshold_so_the_probe_stage_says_why(self):
        s = B.FreeState(build_id='b', rejected_rounds=3)
        s.request = 'x'
        files = {f.path: f.content for f in B.FreeGenerator(_Gateway(_answer(_code(64_000))), s).generate(None)}
        self.assertTrue(_FilesTestThreshold().execute(repository=files, spec=None).passed)
        from omni_prod.verification_group import VerificationGroup
        eng = self.engine(_Gateway(_answer(_code(64_000))))
        report = VerificationGroup(_FilesTestThreshold(), [eng.executor._stages[0]]).execute(repository=files, spec=None)
        self.assertIn('64,000 characters', report.failures[0].message)

    def test_the_repair_round_is_told_the_checkers_words_first_and_ends_ready(self):
        gw = _Gateway(_answer(_code(64_000)), _answer(_code(63_000)), _answer(_code(52_000)))
        result = self.engine(gw).build('a football game')
        self.assertEqual(result.status, 'ready')
        findings = json.loads(gw.calls[2]['user'])['findings']
        self.assertEqual(findings[0]['id'], 'GAME_CODE_REFUSED')
        self.assertIn('the game code is 63,000 characters; at most 60,000', findings[0]['message'])

    def test_when_the_files_test_fails_first_the_words_still_reach_the_repair(self):
        # a refused game that holds two Studio.game calls fails test_game itself: the threshold stops the group, the words come from the state
        two = _code(64_000) + '\nStudio.game({});'
        gw = _Gateway(_answer(two), _answer(two + ' '), _answer(_code(52_000)))
        self.engine(gw).build('a football game')
        findings = json.loads(gw.calls[2]['user'])['findings']
        self.assertEqual(findings[0]['id'], 'GAME_CODE_REFUSED')
        self.assertIn('64,0', findings[0]['message'])
