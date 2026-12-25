"""Quality routing (track E04, OMNI_QUALITY_ROUTING, off by default; docs/design/quality-routing.md): work that a check or the reviewer
refused is repaired first by an approved model stronger than the one that wrote it.

Real: the RoutedModelGateway, the shipped model catalog, the cost classes, the budget, the build engine's own repair loop and the
generator and repair agents. Only the provider's answer and the check's verdict are doubles.
"""
from __future__ import annotations

import os
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.attempt_ledger import RecordingExecutor, TaskTaggedGateway
from omni_prod.autonomous_agents import GeneratorAgent, RepairAgent
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from tests.test_architect_strong_model import KEYS, _real
from tests.test_first_pass_requires_a_passed_build import Architect
from tests.test_stage_routing import GEMINI_FLASH, OPUS, OPUS_5_6, OWNER, SONNET, SONNET_5_6, _Provider, _gw, _on

SOL = 'openai-gpt-6-1-sol'
PASS = ExecutionReport(True, (), 'ok', tests_executed=1)


def _fail(acceptance_id='A1'):
    return ExecutionReport(False, (AcceptanceFailure(acceptance_id, f'{acceptance_id} is wrong', ''),), '')


def _flag(value):
    return mock.patch.dict(os.environ, {'OMNI_QUALITY_ROUTING': value})


class _Files(_Provider):
    """The provider double, answering with a new version of the one file every time."""
    def complete_json(self, **kw):
        super().complete_json(**kw)
        return {'files': [{'path': 'app.py', 'content': f'print({len(_Provider.calls)})\n'}]}


class QualityRouting(unittest.TestCase):
    def setUp(self):
        for name in ('OMNI_ARCHITECT_MODEL', 'OMNI_HARD_CODEGEN_MODEL', 'OMNI_STAGE_ROUTING', 'OMNI_QUALITY_ROUTING', 'OMNI_MODEL_ONLY'):
            self.enterContext(mock.patch.dict(os.environ))
            os.environ.pop(name, None)

    def gateway(self, flag='on', env=None, cost_class='heavy', difficulty=None):
        from omni_prod.pricing import CostClass
        with _flag(flag):
            gw = _gw(_real(env))
        gw.gateway_factory = _Files
        gw.restrict_to_cost_class(CostClass(cost_class))
        gw.bind_difficulty(difficulty)
        return gw

    def ask(self, gw, task, **kw):
        """The models this one call contacted, in order."""
        before = len(_Provider.calls)
        gw.complete_json(system='s', user='u', max_tokens=kw.pop('max_tokens', 32000), task=task, **kw)
        return [n for n, _ in _Provider.calls[before:]]

    def written_by(self, gw, name, task='codegen'):
        """`name` writes the code: every other model of the task fails."""
        _Provider.fail = {m.endpoint.name for m in gw.ranked} - {name}
        try:
            self.assertEqual(self.ask(gw, task)[-1], name)
        finally:
            _Provider.fail = set()
            gw.unavailable.clear()

    def build(self, gw, reports):
        reports = list(reports)
        executor = type('Checks', (), {'execute': lambda self, **kw: reports.pop(0)})()
        engine = AutonomousProductEngine(architect=Architect(), generator=GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                                         repairer=RepairAgent(TaskTaggedGateway(gw, 'repair')),
                                         executor=RecordingExecutor(executor, gw.recorder), max_repair_rounds=6)
        with mock.patch.dict(os.environ, {'OMNI_ROUND_PREFLIGHT': '0'}):
            result = engine.build('synthetic')
        return result, [n for n, _ in _Provider.calls]

    # ---- the engine's own loop
    def test_the_engines_repairs_go_to_the_strong_model_after_a_failed_check_and_after_the_reviewer(self):
        for refused_by in ('A1', 'REVIEW'):
            gw = self.gateway()
            result, models = self.build(gw, [_fail(refused_by), _fail('A2'), PASS])
            self.assertEqual((result.status, result.repair_rounds), ('ready', 2))
            self.assertEqual(models, [SONNET, OPUS, OPUS], refused_by)
            reasons = [r.selection_reason for r in gw.recorder.records if r.task_type == 'repair']
            self.assertIn(f'quality routing: repair round 1, the work of {SONNET} was refused; a stronger approved model goes first', reasons[0])
            self.assertIn(f'round 2, the work of {OPUS} was refused; the strongest approved model keeps it', reasons[1])

    def test_off_is_the_default_and_every_repair_routes_as_before(self):
        self.assertEqual(self.build(self.gateway('off'), [_fail(), _fail('A2'), PASS])[1], [SONNET, SONNET, SONNET])
        self.assertEqual(self.build(self.gateway(''), [_fail(), PASS])[1], [SONNET, SONNET])
        gw = _gw(_real())                                     # the variable is not set at all
        self.assertFalse(gw.quality_routing)

    def test_a_build_that_passes_its_first_check_never_calls_the_strong_model(self):
        self.assertEqual(self.build(self.gateway(), [PASS])[1], [SONNET])

    # ---- the ladder
    def test_a_cheaper_writer_goes_one_step_up_and_not_straight_to_the_strong_model(self):
        gw = self.gateway()
        self.written_by(gw, GEMINI_FLASH)
        gw.begin_repair_round(1)
        routes = [r[0].endpoint.name for r in gw.ranked_routes({'max_tokens': 32000}, 'repair')]
        self.assertEqual(routes[:4], [SONNET, SOL, OPUS, GEMINI_FLASH])

    def test_the_strongest_refused_writer_counts_and_not_the_last(self):
        gw = self.gateway()
        self.ask(gw, 'codegen')
        gw.begin_repair_round(0)                              # a pre-flight fix before the first check
        self.written_by(gw, GEMINI_FLASH, 'repair')
        gw.begin_repair_round(1)
        self.assertEqual(self.ask(gw, 'repair'), [OPUS])

    def test_work_of_the_strong_model_stays_with_it(self):
        gw = self.gateway(difficulty='complex')
        self.assertEqual(self.ask(gw, 'codegen'), [OPUS])
        gw.begin_repair_round(1)
        self.assertEqual(self.ask(gw, 'repair'), [OPUS])

    def test_the_decision_holds_for_the_whole_round(self):
        gw = self.gateway()
        self.written_by(gw, GEMINI_FLASH)
        gw.begin_repair_round(1)
        self.assertEqual(self.ask(gw, 'repair'), [SONNET])
        gw.begin_repair_round(1)                              # the pre-flight of the same round: no check ran in between
        self.assertEqual(self.ask(gw, 'repair'), [SONNET])
        gw.begin_repair_round(2)
        self.assertEqual(self.ask(gw, 'repair'), [OPUS])

    def test_an_unknown_writer_changes_nothing_in_round_one_and_goes_up_from_round_two(self):
        gw = self.gateway()                                   # a new worker continues the build: nobody wrote through this gateway
        gw.begin_repair_round(1)
        self.assertEqual(self.ask(gw, 'repair'), [SONNET])
        gw = self.gateway()
        gw.begin_repair_round(2)
        self.assertEqual(self.ask(gw, 'repair'), [OPUS])
        self.assertIn('the work of an earlier worker was refused', gw.recorder.records[-1].selection_reason)

    # ---- what it does not touch
    def test_a_repair_nobody_named_a_round_for_and_a_preflight_before_the_first_check_route_as_before(self):
        gw = self.gateway()
        self.ask(gw, 'codegen')
        self.assertEqual(self.ask(gw, 'repair'), [SONNET])
        gw.begin_repair_round(0)
        self.assertEqual(self.ask(gw, 'repair'), [SONNET])

    def test_only_repair_changes(self):
        gw, off = self.gateway(), self.gateway('off')
        for g in (gw, off):
            self.ask(g, 'codegen')
            g.begin_repair_round(1)
        for task in ('architecture', 'codegen', 'modification', 'review', 'classification', 'general', 'conversation'):
            self.assertEqual([r[0].endpoint.name for r in gw.ranked_routes({'max_tokens': 2000}, task)],
                             [r[0].endpoint.name for r in off.ranked_routes({'max_tokens': 2000}, task)], task)

    def test_the_owners_stage_plan_still_decides_his_builds(self):
        from omni_prod import stage_routing as S
        gw = self.gateway()
        with _on():
            S.bind(gw, OWNER, {})
        self.assertEqual(self.ask(gw, 'codegen'), [OPUS_5_6])
        gw.begin_repair_round(1)
        self.assertEqual(self.ask(gw, 'repair'), [SONNET_5_6])

    def test_the_plans_own_use_of_the_strong_model_keeps_its_money_rule(self):
        from omni_prod import stage_routing as S
        cut = {}
        for flag in ('off', 'on'):
            gw = self.gateway(flag)
            with _on():
                S.bind(gw, OWNER, {})
            self.ask(gw, 'codegen')
            gw.begin_repair_round(3)
            route, kwargs, option = next(r for r in gw.ranked_routes({'max_tokens': 32000}, 'repair') if r[0].endpoint.name == OPUS)
            gw.bind_budget(Decimal('0.50'))                   # 32,000 tokens of it cost 0.64
            gw.state.external_spend_usd = Decimal('0')
            cut[flag] = gw.fit_to_budget(route, {**kwargs, 'max_tokens': 32000}, option, 'repair', 32000)
        self.assertEqual(cut, {'off': None, 'on': None})

    # ---- limits that still hold
    def test_when_the_strong_model_fails_the_usual_one_repairs(self):
        gw = self.gateway()
        self.ask(gw, 'codegen')
        gw.begin_repair_round(1)
        _Provider.fail = {OPUS}
        self.assertEqual(self.ask(gw, 'repair'), [OPUS, SONNET])

    def test_a_worker_without_the_strong_model_routes_as_before_and_does_not_claim_otherwise(self):
        gw = self.gateway(env={k: v for k, v in KEYS.items() if k != 'ANTHROPIC_API_KEY'})
        first = self.ask(gw, 'codegen')[0]
        off = self.gateway('off', env={k: v for k, v in KEYS.items() if k != 'ANTHROPIC_API_KEY'})
        self.ask(off, 'codegen')
        for g in (gw, off):
            g.begin_repair_round(1)
        self.assertEqual(first, GEMINI_FLASH)
        self.assertEqual(self.ask(gw, 'repair'), [SOL])       # the one measured model above the writer
        gw.begin_repair_round(2)
        self.assertEqual(self.ask(gw, 'repair'), self.ask(off, 'repair'))
        reason = [r.selection_reason for r in gw.recorder.records if r.task_type == 'repair'][-1]
        self.assertNotIn('quality routing', reason)

    def test_the_money_cap_holds_and_the_usual_repair_is_always_left(self):
        def repaired(spent):
            gw = self.gateway()
            gw.bind_budget(Decimal('1.00'))
            self.ask(gw, 'codegen')
            gw.state.external_spend_usd = Decimal(spent)
            gw.begin_repair_round(1)
            models = self.ask(gw, 'repair')
            record = [r for r in gw.recorder.records if r.task_type == 'repair'][-1]
            return models, _Provider.calls[-1][1], Decimal(str(record.authorized_cost_usd))
        self.assertEqual(repaired('0')[:2], ([OPUS], 32000))              # $0.64 of it and $0.32 of Sonnet's own repair fit
        models, tokens, authorized = repaired('0.30')
        self.assertEqual(models, [OPUS])
        self.assertTrue(6000 <= tokens < 32000, tokens)
        self.assertLessEqual(authorized, Decimal('1.00') - Decimal('0.30') - Decimal('0.32'))
        self.assertEqual(repaired('0.60')[0], [SONNET])                   # what is left over does not buy 6,000 tokens of it

    def test_a_timeout_of_the_strong_model_never_costs_the_build_the_repair_it_had_without_the_flag(self):
        """A call that times out keeps its whole reservation. The real engine and budget."""
        class Slow(_Files):
            def complete_json(self, **kw):
                if self.endpoint.name == OPUS:
                    _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
                    raise TimeoutError('timed out')
                return super().complete_json(**kw)
        for budget in ('1.00', '0.80', '0.60'):
            for flag in ('off', 'on'):
                gw = self.gateway(flag)
                gw.gateway_factory = Slow
                gw.bind_budget(Decimal(budget))
                result, models = self.build(gw, [_fail(), PASS])
                self.assertEqual((result.status, models[-1]), ('ready', SONNET), (budget, flag, models))
                self.assertLessEqual(gw.state.external_spend_usd, Decimal(budget))

    def test_the_retries_of_the_strong_model_do_not_spend_the_usual_repairs_money(self):
        """A 503 in the middle of an answer is retried and keeps its reservation (it was served)."""
        from omni_prod.model_gateway import ModelHTTPError

        class Broken(_Files):
            def complete_json(self, **kw):
                if self.endpoint.name == OPUS:
                    _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
                    error = ModelHTTPError('overloaded in the middle of the answer', status=503)
                    error.served = True
                    raise error
                return super().complete_json(**kw)
        for budget in ('0.80', '1.45', '2.00', '2.50'):
            gw = self.gateway()
            gw.gateway_factory, gw.transient_retries, gw.sleep = Broken, 2, lambda seconds: None
            gw.bind_budget(Decimal(budget))
            self.ask(gw, 'codegen')
            gw.begin_repair_round(1)
            models = self.ask(gw, 'repair')
            self.assertEqual((models[0], models[-1], set(models)), (OPUS, SONNET, {OPUS, SONNET}), (budget, models))
            self.assertLessEqual(gw.state.external_spend_usd, Decimal(budget))

    def test_every_request_of_the_strong_model_leaves_the_set_aside_and_no_other_model_does(self):
        """_call_policy is what a first request, a retry and a continuation are all authorized against."""
        gw, seen = self.gateway(), []

        class Watched(_Files):
            def complete_json(self, **kw):
                seen.append((self.endpoint.name, gw._call_policy().external_budget_usd))
                return super().complete_json(**kw)
        gw.gateway_factory = Watched
        gw.bind_budget(Decimal('3.00'))
        self.ask(gw, 'codegen')
        gw.begin_repair_round(1)
        self.ask(gw, 'repair')
        self.ask(gw, 'review')
        self.assertEqual([name for name, _ in seen[:2]], [SONNET, OPUS])
        self.assertEqual(seen[0][1], Decimal('3.00'))
        self.assertLessEqual(seen[1][1], Decimal('3.00') - Decimal('0.32'))
        self.assertEqual(seen[2][1], Decimal('3.00'))

    def test_a_class_whose_price_ceiling_bars_the_strong_model_keeps_it_out_of_repairs(self):
        for name, allowed in (('light', False), ('standard', False), ('advanced', False), ('heavy', True), ('extreme', True)):
            gw = self.gateway(cost_class=name)
            self.ask(gw, 'codegen')
            for number in (1, 2):
                gw.begin_repair_round(number)
                routes = gw.ranked_routes({'max_tokens': 32000}, 'repair')
                self.assertEqual(OPUS in [r[0].endpoint.name for r in routes], allowed, (name, number))
        off, on = self.gateway('off', cost_class='advanced'), self.gateway(cost_class='advanced', difficulty='complex')
        for gw in (off, on):
            self.ask(gw, 'codegen')                           # the plan's approval of the strong model for hard code still stands
            gw.begin_repair_round(1)
        self.assertEqual([r[0].endpoint.name for r in on.ranked_routes({'max_tokens': 32000}, 'repair')],
                         [r[0].endpoint.name for r in off.ranked_routes({'max_tokens': 32000}, 'repair')])

    def test_a_model_whose_answer_was_rejected_is_not_the_writer(self):
        from omni_prod.model_gateway import ModelGatewayError
        gw, answers = self.gateway(), []

        def first_is_unusable(answer):
            answers.append(answer)
            if len(answers) == 1:
                raise ModelGatewayError('the code lost its indentation')
        self.ask(gw, 'codegen', validate=first_is_unusable)
        wrote = _Provider.calls[-1][0]
        gw.begin_repair_round(1)
        self.assertEqual(gw._refused_writers, {wrote})
        self.assertNotEqual(wrote, SONNET)

    def test_a_writer_whose_answer_was_cut_to_fit_the_budget_is_known(self):
        gw = self.gateway()
        gw.bind_budget(Decimal('0.30'))                       # 32,000 tokens of Sonnet cost 0.32
        self.assertEqual(self.ask(gw, 'codegen'), [SONNET])
        self.assertLess(_Provider.calls[-1][1], 32000)
        gw.begin_repair_round(1)
        self.assertEqual(gw._refused_writers, {SONNET})

    def test_a_class_that_admits_no_paid_model_gets_no_strong_model(self):
        from omni_prod.pricing import CostClass
        gw = self.gateway()
        gw.cost_class = CostClass.ZERO
        gw._writers.add(SONNET)
        gw.begin_repair_round(1)
        self.assertNotIn(OPUS, [r[0].endpoint.name for r in gw.ranked_routes({'max_tokens': 2000}, 'repair')])

    def test_an_unknown_value_stops_the_gateway_and_the_worker(self):
        from omni_prod import worker
        for bad in ('true', '1', 'owner', 'yes'):
            with self.assertRaisesRegex(ValueError, 'OMNI_QUALITY_ROUTING'):
                self.gateway(bad)
            with _flag(bad), self.assertRaisesRegex(ValueError, 'OMNI_QUALITY_ROUTING'):
                worker.main()

    def test_the_evidence_export_names_the_flag(self):
        from omni_prod.evidence_export import runtime
        self.assertEqual(runtime({'OMNI_QUALITY_ROUTING': 'on'})['flags']['OMNI_QUALITY_ROUTING'], 'on')


if __name__ == '__main__':
    unittest.main()
