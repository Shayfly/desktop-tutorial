"""2D games, the pre-merge review of #570 (2026-11-28): F1 (the planner and admission follow the rollout) and F2 (the family
the customer approved reaches the worker).

F1. With OMNI_OUTPUT_GAME off (or the account not let through) the Chief Architect, the feasibility check and build
admission must answer for a game EXACTLY as main (15d8b48) did: not executable, outcome UNSUPPORTED, "game: not executable in
this release", 409 capability_not_feasible with the same findings and message. The branch before the fix answered
executable=True / FEASIBLE_WITH_CONSTRAINTS / admitted, and planned the game as a web app: the second line of defence
(warehouse 69's "never a website instead") was gone. tests/fixtures/game_flag_off_main_6e33832.json holds main's answers,
recorded by running the same script on a worktree of main (the global fact is read from main, CLAUDE.md section 4).
Re-recorded on main 6e33832 after #565: the admission's 409 now carries the customer's words per finding (founder=False); the
plan and the family are unchanged from 15d8b48.

F2. A game's m5 build contract keeps a WEB infrastructure profile in `product_family` (product_architect: `profile.key`), so
the worker, which reads the contract the repository stores (job_repository.get_request), never saw `game`. The family now
travels in `output_family`: discovery.requirements_text writes it into the approved prompt's own block, the contract compiler
reads it back, the repository stores it in contract_json, and admission refuses a contract that does not carry the family the
approved brief classifies to. The real repository round trip (PostgreSQL) is tests/test_game_build_pg.py.
"""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import agent as A
from omni_prod.intake import contract as C
from omni_prod.intake.families import classify_family
from omni_prod.intake.interpreter import DeterministicInterpreter
from omni_prod.pricing import _FOUNDER_DEFAULT
from tests.test_conversation_os import MemoryBriefs
from tests.test_output_profile_router import GAME, SITE

MAIN = json.loads((Path(__file__).parent / 'fixtures' / 'game_flag_off_main_6e33832.json').read_text(encoding='utf-8'))
OTHER = 'usr_not_the_owner'
HAS_FASTAPI = __import__('importlib').util.find_spec('fastapi') is not None


def flag(value=None):
    env = {k: v for k, v in os.environ.items() if k != 'OMNI_OUTPUT_GAME'}
    if value is not None:
        env['OMNI_OUTPUT_GAME'] = value
    return mock.patch.dict(os.environ, env, clear=True)


GAME_ANSWERS = {'game_play': 'the hero jumps over platforms and collects bananas; touching a snake costs a heart, '
                             'no hearts left loses, reaching the flag wins',
                'game_levels': '3 levels, each with more snakes', 'game_controls': 'arrow keys and touch buttons'}


def brief_of(message):
    """The brief a guided conversation holds for this request, with the three access questions answered."""
    brief = A.apply(d.start(message, d.GUIDED), DeterministicInterpreter().interpret(message, None)).brief
    if classify_family(message) != 'game':
        brief = d.answer(brief, {'login': 'none', 'personal_data': 'no', 'content_only': 'yes'})
    else:        # a game is asked what a game needs (2026-11-30), none of a site's access questions
        brief = d.answer(brief, GAME_ANSWERS)
        d.record_picture_answer(brief, 'image_subject', 'a small hero jumping over platforms')
    return brief


def stores_with(message):
    briefs, store = MemoryBriefs(), MemoryConversationStore()
    row = briefs.save(project_id='p', account_id='a', brief=brief_of(message), expected_revision=0)
    return row, briefs, store



@unittest.skipUnless(HAS_FASTAPI, 'fastapi is required to import the app')
class TheFlagOffAnswerIsMains(unittest.TestCase):
    """F1: the plan and the admission of a game, with the rollout closed to the account, equal main's recorded answers."""

    def run_it(self, account):
        from omni_prod import investor_app as IA
        from omni_prod.planning.architect import ChiefArchitect
        row, briefs, store = stores_with(GAME)
        contract = C.build(row.brief)
        plan = json.loads(json.dumps(ChiefArchitect().plan(contract, status='PROPOSED', account_id=account), default=str))
        with mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                mock.patch.object(IA, '_conversation_store', return_value=store), \
                mock.patch.object(IA, '_brief_repo', return_value=briefs):
            try:
                IA._bind_execution_plan('p', row.fingerprint, account_id=account)
                admission = 'ADMITTED'
            except IA.HTTPException as exc:
                admission = {'status': exc.status_code, 'detail': exc.detail}
        return contract, plan, admission

    # The pinned copy holds main's words. The owner's order of 2026-11-30 (no internal word reaches the customer: "דרישה")
    # rewords ONE sentence of the blocked-build text; everything else of main's recorded answer must still be equal, so
    # that sentence alone is mapped back before the comparison.
    REWORDED = (('יש משהו שביקשתם שאי אפשר לבנות כרגע.', 'יש דרישה שאי אפשר לבנות כרגע.'),)

    @classmethod
    def _as_main_worded(cls, value):
        text = json.dumps(value, ensure_ascii=False)
        for new, old in cls.REWORDED:
            text = text.replace(new, old)
        return json.loads(text)

    def assertIsMain(self, contract, plan, admission):
        self.assertEqual(contract.product_family, MAIN['family'])
        self.assertEqual({k: plan[k] for k in MAIN['plan']}, MAIN['plan'])
        self.assertEqual(self._as_main_worded(admission), MAIN['admission'])

    def test_with_the_flag_unset_off_or_owner_for_another_account_the_answer_is_mains(self):
        for value, account in ((None, _FOUNDER_DEFAULT), (None, OTHER), ('off', _FOUNDER_DEFAULT), ('owner', OTHER),
                               ('owner', None)):
            with self.subTest(flag=value, account=account), flag(value):
                self.assertIsMain(*self.run_it(account))

    def test_main_says_what_the_review_found_it_said(self):
        self.assertFalse(MAIN['plan']['executable'])
        self.assertEqual(MAIN['plan']['feasibility']['outcome'], 'UNSUPPORTED')
        self.assertEqual(MAIN['plan']['architecture'], 'game: not executable in this release')
        self.assertEqual((MAIN['admission']['status'], MAIN['admission']['detail']['error']), (409, 'capability_not_feasible'))

    def test_a_rollout_that_lets_the_account_through_makes_the_game_buildable_and_admits_it(self):
        for value, account in (('owner', _FOUNDER_DEFAULT), ('all', OTHER)):
            with self.subTest(flag=value), flag(value):
                contract, plan, admission = self.run_it(account)
                self.assertTrue(plan['executable'])
                self.assertEqual(plan['feasibility']['outcome'], 'FEASIBLE_WITH_CONSTRAINTS')
                self.assertEqual(admission, 'ADMITTED')

    def test_a_plan_saved_while_the_rollout_was_open_is_not_admitted_once_it_closes(self):
        from omni_prod import investor_app as IA
        from omni_prod.planning.architect import ChiefArchitect
        row, briefs, store = stores_with(GAME)
        with flag('owner'):
            plan = ChiefArchitect().plan(C.build(row.brief), status='PROPOSED', account_id=_FOUNDER_DEFAULT)
        self.assertTrue(plan['executable'])
        store.save_plan(project_id='p', brief_revision=row.revision, brief_fingerprint=row.fingerprint, plan=plan)
        with flag('off'), mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                mock.patch.object(IA, '_conversation_store', return_value=store), \
                mock.patch.object(IA, '_brief_repo', return_value=briefs):
            with self.assertRaises(IA.HTTPException) as caught:
                IA._bind_execution_plan('p', row.fingerprint, account_id=_FOUNDER_DEFAULT)
        self.assertEqual((caught.exception.status_code, caught.exception.detail['error']), (409, 'capability_not_feasible'))
        self.assertEqual(caught.exception.detail['outcome'], 'UNSUPPORTED')

    def test_a_plan_saved_while_the_rollout_was_closed_does_not_refuse_once_it_opens(self):
        """I3: a saved non-executable plan was re-planned only in one direction, so a rollout opened later kept answering
        capability_not_feasible from the stored plan."""
        from omni_prod import investor_app as IA
        from omni_prod.planning.architect import ChiefArchitect
        row, briefs, store = stores_with(GAME)
        with flag('off'):
            plan = ChiefArchitect().plan(C.build(row.brief), status='PROPOSED', account_id=_FOUNDER_DEFAULT)
        self.assertFalse(plan['executable'])
        store.save_plan(project_id='p', brief_revision=row.revision, brief_fingerprint=row.fingerprint, plan=plan)
        with flag('owner'), mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                mock.patch.object(IA, '_conversation_store', return_value=store), \
                mock.patch.object(IA, '_brief_repo', return_value=briefs):
            binding = IA._bind_execution_plan('p', row.fingerprint, account_id=_FOUNDER_DEFAULT)
        self.assertEqual(binding['status'], 'APPROVED')

    def test_on_the_two_gate_flow_a_plan_verified_before_the_rollout_opened_asks_for_the_spec_again(self):
        """The verifier checked the old (gap) graph; the new one is not verified, so the stored refusal is not simply replaced."""
        from omni_prod import investor_app as IA
        from omni_prod.intake import approval_flow as AF
        briefs, store = MemoryBriefs(), MemoryConversationStore()
        sup = ConversationSupervisor(briefs=briefs, store=store)
        with flag('owner'):
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message=GAME, lang='en')
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, answers=GAME_ANSWERS, lang='en')   # the game's own questions
            for _ in range(14):
                if briefs.latest('p').complete:
                    break
                sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message='you decide', lang='en')
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message='a small hero jumping over platforms', lang='en')
            row = briefs.latest('p')
            sup.approve_spec(project_id='p', account_id=_FOUNDER_DEFAULT, brief_fingerprint=row.fingerprint, lang='en')
            saved = store.plan_for('p', row.fingerprint)
            self.assertTrue(saved['plan'][AF.GATE_KEY]['verification']['accepted'])
            saved['plan']['executable'] = False                    # as if it had been made while the rollout was closed
            with mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                    mock.patch.object(IA, '_conversation_store', return_value=store), \
                    mock.patch.object(IA, '_brief_repo', return_value=briefs):
                with self.assertRaises(IA.HTTPException) as caught:
                    IA._bind_execution_plan('p', row.fingerprint, account_id=_FOUNDER_DEFAULT)
        self.assertEqual((caught.exception.status_code, caught.exception.detail['error']), (409, 'plan_stale'))

    def test_a_site_and_an_app_are_planned_the_same_whatever_the_flag(self):
        from omni_prod.planning.architect import ChiefArchitect
        row, _, _ = stores_with(SITE)
        contract = C.build(row.brief)
        seen = []
        for value, account in ((None, OTHER), ('owner', _FOUNDER_DEFAULT), ('all', OTHER)):
            with flag(value):
                plan = ChiefArchitect().plan(contract, status='PROPOSED', account_id=account)
            seen.append(json.dumps(plan, sort_keys=True, default=str))
            self.assertTrue(plan['executable'], value)
        self.assertEqual(len(set(seen)), 1)


class TheClassifierIsMains(unittest.TestCase):
    def test_a_passing_game_word_in_a_text_that_describes_a_site_is_still_a_website(self):
        """families.classify_family read EXECUTABLE to decide that a family it cannot build, mentioned in passing in a text that
        describes a site, is not the request. With `game` in EXECUTABLE for every account that rule stopped holding for
        games, so with the flag off such a text was refused as a game instead of built as the site main built (found while
        fixing F1; the answers below are main's)."""
        from omni_prod.intake.families import classify_family
        for text, family in (('הנה מבנה הדף של העסק שלנו: בסוף ילדים יוכלו לשחק משחק קטן', 'website'),
                             ('מבנה הדף: בראש תמונה, ובסוף משחק קטן לילדים', 'website'),
                             ('אני רוצה משחק פלטפורמות קטן לטלפון, עם שלבים וניקוד', 'game')):
            for value in (None, 'owner', 'all'):
                with self.subTest(text=text[:20], flag=value), flag(value):
                    self.assertEqual(classify_family(text), family)


class ThePlannerAndTheRouterAskTheSameQuestion(unittest.TestCase):
    def test_a_family_is_buildable_for_the_planner_exactly_when_the_router_supports_it(self):
        from omni_prod.intake.families import FAMILIES
        from omni_prod.output_profile import PROFILES, executable_for, route
        for value in (None, 'off', 'owner', 'all'):
            for account in (_FOUNDER_DEFAULT, OTHER, None):
                with self.subTest(flag=value, account=account), flag(value):
                    buildable = executable_for(account)
                    for family in FAMILIES:
                        self.assertEqual(family in buildable, route(family, account).supported if family in PROFILES else False,
                                         family)

    def test_the_gated_families_are_exactly_the_ones_the_router_can_refuse(self):
        from omni_prod.intake.families import ROLLOUT_GATED
        from omni_prod.output_profile import ROLLOUT_REFUSALS
        self.assertEqual(set(ROLLOUT_GATED), set(ROLLOUT_REFUSALS))

    def test_a_mistyped_rollout_raises_in_the_planner_as_it_does_in_the_router(self):
        from omni_prod.output_profile import executable_for
        with flag('on'), self.assertRaises(ValueError):
            executable_for(_FOUNDER_DEFAULT)

    def test_the_conversation_plans_a_game_for_the_account_of_the_turn(self):
        """The supervisor sets the account of the turn; its plan (approve_spec) and its feasibility answer read it."""
        def run(account):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message=GAME, lang='en')
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, answers=GAME_ANSWERS, lang='en')   # the game's own questions
            for _ in range(14):
                if sup.briefs.latest('p').complete:
                    break
                sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message='you decide', lang='en')
            row = sup.briefs.latest('p')
            self.assertTrue(row.complete)
            with mock.patch('omni_prod.conversation.supervisor._TURN_ACCOUNT') as var:
                var.get.return_value = account
                return sup._feasibility(row)
        with flag('owner'):
            self.assertTrue(run(_FOUNDER_DEFAULT)['buildable'])
            other = run(OTHER)
        self.assertFalse(other['buildable'])
        self.assertIn('game', json.dumps(other))

    def test_turn_and_approve_spec_set_the_account_for_the_feasibility_they_ask(self):
        from omni_prod.conversation import supervisor as SV
        seen = []
        real = SV.F.assess

        def spy(contract, account_id=None):
            seen.append(account_id)
            return real(contract, account_id)
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
        with flag('owner'), mock.patch.object(SV.F, 'assess', spy):
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message=GAME, lang='en')
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, answers=GAME_ANSWERS, lang='en')   # the game's own questions
            for _ in range(14):
                if sup.briefs.latest('p').complete:
                    break
                sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message='you decide', lang='en')
            row = sup.briefs.latest('p')
            self.assertTrue(row.complete)
            sup.approve_spec(project_id='p', account_id=_FOUNDER_DEFAULT, brief_fingerprint=row.fingerprint, lang='en')
        self.assertTrue(seen)
        self.assertEqual(set(seen), {_FOUNDER_DEFAULT})
        self.assertIsNone(SV._TURN_ACCOUNT.get())                  # and it is released


class TheFamilyTravelsWithTheContract(unittest.TestCase):
    """F2, on the real contract objects: the approved prompt -> the compiled m5 contract -> its stored JSON -> what the
    worker reads (is_game_build). The rollout is open here: with OMNI_OUTPUT_GAME off the line is not written at all
    (tests/test_game_loud_failures.py)."""

    def setUp(self):
        patcher = flag('all')
        patcher.start()
        self.addCleanup(patcher.stop)

    def compiled(self, message, **kw):
        from omni_prod.product_architect import ProductArchitect
        prompt, _ = d.build_prompt(brief_of(message))
        return prompt, ProductArchitect().compile(prompt, project_id='prj_x', contract_version=1, **kw)

    def test_a_games_contract_says_game_in_output_family_and_never_in_product_family(self):
        from omni_prod.game_kit.builder import is_game_build
        prompt, contract = self.compiled(GAME)
        self.assertEqual(contract.output_family, 'game')
        self.assertNotEqual(contract.product_family, 'game')            # the web infrastructure profile: why the worker never saw it
        self.assertIn(contract.product_family, ('self_contained_web_v1', 'managed_web_saas_v1'))
        stored = contract.to_dict()
        self.assertEqual(stored['output_family'], 'game')
        self.assertTrue(is_game_build({'build_contract': stored}))
        self.assertFalse(is_game_build({'build_contract': {'product_family': 'game'}}))     # the key the worker used to read

    def test_the_stored_contract_reads_back_with_its_family_and_its_fingerprint_verifies(self):
        from omni_prod.build_contract import BuildContract
        _, contract = self.compiled(GAME)
        back = BuildContract.from_dict(json.loads(json.dumps(contract.to_dict())))
        self.assertEqual(back.output_family, 'game')
        self.assertTrue(back.verify_fingerprint())
        forged = json.loads(json.dumps(contract.to_dict()))
        forged['output_family'] = ''                                 # a stored contract whose family was edited no longer verifies
        with self.assertRaises(ValueError):
            BuildContract.from_dict(forged)

    def test_a_site_prompt_and_contract_are_what_they_were(self):
        prompt, contract = self.compiled(SITE)
        self.assertNotIn('Output type', prompt)
        self.assertEqual(contract.output_family, '')
        self.assertNotIn('output_family', contract.to_dict())

    def test_text_the_customer_typed_never_sets_the_family(self):
        from omni_prod.intake.families import output_type_line, read_output_type
        line = output_type_line('game')
        self.assertEqual(read_output_type(line), '')                                  # no approved block at all
        prompt, contract = self.compiled(SITE + '\n' + line)
        self.assertEqual(contract.output_family, '')
        self.assertEqual(read_output_type(prompt), '')
        self.assertIsNone(output_type_line('website'))

    def test_a_customers_value_inside_the_block_never_sets_the_family(self):
        """Only the line DIRECTLY after the marker is read: customer values further down the block (audience, main action,
        facts) that carry the same words are not (second review of #570, I1)."""
        from omni_prod.intake.families import output_type_line, read_output_type
        line = output_type_line('game')
        site_prompt, _ = d.build_prompt(brief_of(SITE))
        self.assertEqual(read_output_type(site_prompt), '')
        self.assertEqual(read_output_type(site_prompt + '\nAudience: ' + line), '')
        self.assertEqual(read_output_type(site_prompt.replace('Sign-in:', 'Main action: ' + line + '\nSign-in:')), '')
        game_prompt, _ = d.build_prompt(brief_of(GAME))
        self.assertEqual(read_output_type(game_prompt), 'game')                      # positive control
        self.assertEqual(read_output_type(game_prompt + '\nAudience: ' + output_type_line('game')), 'game')

    def test_the_line_is_in_the_decisions_block_that_is_never_cut(self):
        prompt, cut = d.build_prompt(brief_of(GAME))
        self.assertIsNone(cut)
        self.assertGreater(prompt.index('Output type v1:'), prompt.index(d.BRIEF_MARKER))


@unittest.skipUnless(HAS_FASTAPI, 'fastapi is required to import the app')
class AdmissionRefusesAGameThatTheContractDoesNotCarry(unittest.TestCase):
    """F2, the honest state when the family does not travel: refused out loud, never built as a website."""

    def setUp(self):
        patcher = flag('all')       # the rollout is open: with it off the line is not written (tests/test_game_loud_failures.py)
        patcher.start()
        self.addCleanup(patcher.stop)

    def compiled(self, message):
        from omni_prod.product_architect import ProductArchitect
        return ProductArchitect().compile(d.build_prompt(brief_of(message))[0], project_id='prj_x', contract_version=1)

    def row(self, message):
        return stores_with(message)[0]

    def test_a_game_with_a_contract_that_carries_it_passes_and_one_that_does_not_is_refused(self):
        from omni_prod import investor_app as IA
        game_row, site_contract = self.row(GAME), self.compiled(SITE)
        IA._require_output_family(game_row, self.compiled(GAME))
        with self.assertRaises(IA.HTTPException) as caught:
            IA._require_output_family(game_row, site_contract)            # a website's contract for a game's brief
        self.assertEqual((caught.exception.status_code, caught.exception.detail['error']), (409, 'output_family_not_carried'))
        self.assertEqual((caught.exception.detail['expected'], caught.exception.detail['carried']), ('game', ''))

    def test_a_site_whose_contract_claims_to_be_a_game_is_refused(self):
        import dataclasses
        from omni_prod import investor_app as IA
        claims = dataclasses.replace(self.compiled(SITE), output_family='game')
        with self.assertRaises(IA.HTTPException) as caught:
            IA._require_output_family(self.row(SITE), claims)
        self.assertEqual(caught.exception.detail['error'], 'output_family_not_carried')

    def test_a_site_with_a_site_contract_is_not_touched(self):
        from omni_prod import investor_app as IA
        IA._require_output_family(self.row(SITE), self.compiled(SITE))

    def test_the_build_routes_own_admission_checks_the_contract_it_is_given(self):
        from omni_prod import investor_app as IA
        row, briefs, store = stores_with(GAME)
        with flag('owner'), mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                mock.patch.object(IA, '_conversation_store', return_value=store), \
                mock.patch.object(IA, '_brief_repo', return_value=briefs):
            binding = IA._bind_execution_plan('p', row.fingerprint, account_id=_FOUNDER_DEFAULT, build_contract=self.compiled(GAME))
            self.assertEqual(binding['status'], 'APPROVED')
            with self.assertRaises(IA.HTTPException) as caught:
                IA._bind_execution_plan('p', row.fingerprint, account_id=_FOUNDER_DEFAULT, build_contract=self.compiled(SITE))
        self.assertEqual(caught.exception.detail['error'], 'output_family_not_carried')

    def test_with_the_flag_off_the_refusal_is_still_mains_not_this_one(self):
        """The family check comes after the feasibility gate: a closed rollout answers capability_not_feasible as it always did."""
        from omni_prod import investor_app as IA
        row, briefs, store = stores_with(GAME)
        with flag(), mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                mock.patch.object(IA, '_conversation_store', return_value=store), \
                mock.patch.object(IA, '_brief_repo', return_value=briefs):
            with self.assertRaises(IA.HTTPException) as caught:
                IA._bind_execution_plan('p', row.fingerprint, account_id=_FOUNDER_DEFAULT, build_contract=self.compiled(SITE))
        self.assertEqual(caught.exception.detail['error'], 'capability_not_feasible')


if __name__ == '__main__':
    unittest.main()
