"""The architecture stage runs on a strong model for every customer (the owner, 2026-12-07).

Real RoutedModelGateway (real ranking, real budget authorization), the real shipped model-catalog.json through the real parser,
the real cost-class restriction. Only the provider's answer is a double (tests.test_stage_routing._Provider).
"""
from __future__ import annotations

import os
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from tests.test_stage_routing import FABLE, OPUS, SONNET, OWNER, _Provider, _gw, _on

CATALOG = Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json'
KEYS = {'ANTHROPIC_API_KEY': 'sk-ant-' + 'x' * 30, 'GEMINI_API_KEY': 'g' * 30, 'OPENAI_API_KEY': 'o' * 30}


def _real(env=None):
    from omni_prod.model_catalog import parse_model_catalog
    return parse_model_catalog(CATALOG.read_text(encoding='utf-8'), KEYS if env is None else env)


def _run(task, gw=None):
    gw = gw or _gw(_real())
    gw.complete_json(system='s', user='u', max_tokens=6000, task=task)
    return gw


class TheArchitectIsStrong(unittest.TestCase):
    def setUp(self):
        os.environ.pop('OMNI_ARCHITECT_MODEL', None)

    def test_a_customer_build_architecture_goes_to_opus_on_the_real_catalog(self):
        _run('architecture')
        self.assertEqual([n for n, _ in _Provider.calls], [OPUS])

    def test_opus_is_not_chosen_for_any_other_task(self):
        for task in ('codegen', 'repair', 'review', 'security_review', 'conversation', 'conversation_complex',
                     'direction_sketch', 'modification', 'general', 'classification', 'screenshot_fix'):
            gw = _gw(_real())
            try:
                gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
            except Exception:
                pass
            self.assertNotIn(OPUS, [n for n, _ in _Provider.calls], task)

    def test_eligible_refuses_opus_outside_the_architecture_even_when_enabled_with_a_high_quality(self):
        from omni_prod.intelligence.task_policy import eligible
        for model in (OPUS, 'claude-opus-5-5'):
            self.assertTrue(eligible('architecture', model_id=model, quality=95), model)
            for task in ('codegen', 'repair', 'review', 'conversation', 'general', 'modification'):
                self.assertFalse(eligible(task, model_id=model, quality=95), (model, task))

    def test_when_opus_fails_the_station_answers_with_sonnet(self):
        gw = _gw(_real())
        _Provider.fail = {OPUS}
        gw.complete_json(system='s', user='u', max_tokens=6000, task='architecture')
        self.assertEqual([n for n, _ in _Provider.calls][:2], [OPUS, SONNET])

    def test_without_the_anthropic_key_there_is_no_opus_and_the_station_routes_as_before(self):
        gw = _gw(_real({'GEMINI_API_KEY': 'g' * 30, 'OPENAI_API_KEY': 'o' * 30}))
        self.assertIsNone(gw.strong_lead)
        _run('architecture', gw)
        self.assertNotIn(OPUS, [n for n, _ in _Provider.calls])

    def test_the_kill_switch_and_an_unknown_value(self):
        with mock.patch.dict(os.environ, {'OMNI_ARCHITECT_MODEL': 'station'}):
            _run('architecture')
            self.assertEqual([n for n, _ in _Provider.calls], [SONNET])
        for bad in ('opus', 'on', '1', 'Strong2'):
            with mock.patch.dict(os.environ, {'OMNI_ARCHITECT_MODEL': bad}), self.assertRaises(ValueError, msg=bad):
                _gw(_real())

    def test_a_light_class_build_gets_opus_for_the_architecture_and_still_not_for_code(self):
        gw = _gw(_real(), )
        gw.bind_budget(Decimal('0.60'))
        gw.restrict_to_cost_class('light')
        gw.complete_json(system='s', user='u', max_tokens=6000, task='architecture')
        self.assertEqual([n for n, _ in _Provider.calls], [OPUS])
        gw.complete_json(system='s', user='u', max_tokens=6000, task='codegen')
        self.assertNotIn(OPUS, [n for n, _ in _Provider.calls[1:]])

    def test_a_budget_too_small_for_the_opus_worst_case_skips_it_and_the_cap_holds(self):
        gw = _gw(_real())
        gw.bind_budget(Decimal('0.05'))
        try:
            gw.complete_json(system='s', user='u', max_tokens=6000, task='architecture')
        except Exception:
            pass
        self.assertNotIn(OPUS, [n for n, _ in _Provider.calls])

    def test_every_class_but_zero_orders_the_architecture_opus_then_sonnet_and_the_other_tasks_keep_their_class_rules(self):
        from omni_prod.pricing import CostClass
        ask = {'system': 's', 'user': 'u', 'max_tokens': 6000}
        for cc in CostClass:
            gw = _gw(_real())
            gw.restrict_to_cost_class(cc)
            names = [r[0].endpoint.name for r in gw.ranked_routes(ask, 'architecture')]
            if cc == CostClass.ZERO:
                self.assertNotIn(OPUS, names, cc)
                self.assertNotIn(SONNET, names, cc)
                continue
            self.assertEqual(names[:2], [OPUS, SONNET], cc)
        for cc in (CostClass.ADVANCED,):          # Sonnet is above this class's price ceiling: not for code, repair or review
            gw = _gw(_real())
            gw.restrict_to_cost_class(cc)
            for task in ('codegen', 'repair', 'review', 'modification'):
                self.assertNotIn(SONNET, [r[0].endpoint.name for r in gw.ranked_routes(ask, task)], (cc, task))

    def test_without_the_strong_lead_switch_the_classes_are_as_before(self):
        from omni_prod.pricing import CostClass
        with mock.patch.dict(os.environ, {'OMNI_ARCHITECT_MODEL': 'station'}):
            gw = _gw(_real())
            gw.restrict_to_cost_class(CostClass.ADVANCED)
            self.assertNotIn(SONNET, [r[0].endpoint.name for r in gw.ranked_routes(
                {'system': 's', 'user': 'u', 'max_tokens': 6000}, 'architecture')])

    def test_the_zero_class_admits_no_external_model_so_no_strong_lead_either(self):
        from omni_prod.pricing import CostClass
        gw = _gw(_real())
        gw.bind_difficulty('complex')
        gw.restrict_to_cost_class(CostClass.ZERO)
        for task in ('architecture', 'codegen'):
            try:
                gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
            except Exception:
                pass
        self.assertEqual(_Provider.calls, [])

    def test_the_owners_stage_plan_still_decides_the_architecture_for_the_owner(self):
        from omni_prod import stage_routing as S
        gw = _gw(_real())
        with _on():
            S.bind(gw, OWNER, {})
        gw.complete_json(system='s', user='u', max_tokens=2000, task='architecture')
        self.assertEqual([n for n, _ in _Provider.calls], [FABLE])


if __name__ == '__main__':
    unittest.main()
