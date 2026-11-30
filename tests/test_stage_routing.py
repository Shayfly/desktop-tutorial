"""Per-stage model routing for the owner's measurement builds (the owner, 2026-11-30; omni_prod/stage_routing.py).

Real RoutedModelGateway (the real `_route`, the real ranking, the real budget authorization), the real
`worker_tasks.bind_model_budget_to_reservation` and the real flag/account gate. Only the provider's answer is a double.
The catalog entries are shaped like the real ones: Opus and Fable enrolled with a placeholder quality of 1, far below every
task's mandatory floor, so without the plan nothing ever routes to them.
"""
from __future__ import annotations

import os
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.model_catalog import CatalogModel
from omni_prod.model_gateway import ModelEndpoint, ModelGatewayError, ModelHTTPError
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import ModelOption, RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway

OWNER = 'usr_GCWlMxENgr9vpwph'
FABLE, OPUS, SONNET = 'anthropic-claude-fable-5-2', 'anthropic-claude-opus-5-5', 'anthropic-claude-sonnet-5-5'


def _model(name, model, quality, inp, out, max_out):
    return CatalogModel(endpoint=ModelEndpoint(name=name, base_url='https://x.invalid', model=model, api_key='k', external=True,
                                               api_style='anthropic'),
                        option=ModelOption('anthropic', model, quality, 1000, Decimal(inp), Decimal(out)),
                        max_output_tokens=max_out, api_key_env='K')


def _catalog(with_fable=True, with_opus=True):
    out = [_model(SONNET, 'claude-sonnet-5-5', 92, '2', '10', 64000)]
    if with_opus:
        out.append(_model(OPUS, 'claude-opus-5-5', 1, '4', '20', 64000))
    if with_fable:
        out.append(_model(FABLE, 'claude-fable-5-2', 1, '8', '40', 64000))
    return tuple(out)


class _Provider:
    """Answers {'ok': True}; `fail` names the endpoints that answer HTTP 400 instead. Records every call."""
    calls: list = []
    fail: set = set()

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'end_turn'

    def complete_json(self, **kw):
        _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
        if self.endpoint.name in _Provider.fail:
            raise ModelHTTPError('model request failed: HTTP 400: nope', status=400)
        return {'ok': True}


def _gw(catalog=None, **kw):
    _Provider.calls, _Provider.fail = [], set()
    kw.setdefault('primary', None)
    kw.setdefault('fallback', ())
    return RoutedModelGateway(ranked=_catalog() if catalog is None else catalog,
                              routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                    external_budget_usd=Decimal('50'), max_external_calls_per_build=100),
                              gateway_factory=_Provider, transient_retries=0, **kw)


def _request(user=OWNER):
    return {'user_id': user, 'economics_quote': {'components': {'llm_maximum_usd': '5', 'cost_class': 'heavy',
                                                                'founder_test': True}}}


def _on():
    return mock.patch.dict(os.environ, {'OMNI_STAGE_ROUTING': 'owner'})


class TheGate(unittest.TestCase):
    def test_off_by_default_and_the_bind_adds_nothing(self):
        from omni_prod import stage_routing as S
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_STAGE_ROUTING', None)
            self.assertEqual(S.stage_routing_mode(), 'off')
            self.assertIsNone(S.plan_for(OWNER))
            gw = _gw()
            self.assertIsNone(S.bind(gw, OWNER))
            self.assertIsNone(gw.stage_plan)

    def test_an_unknown_flag_value_fails_loudly_and_there_is_no_all(self):
        from omni_prod import stage_routing as S
        for bad in ('all', 'yes', '1', 'true', 'Owner2'):
            with mock.patch.dict(os.environ, {'OMNI_STAGE_ROUTING': bad}):
                with self.assertRaises(ValueError, msg=bad):
                    S.plan_for(OWNER)

    def test_only_the_owner_account_gets_the_plan_and_the_founder_list_does_not_widen_it(self):
        from omni_prod import stage_routing as S
        with _on(), mock.patch.dict(os.environ, {'OMNI_FOUNDER_ACCOUNT_IDS': f'{OWNER},usr_partner'}):
            self.assertIsNotNone(S.plan_for(OWNER))
            self.assertIsNone(S.plan_for('usr_partner'))
            self.assertIsNone(S.plan_for(None))
            self.assertIsNone(S.plan_for(''))

    def test_the_real_worker_binding_carries_the_plan_into_the_evidence_for_the_owner_only(self):
        from omni_prod.worker_tasks import bind_model_budget_to_reservation
        with _on():
            out = bind_model_budget_to_reservation(_gw(), _request(OWNER))
            self.assertEqual(out['stage_routing']['binding'], 'stage_routing')
            self.assertTrue(out['stage_routing']['independence_waived'])
            self.assertEqual(out['stage_routing']['stages']['architecture']['models'], [FABLE])
            other = _gw()
            out2 = bind_model_budget_to_reservation(other, _request('usr_someone_else'))
            self.assertNotIn('stage_routing', out2)
            self.assertIsNone(other.stage_plan)
        out3 = bind_model_budget_to_reservation(_gw(), _request(OWNER))      # flag unset: nothing added
        self.assertNotIn('stage_routing', out3)

    def test_a_catalog_without_a_planned_model_fails_at_bind_time_and_binds_nothing(self):
        from omni_prod import stage_routing as S
        gw = _gw(_catalog(with_fable=False))
        with _on(), self.assertRaises(ModelGatewayError) as ctx:
            S.bind(gw, OWNER)
        self.assertIn(FABLE, str(ctx.exception))
        self.assertIsNone(gw.stage_plan)


class TheRouting(unittest.TestCase):
    def setUp(self):
        from omni_prod import stage_routing as S
        self.gw = _gw()
        with _on():
            S.bind(self.gw, OWNER)

    def call(self, task, **kw):
        return self.gw.complete_json(system='s', user='u', max_tokens=kw.pop('max_tokens', 2000), task=task, **kw)

    def names(self):
        return [n for n, _ in _Provider.calls]

    def test_each_stage_goes_to_its_model_and_only_to_it(self):
        for task in ('architecture', 'codegen', 'review'):
            self.call(task)
        self.assertEqual(self.names(), [FABLE, OPUS, OPUS])

    def test_the_output_floor_lifts_a_small_request_but_not_past_the_models_maximum(self):
        self.call('architecture', max_tokens=6000)
        self.call('codegen', max_tokens=16384)
        self.assertEqual(_Provider.calls, [(FABLE, 16000), (OPUS, 32000)])
        gw = _gw((_model(SONNET, 'claude-sonnet-5-5', 92, '2', '10', 64000), _model(OPUS, 'claude-opus-5-5', 1, '4', '20', 16384),
                  _model(FABLE, 'claude-fable-5-2', 1, '8', '40', 64000)))
        from omni_prod import stage_routing as S
        with _on():
            S.bind(gw, OWNER)
        gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        self.assertEqual(_Provider.calls, [(OPUS, 16384)])

    def test_repair_is_sonnet_first_then_opus_from_the_second_call_on(self):
        for _ in range(3):
            self.call('repair')
        self.assertEqual(self.names(), [SONNET, OPUS, OPUS])

    def test_repair_escalates_inside_a_call_when_the_first_model_fails_and_the_count_is_per_call_not_per_retry(self):
        _Provider.fail = {SONNET}
        self.call('repair')                 # call 1: Sonnet fails, the plan's escalation (Opus) answers
        self.call('repair')                 # call 2: Opus first (and Sonnet is still down: not tried first)
        self.assertEqual(self.names(), [SONNET, OPUS, OPUS])
        self.assertEqual(self.gw.stage_calls['repair'], 2)

    def test_a_staged_task_whose_planned_models_all_fail_raises_and_never_falls_to_another_model(self):
        _Provider.fail = {OPUS}
        with self.assertRaises(ModelGatewayError):
            self.call('codegen')
        self.assertEqual(self.names(), [OPUS])            # Sonnet (quality 92, a normal codegen model) was not tried

    def test_a_task_outside_the_plan_routes_as_before_and_never_reaches_the_unmeasured_models(self):
        self.call('classification')
        self.call('general')
        self.assertEqual(self.names(), [SONNET, SONNET])

    def test_the_local_primary_and_the_configured_fallbacks_do_not_serve_a_staged_task(self):
        from omni_prod import stage_routing as S
        primary_ep = ModelEndpoint(name='local-x', base_url='https://x.invalid', model='claude-sonnet-5-5', api_key='k',
                                   external=False)
        from omni_prod.routed_gateway import ProviderRoute
        gw = _gw(primary=ProviderRoute(primary_ep, Decimal('0')), fallback=(ProviderRoute(
            ModelEndpoint(name='fb', base_url='https://x.invalid', model='claude-sonnet-5-5', api_key='k', external=True),
            Decimal('0.01'), declared_quality=95),))
        with _on():
            S.bind(gw, OWNER)
        _Provider.fail = {OPUS}
        with self.assertRaises(ModelGatewayError):
            gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        self.assertEqual([n for n, _ in _Provider.calls], [OPUS])

    def test_the_attempt_says_it_was_the_plan_that_chose(self):
        self.call('architecture')
        reasons = [e.reason for e in self.gw.events] + [str(getattr(e, 'error', '')) for e in self.gw.events]
        decisions = [r for r in self.gw.recorder.records] if hasattr(self.gw.recorder, 'records') else []
        text = ' '.join(map(str, decisions)) + ' '.join(reasons)
        self.assertIn('stage routing (owner measurement) for architecture, call #1: planned model', text)

    def test_images_still_go_only_to_a_model_with_vision_evidence_so_opus_review_of_a_screenshot_is_refused(self):
        # Opus 5.5 is not in vision_models.VISION_MODELS (no probe run of it exists yet): the design review's screenshots
        # are refused loudly instead of being sent to a model nobody has shown reads them.
        with self.assertRaises(ModelGatewayError) as ctx:
            self.call('review', images=(b'\x89PNG\r\n\x1a\n' + b'0' * 8,))
        self.assertIn('no vision-capable model route', str(ctx.exception))
        self.assertEqual(_Provider.calls, [])


class TheStage(unittest.TestCase):
    def test_a_stage_is_validated(self):
        from omni_prod.stage_routing import Stage
        with self.assertRaises(ValueError):
            Stage(first=(), max_tokens_floor=100)
        with self.assertRaises(ValueError):
            Stage(first=('a',), max_tokens_floor=0)
        with self.assertRaises(ValueError):
            Stage(first=('a',), after=('b',), max_tokens_floor=100)          # `after` without `escalate_after`
        with self.assertRaises(ValueError):
            Stage(first=('a',), escalate_after=1, max_tokens_floor=100)      # `escalate_after` without `after`


if __name__ == '__main__':
    unittest.main()
