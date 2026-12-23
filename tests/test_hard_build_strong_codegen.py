"""Route by difficulty (the owner, 2026-12-07, second order): a `complex` build's code is written by the strong model (Opus),
a simple or standard one stays on the station (Sonnet). The difficulty is the intake contract's own `complexity`, carried by
the plan bound to the build at admission; no second classifier.

Real: the real intake contract and Chief Architect for the words, the real `_bind_execution_plan`, the real worker binding
`bind_build_difficulty`, the real shipped catalog and the real RoutedModelGateway. Only the provider's answer is a double.
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from tests.test_architect_strong_model import _real
from tests.test_game_planner_rollout import flag, stores_with
from tests.test_output_profile_router import GAME, SITE
from tests.test_stage_routing import FABLE, OPUS, OPUS_5_6, OWNER, SONNET, _Provider, _gw, _on


def _gateway(difficulty):
    gw = _gw(_real())
    gw.bind_difficulty(difficulty)
    return gw


def _models(gw, task):
    _Provider.calls.clear()
    gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
    return [n for n, _ in _Provider.calls]


class TheRoutingFollowsTheDifficulty(unittest.TestCase):
    def setUp(self):
        for k in ('OMNI_ARCHITECT_MODEL', 'OMNI_HARD_CODEGEN_MODEL'):
            os.environ.pop(k, None)

    def test_a_complex_build_codegen_goes_to_opus(self):
        self.assertEqual(_models(_gateway('complex'), 'codegen'), [OPUS])

    def test_a_simple_or_standard_build_codegen_stays_on_sonnet_and_so_does_a_build_with_no_plan(self):
        for value in ('simple', 'standard', None):
            self.assertEqual(_models(_gateway(value), 'codegen'), [SONNET], value)

    def test_even_a_complex_build_keeps_repair_review_and_the_conversation_off_opus(self):
        gw = _gateway('complex')
        for task in ('repair', 'review', 'conversation', 'modification', 'general'):
            try:
                self.assertNotIn(OPUS, _models(gw, task), task)
            except Exception:
                self.assertNotIn(OPUS, [n for n, _ in _Provider.calls], task)

    def test_an_unknown_difficulty_raises_and_is_never_read_as_simple_or_complex(self):
        for bad in ('hard', 'COMPLEX', 'high', '', 1, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                _gw(_real()).bind_difficulty(bad)

    def test_when_opus_fails_the_complex_codegen_is_written_by_sonnet(self):
        gw = _gateway('complex')
        _Provider.fail = {OPUS}
        self.assertEqual(_models(gw, 'codegen')[:2], [OPUS, SONNET])

    def test_the_kill_switch_and_a_bad_switch_value(self):
        with mock.patch.dict(os.environ, {'OMNI_HARD_CODEGEN_MODEL': 'station'}):
            self.assertEqual(_models(_gateway('complex'), 'codegen'), [SONNET])
        with mock.patch.dict(os.environ, {'OMNI_HARD_CODEGEN_MODEL': 'opus'}), self.assertRaises(ValueError):
            _gw(_real())

    def test_the_owners_stage_plan_still_decides_the_codegen_for_the_owner(self):
        from omni_prod import stage_routing as S
        gw = _gateway('simple')
        with _on():
            S.bind(gw, OWNER, {})
        self.assertEqual(_models(gw, 'codegen'), [OPUS_5_6])
        gw = _gateway('complex')
        with _on():
            S.bind(gw, OWNER, {})
        self.assertEqual(_models(gw, 'architecture'), [FABLE])

    def test_the_worker_binding_reads_the_stored_plan_and_says_what_it_bound(self):
        from omni_prod import worker_tasks as W
        for stored, expect in (({'complexity': 'complex'}, 'complex'), ({'complexity': 'simple'}, 'simple'), (None, 'unspecified'),
                               ({}, 'unspecified')):
            gw = _gw(_real())
            with mock.patch.object(W, '_read_execution_plan', return_value=stored):
                out = W.bind_build_difficulty(gw, {'binding': 'bound'}, object(), 'bld_1')
            self.assertEqual(out['difficulty']['complexity'], expect)
            self.assertEqual(out['binding'], 'bound')
            self.assertEqual('codegen' in out['difficulty']['strong_model_leads'], expect == 'complex')
        with mock.patch.object(W, '_read_execution_plan', return_value={'complexity': 'hard'}), self.assertRaises(ValueError):
            W.bind_build_difficulty(_gw(_real()), {}, object(), 'bld_1')

    def test_the_evidence_names_only_the_tasks_the_strong_model_really_leads(self):
        from omni_prod import stage_routing as S
        from omni_prod.pricing import CostClass
        self.assertEqual(_gateway('complex').bind_difficulty('complex')['strong_model_leads'], ['architecture', 'codegen'])
        self.assertEqual(_gateway('simple').bind_difficulty('simple')['strong_model_leads'], ['architecture'])
        zero = _gw(_real()); zero.restrict_to_cost_class(CostClass.ZERO)
        self.assertEqual(zero.bind_difficulty('complex')['strong_model_leads'], [])           # the zero class admits no external model
        owner = _gw(_real())
        with _on():
            S.bind(owner, OWNER, {})
        self.assertEqual(owner.bind_difficulty('complex')['strong_model_leads'], [])          # the stage plan decides, Fable served
        keyless = _gw(_real({'GEMINI_API_KEY': 'g' * 30, 'OPENAI_API_KEY': 'o' * 30}))
        self.assertEqual(keyless.bind_difficulty('complex')['strong_model_leads'], [])        # no Anthropic key: no Opus
        with mock.patch.dict(os.environ, {'OMNI_ARCHITECT_MODEL': 'station'}):
            self.assertEqual(_gw(_real()).bind_difficulty('complex')['strong_model_leads'], ['codegen'])

    def test_a_failed_plan_lookup_is_never_reported_as_no_plan(self):
        from omni_prod import worker_tasks as W
        gw = _gw(_real())
        with mock.patch.object(W, '_read_execution_plan', side_effect=RuntimeError('connection lost')), \
                self.assertLogs('omni_prod.worker_tasks', level='ERROR') as logs:
            out = W.bind_build_difficulty(gw, {'binding': 'bound'}, object(), 'bld_1')
        self.assertEqual(out['difficulty']['complexity'], 'lookup_failed')
        self.assertEqual(out['difficulty']['strong_model_leads'], ['architecture'])      # it goes on, on the station route
        self.assertIsNone(gw.build_difficulty)
        self.assertTrue(any('bld_1' in line for line in logs.output))
        with mock.patch.object(W, '_read_execution_plan', return_value=None):
            self.assertEqual(W.bind_build_difficulty(_gw(_real()), {}, object(), 'bld_1')['difficulty']['complexity'], 'unspecified')
        # the wrapper the recorder uses still answers None on a failure, as before
        with mock.patch.object(W, '_read_execution_plan', side_effect=RuntimeError('x')):
            self.assertIsNone(W.execution_plan_binding(object(), 'bld_1'))

    def test_a_build_with_a_tiny_budget_does_not_pay_for_opus_code_and_the_cap_holds(self):
        from decimal import Decimal
        gw = _gateway('complex')
        gw.bind_budget(Decimal('0.30'))
        try:
            gw.complete_json(system='s', user='u', max_tokens=40000, task='codegen')
        except Exception:
            pass
        self.assertNotIn(OPUS, [n for n, _ in _Provider.calls])


class TheDifficultyIsTheIntakeContractsOwn(unittest.TestCase):
    def test_a_game_is_complex_and_a_small_site_is_not(self):
        from omni_prod.intake import contract as C
        from omni_prod.planning.architect import ChiefArchitect
        got = {}
        for name, text in (('game', GAME), ('site', SITE)):
            row, _, _ = stores_with(text)
            contract = C.build(row.brief)
            with flag('all'):
                plan = ChiefArchitect().plan(contract, status='PROPOSED', account_id=OWNER)
            self.assertEqual(plan['complexity'], contract.complexity)
            got[name] = contract.complexity
        self.assertEqual(got['game'], 'complex')
        self.assertNotEqual(got['site'], 'complex')

    def test_admission_binds_the_plans_complexity_to_the_build(self):
        from omni_prod import investor_app as IA
        for text in (SITE, GAME):
            row, briefs, store = stores_with(text)
            with flag('all'), mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                    mock.patch.object(IA, '_conversation_store', return_value=store), \
                    mock.patch.object(IA, '_brief_repo', return_value=briefs):
                bound = IA._bind_execution_plan('p', row.fingerprint, account_id=OWNER)
            from omni_prod.intake import contract as C
            self.assertEqual(bound['complexity'], C.build(row.brief).complexity)

    def test_the_contract_and_the_router_share_one_list_of_values(self):
        from omni_prod.intelligence.task_policy import BUILD_COMPLEXITIES
        self.assertEqual(BUILD_COMPLEXITIES, ('simple', 'standard', 'complex'))


if __name__ == '__main__':
    unittest.main()
